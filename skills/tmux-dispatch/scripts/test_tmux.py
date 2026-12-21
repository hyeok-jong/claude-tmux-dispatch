"""A tmux server of the tests' own, so no test window shows in the user's list.

private_server() points this process and everything it starts at it (TMUX_TMPDIR set, TMUX dropped). It ends with the test:
normally, on an error, on Ctrl-C/TERM/HUP, and after kill -9 too (a watcher process). Only that socket is ever closed."""
import atexit, os, shutil, signal, subprocess, sys, tempfile

HOLD = "hold"  # keeps the server up between cases
WATCHER = """
import os, shutil, subprocess, sys, time
pid, sock, d, tag = int(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
while os.path.isdir(d):
    try:
        os.kill(pid, 0)
    except OSError:
        subprocess.run(["tmux", "-S", sock, "kill-server"], capture_output=True)
        subprocess.run(["pkill", "-f", tag], capture_output=True) if tag else None
        shutil.rmtree(d, ignore_errors=True)
        break
    time.sleep(1)
"""


def private_server(tag=""):
    """tag: a unique word in the command line of what the tests leave running; those are ended with the server."""
    d = tempfile.mkdtemp(prefix="dregr-tmux-", dir="/tmp")  # not $TMPDIR: a macOS socket path is at most 104 bytes
    sock = os.path.join(d, f"tmux-{os.getuid()}", "default")
    # Claude's own variables would reach every pane through the server: this conversation's worker would count them as its Still running job
    for k in [k for k in os.environ if k in ("TMUX", "TMUX_PANE") or k.startswith(("CLAUDE", "CODEX_COMPANION"))]:
        del os.environ[k]
    os.environ["TMUX_TMPDIR"] = d

    def close():
        subprocess.run(["tmux", "-S", sock, "kill-server"], capture_output=True)
        if tag:
            subprocess.run(["pkill", "-f", tag], capture_output=True)
        shutil.rmtree(d, ignore_errors=True)
    atexit.register(close)
    for s in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, lambda n, _: sys.exit(128 + n))
    code = WATCHER if not tag else WATCHER.replace("sys.argv[4]", repr(tag[:4]) + "+" + repr(tag[4:]))  # its own command line must not match tag
    subprocess.Popen([sys.executable, "-c", code, str(os.getpid()), sock, d, ""], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["tmux", "-f", "/dev/null", "new-session", "-d", "-s", HOLD, "-x", "200", "-y", "50"], check=True)
    assert os.path.exists(sock), sock
    return sock


def end_sessions():
    """Close every session on the private server but HOLD."""
    assert "dregr-tmux-" in os.environ.get("TMUX_TMPDIR", "")  # never the user's server
    for s in subprocess.run(["tmux", "ls", "-F", "#{session_name}"], capture_output=True, text=True).stdout.split("\n"):
        if s and s != HOLD:
            subprocess.run(["tmux", "kill-session", "-t", "=" + s], capture_output=True)
