"""Send Codex's own prediction of the user's next message after every turn.

  $autoprompt [N] [message]   turn on for N messages (default 10); Codex gets the message as usual
  $autoprompt status
  $autoprompt off

Codex runs this file as a UserPromptSubmit hook, which handles the command, and as a Stop hook, which gets a
prediction and returns it as the next message.
"""
import base64, contextlib, fcntl, http.client, json, os, re, shutil, signal, subprocess, sys, threading, time, uuid
from pathlib import Path

DEFAULT_LIMIT = 10
EXPIRES = 12 * 3600    # an untouched run is dropped, so reopening an old session does not restart it
PROMPT_TTL = 3600
SAMPLE_SECONDS = 240   # less than the Stop hook's 300 second timeout, which leaves time to clean up
# The Codex app may write a skill mention as a link: [$autoprompt](path/to/SKILL.md)
COMMAND = re.compile(r"^\s*(?:\[\$(?:autoprompt:)?autoprompt\]\([^)]*\)|\$(?:autoprompt:)?autoprompt(?![\w:-]))\s*(.*)$", re.S)
# The Codex app adds this same line when OpenAI's prompt comes without a schema.
JSON_ONLY = ('\n\nReturn only JSON matching this schema: {"type":"object","properties":{"suggestion":{"anyOf":[{"type":"string"},'
             '{"type":"null"}]}},"required":["suggestion"],"additionalProperties":false}.')


class Problem(Exception):
    """A failure to show to the user."""


# State: one small file per session, plus lock files.

def data_dir():
    return Path(os.environ.get("PLUGIN_DATA") or os.environ.get("CLAUDE_PLUGIN_DATA") or Path.home() / ".codex" / "autoprompt")

def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    tmp.write_text(json.dumps(value))
    os.replace(tmp, path)

def read_json(path):
    try: return json.loads(path.read_text())
    except (FileNotFoundError, ValueError): return None

@contextlib.contextmanager
def lock(path, wait=True):
    """Hold an exclusive lock. Yields False if it is taken and wait is off. Released if the process dies."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        try: fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
        except BlockingIOError:
            yield False
            return
        yield True

class Session:
    def __init__(self, session_id):
        self.id = session_id
        base = data_dir() / re.sub(r"[^\w-]", "", session_id)
        self.path, self.state_lock, self.stop_lock, self.leftover = (
            base.with_name(base.name + end) for end in (".json", ".lock", ".stop.lock", ".fork"))

    def run(self):
        run = read_json(self.path)
        if run and time.time() - run["at"] > EXPIRES:
            self.path.unlink(missing_ok=True)
            return None
        return run

    def start(self, run):
        with lock(self.state_lock): write_json(self.path, run)

    def end(self, run_id=None):
        """End the current run, or only the given one. Returns whether a run ended."""
        with lock(self.state_lock):
            run = self.run()
            if not run or run_id not in (None, run["id"]): return False
            self.path.unlink(missing_ok=True)
            return True

    def accept(self, run_id, text):
        """Count a message, unless the run was turned off or replaced while it was being predicted."""
        with lock(self.state_lock):
            run = self.run()
            if not run or run["id"] != run_id: return None
            run.update(used=run["used"] + 1, last=text, at=time.time())
            write_json(self.path, run)
            return run

    def clean_up(self):
        """Delete a temporary copy left by an interrupted prediction: Codex kills the hook when the user presses Esc."""
        if not self.leftover.exists(): return
        with lock(self.stop_lock, wait=False) as idle:
            if not idle: return
            with contextlib.suppress(Problem), AppServer(8) as server: self.delete_copy(server)

    def delete_copy(self, server):
        copy = read_json(self.leftover)
        if copy and copy != self.id: server.call("thread/delete", threadId=copy)
        self.leftover.unlink(missing_ok=True)


# Codex

def find_codex():
    """The Codex that is running this hook, or else the one on PATH. The desktop app's own copy is not on PATH."""
    pid = os.getppid()
    for _ in range(8):
        out = subprocess.run(["ps", "-ww", "-o", "ppid=,comm=", "-p", str(pid)], capture_output=True, text=True).stdout.split(None, 1)
        if len(out) < 2: break
        try: path = os.readlink(f"/proc/{pid}/exe")  # Linux, where ps gives only a short name
        except OSError: path = out[1].strip()        # macOS, where ps gives the full path
        if re.fullmatch(r"codex(-(x86_64|aarch64)-.*)?", os.path.basename(path)) and os.path.isabs(path) and os.access(path, os.X_OK):
            return path
        pid = int(out[0])
    path = shutil.which("codex")
    if not path: raise Problem("could not find the codex command")
    return path

