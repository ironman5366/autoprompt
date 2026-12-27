#!/usr/bin/env python3
"""Stands in for `codex app-server`. FAKE_DIR/script.json holds the replies; every call is added to FAKE_DIR/calls."""
import json, os, sys, time
from pathlib import Path

D = Path(os.environ["FAKE_DIR"])
script = json.loads((D / "script.json").read_text())
samples = list(script.get("samples", []))
for line in sys.stdin:
    m = json.loads(line)
    with open(D / "calls", "a") as f: f.write(json.dumps([m["method"], m["params"]]) + "\n")
    print(json.dumps({"method": "some/notification", "params": {}}), flush=True)
    reply = {"result": {}}
    if m["method"] == "thread/fork":
        reply = {"result": {"thread": {"id": "the-fork"}}}
    elif m["method"] == "thread/sample":
        time.sleep(script.get("delay", 0))
        s = samples.pop(0)
        reply = {"error": {"message": s["error"]}} if isinstance(s, dict) else {"result": {"text": s}}
    print(json.dumps({"id": m["id"], **reply}), flush=True)
