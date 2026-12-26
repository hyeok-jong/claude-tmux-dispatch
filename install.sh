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
# one backup per run, of settings.json as it was before the first change: each step made its own under the same name
# (the time to the second) and the second step's copy, already holding the hooks, replaced the original's
BAK="$CONF/settings.json.bak-$(date +%Y%m%d-%H%M%S)"
[ -e "$CONF/settings.json" ] || BAK=""  # nothing to back up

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
python3 - "$CONF/settings.json" "$LINK/scripts" "$BAK" <<'PY'
import json, os, shutil, sys
path, scripts, bak = sys.argv[1], sys.argv[2], sys.argv[3]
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
real = os.path.realpath(path)  # a settings.json that is a link stays a link: what it points to is written
if bak and not os.path.exists(bak):
    shutil.copy2(real, bak)
tmp = real + ".tmp"
with open(tmp, "w") as f:
    json.dump(s, f, indent=2, ensure_ascii=False); f.write("\n")
os.replace(tmp, real)
print(f"hook:   {added} hook entries added to {path} (backup next to it)")
PY

[ "$1" = "--no-board" ] && { echo "board:  skipped (--no-board)"; exit 0; }

python3 - "$CONF/settings.json" "$LINK/board" "$BAK" <<'PY'
import json, os, shutil, sys
path, board, bak = sys.argv[1], sys.argv[2], sys.argv[3]
s = json.load(open(path)) if os.path.exists(path) else {}
env = s.setdefault("env", {})
dirs = [d for d in env.get("CLAUDE_CODE_PLUGIN_DIRS", "").split(":") if d]
if board in dirs:
    print("board:  already in CLAUDE_CODE_PLUGIN_DIRS")
    sys.exit()
real = os.path.realpath(path)  # a settings.json that is a link stays a link: what it points to is written
if bak and not os.path.exists(bak):
    shutil.copy2(real, bak)
env["CLAUDE_CODE_PLUGIN_DIRS"] = ":".join(dirs + [board])
tmp = real + ".tmp"
with open(tmp, "w") as f:
    json.dump(s, f, indent=2, ensure_ascii=False); f.write("\n")
os.replace(tmp, real)
print(f"board:  added to CLAUDE_CODE_PLUGIN_DIRS in {path} (backup next to it)")
PY
echo "done. Open a new Claude Code session inside tmux and say: \"dispatch this to the worker in pane web:0.0\""
