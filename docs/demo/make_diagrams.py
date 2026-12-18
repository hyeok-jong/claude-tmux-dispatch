"""Draw the README pictures as SVGs, each in a light and a dark version.

  python3 make_diagrams.py <out dir>
    -> main-*.svg (one dispatch, many conversations), hub-*.svg and flow-*.svg (+ Korean hub-ko-*, flow-ko-*)

Hand-made shapes only: a terminal window with a small pixel robot stands for one Claude Code conversation.
"""
import os, sys

THEMES = {
    "light": dict(panel="#f6f8fa", line="#d0d7de", ink="#1f2328", soft="#59636e", card="#ffffff", term="#24292f",
                  working="#9a6700", waiting="#cf222e", finished="#1a7f37", robot="#e6edf3"),
    "dark": dict(panel="#161b22", line="#30363d", ink="#e6edf3", soft="#9198a1", card="#0d1117", term="#010409",
                 working="#d29922", waiting="#f85149", finished="#3fb950", robot="#c9d1d9"),
}
ACCENT, ACCENT_EDGE = "#d97757", "#a8482a"
FONT = "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"

# a 7x6 pixel robot: antenna, head, two eyes, mouth (1 = filled, 2 = eye, 3 = mouth)
ROBOT = ["0001000",
         "0111110",
         "1121211",
         "1111111",
         "1133311",
         "0111110"]


def agent(x, y, name, state, c, label=None):
    """One conversation: a card with a terminal-window icon (pixel robot inside), its name and its state."""
    w, h = 214, 64
    col = c[state] if state else c["soft"]
    out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{c["card"]}" stroke="{c["line"]}"/>',
           # terminal window: title bar with three dots, dark screen
           f'<rect x="{x + 10}" y="{y + 9}" width="58" height="46" rx="6" fill="{c["term"]}"/>',
           f'<rect x="{x + 10}" y="{y + 9}" width="58" height="10" rx="5" fill="{c["line"]}"/>']
    out += [f'<circle cx="{x + 17 + i * 6}" cy="{y + 14}" r="2" fill="{c["soft"]}"/>' for i in range(3)]
    px = 4
    ox, oy = x + 25, y + 22
    for r, row in enumerate(ROBOT):
        for k, v in enumerate(row):
            if v != "0":
                fill = {"1": c["robot"], "2": col, "3": c["term"]}[v]
                out.append(f'<rect x="{ox + k * px}" y="{oy + r * px}" width="{px}" height="{px}" fill="{fill}"/>')
    out.append(f'<text x="{x + 80}" y="{y + 27}" font-size="14" font-weight="600" fill="{c["ink"]}" style="{FONT}">{name}</text>')
    if state:
        out.append(f'<circle cx="{x + 85}" cy="{y + 44}" r="4.5" fill="{col}"/>')
        out.append(f'<text x="{x + 95}" y="{y + 48}" font-size="12.5" fill="{col}" style="{FONT}">{label or state}</text>')
    return out


def panel(x, y, w, h, title, c):
    return [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{c["panel"]}" stroke="{c["line"]}"/>',
            f'<text x="{x + 16}" y="{y + 24}" font-size="14" font-weight="600" fill="{c["soft"]}" style="{FONT}">{title}</text>']


def more(x, y, text, c):
    return [f'<rect x="{x}" y="{y}" width="214" height="34" rx="10" fill="none" stroke="{c["line"]}" stroke-dasharray="5 4"/>',
            f'<text x="{x + 107}" y="{y + 22}" font-size="13" text-anchor="middle" fill="{c["soft"]}" style="{FONT}">{text}</text>']


def link(x1, y1, x2, y2, label, lx, ly, c, anchor="middle"):
    return [f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{c["soft"]}" stroke-width="2"/>',
            f'<text x="{lx}" y="{ly}" font-size="13" text-anchor="{anchor}" fill="{c["soft"]}" style="{FONT}">{label}</text>']


def svg(W, H, aria, body):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" '
            f'aria-label="{aria}">\n' + "\n".join(body) + "\n</svg>\n")


