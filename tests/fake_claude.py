"""Pretends to be the `claude` program. It never uses the internet.

Its first argument is a folder: it reads what to answer from plan.json, and writes what it
received to calls.jsonl.
"""

import json
import os
import sys
import time
from pathlib import Path

folder, arguments = Path(sys.argv[1]), sys.argv[2:]
plan = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
asked = "-p" in arguments
call = {
    "arguments": arguments,
    "environment": dict(os.environ),
    "prompt": sys.stdin.buffer.read().decode("utf-8") if asked else None,
    "files": sorted(os.listdir()) if asked else None,
}
with (folder / "calls.jsonl").open("a", encoding="utf-8") as file:
    file.write(json.dumps(call) + "\n")

if arguments == ["--version"]:
    print("9.9.9 (Fake Claude Code)")
elif arguments[:2] == ["auth", "status"]:
    print(json.dumps(plan["status"]))
elif asked:
    for event in plan["events"]:
        if event == "wait":
            time.sleep(60)
        print(event if isinstance(event, str) else json.dumps(event), flush=True)
