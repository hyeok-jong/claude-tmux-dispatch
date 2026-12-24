#!/bin/sh
# Install tmux-dispatch for Claude Code:
#   1. link skills/tmux-dispatch into ~/.claude/skills (the skill, worker.py and the board)
#   2. add the state hook (scripts/state_hook.py: start, prompt, tool, question, Stop and StopFailure) to the hooks in
#      ~/.claude/settings.json: workers report their state;
#      and a Stop hook (scripts/watch_check.py): a dispatch conversation may not end its turn while its watch is off
#   3. add the board to CLAUDE_CODE_PLUGIN_DIRS in ~/.claude/settings.json so every new session loads it
#      (skip with --no-board; settings.json is backed up first)
# Run it again after moving the repository. Honors CLAUDE_CONFIG_DIR.
set -e
REPO=$(cd "$(dirname "$0")" && pwd)
SKILL="$REPO/skills/tmux-dispatch"
CONF="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"

for c in tmux python3; do
  command -v "$c" >/dev/null 2>&1 || echo "warning: $c not found (needed on every machine that runs a worker)"
done

mkdir -p "$CONF/skills"
LINK="$CONF/skills/tmux-dispatch"
if [ -e "$LINK" ] && [ ! -L "$LINK" ]; then
  echo "error: $LINK exists and is not a link; move it away and run again" >&2; exit 1
fi
ln -sfn "$SKILL" "$LINK"
echo "skill:  $LINK -> $SKILL"

# the state hook: a worker's own Claude writes busy / question / idle for worker.py (every machine that runs workers)
python3 - "$CONF/settings.json" "$LINK/scripts" <<'PY'
import json, os, shutil, sys, time
path, scripts = sys.argv[1], sys.argv[2]
s = json.load(open(path)) if os.path.exists(path) else {}
hooks = s.setdefault("hooks", {})
cmd = lambda f: f'if [ -f "{scripts}/{f}" ]; then python3 "{scripts}/{f}"; fi'
added = 0
for event, matcher, f in (("PreToolUse", "AskUserQuestion", "state_hook.py"), ("PostToolUse", "*", "state_hook.py"),
                          ("Notification", None, "state_hook.py"), ("Stop", None, "state_hook.py"), ("StopFailure", None, "state_hook.py"),
                          ("SessionStart", None, "state_hook.py"), ("UserPromptSubmit", None, "state_hook.py"),
                          ("Stop", None, "watch_check.py")):
    if any(f in h.get("command", "") for e in hooks.get(event, []) for h in e.get("hooks", [])):
        continue
    entry = {"hooks": [{"type": "command", "command": cmd(f)}]}
    if matcher:
        entry["matcher"] = matcher
    hooks.setdefault(event, []).append(entry)
    added += 1
if not added:
    print("hook:   already in settings.json")
    sys.exit()
if os.path.exists(path):
    shutil.copy2(path, f"{path}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
tmp = path + ".tmp"
with open(tmp, "w") as f:
    json.dump(s, f, indent=2, ensure_ascii=False); f.write("\n")
os.replace(tmp, path)
print(f"hook:   {added} hook entries added to {path} (backup next to it)")
PY

[ "$1" = "--no-board" ] && { echo "board:  skipped (--no-board)"; exit 0; }

python3 - "$CONF/settings.json" "$LINK/board" <<'PY'
import json, os, shutil, sys, time
path, board = sys.argv[1], sys.argv[2]
s = json.load(open(path)) if os.path.exists(path) else {}
env = s.setdefault("env", {})
dirs = [d for d in env.get("CLAUDE_CODE_PLUGIN_DIRS", "").split(":") if d]
if board in dirs:
    print("board:  already in CLAUDE_CODE_PLUGIN_DIRS")
    sys.exit()
if os.path.exists(path):
    shutil.copy2(path, f"{path}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
env["CLAUDE_CODE_PLUGIN_DIRS"] = ":".join(dirs + [board])
tmp = path + ".tmp"
with open(tmp, "w") as f:
    json.dump(s, f, indent=2, ensure_ascii=False); f.write("\n")
os.replace(tmp, path)
print(f"board:  added to CLAUDE_CODE_PLUGIN_DIRS in {path} (backup next to it)")
PY
echo "done. Open a new Claude Code session inside tmux and say: \"dispatch this to the worker in pane web:0.0\""