class AppServer:
    """A private `codex app-server` process with hooks and plugins off, so it cannot trigger this plugin."""

    def __init__(self, seconds=SAMPLE_SECONDS):
        self.p = subprocess.Popen(
            [find_codex(), "app-server", "--stdio", "-c", "features.hooks=false", "-c", "features.plugins=false"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.n, self.timer = 0, threading.Timer(seconds, self.p.kill)

    def __enter__(self):
        self.timer.daemon = True
        self.timer.start()
        try:
            self.call("initialize", clientInfo=dict(name="autoprompt", version="0.1.1"), capabilities=dict(experimentalApi=True))
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        self.timer.cancel()
        self.p.kill()
        self.p.wait()
        for pipe in (self.p.stdin, self.p.stdout):
            with contextlib.suppress(OSError): pipe.close()

    def call(self, method, **params):
        self.n += 1
        try:
            self.p.stdin.write(json.dumps(dict(id=self.n, method=method, params=params)) + "\n")
            self.p.stdin.flush()
            for line in self.p.stdout:
                m = json.loads(line)
                if m.get("id") == self.n and "method" not in m:
                    if "error" in m:
                        error = m["error"].get("message", "unknown error")
                        if f"unknown variant `{method}`" in error: raise Problem("this version of Codex is too old. Update it and try again")
                        raise Problem(f"{method}: {error}")
                    return m["result"]
        except (OSError, ValueError): pass
        raise Problem(f"{method}: Codex timed out or closed the connection")


def fetch_config(token):
    """OpenAI's current prediction prompt. The token comes from Codex, goes only to chatgpt.com and is never stored."""
    headers = {"Authorization": "Bearer " + token, "Accept": "application/json"}
    with contextlib.suppress(Exception):
        part = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        headers["ChatGPT-Account-Id"] = claims["https://api.openai.com/auth"]["chatgpt_account_id"]
    conn = http.client.HTTPSConnection("chatgpt.com", timeout=12)
    try:
        conn.request("GET", "/backend-api/wham/predictions/config", headers=headers)
        r = conn.getresponse()
        if r.status != 200: raise Problem(f"HTTP {r.status}")
        return json.load(r)
    finally: conn.close()

def prediction_config(server):
    """Cached for an hour. If OpenAI cannot be reached, the last copy is used."""
    path = data_dir() / "prediction-config.json"
    old = read_json(path)
    if old and time.time() - old["at"] < PROMPT_TTL: return old["config"]
    try:
        auth = server.call("getAuthStatus", includeToken=True, refreshToken=False)
        if not auth.get("authToken") or auth.get("authMethod") == "apikey":
            raise Problem("Codex must be signed in with ChatGPT")
        config = fetch_config(auth["authToken"])
        if not isinstance(config, dict) or not (config.get("prompt") or config.get("prompt_with_schema")):
            raise Problem("the response has no prompt")
    except (Problem, OSError, ValueError, http.client.HTTPException) as e:
        if old: return old["config"]
        raise Problem(f"could not get Codex's prediction prompt: {e}") from None
    write_json(path, dict(at=time.time(), config=config))
    return config

def parse(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    try: value = json.loads(m[0])["suggestion"]
    except (TypeError, ValueError, KeyError): raise Problem("Codex returned an unreadable prediction") from None
    if value is not None and not isinstance(value, str): raise Problem("Codex returned an unreadable prediction")
    return (value or "").strip() or None

def predict(event, session):
    """Predict on a temporary copy of the thread, then delete the copy. Codex cannot sample an ephemeral copy."""
    with AppServer() as server:
        config = prediction_config(server)
        model = config.get("prediction_model") or event["model"]
        if config.get("is_enabled") is False: raise Problem("OpenAI has turned predictions off for this account")
        if model in (config.get("unsupported_models") or []): raise Problem(f"Codex does not support predictions with {model}")
        prompt = config.get("prompt_with_schema") or config["prompt"] + JSON_ONLY

        with contextlib.suppress(Problem): session.delete_copy(server)  # from an earlier interrupted prediction
        fork = server.call("thread/fork", threadId=event["session_id"], cwd=event["cwd"], model=event["model"],
                           excludeTurns=True, sandbox="read-only", approvalPolicy="never")["thread"]["id"]
        try:
            write_json(session.leftover, fork)
            for attempt in range(2):
                out = server.call("thread/sample", threadId=fork, expectedTurnId=event["turn_id"], prompt=prompt, model=model,
                                  effort=config.get("prediction_reasoning_effort") or None, disableMcp=True,
                                  threadSource="autoprompt", turnTrigger="autoprompt")
                try: return parse(out.get("text"))
                except Problem:
                    if attempt: raise
        finally:
            with contextlib.suppress(Problem): session.delete_copy(server)


# Hooks

def tell(message, **more):
    """Answer a command through the model. Blocking the prompt instead would cut short a turn that is in progress."""
    context = f'{message} If there is a task to do or finish, do it. Otherwise reply only "{message}"'
    return dict(hookSpecificOutput=dict(hookEventName="UserPromptSubmit", additionalContext=context), **more)

def on_prompt(event, session):
    session.clean_up()
    m = COMMAND.match(event["prompt"])
    if not m: return None
    arg = m[1].strip()
    if arg.lower() in ("off", "stop"):
        return tell("Autoprompt is off." if session.end() else "Autoprompt was already off.")
    if arg.lower() == "status":
        run = session.run()
        if not run: return tell("Autoprompt is off.")
        return tell(f"Autoprompt is on: {run['used']} of {run['limit']} messages sent.")
    n = re.match(r"(\d+)(?!\S)", arg)
    limit = int(n[1]) if n else DEFAULT_LIMIT
    if limit < 1: return tell("Autoprompt needs a limit of at least 1.")
    session.start(dict(id=uuid.uuid4().hex, limit=limit, used=0, last=None, at=time.time()))
    warning = "Autoprompt: this session does not ask for approval, so predicted messages can act without you."
    return tell(f"Autoprompt is on for the next {limit} messages.",
                **(dict(systemMessage=warning) if event.get("permission_mode") == "bypassPermissions" else {}))

def on_stop(event, session):
    if not session.path.exists(): return None
    with lock(session.stop_lock, wait=False) as mine:
        run = session.run() if mine else None  # not mine: another copy of this hook is already handling the turn
        if not run: return None

        def finish(message):
            return dict(systemMessage=f"Autoprompt {message}") if session.end(run["id"]) else None

        if run["used"] >= run["limit"]: return finish(f"finished: {run['used']} of {run['limit']} messages sent.")
        try: text = predict(event, session)
        except Exception as e: return finish(f"stopped: {str(e)[:300] or type(e).__name__}")
        if not text: return finish("stopped: Codex has nothing to suggest.")
        if text == run["last"]: return finish("stopped: Codex suggested the same message twice.")
        if COMMAND.match(text): return finish("stopped: Codex suggested an autoprompt command.")
        run = session.accept(run["id"], text)
        if not run: return None
        return dict(decision="block", reason=text, systemMessage=f"Autoprompt {run['used']}/{run['limit']}")

def main():
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))  # so an interrupted prediction still cleans up
    event = json.load(sys.stdin)
    hook = {"UserPromptSubmit": on_prompt, "Stop": on_stop}.get(event["hook_event_name"])
    out = hook and hook(event, Session(event["session_id"]))
    if out: print(json.dumps(out))

if __name__ == "__main__": main()
