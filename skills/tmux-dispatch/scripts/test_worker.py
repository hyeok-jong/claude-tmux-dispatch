"""Self-checks for worker.py on real Claude Code screens and transcripts. Run: python3 test_worker.py (no tmux needed)."""
import re, pathlib
src = pathlib.Path(__file__).with_name("worker.py").read_text()
ns = {"re": re}
exec(src[src.index("def plain_options"):src.index("def state(t):")], ns)
po = ns["plain_options"]

echo = ["❯ [dispatch · laptop · demo-master · 2026-01-05 15:58 UTC+0000 ·", "  Compute the merged threshold, please.", "▔▔▔▔"]
account = echo + ["  This session belongs to another account", "  Started as    a@example.com", "  Logged in as  b@example.com",
                  "  ❯ Exit Claude Code", "    Change login", "    Copy to b@example.com and continue",
                  "    Continue, and don't ask again", "", "", "  enter to confirm · esc to exit"]
confirm = echo + ["  Copy this session to b@example.com?", "  Continuing this conversation in a new account shares its history.",
                  "    Continue", "  ❯ Go Back", "  enter to confirm · esc to cancel"]

o = po(account)
assert len(o) == 4 and "Exit" in o[0] and "❯" in o[0], o          # the echoed `❯ [dispatch` is not the list
o = po(confirm)
assert len(o) == 2 and "Continue" in o[0] and "❯" in o[1], o      # cursor opens on the 2nd line
trust = [" Security guide", "", " ❯ No, exit", "   Yes, I trust this folder", "", " enter to confirm · esc to cancel"]
o = po(echo + trust)
assert len(o) == 2 and "No, exit" in o[0] and "Yes" in o[1], o     # real folder-trust screen: cursor at 1 space, options at 3
assert po(echo + ["  plain text, no menu"]) == []
print("ok")

# wait --id: the reply is the turn after the message is read, not the turn running when it was queued
import json, os, tempfile, types
wsrc = src[src.index("def wait("):src.index("ap = argparse.ArgumentParser()")]
class Done(Exception): pass
def run_wait(lines):
    d = tempfile.mkdtemp()
    with open(os.path.join(d, "s.jsonl"), "w") as f:
        f.write("\n".join(json.dumps(x) for x in lines) + "\n")
    def out(x, code=0): raise Done(x)
    w = {"glob": __import__("glob"), "os": os, "json": json, "time": __import__("time"), "out": out,
         "projdir": lambda t: d, "state": lambda t: ("busy", []), "screen": lambda t, n: [], "brief": lambda x: {"summary": x}}
    exec(wsrc, w)
    try:
        w["wait"]("p", "abcd1234", 5, 0)
    except Done as e:
        return e.args[0]
say = lambda t: {"type": "assistant", "message": {"id": t, "content": [{"type": "text", "text": t}]}}
end = {"type": "system", "subtype": "turn_duration"}
msg = "[dispatch · #abcd1234] do it"
queued = [{"type": "queue-operation", "operation": "enqueue", "content": msg}, say("old reply"), end,
          {"type": "user", "message": {"role": "user", "content": msg}}, say("new reply"), end]
assert run_wait(queued)["summary"] == "new reply"
merged = [say("working"), {"type": "queue-operation", "operation": "enqueue", "content": msg},
          {"type": "attachment", "attachment": {"type": "queued_command", "prompt": msg}}, say("merged reply"), end]
assert run_wait(merged)["summary"] == "merged reply"
idle = [{"type": "user", "message": {"role": "user", "content": msg}}, say("idle reply"), end]
assert run_wait(idle)["summary"] == "idle reply"
print("wait ok")

# usage: "<5h %> <reset> <week %> <reset> <written>" in ~/.claude/dispatch-usage; a limit past its reset is dropped
usrc = src[src.index("USAGE_FILE ="):src.index("def screen(")]
for line, want in [("78 2000 25 3000 900", {"five": 78, "five_reset": 2000.0, "week": 25, "week_reset": 3000.0, "at": 900.0}),
                   ("78 500 25 3000 900", {"week": 25, "week_reset": 3000.0, "at": 900.0}),   # 5h already reset
                   ("- - 52 3000 900", {"week": 52, "week_reset": 3000.0, "at": 900.0}),
                   ("garbage", {})]:
    f = tempfile.NamedTemporaryFile("w", delete=False); f.write(line); f.close()
    ns = {"re": re, "os": os, "time": types.SimpleNamespace(time=lambda: 1000), "open": open}
    exec(usrc.replace('"~/.claude/dispatch-usage"', repr(f.name)), ns)
    got = ns["usage"]("p")
    assert got == want, (line, got)
print("ok usage")

# pending_input: a queued message leaves only the "Press up to edit queued messages" hint in the box
psrc = src[src.index("def pending_input("):src.index("def paste(")]
rule = "─" * 40
for box, want in [("❯ Press up to edit queued messages", False), ("❯ ", False), ("❯ [dispatch · x · #ab12] still here", True),
                  ("\x1b[39m❯\xa0\x1b[2mcheck the training log for the final val_acc\x1b[0m", False),   # grey suggestion
                  ("\x1b[39m❯\xa0still \x1b[1mtyped\x1b[0m here", True)]:
    ns = {"re": re, "tm": lambda *a, box=box: "\n".join(["  ⎿  Queued · ctrl+x ctrl+s to send now", rule, box, rule, "  ⏵⏵ auto mode on"])}
    exec(psrc, ns)
    assert ns["pending_input"]("p") is want, (box, want)
print("ok pending")

# watch: what counts as news for the master
fr = {}
exec(src[src.index("def fresh("):src.index("def probe(")], fr)
f = fr["fresh"]
idle = {"state": "idle", "reply": "done", "bg": 0}
base = f(None, idle)[1]
assert f(None, idle) == (False, base)                            # first sight: baseline only
assert f(base, idle) == (False, base)                            # same reply again: nothing new
assert f(base, {**idle, "reply": "new reply"})[0]                # new reply: tell the master
assert f(base, {"state": "busy"}) == (False, base)               # working: keep the old signature
assert f(base, {**idle, "reply": "new reply", "bg": 2}) == (False, base)  # idle with background shells is still working
m = f(base, {"state": "menu", "screen": ["❯ 1. Yes", "  2. No"]})
assert m[0] and m[1].startswith("menu:")                         # a question: tell the master
assert f(m[1], {"state": "menu", "screen": ["❯ 1. Yes", "  2. No"]})[0] is False  # same question: once
assert f(None, {"state": "idle", "reply": ""}) == (False, "")    # cleared worker: seen, nothing yet
assert f("", idle)[0]                                            # ...so its first reply after that is news
d = {**idle, "reply": "done for dispatch", "by": "dispatch"}
assert f(base, d) == (False, f(base, d)[1]) and f(base, d)[1] != base  # dispatch's own request: ask/wait reports it
assert f(base, {**d, "by": "self"})[0]                           # woke on its own background job: report it
print("ok watch")
