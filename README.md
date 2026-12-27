# autoprompt

A Codex plugin that accepts Codex's own prediction of your next message, sends it, and repeats.

```
› $autoprompt 3 Write a tiny haiku.py using only the standard library. Keep it very short.
• Created and tested haiku.py. Three lines, no dependencies.
  └ Autoprompt 1/3
  └ Make haiku.py randomly choose from three haikus each time it runs. Keep it very short and standard library only.
• Updated haiku.py to randomly select one of three haikus using random.choice. Verified all three outputs.
  └ Autoprompt 2/3
  └ Add a --all flag to haiku.py to print all three haikus. Keep it very short and standard library only.
```

## Install

You need Codex signed in with ChatGPT, and `python3` 3.9 or later on Linux or macOS.

```bash
codex plugin marketplace add ironman5366/autoprompt
codex plugin add autoprompt@autoprompt
```

Start Codex and approve the plugin's two hooks when it asks, or later with `/hooks`. Codex asks again after each update.

### Desktop app

If your terminal has no `codex` command, use the copy inside the app. On a Mac:

```bash
CODEX="$(find /Applications ~/Applications -maxdepth 5 -path '*/Contents/Resources/codex' 2>/dev/null | head -1)"
"$CODEX" plugin marketplace add ironman5366/autoprompt
"$CODEX" plugin add autoprompt@autoprompt
```

Then restart the app and trust the two hooks under **Review hooks** or **Settings > Hooks**. Autoprompt has not been tested in the desktop app yet. It does not work in cloud tasks.

## Use

| Command | Effect |
|---|---|
| `$autoprompt` | Accept the next 10 predictions |
| `$autoprompt 20` | Accept the next 20 |
| `$autoprompt 20 build a haiku generator` | Give Codex a message as usual, then accept the next 20 |
| `$autoprompt status` | Show how many have been sent |
| `$autoprompt off` | Stop. Codex finishes what it is doing first. |

Autoprompt needs a conversation to predict from, so use it after a message or put one in the command.

It also stops when it reaches the limit, when Codex has nothing to suggest or repeats itself, and when a prediction fails. Codex rarely has nothing to suggest, so expect it to run to the limit. Esc interrupts the current turn only: autoprompt continues after your next message unless you turn it off. Messages you type yourself do not count.

## Before you use it

- **Predicted messages have your authority.** Codex treats them as yours, with the permissions the session already has. Text that Codex reads, such as a web page, could influence them. Be careful in sessions that do not ask for approval; autoprompt warns you but does not stop.
- **Predictions can be wrong.** They can claim that something was done when it was not, and they tend to build on the current plan rather than question it.
- **It uses your Codex plan**: one extra model request per message, as well as the turns themselves.
- **It relies on undocumented parts of Codex**, so an update can break it. Tested with Codex CLI 0.174.0.

## How it works

A `Stop` hook runs after each turn. It:

1. gets the prompt behind Codex's composer predictions from OpenAI, and caches it for an hour;
2. makes a temporary, read-only copy of the thread and runs the prompt on it with `thread/sample`, the Codex call made for this;
3. deletes the copy, and returns the prediction to Codex as the next message.

This is how the Codex app fills its own prompt bar. The app has no call that returns the finished suggestion, so autoprompt repeats the same steps with the same prompt, including the line the app adds to ask for JSON. Codex also skips predictions for some models, and autoprompt respects that list.

To get the prompt, the hook asks Codex for your ChatGPT access token. It sends the token only to `chatgpt.com` and never stores it. Nothing else is contacted, and there is no telemetry. While it is on, the last prediction is kept in a file in the plugin's data folder that only you can read.

If you press Esc during a prediction, the temporary copy can appear in your thread list until you send another message in that session.

## Develop

There are no dependencies. The tests use a fake `codex`:

```bash
python3 -m unittest discover -s tests
```

To try a local checkout, use its path in `codex plugin marketplace add`. After a change, remove and add the plugin again.

Not affiliated with OpenAI, or with other projects called autoprompt. [MIT license](LICENSE).
