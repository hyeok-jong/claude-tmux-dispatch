"""Build an example dispatch folder whose board shows made-up workers, for README screenshots: no real worker,
machine or account is involved.

  python3 example_board.py <folder> [codex=running|done]

Writes <folder>/dispatch/{board.json,log.md}, a fake worker.py that answers `status <pane>` with canned states, and
<folder>/board-plugin/: a copy of the board whose assets/info.py returns example machines and accounts.
Workers on other machines go through <folder>/bin/ssh, which runs the command here: put <folder>/bin first in PATH.
Open it with: PATH=<folder>/bin:$PATH claude --setting-sources project --plugin-dir <folder>/board-plugin   (inside tmux, in <folder>)
"""
import json, os, shutil, sys, time

folder = os.path.abspath(sys.argv[1])
codex = (sys.argv[2].split("=")[1] if len(sys.argv) > 2 else "running")
board_src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "skills", "tmux-dispatch", "board")
now = time.time()
iso = lambda m: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now - m * 60))
hm = lambda m: time.strftime("%H:%M", time.localtime(now + m * 60))
day = time.strftime("%Y-%m-%d", time.localtime(now))
usage = lambda f, w: {"five": f, "five_reset": now + 2.2 * 3600, "week": w, "week_reset": now + 3.4 * 86400}
codex_usage = [{"name": "5h", "pct": 23, "reset": now + 3.1 * 3600}, {"name": "Week", "pct": 9, "reset": now + 5.2 * 86400}]
limiter = {"id": "task-1", "kind": "coding", "title": "add a token-bucket rate limiter to POST /login with tests", "since": iso(14)}

W = {  # pane -> what worker.py status would say
    "web:0.0": {"state": "busy", "task": "fix the login redirect loop", "step": "Bash: npm test -- auth", "reply": "", "usage": usage(41, 18)},
    "api:0.0": {"state": "busy", "task": "add rate limiting to /login, have Codex write it", "step": "Bash: codex task", "reply": "",
                "usage": usage(41, 18),
                **({"codex": [limiter]} if codex == "running" else
                   {"codex_log": [{**limiter, "state": "completed", "ended": iso(2), "did": "Added the limiter to POST /login; 6 new tests pass."}]}),
                "codex_usage": codex_usage},
    "train:0.0": {"state": "idle", "task": "train the baseline for 3 epochs", "reply": "Started training in tmux window `train-run`.\n\n"
                  f"Still running: pid=48213 · baseline training, 3 epochs · {hm(35)}\nSummary:\nBaseline training started (3 epochs).",
                  "job": {"where": "pid=48213", "pid": 48213, "what": "baseline training, 3 epochs", "eta": hm(35), "alive": True},
                  "usage": usage(64, 30)},
    "docs:0.0": {"state": "menu", "task": "write up the benchmark results", "reply": "", "usage": usage(12, 5),
                 "questions": [{"header": "Chart", "question": "Which chart should the results page lead with?",
                                "options": [{"label": "Bar chart per model (Recommended)", "description": "One bar per model, sorted by accuracy"},
                                            {"label": "Line chart over epochs", "description": "Shows the training curve too"},
                                            {"label": "Table only", "description": "No chart, exact numbers"}]}],
                 "screen": ["Which chart should the results page lead with?", "❯ 1. Bar chart per model (Recommended)",
                            "  2. Line chart over epochs", "  3. Table only"]},
    "eval:0.0": {"state": "idle", "task": "review the eval script with Codex", "reply": "Codex found two issues; both fixed.\n\n"
                 "Summary:\nCodex review done: 2 issues fixed (seed not set, wrong split).\nEval suite passes on the new checkpoint (acc 0.871).",
                 "usage": usage(77, 34),
                 "codex_log": [{"id": "review-2", "kind": "review", "title": "review eval/run_suite.py", "state": "completed",
                                "since": iso(9), "ended": iso(3), "did": "Two issues: the seed is not set, and the test split is read twice."},
                               {"id": "review-1", "kind": "review", "title": "review eval/metrics.py", "state": "failed",
                                "since": iso(19), "ended": iso(17), "did": "Stopped: the file was moved while it was being read."}],
                 "codex_usage": codex_usage},
    "data:0.0": {"state": "idle", "task": "rebuild the data index", "reply": "Index rebuilt; checking the shards in the background.\n\n"
                 "Summary:\nIndex rebuilt (12,480 files).", "bg": 1, "shells": [{"min": 23, "cpu": 0.4}], "usage": usage(12, 5)},
}
I = {  # pane -> what info.py would say
    "web:0.0": ("laptop", "web-app", "dev@example.com", "Max 5x", "claude-opus-5-5"),
    "api:0.0": ("laptop", "api-server", "dev@example.com", "Max 5x", "claude-sonnet-5-5"),
    "train:0.0": ("gpu-box", "trainer", "lab@example.com", "Max 20x", "claude-opus-5-5"),
    "docs:0.0": ("laptop", "docs-site", "writer@example.com", "Pro", "claude-sonnet-5-5"),
    "eval:0.0": ("gpu-box", "eval-suite", "lab@example.com", "Max 20x", "claude-sonnet-5-5"),
    "data:0.0": ("data-server", "data-pipeline", "lab@example.com", "Max 20x", "claude-haiku-5-5"),
    "dispatch:0.0": ("laptop", "dispatch-home", "dev@example.com", "Max 5x", "claude-opus-5-5"),
}
os.makedirs(os.path.join(folder, "dispatch"), exist_ok=True)
state = os.path.join(folder, "states.json")
json.dump(W, open(state, "w"))
json.dump({k: dict(zip(("host", "project", "email", "plan", "model"), v), cwd="/home/dev/" + v[1]) for k, v in I.items()},
          open(os.path.join(folder, "infos.json"), "w"))
