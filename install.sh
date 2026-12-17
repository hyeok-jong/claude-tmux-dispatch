#!/bin/sh
# Install tmux-dispatch for Claude Code:
#   1. link skills/tmux-dispatch into ~/.claude/skills (the skill, worker.py and the board)
#   2. add the board to CLAUDE_CODE_PLUGIN_DIRS in ~/.claude/settings.json so every new session loads it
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
