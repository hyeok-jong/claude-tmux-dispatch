# claude-tmux-dispatch

**동시에 쓰는 Claude Code 대화 수십 개를 한 곳에서 조종하는 dispatch.** 프로젝트마다, 기계마다, GPU 서버와 컨테이너마다 Claude Code 대화를 여러 개 열어 두고 쓰고 있다면, tmux-dispatch는 그중 하나를 **dispatch**(지휘 본부)로 만듭니다. 한 화면에서 모든 대화를 지켜보고, 일을 맡기고, 그 대화들의 승인·선택 질문에 답합니다.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/main-dark.svg">
    <img src="docs/images/main-light.svg" width="900" alt="가운데의 dispatch 대화 하나가 내 PC, SSH로 닿는 GPU 서버, 다른 서버의 docker 안에 있는 Claude Code 대화 여러 개를 조종하는 그림">
  </picture>
</p>

속은 **tmux로 Claude Code를 지휘하는 멀티 에이전트 오케스트레이션**입니다. dispatch가 tmux에 이미 열린 대화(내 컴퓨터, SSH 서버, docker 안)에 일을 붙여 넣고, 답은 그 대화의 기록 파일에서 읽어 오고, 질문은 모두 나에게 가져오고, 전체를 실시간 현황판에 보여 줍니다.

이것으로 할 수 있는 대표적인 예 — **내 PC를 허브로 서버끼리 함께 일하기:** 서로 직접 연결되지 않는 두 SSH 서버(다른 기관, 서로 다른 방화벽 안, 네트워크·계정 공유 없음)도 한 목표를 같이 할 수 있습니다. dispatch가 서버 A의 결과를 받아 서버 B의 일꾼에게 넘깁니다.

[English README](README.md) · [가이드 (한국어)](docs/guide.ko.md) · [실제로 쓰는 예](docs/examples.ko.md) · [Guide (English)](docs/guide.md)

![dispatch 대화가 두 일을 맡기고, 일꾼의 승인 질문을 전하고, 결과를 알리는 장면. 오른쪽은 실시간 현황판](docs/images/demo.gif)

*데모용 가짜 프로젝트로 실제로 돌려 녹화했습니다(빠르게 재생). 이메일·기기 이름·경로는 바꿨습니다.*

## 이렇게 쓰면 이렇게 된다

매일 쓰는 dispatch에서 고른 다섯 장면입니다. 실제로 보이는 것까지 그대로 옮겼습니다(이름은 지어낸 것). 더 많은 예는 [실제로 쓰는 예](docs/examples.ko.md)에 있습니다.

### 1. "네가 알아서 해": 일 하나의 결정을 dispatch가 맡고, 파란색으로 보인다

> **나:** /login에 요청 제한 넣고 배포까지 해. 네가 알아서 해.

"네가 알아서 해"("직접 해", "묻지 말고"도)는 이 일 안의 승인을 dispatch에 맡기는 말입니다. dispatch는 보내기 전에 자기가 정할 것과 여전히 나에게 물을 것을 장부에 적습니다:

```
- 17:00 · dispatch · note: delegated: api · /login 요청 제한, 배포까지 — 배포까지 가는 길의 이번만 허용과 단계 진행은
  dispatch가, '항상 허용'과 제한 값 자체는 사용자에게
- 17:01 · api · asked: /login 요청 제한 넣기, Codex가 코드 쓰게
```

그때부터 현황판의 그 일꾼 카드에 **🔵 Delegated**가 붙고, dispatch 카드에는 **🔵 1 delegated**가 셉니다. 어느 일이 나 없이 돌고 있는지 한눈에 보입니다:

<p align="center"><img src="docs/images/board-delegated.png" width="420" alt="현황판: dispatch 카드에 파란 1 delegated, api 카드 이름 옆에 파란 Delegated, 그 안에 도는 Codex 상자"></p>

일꾼이 그 범위 안의 승인을 물으면 dispatch가 답하고, 무엇을 왜 골랐는지 바로 알려 줍니다:

