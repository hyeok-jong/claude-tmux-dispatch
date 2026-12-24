# Run on a worker machine: python3 - <tmux pane> < info.py
# Prints {"host","cwd","project","email","plan","model","cc","codex"} for the Claude session in that pane.
# cc: the running Claude Code's version, from the same transcript lines ("version"); codex: what state_hook.py read once at start.
# Email: `claude auth status` (live). Plan tier: only the oauthAccount fields of ~/.claude.json (never a token).
# Model: the last "model" in the pane's newest transcript ("<synthetic>" skipped).
# A pane started with its own CLAUDE_CONFIG_DIR (a second login on one machine): state_hook.py wrote that folder as
# "config"; its transcripts, its .claude.json (inside the folder) and its login are read there, not from ~/.claude.
import glob, json, os, re, shutil, socket, subprocess, sys, zlib
pane = sys.argv[1]
out = {"host": socket.gethostname()}
home = conf = os.path.expanduser("~/.claude")
try:
    mine = None
    cwd, pid, first, sock = (subprocess.run(["tmux", "display", "-p", "-t", pane, "#{pane_current_path}\t#{pane_id}\t#{pane_pid}\t#{socket_path}"], capture_output=True, text=True).stdout.strip().split("\t") + ["", "", ""])[:4]
    try:
        # named as state_hook.py names it (server_tag): a tmux server other than the usual one has its own files
        sock = os.path.realpath(sock) if sock else ""
        tag = "" if not sock or sock == os.path.realpath("/tmp/tmux-%d/default" % os.getuid()) else "-%08x" % zlib.crc32(sock.encode())
        st = json.load(open(os.path.expanduser("~/.claude/dispatch-state/%s%s.json" % (pid.lstrip("%"), tag))))
        if str(st.get("pane_pid") or first) == first:  # else a file another pane wrote: pane ids start again with each tmux server
            out["codex"], conf, mine = st.get("codex_version"), st.get("config") or home, st.get("transcript")
    except (OSError, ValueError):
        pass
    if mine is None and conf == home:
        # no record from the hook yet (a window's first minute): its own CLAUDE_CONFIG_DIR, from the environment of the pane's
        # process or what it started, else a second account's window showed this account's login and plan
        try:
            rows = [r.split(None, 2) for r in subprocess.run(["ps", "axeww", "-o", "pid=,ppid=,command="], capture_output=True, text=True).stdout.splitlines()]
            kin = {first}
            for _ in range(4):  # a shell above Claude: a few levels down
                kin |= {r[0] for r in rows if len(r) == 3 and r[1] in kin}
            for r in rows:
                m = re.search(r"(?:^|\s)CLAUDE_CONFIG_DIR=(\S+)", r[2]) if len(r) == 3 and r[0] in kin else None
                if m and os.path.isdir(m.group(1)):
                    conf = m.group(1).rstrip("/")
                    break
        except Exception:
            pass
    out["cwd"], out["project"] = cwd, os.path.basename(cwd)
    proj = os.path.join(conf, "projects", re.sub(r"[^A-Za-z0-9]", "-", cwd))
    # the pane's own record when its hook named it: the folder's newest may be another pane's (two panes, one folder)
    files = [mine] if mine and os.path.exists(mine) else sorted(glob.glob(proj + "/*.jsonl"), key=os.path.getmtime)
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
    text = open(os.path.expanduser("~/.claude.json") if conf == home else os.path.join(conf, ".claude.json"), encoding="utf-8", errors="replace").read()
    v = {}
    for k in ("emailAddress", "organizationType", "userRateLimitTier", "organizationRateLimitTier"):
        m = re.search(r'"%s" *: *"([^"]*)"' % k, text)
        if m:
            v[k] = m.group(1)
    live = {}
    try:  # the live login; ~/.claude.json can keep an older account
        exe = shutil.which("claude") or os.path.expanduser("~/.local/bin/claude")
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}  # the pane's account, not the caller's
        if conf != home:
            env["CLAUDE_CONFIG_DIR"] = conf
        live = json.loads(subprocess.run([exe, "auth", "status", "--json"], capture_output=True, text=True, timeout=20, env=env).stdout)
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
