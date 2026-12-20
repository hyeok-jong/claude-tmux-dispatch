# dispatch Stop hook (install.sh): a dispatch conversation may not end its turn while its watch is off.
# watch is the one way the dispatch hears from workers; nobody has to remember to start it again.
import json, os, subprocess, sys

e = json.load(sys.stdin)
if e.get("stop_hook_active"):
    sys.exit(0)  # already blocked once this turn: do not loop
cwd = e.get("cwd") or os.getcwd()
for d in (os.path.join(cwd, "dispatch"), os.path.join(cwd, "docs", "dispatch")):
    try:
        workers = json.load(open(os.path.join(d, "board.json"))).get("workers")
    except (OSError, ValueError):
        continue
    if not workers:
        sys.exit(0)
    try:
        pid = int(open(os.path.join(d, "watch.pid")).read().split()[0])
        cmd = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True).stdout
    except (OSError, ValueError, IndexError):
        cmd = ""
    if "worker.py" in cmd and " watch " in cmd:
        sys.exit(0)
    w = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worker.py")
    print(json.dumps({"decision": "block", "reason": f"watch is off: start it as a background Bash command (run_in_background): "
                      f"`python3 {w} watch {cwd} --timeout 86400` (tmux-dispatch SKILL.md)"}, ensure_ascii=False))
    sys.exit(0)