```
[chose for you] api · 새 시험 돌리기(npm test -- login) → 1 Yes, 이번만 (allowed: 배포까지 가는 길의 이번만 허용)
What you want: /login 요청 제한과 배포 (맡길 때 하신 말)
Worker's recommendation: 1 → kept
바꾸고 싶으면 말해 주세요.
```

'항상 허용'이나 범위 밖의 것은 여전히 나에게 질문으로 옵니다. 일이 끝나면 장부에 `delegation done:`이 적히고 파란 표시가 사라집니다.

### 2. 서로 닿지 않는 두 서버, 결과는 하나

> **나:** trainer(gpu-a)랑 eval(gpu-b)이 각자 데이터로 정확도 표 만들고, report가 둘 다 합쳐.

```
dispatch  trainer와 eval에 보냈습니다. 끝나는 대로 알려 드릴게요.
dispatch  trainer 끝: 표 push (a1f3c09).
dispatch  eval에 trainer의 코드 묶음이 필요한데 gpu-b는 gpu-a에 닿지 않아 제가 옮깁니다:
          gpu-a → dispatch/transfer/2026-01-12_code-bundle/ → gpu-b (eval-box 안으로 docker cp), sha256 같음.
dispatch  eval 끝: 표 push (7be2d41). report에 두 표를 보냈습니다.
```

두 서버에 SSH로 닿아야 하는 것은 내 PC 하나뿐입니다. 서버끼리는 연결되지도, 계정을 나누지도 않습니다.

### 3. 일꾼의 질문에 번호로 답하기

일꾼이 고르기 질문을 띄우면 현황판 카드가 질문 전체와 함께 **Need!**로 바뀌고, dispatch는 선택지를 그대로 보여 줍니다:

```
report의 질문 (4개):
1 크기 구간: 1) 작음·큼 (추천)  2) 4구간  3) 8구간
2 데이터셋:  1) A·B, 나머지는 N/A 줄 (추천)  2) A·B만
3 모양:      1) 표와 그림 (추천)  2) 표만  3) 그림만
4 값:        1) 정확도만 (추천)  2) 정확도와 지연 시간
```

> **나:** 1, 1, 1, 2

dispatch가 탭마다 번호 하나씩 그대로 넣습니다. 맞는 선택지가 없으면 내 말로 답하면 되고, 그 말이 "직접 입력" 칸에 들어갑니다.

<p align="center"><img src="docs/images/board-need-shells.png" width="420" alt="현황판: Need! 카드에 일꾼의 질문과 번호 붙은 선택지"></p>

### 4. "지금 어때?"

> **나:** 현재 상황 요약해 줘.

기록이 아니라 일꾼마다 지금 상태를 보고, 현황판 번호 그대로 표 하나로 답합니다:

| # | 일꾼 | Claude | 밖에서 도는 것 |
|---|---|---|---|
| 1, 3 | web, blog | 쉼 | - |
| 2 | report | 일하는 중: 13판, 그림 남음 | - |
| 4 | trainer | 질문: 어느 split으로 평가할지 | 재학습 · 04:30 |
| 5 | eval | 쉼 | - |

표 아래에는 정할 것만 씁니다. 여기서는 trainer의 질문과 선택지입니다.

### 5. 창 열기, 창 끄기

> **나:** ~/code/blog에 창 열어서 이진 탐색 글 하나 써 줘.

```
dispatch  ~/code/blog에 tmux 창 blog를 엽니다 (claude-sonnet-5-5, effort medium). 들여다보기: tmux attach -t blog
dispatch  blog가 "이 폴더를 믿나요?"를 묻습니다: 1) No, exit  2) Yes, I trust this folder
```

> **나:** blog는 끝났어. 꺼 줘.

```
dispatch  blog에 남은 것: README 옛 스크린샷(미룸), 결정 대기 1개(그림 폭). 그래도 끌까요?
```

새 창은 열기 전에 어느 모델로 열지 추천과 함께 묻고, 모델과 effort를 밝히고 엽니다. effort는 `medium`이 기본이고, 일이 더 높은 effort를 요구해 보이면 추천한 뒤 먼저 묻습니다. 끌 때는 남은 일이 있으면 한 번 더 묻고, 그 뒤에 끄고 현황판에서 뺍니다.

