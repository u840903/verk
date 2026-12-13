---
name: live
description: Starts (or stops) verk's live view, a read-only web page on this machine that shows every verk run as it happens, including runs in verk's containers. Use when the user runs /verk:live or asks to see or watch their verk runs.
argument-hint: "[stop]"
---

# verk live

Run one command and reply with its result. Do nothing else.

- With no argument, run:

  ```bash
  python3 "${CLAUDE_PLUGIN_ROOT}/scripts/verk.py" live
  ```

  It prints one line of JSON such as
  `{"url": "http://127.0.0.1:7319", "pid": 123, "reused": false}`. Reply with
  the URL, and say that the page is read-only and that stall questions are
  still answered in the Claude session. `"reused": true` means a server was
  already running; that's fine.
- With the argument `stop`, run:

  ```bash
  python3 "${CLAUDE_PLUGIN_ROOT}/scripts/verk.py" live stop
  ```

  It prints `stopped` or `not-running`. Reply with that word.

If the command exits non-zero, reply with the error line it printed (it
starts with `verk:`). For a busy port, suggest
`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/verk.py" live --port <another port>`.
