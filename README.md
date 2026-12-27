# autoprompt

A Codex plugin that accepts Codex's own prediction of your next message, sends it, and repeats.

```
› $autoprompt 4 only ask short questions about haiku.py
• Autoprompt is on for the next 4 messages.
  └ Autoprompt 1/4
  └ Does the poem in haiku.py follow the 5-7-5 syllable pattern?
• Yes, the three lines have 5, 7, and 5 syllables.
  └ Autoprompt 2/4
  └ How does haiku.py print three lines with one print call?
```

## Install

You need Codex signed in with ChatGPT, and `python3` 3.10 or later on Linux or macOS.

```bash
codex plugin marketplace add ironman5366/autoprompt
codex plugin add autoprompt@autoprompt
```

Start Codex and approve the plugin's two hooks when it asks, or later with `/hooks`. Codex asks again after each update.

## Use

| Command | Effect |
|---|---|
| `$autoprompt` | Accept the next 10 predictions |
| `$autoprompt 20` | Accept the next 20 |
| `$autoprompt 20 keep it simple, push back a lot` | The same, with instructions for choosing messages |
| `$autoprompt status` | Show how many have been sent |
| `$autoprompt off` | Stop. Codex finishes what it is doing first. |

Start with a normal message, so there is a conversation to predict from. Text after the command steers the predictions; it is not a task for Codex.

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

Without instructions, OpenAI's prompt is used as it is, plus a line asking for JSON. Your instructions are added at the end. Codex also skips predictions for some models, and autoprompt respects that list.

To get the prompt, the hook asks Codex for your ChatGPT access token. It sends the token only to `chatgpt.com` and never stores it. Nothing else is contacted, and there is no telemetry. While it is on, your instructions and the last prediction are kept in a file in the plugin's data folder that only you can read.

If you press Esc during a prediction, the temporary copy can appear in your thread list until you send another message in that session.

## Develop

There are no dependencies. The tests use a fake `codex`:

```bash
python3 -m unittest discover -s tests
```

To try a local checkout, use its path in `codex plugin marketplace add`. After a change, remove and add the plugin again.

Not affiliated with OpenAI, or with other projects called autoprompt. [MIT license](LICENSE).