## 왜 만들었나

Claude Code 대화를 프로젝트마다, GPU 서버마다, 컨테이너 안에 여러 개 열어 두고 쓰고 있다면, 그중 하나를 dispatch로 삼아 나머지를 지휘하게 할 수 있습니다.

- **이미 열어 둔 대화에 붙습니다.** 일은 일꾼의 평소 대화 안에서, 그 대화의 기록·프로젝트·로그인 그대로 진행됩니다. 언제든 `tmux attach`로 들어가 지켜보거나 직접 끼어들 수 있습니다.
- **서로 닿지 않는 서버 사이의 다리.** 각 서버에 SSH로 닿는 기계는 내 PC 하나면 됩니다. 서버 A가 계산하면 dispatch가 결과를 옮기고(`scp` A → 내 PC → B) 서버 B의 일꾼에게 비교·이어 하기·합치기를 시킵니다. 서버끼리는 연결도, 계정 공유도, 서로의 존재를 알 필요도 없습니다.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/hub-ko-dark.svg">
    <img src="docs/images/hub-ko-light.svg" width="900" alt="가운데 내 PC가 서버 A, 서버 B와 SSH로 주고받고, 두 서버는 서로 연결되지 않은 그림">
  </picture>
</p>

- **내 컴퓨터, SSH 서버, docker 모두 같은 방식.** 표준 라이브러리만 쓰는 작은 Python 스크립트(`worker.py`)를 `ssh`로 흘려 보내 실행합니다. 일꾼 쪽에는 설치할 것이 없습니다.
- **일꾼마다 Claude 계정이 달라도 됩니다.** 일꾼은 평범한 Claude Code 대화라서 그 기계에 로그인된 계정으로 돌고, 사용량도 그 계정에서 나갑니다. 그래서 dispatch 하나가 내 노트북(한 구독), 연구실 서버(다른 구독), 그리고 허락을 받아 그 tmux 세션에 SSH로 들어갈 수 있다면 동료가 자기 계정으로 연 대화까지 지휘할 수 있습니다.
- **일꾼 창에 직접 시킨 일도 dispatch가 알림으로 받습니다.** 일꾼 창에 바로 입력해 시켜도, 끝나거나 질문이 뜨면 dispatch에 알림이 오고 dispatch가 아니라 내가 시킨 일(`by: user`)로 표시됩니다.
- **고르는 것은 늘 나.** 일꾼이 승인이나 선택을 물으면 dispatch가 질문과 선택지를 그대로 보여 주고, 내가 고른 번호만 넣습니다. 묻지 말라고 범위를 정해 주면 그 안에서만 대신 고르고, 무엇을 왜 골랐는지 알립니다.
- **Codex 작업도 보입니다.** 일꾼 Claude가 OpenAI Codex에 일을 맡기면 그 카드 안에 청록색 Codex 상자(Running → Done, 한 일 한 줄)가 뜨고, Codex 한도 사용량도 보이며, 끝나면 dispatch가 알림을 받습니다. dispatch는 Codex에 직접 시키지 않고 늘 그 일꾼 Claude를 거칩니다([아래](#현황판의-codex)).
- **답은 화면이 아니라 기록 파일에서.** `worker.py`가 일꾼의 `~/.claude/projects/*.jsonl`을 따라가다 그 차례가 끝나는 순간 돌아오므로, 답이 잘리거나 줄바꿈에 깨지지 않습니다.
- **지휘하는 쪽 토큰이 적게 듭니다.** 일꾼은 답 끝에 3줄 `Summary:`를 붙이고 dispatch는 그것만 읽습니다. 전문은 현황판에서 봅니다.
- **실시간 현황판**(Claude Code mod)이 대화 옆 칸과 브라우저에 뜹니다. 일꾼마다 상태(WORKING · Need! · BREAK, 사용량 한도나 API 오류로 차례가 끊기면 Stopped), 지금 하는 일, 모델, 계정, 5시간·주간 한도 사용량, 뒤에 남은 셸과 작업, Codex 작업, 장부 타임라인. 이 기계의 일꾼은 10초마다(패널의 `Local` 버튼이 5·10·20·60초에서 고름), SSH·docker 일꾼은 15초마다 확인합니다. 모델을 부르지 않습니다.

| | tmux-dispatch | [bassimeledath/dispatch](https://github.com/bassimeledath/dispatch) | [claude-squad](https://github.com/smtg-ai/claude-squad) |
|---|---|---|---|
| 누가 지휘하나 | Claude 대화 | Claude 대화 | 사람이 TUI에서 |
| 일꾼 | tmux에 **열어 둔** 대화형 세션 | 새로 띄우는 headless 실행·하위 에이전트 | 일마다 새 세션 |
| SSH 서버의 일꾼 | 됨 (그 서버의 docker도) | 안 됨 | 안 됨 |
| **서로 닿지 않는 서버끼리 함께 일하기** (내 PC가 허브) | **됨** | 안 됨 | 안 됨 |
| 일꾼의 질문 | 나에게 전하고 내가 고름 | 파일로 돌려받음 | 각 세션에서 직접 |
| 답을 읽는 곳 | 일꾼의 기록 파일 | IPC 파일 | — |
| 현황판 | 터미널 칸 + 웹 | — | TUI |
| **일꾼마다 다른 Claude 계정** | **됨** (각자 자기 로그인·한도) | 확인 안 함 | 확인 안 함 |

[Tmux-Orchestrator](https://github.com/Jedward23/Tmux-Orchestrator)도 tmux 안에서 Claude끼리 지휘하는 방식입니다.

**Claude Code 내장 멀티 에이전트 기능과 비교하면** (공식 문서에 적힌 범위): [하위 에이전트](https://code.claude.com/docs/en/sub-agents)는 "한 세션 안에서" 일하고 사용량이 "메인 대화와 같은 한도"에서 나갑니다. [agent teams](https://code.claude.com/docs/en/agent-teams)는 실험 기능이고, 리더가 팀원을 띄우며 "세션 하나에 팀 하나"입니다. [세션 간 메시지](https://code.claude.com/docs/en/cross-session-messaging)는 *내* 세션끼리 잇는 기능이고, 다른 기계와는 claude.ai 로그인의 Remote Control로만, 컨테이너와 그 호스트 사이는 안 된다고 적혀 있습니다. tmux-dispatch는 tmux와 SSH만 있으면 되므로 이 기능들이 닿지 않는 대화(docker 안, Remote Control 없는 서버, 다른 계정으로 로그인한 대화)도 지휘합니다.

일이 여러 기계에 흩어져 있고 대화를 내 것으로 계속 두고 싶다면 tmux-dispatch, 여러 회사 모델로 짧은 백그라운드 일꾼을 돌리려면 bassimeledath/dispatch, 세션을 손으로 오가며 관리하려면 claude-squad가 맞습니다.

## 필요한 것

- dispatch 기계와 각 일꾼 기계에 [Claude Code](https://code.claude.com), 그 기계에서 로그인돼 있을 것.
- 일꾼이 도는 곳마다 `tmux`, Python 3.8 이상 (macOS·Linux). 일꾼은 **tmux 안에서** 켜야 합니다.
- 일꾼 기계마다 `install.sh`도 한 번 돌립니다(`--no-board`면 충분). 그 Claude가 일하는 중인지·묻는 중인지·쉬는지·사용량 한도로 끊겼는지 dispatch에 알려 주는 상태 훅이 들어갑니다. 훅이 없는 창은 `unknown`(현황판 NO HOOK)으로 보이고, dispatch는 화면으로 짐작하지 않습니다.
- 원격 일꾼: dispatch 기계에서 쓸 SSH 키, 가능하면 연결 재사용(`ControlMaster`, 가이드 참고).
- 현황판은 mod를 지원하는 Claude Code가 필요합니다(`claude plugin test`가 되는 판). 없어도 나머지는 다 됩니다.

## 설치

```bash
git clone https://github.com/hyeok-jong/claude-tmux-dispatch ~/.claude-tmux-dispatch && ~/.claude-tmux-dispatch/install.sh
```

스킬을 `~/.claude/skills/tmux-dispatch`에 연결하고, 상태 훅(`scripts/state_hook.py`)과 Stop 훅(`scripts/watch_check.py`: watch가 꺼져 있으면 dispatch 대화가 차례를 끝내지 못하게 함)을 `~/.claude/settings.json` 훅에 넣고, 현황판을 `~/.claude/settings.json`의 `CLAUDE_CODE_PLUGIN_DIRS`에 넣습니다(먼저 사본을 남김). 현황판을 빼려면 `--no-board`(스킬과 훅만). 설정을 건드리지 않고 현황판만 써 보려면 `claude --plugin-dir ~/.claude-tmux-dispatch/skills/tmux-dispatch/board`.

## 빠르게 시작

```bash
# 1. 일꾼: 아무 프로젝트에서, tmux 안에서
tmux new -s web -c ~/code/web-app 'claude'

# 2. dispatch: 전용 폴더에서, 역시 tmux 안에서
mkdir -p ~/dispatch-home && cd ~/dispatch-home && git init
tmux new -s dispatch 'claude'
```

dispatch 대화에 이렇게 말합니다.

> Use tmux-dispatch. The worker "web" is the Claude in tmux pane web:0.0. Ask it to make the failing tests pass and commit. Show me any question it asks.

(한국어로 말해도 됩니다: "tmux-dispatch로 web:0.0 창의 Claude에게 실패하는 테스트를 고치고 커밋하라고 시켜. 질문하면 나한테 보여 줘.")

dispatch가 창을 찾아 머리말(`[dispatch · laptop · dispatch-home · 2026-01-05 14:05 UTC+0900 · #701909d3]`)을 붙여 일을 보내고, `watch` 하나를 켜 두어 어느 일꾼이든 끝나거나 질문하면 알림을 받고, 질문을 전하고, 끝나면 한 줄로 알립니다. 현황판을 쓰려면 `dispatch/board.json`을 만들어 달라고 하고(예: [`examples/dispatch/`](examples/dispatch/)) `claude --continue`로 다시 켭니다.

명령과 출력까지 한 단계씩 따라 하는 설명은 [가이드](docs/guide.ko.md)에 있습니다.

## 동작 원리

```mermaid
flowchart LR
  you([나]) <--> M
  subgraph local["내 컴퓨터"]
    M["dispatch<br/>Claude Code + tmux-dispatch 스킬"]
    B["현황판 칸 · 웹 현황판<br/>(Claude Code mod)"]
    L[("dispatch/log.md<br/>장부")]
    W1["일꾼: web<br/>tmux 안 Claude Code"]
  end
  subgraph gpu["gpu-box (SSH)"]
    W2["일꾼: trainer<br/>tmux 안 Claude Code"]
    subgraph box["docker: eval-box"]
      W3["일꾼: eval<br/>tmux 안 Claude Code"]
    end
  end
  M -- "python3 worker.py ask / choose" --> W1
  W1 & W2 & W3 -. "watch: 차례 끝 · 질문 · 뒤 작업이나 Codex 끝" .-> M
  M -- "ssh gpu-box python3 - #lt; worker.py" --> W2
  M -- "ssh … docker exec -i eval-box python3 -" --> W3
  M --> L
  L --> B
  B -- "10~15초마다 worker.py status" --> W1 & W2 & W3
```

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/flow-ko-dark.svg">
    <img src="docs/images/flow-ko-light.svg" width="900" alt="다섯 단계: dispatch가 일을 넣고, 일꾼이 일하고, 질문이 뜨면 dispatch가 나에게 전하고, 내가 고르면 dispatch가 입력하고, dispatch가 기록 파일에서 답을 읽는 그림">
  </picture>
</p>

서버 사이 따라 하기: [서로 닿지 않는 두 서버 잇기](docs/guide.ko.md#서로-닿지-않는-두-서버-잇기). 질문 화면 감지, 대기열에 들어간 메시지, 백그라운드 일, 현황판은 [가이드](docs/guide.ko.md#동작-원리)에 자세히 있습니다.

## 현황판의 Codex

일꾼 Claude는 [Claude Code용 Codex 플러그인](https://github.com/openai/codex-plugin-cc)으로 OpenAI Codex에 리뷰나 코딩을 맡길 수 있습니다. 현황판은 그 플러그인의 작업 기록을 읽어 보여 줍니다(모델 호출 없음).

- **그 일꾼 카드 안의 청록색 Codex 상자**, 작업마다 하나: 작은 Codex 캐릭터(도는 동안 프롬프트가 계속 입력되는 글자 그림), `coding`·`review`, 무엇을 하는지, `Running · N min`. 끝나면 멈춘 `✓`와 `Done · 19:40 · took 12 min`(또는 `Failed`·`Cancelled`·`Lost`), 그리고 한 일 한 줄. 끝난 상자는 30분 남고 `Close`로 먼저 닫을 수 있습니다. `Close all`은 그 일꾼의 끝난 상자를 한 번에 닫습니다. 웹 현황판에도 같은 상자가 뜹니다.
- **Codex 기록(`Codex history`):** 카드를 열면 최근 5건이 보이고, 건을 누르면 Codex 결과 전문이 펼쳐집니다.
- **Codex 한도 사용량**이 계정 줄의 Claude 한도 옆에(`Codex 5h 23% (resets 18:50) · Week 9% (resets Fri 17:00)`, 괄호는 한도가 풀리는 시각) 같은 색 기준으로 보입니다. 그 기계의 가장 최근 `~/.codex/sessions` 기록에서 읽습니다. Claude처럼 카드마다 자기 기계의 값만 보이고, Codex 계정·플랜과 그 기록이 쓰인 때(`last run 12/22 01:45`)가 붙으며, Codex 상자마다 쓴 양과 남은 양이 함께 보입니다.
- **Codex가 끝나면 알림:** `watch`가 `event: "codex"`를 돌려주고, dispatch는 그 일꾼 Claude에게 결과를 읽고(`/codex:result`) diff와 시험을 확인한 뒤 이어 가라고 보냅니다.

상자에는 **번호(바로가기 키)도 따로 된 카드도 없습니다.** dispatch는 Codex에 직접 시킬 수 없고, 늘 그 일꾼 Claude를 거칩니다. Codex는 그 Claude가 같은 폴더·같은 대화에서 부른 도구이고, 커밋 전에 결과를 확인하는 것도 그 Claude입니다.

![도는 동안 프롬프트가 움직이는 Codex 상자가 있는 현황판](docs/images/board-codex.gif)

## 카드 그림

카드마다 일꾼의 상태에 따라 움직이는 작은 그림이 있습니다. `dispatch/board.json` 맨 바깥에 `icon`을 적어 고릅니다.

| `"icon"` | 보이는 것 |
|---|---|
| `"claude"` (기본) | 작은 캐릭터. 일하는 동안 걷습니다 |
| `"motion"` | 일하는 중에는 CPU 칩, 질문이 뜨면 빨간 물음표, 쉴 때는 커피 |
| `"none"` | 그림 없이 글을 넓게 |

터미널 현황판과 웹 현황판에 똑같이 적용됩니다.

## 화면

### 현황판 (예시 데이터)

일꾼·기계·계정은 모두 지어낸 예시입니다(`docs/demo/example_board.py`가 폴더를 만듭니다. 실제 화면이 아닙니다).

| 현황판 칸: WORKING, Need!, BREAK, 끝난 Codex 작업(Done·Failed) | 질문이 뜬 Need!, 뒤 셸이 남은 일꾼 |
|---|---|
| ![](docs/images/board-overview.png) | ![](docs/images/board-need-shells.png) |

| 웹 현황판 (라이트) | 웹 현황판 (다크) |
|---|---|
| ![](docs/images/web-board-light.png) | ![](docs/images/web-board-dark.png) |

### 데모 실행

버리는 데모 프로젝트 두 개로 찍었습니다. 계정과 한도 값은 지어낸 것입니다.

| dispatch가 일꾼의 승인 질문을 전함 | 일꾼 자신의 창 |
|---|---|
| ![](docs/images/master-relays-question.png) | ![](docs/images/worker-question.png) |

| 답을 넣은 뒤, 두 일꾼이 일하는 중 | 웹 현황판: 답 전문과 장부 |
|---|---|
| ![](docs/images/master-working.png) | ![](docs/images/web-board.png) |

## 저장소 구성

```
install.sh                         스킬 연결, 상태 훅 넣기, 현황판 불러오기
skills/tmux-dispatch/
  SKILL.md                         dispatch Claude가 따르는 규칙
  references/                      dispatch가 필요할 때만 여는 스킬의 나눈 글: targets.md(내 컴퓨터·SSH·docker 일꾼에 닿는 법, 함정, 새 창 열기), worker.md(종료 코드, 상태를 아는 법), board.md(현황판 자세히), transfer.md(일꾼 사이 파일)
  scripts/worker.py                status · screen · ask · wait · choose · esc · codex · stop · watch
  scripts/state_hook.py            일꾼의 상태 훅; watch_check.py: dispatch의 Stop 훅
  scripts/test_worker.py           실제 화면·기록으로 만든 자체 시험
  scripts/test_regressions.py      지금까지 겪은 오류를 tmux 속 가짜 Claude(fake_claude.py)로 재현
  scripts/test_tmux.py             시험 전용 tmux 서버 (시험 창이 내 창 목록에 안 섞이게)
  board/                           Claude Code mod: 현황판 칸, 웹 현황판, 시험
examples/dispatch/                 board.json, workers.md, log.md
docs/guide.md, guide.ko.md         동작 원리, 따라 하기, 사용 예, 문제 해결
docs/examples.md, examples.ko.md   실제로 쓰는 예: 이렇게 말하면 dispatch가 하는 일
docs/demo/                         화면 그림을 만든 방법: example_board.py(예시 데이터), crop_ansi.py, render.py(tmux 캡처 → PNG/GIF)
```

## 시험

```bash
python3 skills/tmux-dispatch/scripts/test_worker.py       # worker.py, tmux 없이
python3 -B skills/tmux-dispatch/scripts/test_regressions.py  # 지난 오류를 tmux 속 가짜 Claude로 (8개씩 동시에 약 1분 30초, r_codex처럼 이름을 붙이면 그것만)
python3 -B skills/tmux-dispatch/board/web/test_server.py  # 웹 현황판
claude plugin test skills/tmux-dispatch/board              # 현황판 로직 (30개)
```

## 안전

- `worker.py`는 Claude가 돌지 않는 창에는 넣지 않습니다. 셸이면 글이 명령으로 실행되기 때문입니다.
- 질문이 떠 있는 동안 `ask`는 거부합니다. 붙여 넣은 뒤의 Enter가 무언가를 승인하는 일이 없습니다.
- 범위를 정해 주지 않는 한("테스트 실행은 묻지 말고 허용") dispatch는 스스로 고르지 않습니다.
- 현황판은 `claude auth status`와 `~/.claude.json`의 비밀이 아닌 항목만 읽고, 토큰은 읽지 않습니다. 웹 현황판은 `127.0.0.1`에서만 열립니다.

## 라이선스

[MIT](LICENSE). 저작권 고지는 그대로 두고, 가져다 쓰거나 고칠 때는 링크와 함께 이 저장소를 출처로 밝혀 주세요(아래 안내 참고).

> [!IMPORTANT]
> **가져다 쓰거나 고쳐서 배포한다면 출처를 꼭 밝혀 주세요.** MIT 라이선스라 자유롭게 쓰고 고치고 배포할 수 있습니다. MIT 조건대로 [LICENSE](LICENSE)의 저작권 고지는 그대로 두어야 하고, 더해서 이 저장소를 바탕으로 만든 것에는 링크와 함께 출처를 적어 주시길 부탁드립니다. 예:
> `Based on claude-tmux-dispatch (https://github.com/hyeok-jong/claude-tmux-dispatch)`
