---
name: autoprompt
description: Turn automatic acceptance of predicted next messages on or off for this session. Use only when the user types $autoprompt.
---
A hook handles this command. Do not run anything to set it up, and do not write predicted messages yourself.

- If hook context says autoprompt is on, reply only "Autoprompt is on." The next message arrives by itself.
- If there is no hook context about autoprompt, tell the user that the plugin's hooks are not running and that they may need approval in `/hooks`.
