import json, os, shutil, signal, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "autoprompt"
SCRIPT = PLUGIN / "scripts" / "autoprompt.py"
sys.path.insert(0, str(SCRIPT.parent))
import autoprompt as ap

CONFIG = dict(is_enabled=True, prompt="NATIVE PROMPT", prediction_model="", prediction_reasoning_effort="high",
              unsupported_models=["old-model"])

def say(text): return json.dumps({"suggestion": text})


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.data = self.dir / "data"
        (self.dir / "bin").mkdir()
        (self.dir / "bin" / "codex").symlink_to(Path(__file__).with_name("fake_codex.py"))
        self.env = dict(os.environ, PLUGIN_DATA=str(self.data), FAKE_DIR=str(self.dir),
                        PATH=f"{self.dir / 'bin'}{os.pathsep}{os.environ['PATH']}")
        self.config()
        self.script()

    def config(self, **changes):
        ap.write_json(self.data / "prediction-config.json", dict(at=time.time(), config={**CONFIG, **changes}))

    def script(self, *samples, **more):
        (self.dir / "script.json").write_text(json.dumps(dict(samples=samples, **more)))

    def system_path(self):
        """A PATH with ps but no codex."""
        (self.dir / "sys").mkdir()
        (self.dir / "sys" / "ps").symlink_to(shutil.which("ps"))
        return str(self.dir / "sys")

    def popen(self, name, **event):
        event = dict(hook_event_name=name, session_id="s1", turn_id="t1", cwd=str(self.dir), model="new-model",
                     permission_mode="default", **event)
        p = subprocess.Popen([sys.executable, str(SCRIPT)], env=self.env, text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        p.stdin.write(json.dumps(event))
        p.stdin.close()
        p.stdin = None
        return p

    def result(self, p):
        out, err = p.communicate(timeout=20)
        self.assertEqual((p.returncode, err), (0, ""))
        return json.loads(out) if out else None

    def type(self, prompt): return self.result(self.popen("UserPromptSubmit", prompt=prompt))
    def told(self, command):
        out = self.type(command)
        self.assertNotIn("decision", out)  # blocking would cut short a turn in progress
        return out["hookSpecificOutput"]["additionalContext"]

    def stop(self): return self.result(self.popen("Stop"))
    def state(self): return ap.read_json(self.data / "s1.json")

    def calls(self, method):
        f = self.dir / "calls"
        return [p for m, p in map(json.loads, f.read_text().splitlines()) if m == method] if f.exists() else []

    def wait_for(self, check):
        end = time.time() + 10
        while not check():
            self.assertLess(time.time(), end, "timed out")
            time.sleep(0.02)

    def assertEnded(self, out, words):
        self.assertIn(words, out["systemMessage"])
        self.assertNotIn("decision", out)
        self.assertIsNone(self.state())
        self.assertEqual(len(self.calls("thread/fork")), len(self.calls("thread/delete")))


class Commands(Base):
    def test_forms(self):
        for text, limit in [
            ("$autoprompt", 10), ("$autoprompt 3", 3), ("$autoprompt 3 fix this\nand that", 3), ("$autoprompt fix this", 10),
            ("$autoprompt:autoprompt 4 x", 4), ("[$autoprompt](/a b/SKILL.md) 5 y", 5), ("$autoprompt 3rd item first", 10),
        ]:
            with self.subTest(text):
                self.assertIn(f"next {limit} messages", self.told(text))
                self.assertEqual(self.state()["limit"], limit)

    def test_other_messages_are_ignored(self):
        for text in ("hello", "what does $autoprompt do?", "$autoprompter", "$autoprompt-loop 3", "autoprompt 3"):
            self.assertIsNone(self.type(text), text)
        self.assertIsNone(self.state())
        self.assertIsNone(self.stop())

    def test_zero_is_rejected(self):
        self.assertIn("at least 1", self.told("$autoprompt 0"))
        self.assertIsNone(self.state())

    def test_off_and_status(self):
        self.assertIn("is off", self.told("$autoprompt status"))
        self.type("$autoprompt 3")
        self.assertIn("0 of 3", self.told("$autoprompt status"))
        self.assertIn("is off", self.told("$autoprompt off"))
        self.assertIn("already off", self.told("$autoprompt off"))
        self.assertIsNone(self.stop())

    def test_full_access_warning(self):
        event = dict(prompt="$autoprompt", permission_mode="bypassPermissions")
        self.assertIn("does not ask for approval", ap_on_prompt(self, event)["systemMessage"])
        self.assertNotIn("systemMessage", self.type("$autoprompt"))


def ap_on_prompt(test, event):
    with mock.patch.dict(os.environ, PLUGIN_DATA=str(test.data)): return ap.on_prompt(event, ap.Session("s1"))


class Loop(Base):
    def test_runs_to_the_limit(self):
        self.type("$autoprompt 2")
        for i in (1, 2):
            self.script(say(f"message {i}"))
            self.assertEqual(self.stop(), dict(decision="block", reason=f"message {i}", systemMessage=f"Autoprompt {i}/2"))
        self.assertEnded(self.stop(), "finished: 2 of 2")
        self.assertEqual(len(self.calls("thread/sample")), 2)

    def test_native_prompt_is_used_as_it_is(self):
        self.type("$autoprompt 5 a message for Codex")
        self.script(say("a"))
        self.stop()
        [sample], [fork] = self.calls("thread/sample"), self.calls("thread/fork")
        self.assertEqual(sample["prompt"], "NATIVE PROMPT" + ap.JSON_ONLY)
        self.assertEqual((sample["threadId"], sample["expectedTurnId"], sample["model"], sample["effort"]),
                         ("the-fork", "t1", "new-model", "high"))
        self.assertEqual((fork["threadId"], fork["sandbox"], fork["approvalPolicy"]), ("s1", "read-only", "never"))
        self.assertEqual(self.calls("thread/delete"), [dict(threadId="the-fork")])

    def test_native_prompt_with_schema_and_model(self):
        self.config(prompt_with_schema="FULL PROMPT", prediction_model="special")
        self.type("$autoprompt")
        self.script(say("a"))
        self.stop()
        [sample] = self.calls("thread/sample")
        self.assertEqual((sample["prompt"], sample["model"]), ("FULL PROMPT", "special"))

    def test_manual_messages_do_not_count(self):
        self.type("$autoprompt 2")
        self.type("my own message")
        self.assertEqual(self.state()["used"], 0)

    def test_stops(self):
        for sample, words in [(say(None), "nothing to suggest"), (say("  "), "nothing to suggest"),
                              (say("$autoprompt 99"), "autoprompt command"), (dict(error="boom"), "thread/sample: boom"),
                              (dict(error="Invalid request: unknown variant `thread/sample`, expected"), "too old")]:
            with self.subTest(words):
                self.type("$autoprompt")
                self.script(sample)
                self.assertEnded(self.stop(), words)

    def test_same_message_twice(self):
        self.type("$autoprompt")
        self.script(say("again"))
        self.assertEqual(self.stop()["reason"], "again")
        self.assertEnded(self.stop(), "same message twice")

    def test_unreadable_prediction_is_retried_once(self):
        self.type("$autoprompt")
        self.script("not json", "```json\n" + say("ok") + "\n```")
        self.assertEqual(self.stop()["reason"], "ok")
        self.script("", '{"suggestion": 5}', say("too late"))
        self.assertEnded(self.stop(), "unreadable")

    def test_unsupported_or_disabled(self):
        for change, words in [(dict(unsupported_models=["new-model"]), "does not support predictions with new-model"),
                              (dict(is_enabled=False), "turned predictions off")]:
            self.type("$autoprompt")
            self.config(**change)
            self.assertEnded(self.stop(), words)

    def test_codex_missing(self):
        self.type("$autoprompt")
        self.env["PATH"] = self.system_path()
        self.assertEnded(self.stop(), "could not find the codex command")

    def test_uses_the_codex_that_runs_the_hook(self):
        """As in the desktop app, whose own codex is not on PATH."""
        app = self.dir / "My App.app"
        app.mkdir()
        shutil.copy(shutil.which("sleep"), app / "codex")
        os.chmod(app / "codex", 0o755)
        ps = lambda cmd, **_: mock.Mock(stdout={"10": "11 /bin/sh\n", "11": f"1 {app / 'codex'}\n"}.get(cmd[-1], ""))
        with mock.patch.object(ap.os, "getppid", return_value=10), mock.patch.object(ap.subprocess, "run", ps), \
             mock.patch.object(ap.os, "readlink", side_effect=OSError):
            self.assertEqual(ap.find_codex(), str(app / "codex"))

    def test_expired_run_does_not_restart(self):
        self.type("$autoprompt")
        ap.write_json(self.data / "s1.json", {**self.state(), "at": time.time() - ap.EXPIRES - 1})
        self.assertIsNone(self.stop())
        self.assertIsNone(self.state())


class Races(Base):
    def predicting(self):
        self.script(say("late"), delay=0.7)
        p = self.popen("Stop")
        self.wait_for(lambda: self.calls("thread/sample"))
        return p

    def test_off_during_a_prediction(self):
        self.type("$autoprompt")
        p = self.predicting()
        self.type("$autoprompt off")
        self.assertIsNone(self.result(p))
        self.assertIsNone(self.state())
        self.assertEqual(len(self.calls("thread/delete")), 1)

    def test_new_run_during_a_prediction(self):
        self.type("$autoprompt 3")
        p = self.predicting()
        self.type("$autoprompt 7")
        self.assertIsNone(self.result(p))
        self.assertEqual((self.state()["limit"], self.state()["used"]), (7, 0))

    def test_duplicate_hook_sends_one_message(self):
        self.type("$autoprompt")
        p = self.predicting()
        self.assertIsNone(self.stop())
        self.assertEqual(self.result(p)["reason"], "late")
        self.assertEqual(self.state()["used"], 1)

    def test_interrupt_deletes_the_copy(self):
        self.type("$autoprompt")
        p = self.predicting()
        p.send_signal(signal.SIGTERM)
        p.communicate(timeout=10)
        self.assertEqual(self.calls("thread/delete"), [dict(threadId="the-fork")])

    def test_copy_left_by_a_kill_is_deleted_next_time(self):
        self.type("$autoprompt")
        p = self.predicting()
        p.kill()
        p.communicate(timeout=10)
        self.assertEqual(self.calls("thread/delete"), [])
        self.script(say("next"))
        self.assertEqual(self.stop()["reason"], "next")
        self.assertEqual(len(self.calls("thread/delete")), 2)
        self.assertFalse((self.data / "s1.fork").exists())

    def test_copy_left_by_a_kill_is_deleted_at_the_next_message(self):
        self.type("$autoprompt")
        p = self.predicting()
        self.type("sent while predicting")
        self.assertEqual(self.calls("thread/delete"), [])
        p.kill()
        p.communicate(timeout=10)
        self.assertIsNone(self.type("hello"))
        self.assertEqual(self.calls("thread/delete"), [dict(threadId="the-fork")])
        self.assertFalse((self.data / "s1.fork").exists())

    def test_files_are_private(self):
        self.type("$autoprompt")
        self.assertEqual((self.data / "s1.json").stat().st_mode & 0o077, 0)


class Config(Base):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, PLUGIN_DATA=str(self.data))
        env.start()
        self.addCleanup(env.stop)
        self.path = self.data / "prediction-config.json"
        self.server = mock.Mock()
        self.server.call.return_value = dict(authMethod="chatgpt", authToken="SECRET-TOKEN")

    def age(self): ap.write_json(self.path, dict(at=0, config=CONFIG))

    def test_fresh_copy_needs_no_token(self):
        self.assertEqual(ap.prediction_config(self.server), CONFIG)
        self.server.call.assert_not_called()

    def test_refresh_never_stores_the_token(self):
        self.age()
        with mock.patch.object(ap, "fetch_config", return_value=dict(prompt="NEW")):
            self.assertEqual(ap.prediction_config(self.server)["prompt"], "NEW")
        self.assertEqual(ap.read_json(self.path)["config"]["prompt"], "NEW")
        for f in self.data.iterdir(): self.assertNotIn("SECRET-TOKEN", f.read_text())

    def test_old_copy_is_used_when_offline(self):
        self.age()
        with mock.patch.object(ap, "fetch_config", side_effect=OSError("offline")):
            self.assertEqual(ap.prediction_config(self.server), CONFIG)

    def test_no_copy_and_no_connection(self):
        self.path.unlink()
        with mock.patch.object(ap, "fetch_config", side_effect=OSError("offline")):
            with self.assertRaisesRegex(ap.Problem, "offline"): ap.prediction_config(self.server)

    def test_api_key_is_never_sent(self):
        self.path.unlink()
        self.server.call.return_value = dict(authMethod="apikey", authToken="sk-x")
        with mock.patch.object(ap, "fetch_config") as fetch:
            with self.assertRaisesRegex(ap.Problem, "signed in with ChatGPT"): ap.prediction_config(self.server)
        fetch.assert_not_called()


class Package(unittest.TestCase):
    def test_manifests(self):
        market = json.loads((ROOT / ".agents/plugins/marketplace.json").read_text())
        plugin = json.loads((PLUGIN / ".codex-plugin/plugin.json").read_text())
        self.assertEqual((ROOT / market["plugins"][0]["source"]["path"]).resolve(), PLUGIN)
        self.assertEqual(market["plugins"][0]["name"], plugin["name"])
        for key in ("skills", "hooks"): self.assertTrue((PLUGIN / plugin[key]).exists())


if __name__ == "__main__": unittest.main()