fake = os.path.join(folder, "worker.py")
open(fake, "w").write(f"import json, sys\nd = json.load(open({state!r})).get(sys.argv[2])\n"
                      "if sys.argv[1] == 'codex': print(json.dumps({'id': sys.argv[-1], 'text': 'Example result of ' + sys.argv[-1]})); sys.exit()\n"
                      "print(json.dumps(dict({'screen': [], 'task': '', 'step': '', 'reply': '', 'bg': 0, 'job': {}}, **d) if d else {'error': 'no such pane'}))\n")
names = [("web", "web app", "web:0.0", {}), ("api", "API server", "api:0.0", {}),
         ("gpu", "training", "train:0.0", {"host": "gpu-box"}), ("docs", "write-up", "docs:0.0", {}),
         ("eval", "evaluation", "eval:0.0", {"host": "gpu-box", "docker": "eval-box", "project": "eval-suite"}),
         ("data", "data pipeline", "data:0.0", {"host": "data-server"})]
json.dump({"worker": fake, "dispatch": {"pane": "dispatch:0.0"},
           "workers": [{"name": n, "role": r, "host": "local", "pane": p, **x} for n, r, p, x in names],
           "groups": [{"name": "model", "lead": "gpu", "workers": ["gpu", "eval"]}]},
          open(os.path.join(folder, "dispatch", "board.json"), "w"), indent=2)
t = lambda m: time.strftime("%Y-%m-%d %H:%M", time.localtime(now - m * 60))
open(os.path.join(folder, "dispatch", "log.md"), "w").write("# Dispatch ledger\n\n" + "\n".join([
    f"- {t(95)} · gpu · asked: train the baseline for 3 epochs, run it in the background",
    f"- {t(90)} · gpu · done: baseline training started · Still running until {hm(35)}",
    f"- {t(70)} · eval · asked(← gpu): review the eval script with Codex",
    f"- {t(62)} · data · asked: rebuild the data index",
    f"- {t(48)} · data · done: index rebuilt (12,480 files)",
    f"- {t(40)} · web · asked: fix the login redirect loop",
    f"- {t(30)} · docs · asked: write up the benchmark results",
    f"- {t(21)} · dispatch · note: delegated: api · rate limiting on /login, through deploy — one-time approvals and step order on the way to deploy; \"always allow\" and the limits themselves go to the user",
    f"- {t(20)} · api · asked: add rate limiting to /login, have Codex write it",
    f"- {t(12)} · dispatch · decided: api · run the new tests (npm test -- login) → 1 Yes, this time (why: inside the delegation, the worker's own tests)",
    f"- {t(6)} · eval · done: Codex review done, 2 issues fixed, eval passes (acc 0.871)",
    f"- {t(4)} · dispatch · pending: release the new checkpoint today or after the full eval",
]) + "\n")
os.makedirs(os.path.join(folder, "bin"), exist_ok=True)
ssh = os.path.join(folder, "bin", "ssh")  # the last argument is the remote command; "docker exec -i <box>" is dropped too
open(ssh, "w").write('#!/bin/sh\nfor a; do last=$a; done\nexec sh -c "$(echo "$last" | sed -E \'s/^docker exec -i [^ ]+ //\')"\n')
os.chmod(ssh, 0o755)
plug = os.path.join(folder, "board-plugin")
shutil.rmtree(plug, ignore_errors=True)
shutil.copytree(board_src, plug, ignore=shutil.ignore_patterns("__pycache__", "tests"))
open(os.path.join(plug, "assets", "info.py"), "w").write(
    f"import json, sys\nprint(json.dumps(json.load(open({os.path.join(folder, 'infos.json')!r})).get(sys.argv[1], {{}})))\n")
print(folder)