def text(x, y, t, c, size=13, color="soft", weight=400, anchor="middle", mono=False):
    font = "font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace" if mono else FONT
    fill = c.get(color, color)
    return f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" text-anchor="{anchor}" fill="{fill}" style="{font}">{t}</text>'


def arrow(x1, y1, x2, y2, c, dash=False, color=None):
    """A line with a small triangle head at (x2, y2); horizontal or vertical only."""
    col = color or c["soft"]
    d = ' stroke-dasharray="6 5"' if dash else ""
    out = [f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{col}" stroke-width="2"{d}/>']
    if y1 == y2:
        k = 1 if x2 > x1 else -1
        out.append(f'<path d="M{x2} {y2} l{-9 * k} -5 v10 z" fill="{col}"/>')
    else:
        k = 1 if y2 > y1 else -1
        out.append(f'<path d="M{x2} {y2} l-5 {-9 * k} h10 z" fill="{col}"/>')
    return out


def hub_box(x, y, w, h, title, sub):
    return [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="18" fill="{ACCENT}" stroke="{ACCENT_EDGE}" stroke-width="3"/>',
            f'<text x="{x + w / 2}" y="{y + h / 2 - 2}" font-size="28" font-weight="800" text-anchor="middle" fill="#ffffff" style="{FONT}">{title}</text>',
            f'<text x="{x + w / 2}" y="{y + h / 2 + 24}" font-size="14" text-anchor="middle" fill="#ffffff" style="{FONT}">{sub}</text>']


HUB_TEXT = {
    "en": dict(a="Server A · network 1", b="Server B · network 2", pc="Your PC", sub="the dispatch · hub",
               wa="make-table", wb="compare", sa="finished", sb="working", fa="result.csv", fb="result.csv (copy)",
               l1="SSH: jobs · replies", l2="scp: results", no="no direct connection · no shared account",
               aria="Your PC in the middle talks to server A and server B over SSH; the two servers have no connection to each other"),
    "ko": dict(a="서버 A · 네트워크 1", b="서버 B · 네트워크 2", pc="내 PC", sub="dispatch · 허브",
               wa="make-table", wb="compare", sa="끝남", sb="일하는 중", fa="result.csv", fb="result.csv (복사본)",
               l1="SSH: 일 · 답", l2="scp: 결과", no="직접 연결 없음 · 계정 공유 없음",
               aria="가운데 내 PC가 서버 A, 서버 B와 SSH로 주고받고, 두 서버는 서로 연결되지 않은 그림"),
}


def draw_hub(c, t):
    W, H = 1000, 330
    s = []
    for x, title, name, st, lab, f in ((20, t["a"], t["wa"], "finished", t["sa"], t["fa"]),
                                       (750, t["b"], t["wb"], "working", t["sb"], t["fb"])):
        s += panel(x, 20, 230, 190, title, c)
        s += agent(x + 8, 56, name, st, c, lab)
        # a small file chip under the worker
        s += [f'<rect x="{x + 8}" y="140" width="214" height="34" rx="8" fill="{c["card"]}" stroke="{c["line"]}"/>',
              f'<path d="M{x + 22} 147 h11 l6 6 v14 h-17 z" fill="none" stroke="{c["soft"]}" stroke-width="1.5"/>',
              text(x + 49, 162, f, c, 12.5, "ink", anchor="start", mono=True)]
    s += hub_box(400, 45, 200, 140, t["pc"], t["sub"])
    for x1, x2 in ((250, 400), (600, 750)):
        s += [f'<line x1="{x1}" y1="100" x2="{x2}" y2="100" stroke="{c["soft"]}" stroke-width="2"/>',
              f'<line x1="{x1}" y1="130" x2="{x2}" y2="130" stroke="{c["soft"]}" stroke-width="2" stroke-dasharray="2 4"/>']
        s += [text((x1 + x2) / 2, 90, t["l1"], c, 12), text((x1 + x2) / 2, 150, t["l2"], c, 12)]
    # the missing link: dashed path under everything, cut in the middle by a red cross
    red = c["waiting"]
    s += [f'<path d="M135 210 V275 H440" fill="none" stroke="{c["soft"]}" stroke-width="2" stroke-dasharray="6 6"/>',
          f'<path d="M865 210 V275 H560" fill="none" stroke="{c["soft"]}" stroke-width="2" stroke-dasharray="6 6"/>',
          f'<circle cx="500" cy="275" r="16" fill="{c["card"]}" stroke="{red}" stroke-width="2.5"/>',
          f'<path d="M492 267 l16 16 M508 267 l-16 16" stroke="{red}" stroke-width="3" stroke-linecap="round"/>',
          text(500, 315, t["no"], c, 14, red, 600)]
    return svg(W, H, t["aria"], s)


FLOW_TEXT = {
    "en": dict(steps=[
        ("The job goes in", ["dispatch pastes it into the", "worker's pane, with an #id"], "tmux paste-buffer"),
        ("The worker works", ["Claude Code runs", "as usual"], "state: working"),
        ("A question appears", ["dispatch sees the menu", "and shows it to you"], "capture-pane"),
        ("You pick", ["dispatch types your", "choice into the pane"], "send-keys 1"),
        ("The reply comes back", ["dispatch reads it from the", "worker's transcript, after #id"], "transcript .jsonl"),
    ], main="dispatch", you="You", note="Steps 3–4 repeat for every permission or choice prompt. dispatch checks the pane and the transcript every 2 s.",
        st=dict(working="working", waiting="waiting", finished="finished"),
        aria="Five steps: dispatch pastes the job, the worker works, a question appears and dispatch shows it to you, you pick and dispatch types it, dispatch reads the reply from the transcript"),
    "ko": dict(steps=[
        ("dispatch가 일을 넣음", ["일꾼 tmux 창에", "#id 머리말과 함께"], "tmux paste-buffer"),
        ("일꾼이 일함", ["Claude Code가", "평소처럼 일함"], "상태: 일하는 중"),
        ("질문이 뜸", ["dispatch가 선택지를 보고", "나에게 그대로 전함"], "capture-pane"),
        ("내가 고름", ["dispatch가 고른 번호를", "창에 넣음"], "send-keys 1"),
        ("dispatch가 답을 읽음", ["일꾼의 기록 파일에서", "#id 뒤의 답"], "기록 파일 .jsonl"),
    ], main="dispatch", you="나", note="3–4단계는 승인·선택 질문이 뜰 때마다 되풀이됩니다. dispatch는 2초마다 화면과 기록 파일을 봅니다.",
        st=dict(working="일하는 중", waiting="질문 대기", finished="끝남"),
        aria="다섯 단계: dispatch가 일을 넣고, 일꾼이 일하고, 질문이 뜨면 dispatch가 나에게 전하고, 내가 고르면 dispatch가 입력하고, dispatch가 기록 파일에서 답을 읽는 그림"),
}


def icon_main(cx, cy, label):
    return [f'<rect x="{cx - 34}" y="{cy - 22}" width="68" height="44" rx="10" fill="{ACCENT}" stroke="{ACCENT_EDGE}" stroke-width="2"/>',
            f'<text x="{cx}" y="{cy + 6}" font-size="13" font-weight="800" text-anchor="middle" fill="#ffffff" style="{FONT}">{label}</text>']


def icon_robot(cx, cy, state, c):
    col = c[state]
    out = [f'<rect x="{cx - 29}" y="{cy - 23}" width="58" height="46" rx="6" fill="{c["term"]}"/>',
           f'<rect x="{cx - 29}" y="{cy - 23}" width="58" height="10" rx="5" fill="{c["line"]}"/>']
    out += [f'<circle cx="{cx - 22 + i * 6}" cy="{cy - 18}" r="2" fill="{c["soft"]}"/>' for i in range(3)]
    for r, row in enumerate(ROBOT):
        for k, v in enumerate(row):
            if v != "0":
                fill = {"1": c["robot"], "2": col, "3": c["term"]}[v]
                out.append(f'<rect x="{cx - 14 + k * 4}" y="{cy - 10 + r * 4}" width="4" height="4" fill="{fill}"/>')
    return out


def icon_person(cx, cy, label, c):
    return [f'<circle cx="{cx}" cy="{cy - 10}" r="10" fill="{c["soft"]}"/>',
            f'<path d="M{cx - 18} {cy + 20} a18 16 0 0 1 36 0 z" fill="{c["soft"]}"/>',
            f'<rect x="{cx + 14}" y="{cy - 26}" width="26" height="22" rx="6" fill="{c["card"]}" stroke="{c["finished"]}" stroke-width="2"/>',
            text(cx + 27, cy - 10, "1", c, 13, "finished", 700)]


def icon_file(cx, cy, c):
    return [f'<path d="M{cx - 18} {cy - 24} h26 l12 12 v36 h-38 z" fill="{c["card"]}" stroke="{c["soft"]}" stroke-width="2"/>',
            f'<path d="M{cx + 8} {cy - 24} v12 h12" fill="none" stroke="{c["soft"]}" stroke-width="2"/>'] + [
            f'<rect x="{cx - 11}" y="{cy - 6 + i * 8}" width="{22 - (i % 2) * 8}" height="3" rx="1.5" fill="{c["finished"] if i == 2 else c["line"]}"/>'
            for i in range(3)]


def draw_flow(c, t):
    W, H = 1000, 330
    cw, gap, y0, ch = 172, 26, 24, 236
    s = []
    for i, (title, lines, code) in enumerate(t["steps"]):
        x = 20 + i * (cw + gap)
        cx = x + cw / 2
        highlight = i in (2, 3)
        edge = f'stroke="{c["waiting"]}" stroke-dasharray="6 4"' if highlight else f'stroke="{c["line"]}"'
        s.append(f'<rect x="{x}" y="{y0}" width="{cw}" height="{ch}" rx="14" fill="{c["panel"]}" {edge}/>')
        # number badge
        s += [f'<circle cx="{x + 22}" cy="{y0 + 22}" r="13" fill="{ACCENT}"/>', text(x + 22, y0 + 27, str(i + 1), c, 14, "#ffffff", 800)]
        iy = y0 + 72
        if i == 0:
            s += icon_main(cx - 30, iy, t["main"]) + arrow(cx + 6, iy, cx + 22, iy, c)
            s += [f'<rect x="{cx + 24}" y="{iy - 15}" width="40" height="30" rx="6" fill="{c["term"]}"/>',
                  text(cx + 44, iy + 5, "#id", c, 12, "robot", 700, mono=True)]
        elif i == 1:
            s += icon_robot(cx, iy, "working", c)
        elif i == 2:
            s += icon_robot(cx - 22, iy, "waiting", c)
            s += [f'<rect x="{cx + 14}" y="{iy - 34}" width="30" height="26" rx="8" fill="{c["waiting"]}"/>',
                  text(cx + 29, iy - 15, "?", c, 17, "#ffffff", 800)]
        elif i == 3:
            s += icon_person(cx - 12, iy, t["you"], c)
        else:
            s += icon_file(cx, iy, c)
        s.append(text(cx, y0 + 134, title, c, 14.5, "ink", 700))
        s += [text(cx, y0 + 160 + k * 19, ln, c, 12.5) for k, ln in enumerate(lines)]
        s += [f'<rect x="{x + 12}" y="{y0 + 196}" width="{cw - 24}" height="26" rx="7" fill="{c["card"]}" stroke="{c["line"]}"/>',
              text(cx, y0 + 213, code, c, 11, "ink", mono=True)]
        if i < 4:
            s += arrow(x + cw + 3, y0 + ch / 2, x + cw + gap - 3, y0 + ch / 2, c)
    # loop arrow back from 4 to 3 under the highlighted pair
    x3, x4 = 20 + 2 * (cw + gap) + cw / 2, 20 + 3 * (cw + gap) + cw / 2
    yb = y0 + ch + 18
    s += [f'<path d="M{x4} {y0 + ch} V{yb} H{x3} V{y0 + ch + 9}" fill="none" stroke="{c["waiting"]}" stroke-width="2" stroke-dasharray="5 4"/>',
          f'<path d="M{x3} {y0 + ch + 1} l-5 9 h10 z" fill="{c["waiting"]}"/>',
          text(W / 2, H - 14, t["note"], c, 13)]
    # state dots on steps 2, 3, 5
    for i, st in ((1, "working"), (2, "waiting"), (4, "finished")):
        x = 20 + i * (cw + gap)
        s += [f'<circle cx="{x + cw - 22}" cy="{y0 + 22}" r="5" fill="{c[st]}"/>',
              text(x + cw - 32, y0 + 26, t["st"][st], c, 11.5, st, anchor="end")]
    return svg(W, H, t["aria"], s)


def draw(c):
    W, H = 1000, 560
    s = []
    # left: this machine
    s += panel(20, 20, 246, 316, "Your PC · tmux", c)
    for i, (n, st) in enumerate([("web-app", "working"), ("docs-site", "finished"), ("mobile-app", "waiting")]):
        s += agent(36, 52 + i * 74, n, st, c)
    s += more(36, 278, "… ×N more", c)
    # right: GPU server over SSH
    s += panel(734, 20, 246, 316, "GPU server A · SSH", c)
    for i, (n, st) in enumerate([("training", "working"), ("data-pipeline", "working"), ("tuning", "finished")]):
        s += agent(750, 52 + i * 74, n, st, c)
    s += more(750, 278, "… ×N more", c)
    # bottom: another server, inside docker
    s += panel(150, 420, 700, 120, "GPU server B · docker", c)
    for i, (n, st) in enumerate([("evaluation", "waiting"), ("paper-figures", "finished")]):
        s += agent(166 + i * 228, 462, n, st, c)
    s += more(622, 477, "… ×N more", c)
    # links from the dispatch
    s += link(266, 200, 360, 200, "tmux", 313, 190, c)
    s += link(640, 200, 734, 200, "SSH", 687, 190, c)
    s += link(500, 290, 500, 420, "SSH + docker exec", 510, 362, c, anchor="start")
    s += link(500, 60, 500, 110, "", 0, 0, c)
    # you
    s += [f'<rect x="455" y="24" width="90" height="36" rx="18" fill="{c["card"]}" stroke="{c["line"]}"/>',
          f'<text x="500" y="47" font-size="14" font-weight="600" text-anchor="middle" fill="{c["ink"]}" style="{FONT}">You</text>']
    # the dispatch, biggest and in the middle
    s += [f'<rect x="360" y="110" width="280" height="180" rx="18" fill="{ACCENT}" stroke="{ACCENT_EDGE}" stroke-width="3"/>',
          f'<text x="500" y="168" font-size="34" font-weight="800" text-anchor="middle" fill="#ffffff" style="{FONT}">dispatch</text>',
          f'<text x="500" y="198" font-size="15" text-anchor="middle" fill="#ffffff" style="{FONT}">one Claude Code</text>',
          f'<text x="500" y="218" font-size="15" text-anchor="middle" fill="#ffffff" style="{FONT}">conversation + live board</text>',
          f'<text x="500" y="256" font-size="13" text-anchor="middle" fill="#ffffff" opacity=".9" style="{FONT}">watch · hand out work · answer prompts</text>']
    # legend, bottom left and right of the docker panel
    for i, st in enumerate(("working", "waiting", "finished")):
        s += [f'<circle cx="{30}" cy="{450 + i * 24}" r="5" fill="{c[st]}"/>',
              f'<text x="{42}" y="{454 + i * 24}" font-size="12.5" fill="{c["soft"]}" style="{FONT}">{st}</text>']
    s += [f'<text x="980" y="{450 + k * 20}" font-size="12.5" text-anchor="end" fill="{c["soft"]}" style="{FONT}">{t}</text>'
          for k, t in enumerate(["one card =", "one Claude Code", "conversation"])]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" '
            f'aria-label="One dispatch conversation in the middle controls many Claude Code conversations on your PC, a GPU server over SSH, and a docker container on another server">\n'
            + "\n".join(s) + "\n</svg>\n")


if __name__ == "__main__":
    d = sys.argv[1]
    for name, c in THEMES.items():
        open(os.path.join(d, f"main-{name}.svg"), "w").write(draw(c))
        for lang, suffix in (("en", ""), ("ko", "-ko")):
            open(os.path.join(d, f"hub{suffix}-{name}.svg"), "w", encoding="utf-8").write(draw_hub(c, HUB_TEXT[lang]))
            open(os.path.join(d, f"flow{suffix}-{name}.svg"), "w", encoding="utf-8").write(draw_flow(c, FLOW_TEXT[lang]))
