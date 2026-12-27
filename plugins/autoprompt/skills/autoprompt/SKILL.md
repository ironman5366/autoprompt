---
name: autoprompt
description: Turn automatic acceptance of predicted next messages on or off for this session. Use only when the user types $autoprompt.
---
A hook handles this command. Do not run anything to set it up, and do not write predicted messages yourself.

- If there is hook context about autoprompt, follow it. Any text after `$autoprompt` and the optional number is a normal request from the user. Predicted messages arrive by themselves.
- If there is no hook context about autoprompt, tell the user that the plugin's hooks are not running and that they may need approval in `/hooks`.
