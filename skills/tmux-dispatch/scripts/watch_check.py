# dispatch Stop hook (install.sh): a dispatch conversation may not end its turn while its watch is off.
# watch is the one way the dispatch hears from workers; nobody has to remember to start it again.
import fcntl, json, os, sys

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
    try:  # a watch holds the lock on watch.pid while it runs (worker.py watching()): a stale or reused pid, or `watch .`, cannot pass for one
        with open(os.path.join(d, "watch.pid")) as fh:
            fcntl.flock(fh, fcntl.LOCK_SH | fcntl.LOCK_NB)
        alive = False  # got it: no watch holds it
    except BlockingIOError:
        alive = True
    except OSError:
        alive = False
    if alive:
        sys.exit(0)
    w = os.path.join(os.path.dirname(os.path.abspath(__file__)), "worker.py")  # not ~/.claude/skills: another config folder has its own link
    print(json.dumps({"decision": "block", "reason": f"watch is off: start it as a background Bash command (run_in_background): "
                      f"`python3 {w} watch {cwd} --timeout 86400` (tmux-dispatch SKILL.md)"}, ensure_ascii=False))
    sys.exit(0)
