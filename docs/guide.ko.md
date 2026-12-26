# tmux-dispatch 가이드

[English](guide.md) · [README](../README.ko.md)

1. [동작 원리](#동작-원리)
2. [따라 하기: 설치부터 첫 일 맡기기까지](#따라-하기-설치부터-첫-일-맡기기까지)
3. [자주 쓰는 사용 예](#자주-쓰는-사용-예) — [서로 닿지 않는 두 서버 잇기](#서로-닿지-않는-두-서버-잇기) 포함
4. [현황판 참고](#현황판-참고)
5. [문제 해결과 FAQ](#문제-해결과-faq)

이 문서의 말: **dispatch**는 내가 대화하는 Claude Code 대화입니다. **일꾼**은 tmux 창에서 도는 다른 Claude Code 대화이고, `세션:창.칸` 형식(예: `web:0.0`)으로 부릅니다. **일**은 한 일꾼에게 보내는 요청 하나입니다.

---

## 동작 원리

### 일 하나의 흐름, 단계별로

README 그림의 다섯 단계를 각 부분이 실제로 돌리는 명령과 함께 그리면 이렇습니다.

```mermaid
sequenceDiagram
  actor U as 나
  participant M as dispatch
  participant P as worker.py
  participant T as tmux 창
  participant C as 일꾼 Claude
  participant J as 기록 파일 (.jsonl)
  U->>M: "web에서 실패하는 테스트 고쳐"
  M->>P: ask web:0.0 --from … --b64 …
  P->>T: capture-pane: Claude가 도는가? 질문이 떠 있나?
  P->>T: 머리말 #id + 메시지 붙여 넣고 Enter
  P->>T: 입력 칸이 비었나? (아니면 Enter, 최대 3번)
  T->>C: 새 사용자 메시지
  P-->>M: {"id","sent":true} (ask는 바로 돌아옴)
  C->>J: #id가 든 user 항목, 이어서 답
  Note over C: 훅이 일하는 중·질문·쉼과 차례 번호를 dispatch-state에 적음
  loop watch, 10~15초마다
    M->>P: board.json의 일꾼마다 status
  end
  opt 승인·선택 질문
    P-->>M: watch: {"event":"menu","questions":[…]}
    M-->>U: 질문과 선택지를 그대로
    U->>M: "1"
    M->>P: choose web:0.0 1
  end
  C->>J: 차례 끝 (Stop 훅: done = turn)
  P-->>M: watch: {"event":"end","by":"dispatch","id","summary"}
  M->>M: dispatch/log.md에 장부 한 줄
  M-->>U: "web: 끝, 커밋 06fc150, 테스트 4개 통과"
```

### 구성

| 부분 | 도는 곳 | 하는 일 |
|---|---|---|
| `SKILL.md` | dispatch 대화 안 | dispatch Claude가 따르는 규칙: 일꾼 찾기, 보내기, 지켜보기(watch), 질문 전하기, 장부 쓰기 |
| `scripts/state_hook.py` | 일꾼 기계의 모든 Claude 훅 | 일꾼의 상태, 차례·질문 번호, 누가 시켰는지를 `~/.claude/dispatch-state/<창>.json`에 씀 |
| `scripts/watch_check.py` | dispatch 대화의 Stop 훅 | 그 폴더에 `watch`가 안 돌면 dispatch가 차례를 끝내지 못하게 함 |
| `scripts/worker.py` | **일꾼** 기계 (`ssh`, `docker exec`로 stdin에 실어 보냄) | 창과 기록 파일을 읽고, 메시지를 붙여 넣고, 키를 누름 |
| `board/` (Claude Code mod) | 이 플러그인을 불러온 모든 Claude Code 대화 | dispatch에서는 현황판 칸. 모든 대화에서 그 계정의 한도 사용량을 설정 폴더(`~/.claude`, `CLAUDE_CONFIG_DIR`을 줬으면 그 폴더)의 `dispatch-usage`에 씀 |
| `board/web/server.py` | dispatch 기계, `127.0.0.1:8787` | 브라우저 현황판 |
| `dispatch/`(또는 `docs/dispatch/`) | dispatch 폴더 | `board.json`(일꾼 목록), `workers.md`(메모), `log.md`(장부), `board-state.json`(현황판이 쓰는 파일), `watch.json`(`watch`가 이미 알린 것), `watch.pid`(돌고 있는 watch 하나) |

일꾼 기계에는 `tmux`, Python 3.8 이상, 로그인된 Claude Code가 있어야 하고, `install.sh`를 한 번 돌립니다(`--no-board`면 충분). `scripts/state_hook.py`가 `~/.claude/settings.json` 훅에 들어가, 일꾼 자신의 Claude가 일하는 중·질문(질문 내용 포함)·쉼을 `~/.claude/dispatch-state/<창>.json`에 적고 `worker.py`는 화면을 짐작하지 않고 그것을 읽습니다. 차례와 질문 번호(`turn`·`done`·`ask`), 누가 시켰는지(`by`·`id`: `ask`가 남긴 `<창>.sent` 파일을 그 요청이 들어갈 때 훅이 가져감)도 적습니다. 사용량 한도나 API 오류로 끊긴 차례는 `Stop` 훅이 돌지 않아 `StopFailure` 훅이 적고, 그때 `status`는 `idle`에 `failed`(오류 글 그대로)를 붙입니다. docker 안이면 컨테이너 안에서 돌립니다. 훅이 없는 창은 `unknown`(현황판 NO HOOK)입니다.

### 메시지 보내기 (`ask`)

1. **Claude가 도는 창인가?** tmux에 그 창의 명령(`#{pane_current_command}`)을 묻고, `claude`가 아니면(네이티브 설치는 버전 번호로 보임) 프로세스 트리를 봅니다. 셸 창이면 거부합니다. 붙여 넣은 글이 명령으로 실행되기 때문입니다.
2. **질문이 떠 있나?** 화면을 캡처(`tmux capture-pane`)해 질문 화면(아래)인지 봅니다. 질문이 떠 있으면 `ask`는 거부합니다. 붙여 넣은 뒤의 Enter가 선택된 항목을 눌러 버리기 때문입니다.
3. **머리말을 붙여 넣기.** 이름 붙은 tmux 버퍼(`load-buffer` + `paste-buffer`, 호출마다 다른 버퍼라 동시에 보내도 섞이지 않음)로 넣고 Enter를 누릅니다. 첫 줄들은 이렇습니다.

   ```
   [dispatch · laptop · dispatch-home · 2026-12-18 02:53 UTC+0900 · #701909d3]
   (Sent by a dispatch Claude on the user's behalf, not typed by the user. Stop and ask before anything that needs
   approval; dispatch relays the question to the user. End your reply with a 'Summary:' of at most 3 lines: ...)
   ```

   일꾼은 입력 칸에 들어온 글을 사용자의 말로 받으므로, 머리말이 실제로 누가 시키는지 알려 줍니다. `#701909d3`은 기록 파일에서 바로 이 메시지를 찾기 위한 무작위 번호입니다.
4. **Enter가 먹었나?** 느린 원격 창에서는 긴 붙여 넣기가 Enter를 삼키기도 합니다. `worker.py`는 입력 칸(마지막 두 `───` 줄 사이)을 보고 최대 3번 더 Enter를 누릅니다. 돌고 있는 차례 뒤 대기열에 들어간 메시지는 칸에 `Press up to edit queued messages`만 남기는데, 이것은 보낸 것으로 칩니다. 그보다 먼저 일꾼 훅이 `.sent` 파일을 가져갔는지(요청이 들어갔다는 뜻)를 봅니다. 그래도 글이 남아 있으면 `ask`는 `"sent": false`를 돌려주고, 아니면 답을 기다리지 않고 바로 `{"id","sent":true}`를 돌려줍니다.

![일꾼의 창: 머리말, 맡긴 일, 승인 질문](images/worker-question.png)

### 소식 받기 (`watch`)

`ask`와 `choose`는 넣기만 합니다. 돌아오는 소식은 누가 시켰든(dispatch, 일꾼 창에 직접 입력한 나, 스스로 깨어난 일꾼) dispatch 폴더마다 **하나뿐인** `watch`로 옵니다.

```bash
python3 worker.py watch ~/dispatch-home --timeout 86400     # dispatch가 백그라운드로 돌림
```

기계 시계의 눈금마다(ssh·docker 일꾼은 15초, 이 기계 일꾼은 기본 10초이고 현황판 `Local` 버튼으로 고른 간격) `dispatch/board.json`의 일꾼을 봅니다. 이 기계 칸은 가벼운 `peek`으로 훅 상태를 읽고, 바뀌었거나 15초 눈금이면 전체 `status`(ssh·docker 너머도)를 보고, 첫 소식을 JSON 하나로 돌려줍니다: `event: "end"`(차례 끝. `by`는 `dispatch`(`ask`의 `id`와 함께)·`user`·`self`, 그리고 `summary`), `event: "menu"`(질문. `questions`), `event: "job"`(알렸던 Still running 작업이 멈춤), `event: "codex"`(일꾼이 띄운 Codex 작업이 끝남. 건마다 한 번, 두 번 확인하는 사이에 시작해 끝난 것도 알림), `event: "lost"`(일꾼을 세 번 연속 읽지 못함: 창이 닫혔거나 SSH가 끊김). `failed`가 붙은 `end`는 사용량 한도나 API 오류로 끊긴 차례이고 끝난 답이 아닙니다. `late: true`가 붙은 `end`는 두 번 보는 사이에 끝난 여러 차례 가운데 앞의 것이고(답은 `wait --id`로 읽습니다), `again: true`는 Stop 훅이 첫 끝을 막은 뒤 같은 요청이 다시 끝난 것입니다. 답 글을 비교하지 않고 훅의 차례·질문 번호로 판단하므로 끝과 질문은 정확히 한 번씩 알립니다. 알린 것은 `dispatch/watch.json`에 남습니다. Claude 자신의 백그라운드 셸이 남아 있어도 차례가 끝나면 바로 알립니다(`bg`·`shells`가 붙음). 폴더마다 watch는 하나만 돕니다(`dispatch/watch.pid`, 두 번째는 `{"already": pid}`). 꺼져 있으면 Stop 훅 `watch_check.py`가 dispatch에게 다시 켜게 합니다. dispatch는 알림을 처리할 때마다 다시 켭니다.

### 답 읽기 (`wait`, 손으로)

`wait`는 키보드 앞의 사람이 쓰는 명령이고, dispatch는 `watch`를 씁니다. Claude Code는 모든 대화를 `~/.claude/projects/<폴더>/<세션 id>.jsonl`에 씁니다. `<폴더>`는 작업 폴더 경로에서 영숫자가 아닌 글자를 모두 `-`로 바꾼 것입니다. `worker.py`는 창의 폴더(`#{pane_current_path}`)로 그 기록 폴더를 찾고, `#701909d3`이 든 기록 파일을 그 줄부터 2초마다 읽습니다.

- id가 든 `user` 항목(돌던 차례에 합쳐졌으면 `attachment` 항목)이 나와야 메시지가 **읽힌** 것으로 칩니다. 메시지가 대기열에 들어갈 때 이미 돌던 차례는 그 답이 아닙니다.
- `assistant` 항목을 메시지 id별로 모으고, 글이 있는 마지막 것이 답입니다.
- `subtype: turn_duration`인 `system` 항목이 차례의 끝입니다. 그때 `wait`가 돌려주는 것:

  ```json
  {"id": "701909d3", "session_id": "0f1e2d3c-4b5a-4c6d-8e7f-a1b2c3d4e5f6",
   "summary": "Summary:\n- test_app.py passes (4 tests) after the app.py fix ...", "chars": 1184}
  ```

  `summary`는 답의 마지막 `Summary:`부터 끝까지(없으면 마지막 600자)입니다. `--full`이면 답 전체를 `result`로 줍니다.
- 읽는 사이사이 상태를 봅니다. 질문이 뜨면 바로 종료 코드 3으로 돌아옵니다.

  ```json
  {"id": "701909d3", "state": "menu", "screen": ["…", "Do you want to proceed?", "❯ 1. Yes", "  2. Yes, and don't ask again for: python3 test_app.py", "  3. Yes, and switch to auto mode", "  4. No"]}
  ```

- `--timeout`(기본 1800초)까지 없으면 `{"timeout": true, "state": …, "screen": …}`, 종료 코드 1.

화면으로 답을 읽지 않는 이유: 화면은 답이 언제 끝났는지 알려 주지 않고, 긴 줄을 접고, 스크롤됩니다. 화면은 상태를 볼 때만 씁니다.

`--id` 없는 `wait`는 지금부터 새로 끝나는 다음 차례를 기다립니다. 긴 명령을 백그라운드로 돌려 둔 일꾼이 나중에 스스로 깨어나 보고할 때 씁니다.

### 화면 읽기 (`status`)

| 상태 | 어디서 오나 |
|---|---|
| `busy` · `menu` · `idle` | 일꾼의 상태 훅(`~/.claude/dispatch-state/<창>.json`). Esc는 훅을 부르지 않으므로, 훅 시각 뒤 기록 파일에 중단 줄이 있으면 쉼 |
| `menu`(대화 시작 전) | 폴더 신뢰·계정 화면은 화면에서 읽음: `enter to confirm` 바로 위의 `❯` 줄과, 같은 들여쓰기의 다른 선택지 |
| `unknown` | 그 창의 상태 파일이 없음: 그 기계에서 `install.sh` |

`status`는 기록 파일 끝에서(모델 호출 없이) 일꾼이 지금 하는 일도 돌려줍니다: `task`(마지막으로 입력된 요청의 첫 줄, 머리말 제외), `step`(마지막 도구 실행, 예: `Bash: run the tests`), `reply`(마지막 답), `bg`·`shells`(창 아래에서 아직 도는 Claude 자신의 백그라운드 셸, 프로세스 트리에서: 셸마다 `[{min, cpu}]`), `stalled`(백그라운드 셸이 30분 넘게 프로세스 트리 전체 CPU 1% 미만 — 끝나지 않는 대기 루프인 경우가 많음), `usage`, `job`(아래), `codex`·`codex_log`·`codex_usage`(이 대화가 띄운 Codex 작업, 도는 것과 끝난 것은 Codex 플러그인의 작업 기록에서, Codex 한도는 `~/.codex/sessions`에서. README 참고).

### 질문에 답하기 (`choose`)

번호 있는 질문: `choose web:0.0 2`는 화면에 2번이 있을 때만 `2`를 누릅니다. `--b64 글`을 주면 번호 뒤 "직접 입력" 칸에 그 글을 넣습니다. 번호 없는 목록: 커서 `❯`가 지금 몇째 줄에 있는지 읽고(둘째 줄에서 열리는 화면도 있음) 위아래로 옮긴 뒤 Enter를 누릅니다. 어느 쪽이든 dispatch는 내가 고른 것만 넣습니다.

### 장부와 현황판

보낼 때와 결과가 올 때마다 `dispatch/log.md`에 한 줄씩 씁니다.

```
- 2026-12-18 02:53 · web · asked: fix app.py so test_app.py passes, commit
- 2026-12-18 02:58 · trainer · done: train.py finished, final val_acc 0.869 (3 epochs)
- 2026-12-18 03:00 · web · done(commit 06fc150): redirect_target fixed, test_app.py passes
```

현황판(dispatch 대화의 Claude Code mod)은 `dispatch/board.json`의 일꾼을 `watch`와 같은 눈금(ssh·docker 일꾼은 15초, 이 기계 일꾼은 기본 10초이거나 `Local` 버튼으로 고르고 `board.json`의 `localEvery`에 적히는 간격)에 맞춰 보고, 5분에 한 번 `board/assets/info.py`(기계, 프로젝트, 모델, `claude auth status`의 이메일과 요금제)를 돌리고, 장부를 5초마다 다시 읽습니다. 보여 주는 내용을 `dispatch/board-state.json`에 쓰고, 웹 현황판이 그 파일을 보여 줍니다. 모델은 부르지 않습니다.

계정 한도: 이 플러그인을 불러온 모든 대화는 Claude Code가 직접 재는 한도 값(`session.measure`)을 받아 자기 설정 폴더의 `dispatch-usage`(`<5시간 %> <리셋> <주간 %> <리셋> <쓴 시각>`)에 씁니다. `worker.py status`가 일꾼 기계에서 그 일꾼의 설정 폴더에 있는 파일을 읽습니다. 한도는 로그인 계정 단위이고 로그인은 설정 폴더마다 따로입니다: `~/.claude`, 또는 대화를 켤 때 `CLAUDE_CONFIG_DIR`로 준 폴더.

---

## 따라 하기: 설치부터 첫 일 맡기기까지

화면 그림을 찍은 데모 실행 그대로입니다: 한 기계에 버려도 되는 프로젝트 두 개. 원격 일꾼도 앞에 `ssh`만 붙이면 같습니다([사용 예](#자주-쓰는-사용-예) 참고).
아래 출력은 줄인 것이고, id·시각·경로는 기계마다 다릅니다.

### 1. 설치

```bash
git clone https://github.com/hyeok-jong/claude-tmux-dispatch ~/.claude-tmux-dispatch
~/.claude-tmux-dispatch/install.sh
```

```
skill:  /home/you/.claude/skills/tmux-dispatch -> /home/you/.claude-tmux-dispatch/skills/tmux-dispatch
hook:   8 hook entries added to /home/you/.claude/settings.json (backup next to it)
board:  added to CLAUDE_CODE_PLUGIN_DIRS in /home/you/.claude/settings.json (backup next to it)
done. Open a new Claude Code session inside tmux and say: "dispatch this to the worker in pane web:0.0"
```

확인:

```bash
python3 ~/.claude/skills/tmux-dispatch/scripts/test_worker.py
```

```
ok
wait ok
ok usage
ok pending
```

### 2. 데모 프로젝트 두 개 만들기

```bash
mkdir -p ~/code/web-app ~/code/trainer
cd ~/code/web-app
cat > app.py <<'EOF'
def redirect_target(next_url, default="/home"):
    """Where to send the user after login: next_url if it is a local path, else default."""
    if next_url.startswith("/"):
        return next_url
    return default
EOF
cat > test_app.py <<'EOF'
from app import redirect_target
assert redirect_target("/settings") == "/settings"
assert redirect_target("https://evil.example") == "/home"
assert redirect_target("//evil.example") == "/home", "protocol-relative URL must not redirect off-site"
print("tests pass")
EOF
git init -q && git add -A && git commit -qm init

cd ~/code/trainer
cat > train.py <<'EOF'
import json, time
acc = 0.62
for epoch in range(1, 4):
    time.sleep(15); acc = round(acc + 0.083, 3)
    print(f"epoch {epoch}/3  val_acc {acc}", flush=True)
json.dump({"val_acc": acc}, open("metrics.json", "w"))
EOF
git init -q && git add -A && git commit -qm init
```

### 3. tmux 안에서 일꾼 켜기

```bash
tmux new-session -d -s web   -c ~/code/web-app 'claude'
tmux new-session -d -s train -c ~/code/trainer 'claude'
```

처음 여는 폴더는 "Do you trust this folder?"를 묻습니다. 들어가서 답하거나(`tmux attach -t web`, 나올 때 `Ctrl-b d`) `worker.py`로 답합니다.

```bash
W=~/.claude/skills/tmux-dispatch/scripts/worker.py
python3 $W status web:0.0 | head -c 300
```

```
{"state": "menu", "screen": [" Accessing workspace:", " ~/code/web-app", …, " ❯ No, exit", "   Yes, I trust this folder", " enter to confirm · esc to cancel"], …
```

```bash
python3 $W choose web:0.0 2
python3 $W choose train:0.0 2
```

```
{"chose": 2, "option": "Yes, I trust this folder", "state": "idle", "screen": []}
```

### 4. `worker.py`를 손으로 써 보기 (선택)

```bash
FROM="$(hostname -s | tr -d "'") · $(basename "$PWD")"
python3 $W ask web:0.0 --from "$FROM" --b64 "$(printf 'What does app.py do? One sentence.' | base64)"
```

```json
{"id": "3c9e01aa", "sent": true}
```

```bash
python3 $W wait web:0.0 --id 3c9e01aa
```

```json
{"id": "3c9e01aa", "session_id": "…", "summary": "Summary: app.py has one helper, redirect_target, that …", "chars": 412}
```

이것이 주고받는 방식의 전부입니다. dispatch Claude도 똑같이 하되 `wait` 대신 `watch`로 듣고, 기록·정리를 더합니다.

### 5. dispatch 켜기

```bash
mkdir -p ~/dispatch-home/dispatch && cd ~/dispatch-home && git init -q
printf 'dispatch/watch.*\ndispatch/board-state.json\ndispatch/transfer/\n' > .gitignore
cat > dispatch/board.json <<EOF
{
  "worker": "$HOME/.claude/skills/tmux-dispatch/scripts/worker.py",
  "dispatch": { "pane": "dispatch:0.0" },
  "workers": [
    { "name": "web", "role": "web app", "host": "local", "pane": "web:0.0" },
    { "name": "trainer", "role": "training", "host": "local", "pane": "train:0.0" }
  ]
}
EOF
tmux new -s dispatch 'claude'
```

`dispatch/board.json`이 있으니 오른쪽에 현황판 칸이 뜨고, 15초쯤 안에 두 일꾼을 읽습니다.

### 6. 첫 일 맡기기

dispatch 대화에 입력합니다(한국어로 써도 됩니다).

> Use the tmux-dispatch skill. Workers: web (pane web:0.0) and trainer (pane train:0.0). Send both jobs in parallel and keep the ledger in dispatch/log.md:
> 1) web: test_app.py fails. Fix app.py so all tests pass, run python3 test_app.py, and commit.
> 2) trainer: run python3 train.py in the background (about 45 s), wait for it to finish, and report the final val_acc.
> If a worker asks a question, show it to me and wait for my pick.

데모에서 일어난 일:

1. dispatch가 두 창을 `status`로 보고, 어디에 무엇을 보내는지 한 줄로 알린 뒤 `ask` 두 개(각각 바로 돌아옴)를 보내고 `watch` 하나를 켜 둡니다.
2. web 일꾼이 테스트를 돌리려 하자 승인 질문이 뜹니다(기본 권한 모드). `watch`가 `event: menu`를 돌려주고, dispatch가 질문을 보여 줍니다.

![dispatch가 일꾼의 질문을 전하고, 현황판에 web이 Need!](images/master-relays-question.png)

3. `1`이라고 답하면 dispatch가 `choose web:0.0 1`을 돌리고 `watch`를 다시 켭니다. 그 뒤의 질문(파일 수정, 커밋)도 같은 길로 옵니다.

![1이라고 답한 뒤, 두 카드가 WORKING](images/master-working.png)

4. trainer는 `train.py`를 백그라운드로 돌리고 끝나면 확인하겠다고 답했습니다. 그 차례는 끝났고(`watch`가 알림), 학습이 끝나면 trainer가 깨어나 새 차례를 쓰며 `watch`가 그것을 `by: self`로 알립니다.

![trainer의 창: 백그라운드 실행이 끝나고 Summary와 함께 val_acc를 보고](images/worker-trainer.png)

5. 둘 다 끝. dispatch가 몇 줄로 알리고, 장부에 단계마다 기록이 남습니다.

![두 일 모두 끝](images/master-done.png)

### 7. 현황판에서 답 전문 읽기

카드를 열면(번호 키나 클릭) **Last reply**와 장부가 보입니다. 브라우저로 보려면 **Web ○**(`w`).

![웹 현황판](images/web-board.png)

### 8. 마치기

일꾼은 내가 끄라고 할 때까지 계속 돕니다. 끄려면 "web 꺼"라고 합니다. dispatch가 커밋됐는지 확인하고 `/exit`(`worker.py stop`)를 보낸 뒤 `board.json`에서 뺍니다. `stop`은 창이 정말 닫혔는지 보고 알려 줍니다. 뒤에서 도는 셸이 남은 일꾼은 닫기 전에 먼저 묻고, 그 질문은 사용자가 답합니다.

---

## 자주 쓰는 사용 예

### 여러 서버에 동시에

`dispatch/board.json`에 일꾼마다 한 줄, `host`에는 dispatch 기계 `~/.ssh/config`의 SSH 별칭을 씁니다.

```json
"workers": [
  { "name": "web", "host": "local",   "pane": "web:0.0" },
  { "name": "a",   "host": "gpu-a",   "pane": "train:0.0" },
  { "name": "b",   "host": "gpu-b",   "pane": "train:0.0" }
]
```

한 메시지에 동시에 시키라고 하면("이 셋을 동시에 보내") dispatch가 일꾼마다 `ask`를 따로 백그라운드로 돌리고, 끝나는 대로 알립니다. 한 일꾼에는 한 번에 일 하나: 일하는 중인 일꾼에게 또 보내면 같은 차례에 합쳐집니다.

### SSH 서버의 일꾼

서버에서 한 번:

```bash
ssh gpu-box
tmux new -s train -c ~/code/trainer 'claude'     # 처음이면 Claude Code 로그인, 그다음 Ctrl-b d
```

dispatch 기계에서는 연결 재사용을 켭니다. 짧은 `ssh`를 자주 부르기 때문에 로그인 하나를 같이 쓰게 합니다.

```
# ~/.ssh/config
Host gpu-box
  ControlMaster auto
  ControlPath ~/.ssh/cm-%r@%h:%p
  ControlPersist 4h
```

```bash
ssh -O check gpu-box        # → Master running (첫 접속 뒤)
ssh -o BatchMode=yes gpu-box "python3 - status train:0.0" < ~/.claude/skills/tmux-dispatch/scripts/worker.py
```

`worker.py`는 매번 stdin으로 넘어가고 서버에 복사되지 않습니다. `BatchMode=yes`는 비밀번호를 묻는 대신 바로 실패합니다. 키는 `ssh-copy-id gpu-box`로 한 번 설정합니다.

### 서로 닿지 않는 두 서버 잇기

서버 A와 서버 B는 서로 다른 네트워크(두 기관, 두 방화벽)에 있습니다. 서로 SSH로 닿지 않고 계정도 공유하지 않습니다. 내 PC는 둘 다 닿으니 허브가 됩니다.

```mermaid
flowchart LR
  subgraph A["서버 A · 네트워크 1"]
    WA["일꾼 A<br/>tmux 안 Claude Code"]
  end
  subgraph H["내 PC · dispatch (허브)"]
    M["dispatch"]
  end
  subgraph B["서버 B · 네트워크 2"]
    WB["일꾼 B<br/>tmux 안 Claude Code"]
  end
  M <-- "SSH: 일과 답<br/>scp: 결과" --> WA
  M <-- "SSH: 일과 답<br/>scp: 결과" --> WB
  WA x-. "직접 연결 없음<br/>계정 공유 없음" .-x WB
```

가짜 예시: 서버 A가 계산한 결과 표를, 서버 B의 일꾼이 자기 결과와 비교해야 합니다.

1. `dispatch/board.json`에 일꾼 둘:

   ```json
   { "name": "site-a", "host": "server-a", "pane": "eval:0.0" },
   { "name": "site-b", "host": "server-b", "pane": "eval:0.0" }
   ```

2. dispatch에게:

   > site-a에게 검증 결과 표를 results/table_a.csv로 쓰고 경로를 알려 달라고 해. 그다음 그 파일을 site-b에 넘기고, site-b의 results/table_b.csv와 비교해서 0.02 넘게 차이 나는 지표가 뭔지 물어봐.

3. dispatch가 하는 일:

   ```bash
   # A에 일을 보내고, 답은 A의 기록 파일에서 읽음
   ssh server-a "python3 - ask eval:0.0 --from '…' --b64 …" < worker.py      # → 요약: "results/table_a.csv 씀"
   # 파일은 내 PC를 거쳐 옮김. A와 B는 연결되지 않음
   scp server-a:~/proj/results/table_a.csv dispatch/transfer/2026-01-05_table-a/
   scp dispatch/transfer/2026-01-05_table-a/table_a.csv server-b:~/proj/incoming/table_a.csv
   # 파일 위치를 적어 B에 일을 보냄
   ssh server-b "python3 - ask eval:0.0 --from '…' --b64 …" < worker.py      # → 요약: "지표 2개 차이: …"
   ```

4. 장부에 넘겨준 흐름이 남고, 현황판에는 `site-a → site-b` 화살표로 보입니다.

   ```
   - 2026-01-05 10:02 · site-a · done: results/table_a.csv written
   - 2026-01-05 10:03 · site-b · asked(← site-a): compare incoming/table_a.csv with results/table_b.csv
   ```

넘기는 파일만 건너가고, 각 일꾼은 자기 로그인·데이터·환경을 그대로 씁니다. 기관 밖으로 나가면 안 되는 데이터는 이렇게 옮기지 말고, 그쪽 일꾼에게 요약을 받아 그것만 넘기세요.

### docker 안의 일꾼

tmux를 컨테이너 안에서 켜야 합니다.

```bash
ssh gpu-box
docker exec -it eval-box tmux new -s eval -c /workspace/eval-suite 'claude'
```

```json
{ "name": "eval", "host": "gpu-box", "docker": "eval-box", "pane": "eval:0.0", "project": "eval-suite" }
```

현황판과 dispatch는 `ssh gpu-box "docker exec -i eval-box python3 - status eval:0.0" < worker.py`로 부릅니다. 로그인이 컨테이너 안 `/root/.claude`에만 있으면 컨테이너를 다시 만들 때 사라집니다. 오래 쓸 컨테이너면 볼륨으로 붙이세요.

### 오래 걸리는 일 (학습, 배포, 큰 빌드)

Claude Code의 명령 하나는 10분쯤에서 끊깁니다. 일꾼에게 긴 명령은 백그라운드로 돌리고 끝나면 확인하라고 같이 적습니다("백그라운드로 돌리고 끝나면 결과 알려 줘"). 답이 "백그라운드로 시작했고 끝나면 확인하겠다"로 오면 그 차례는 끝난 것입니다. 일꾼이 깨어나 쓰는 차례는 `watch`가 `by: self`로 알립니다. Claude 자신의 백그라운드 셸이 살아 있는 동안 현황판에는 WORKING과 `└ Shells 1 · 12 min · CPU 85%` 줄이 보입니다.

### 일꾼 사이에 결과 옮기기

- git으로(기본): A가 커밋·push하고, dispatch가 B에게 받아 오라고 시킵니다.
- dispatch 기계를 거쳐: `scp a:경로 dispatch/transfer/<날짜>_<무엇>/` 뒤 거기서 `b:경로`로 `scp` (컨테이너는 `docker cp`). `dispatch/transfer/`는 git에 넣지 마세요. A와 B가 서로 닿지 않아도 됩니다.
- 작은 것(숫자, 경로, 짧은 답)은 A의 요약을 B의 다음 메시지에 넣습니다. 장부에 `asked(← gpu): …`처럼 쓰면 현황판에 화살표로 보입니다.

### tmux 창을 열 수 없을 때

headless 실행으로 대신합니다.

```bash
printf '%s' "$PROMPT" | ssh -o BatchMode=yes gpu-box \
  'cd ~/proj && ~/.local/bin/claude -p --output-format json --model sonnet --allowedTools "Read,Edit,Bash(git *)"'
```

이어서 할 때는 `--resume <session_id>`. 단 `-p`로 직접 만든 대화만 이어 갑니다. 창에 열려 있는 대화를 `-p --resume`하면 기록 파일 하나에 둘이 따로 씁니다. 그 대화에서 갈라져 나가려면 `--fork-session`을 씁니다.

### 카드 묶기

"gpu와 eval을 model로 묶고 gpu가 대표" → dispatch가 `board.json`에 넣습니다.

```json
"groups": [{ "name": "model", "lead": "gpu", "workers": ["gpu", "eval"] }]
```

묶인 카드는 묶음 이름 아래 모이고 대표에 ★가 붙습니다. 단축키 번호는 `workers` 순서 그대로입니다.

---

## 현황판 참고

### `dispatch/board.json`

| 항목 | 뜻 |
|---|---|
| `worker` | dispatch 기계의 `worker.py` 경로 |
| `dispatch.pane` | dispatch 자신의 창 (자기 모델·계정 줄용) |
| `workers[].name` | 짧은 이름. 장부와 카드 제목에 씀 |
| `workers[].role` | 이름 옆에 보이는 몇 단어 |
| `workers[].host` | `local` 또는 SSH 호스트 |
| `workers[].docker` | 그 호스트의 컨테이너 이름 (선택) |
| `workers[].pane` | tmux 대상 `세션:창.칸` |
| `workers[].project` | 폴더 이름 대신 보일 이름 (선택) |
| `groups[]` | `name`, `lead`, `workers` (선택) |
| `icon` | 카드 그림: `claude`(기본), `motion`(CPU 칩·물음표·커피), `none`(그림 없음) (선택) |

### 카드 상태

배지는 일꾼의 상태 훅이 알린 Claude 자신의 상태입니다.

| 표시 | 뜻 |
|---|---|
| **WORKING** (도는 아이콘) | 일하는 중, 또는 쉬는 화면이지만 백그라운드 셸이 도는 중 |
| **Need!** `?` | 질문이 떠 있음(답할 것이 있음), 또는 `stuck?` 백그라운드 셸 |
| **BREAK** ✓ | Claude가 쉬는 중 |
| **OFFLINE** | `worker.py`가 창에 닿지 못함 (SSH 끊김, 창 없음, Claude 아님) |

### 단축키 (칸에 초점이 있을 때)

`0`–`9` 카드의 답·장부 열기 · `a` 전체 기록 · `x` 닫기 · `w` 웹 현황판 켜기·끄기 · `-` / `=` 크기 · `d` 입력창 위 줄에서 칸 다시 열기 · `/workers`로도 다시 열림.

### 쓰는 파일

dispatch 폴더의 `dispatch/board-state.json`(웹 현황판이 보여 주는 내용)과 `dispatch/watch.json`(`worker.py watch`가 이미 알린 것), 플러그인이 도는 모든 설정 폴더의 `dispatch-usage`(`CLAUDE_CONFIG_DIR`을 주지 않았으면 `~/.claude`), 일꾼 기계마다 `~/.claude/dispatch-state/<창>.json`(상태 훅). 현황판에서 연 Codex 결과는 `dispatch/codex/`(스스로 git에서 빠짐), 일꾼 사이에 옮기는 파일은 `dispatch/transfer/`에 있습니다. 앞의 둘과 `dispatch/transfer/`는 git에 넣지 마세요.

---

## 문제 해결과 FAQ

**`pane web:0.0 runs 'zsh', not claude`**
그 창은 셸입니다. 그 창에서 `claude`를 켜거나 맞는 창을 가리키세요: `tmux list-panes -a -F "#{session_name}:#{window_index}.#{pane_index} #{pane_current_command} #{pane_current_path}"`.

**`ssh: … command not found: claude` 또는 `python3: not found`**
비대화형 SSH 셸은 프로필을 읽지 않습니다. `worker.py`는 PATH에 `python3`과 `tmux`만 있으면 됩니다. `claude -p`는 전체 경로(`~/.local/bin/claude`)로 부르세요. 경로 찾기: `ssh host 'bash -lc "command -v claude"'`.

**`kex_exchange_identification: Connection reset`, 또는 로그인 알림이 쏟아짐**
`ssh`마다 새 로그인입니다. `ControlMaster`를 켜고([SSH 서버의 일꾼](#ssh-서버의-일꾼)) `ssh -G host | grep -i controlmaster`가 `auto`인지 보세요.

**`ask`가 `"sent": false`를 돌려줌**
글이 일꾼 입력 칸에 남았습니다(Enter가 삼켜졌거나 그 위로 창이 떴음). `worker.py screen <창>`으로 보고, 들어가서 Enter나 `Ctrl-u`로 정리한 뒤 다시 보내세요.

**일꾼이 끝났는데 dispatch가 알림을 못 받음**
dispatch 폴더에 watch가 도는지(`dispatch/watch.pid`), 일꾼 기계에 상태 훅이 있는지(없으면 `status`가 `unknown`, 그 기계에서 `install.sh`) 보세요. watch가 꺼진 동안 끝난 일은 다음 watch가 켜질 때 한 번 알립니다. 메시지 자체가 안 들어갔다면 `status` 화면의 입력 칸에 글이 남아 있으니, 거기서 Enter를 누르거나 다시 보내세요.

**일꾼 입력 칸의 회색 글**
Claude Code가 보여 주는 입력 제안이지 메시지가 아닙니다. `worker.py`는 붙여 넣기가 들어갔는지 볼 때 흐린 글을 무시합니다.

**`{"error": "a question is waiting on screen; answer it with choose first"}`**
의도된 동작입니다. `choose`로 답하면(dispatch가 먼저 나에게 묻습니다) 끝은 `watch`로 옵니다.

**일꾼이 `stuck? · 1 background shell(s) 369m with no CPU`와 함께 Need!**
백그라운드 명령이 30분 넘게 아무것도 안 하고 있습니다. 조건이 끝내 참이 되지 않는 대기 루프인 경우가 많습니다(예: 자기 자신을 찾는 `pgrep -f`). 무엇을 기다리는지 일꾼에게 묻거나 `esc`로 멈추세요.

**현황판이 안 뜸**
`dispatch/board.json`이 있는 폴더에서만, 그리고 `install.sh` 뒤 새로 켠 대화에서만 뜹니다. `~/.claude/settings.json`의 `CLAUDE_CODE_PLUGIN_DIRS`를 보거나 `claude --plugin-dir <저장소>/skills/tmux-dispatch/board`로 켜 보세요. 현황판 코드를 고쳤는데 예전 화면 그대로면 `claude --continue`로 다시 켜세요.

**카드에 `5h · Week` 숫자가 없음**
그 일꾼 기계에서도 현황판 플러그인이 불려야 합니다(그것이 그 대화의 설정 폴더에 `dispatch-usage`를 씀). 또 구독 요금제 계정이어야 합니다. API 키 대화는 한도 값을 주지 않습니다.

**같은 폴더에 일꾼이 둘이면 답이 섞이나?**
아닙니다. 창마다 상태 파일과 기록 파일이 따로 있고, `watch`는 일꾼마다 끝을 따로 알립니다.

**일꾼 창에 내가 직접 입력해도 되나?**
됩니다. 내 대화입니다. 다만 dispatch가 붙여 넣는 순간에는 피하세요. 두 글이 섞입니다.

**dispatch가 스스로 승인하나?**
범위를 정해 주지 않는 한("테스트 실행은 묻지 말고 허용") 하지 않고, 정해 준 범위에서 고른 것은 장부에 남깁니다. "always allow"나 "auto mode로 바꾸기" 같은 선택지는 내가 고를 때만 넣습니다.

**사용량은 어느 계정에서 나가나?**
각 일꾼은 그 기계(또는 컨테이너)에 로그인된 계정으로 돕니다. dispatch는 3줄 요약만 읽어서 자기 사용량이 적습니다.

**Codex, Gemini 같은 다른 에이전트도 일꾼이 되나?**
일꾼으로는 아니요. `worker.py`는 Claude Code의 화면과 기록 파일 형식을 읽습니다. 다만 일꾼 Claude가 Claude Code용 Codex 플러그인으로 Codex를 쓰면, 현황판이 그 일꾼 카드 안에 Codex 작업을 보이고 `watch`가 끝을 알립니다. dispatch는 그때도 일꾼 Claude하고만 말합니다.

**대화 전문은 어디 있나?**
각 일꾼 기계의 `~/.claude/projects/…/<세션 id>.jsonl`, 여느 Claude Code 대화와 같습니다. 장부에는 요약과 세션 id가 남습니다.
