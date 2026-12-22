# Run on a worker machine: python3 - <tmux pane> < info.py
# Prints {"host","cwd","project","email","plan","model","cc","codex"} for the Claude session in that pane.
# cc: the running Claude Code's version, from the same transcript lines ("version"); codex: what state_hook.py read once at start.
# Email: `claude auth status` (live). Plan tier: only the oauthAccount fields of ~/.claude.json (never a token).
# Model: the last "model" in the pane's newest transcript ("<synthetic>" skipped).
import glob, json, os, re, shutil, socket, subprocess, sys
pane = sys.argv[1]
out = {"host": socket.gethostname()}
try:
    cwd, _, pid = subprocess.run(["tmux", "display", "-p", "-t", pane, "#{pane_current_path}\t#{pane_id}"], capture_output=True, text=True).stdout.strip().partition("\t")
    try:
        out["codex"] = json.load(open(os.path.expanduser("~/.claude/dispatch-state/%s.json" % pid.lstrip("%")))).get("codex_version")
    except (OSError, ValueError):
        pass
    out["cwd"], out["project"] = cwd, os.path.basename(cwd)
    proj = os.path.expanduser("~/.claude/projects/" + re.sub(r"[^A-Za-z0-9]", "-", cwd))
    files = sorted(glob.glob(proj + "/*.jsonl"), key=os.path.getmtime)
    if files:
        with open(files[-1], "rb") as fh:
            fh.seek(max(0, os.path.getsize(files[-1]) - 200_000))
            tail = fh.read()
            found = re.findall(rb'"model": *"([^"<]*)"', tail)
            cc = re.findall(rb'"version": *"(\d+\.\d+\.\d+)"', tail)
        if found:
            out["model"] = found[-1].decode()
        if cc:
            out["cc"] = cc[-1].decode()
except Exception as e:
    out["error"] = str(e)[:100]
try:
    text = open(os.path.expanduser("~/.claude.json"), encoding="utf-8", errors="replace").read()
    v = {}
    for k in ("emailAddress", "organizationType", "userRateLimitTier", "organizationRateLimitTier"):
        m = re.search(r'"%s" *: *"([^"]*)"' % k, text)
        if m:
            v[k] = m.group(1)
    live = {}
    try:  # the live login; ~/.claude.json can keep an older account
        exe = shutil.which("claude") or os.path.expanduser("~/.local/bin/claude")
        live = json.loads(subprocess.run([exe, "auth", "status", "--json"], capture_output=True, text=True, timeout=20).stdout)
    except Exception:
        pass
    out["email"] = live.get("email") or v.get("emailAddress")
    if live.get("email") and live.get("email") != v.get("emailAddress"):
        out["plan"] = (live.get("subscriptionType") or "").capitalize()
        raise OSError  # tier in ~/.claude.json belongs to another account
    tier = (v.get("userRateLimitTier", "") + " " + v.get("organizationRateLimitTier", "")).lower()
    t = v.get("organizationType", "")
    out["plan"] = ("Max 20x" if "20x" in tier else "Max 5x" if "5x" in tier else "Max") if t == "claude_max" else \
        {"claude_pro": "Pro", "claude_team": "Team", "claude_enterprise": "Enterprise"}.get(t, t.replace("claude_", "").capitalize())
except OSError:
    pass
print(json.dumps(out))
