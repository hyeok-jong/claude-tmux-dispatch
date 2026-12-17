"""Draw the README's "one Main, many conversations" picture as two SVGs (light and dark).

  python3 make_main_svg.py <out dir>      -> main-light.svg, main-dark.svg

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


def agent(x, y, name, state, c):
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
        out.append(f'<text x="{x + 95}" y="{y + 48}" font-size="12.5" fill="{col}" style="{FONT}">{state}</text>')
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
    # links from Main
    s += link(266, 200, 360, 200, "tmux", 313, 190, c)
    s += link(640, 200, 734, 200, "SSH", 687, 190, c)
    s += link(500, 290, 500, 420, "SSH + docker exec", 510, 362, c, anchor="start")
    s += link(500, 60, 500, 110, "", 0, 0, c)
    # you
    s += [f'<rect x="455" y="24" width="90" height="36" rx="18" fill="{c["card"]}" stroke="{c["line"]}"/>',
          f'<text x="500" y="47" font-size="14" font-weight="600" text-anchor="middle" fill="{c["ink"]}" style="{FONT}">You</text>']
    # Main, biggest and in the middle
    s += [f'<rect x="360" y="110" width="280" height="180" rx="18" fill="{ACCENT}" stroke="{ACCENT_EDGE}" stroke-width="3"/>',
          f'<text x="500" y="168" font-size="34" font-weight="800" text-anchor="middle" fill="#ffffff" style="{FONT}">Main</text>',
          f'<text x="500" y="198" font-size="15" text-anchor="middle" fill="#ffffff" style="{FONT}">the dispatch: one Claude Code</text>',
          f'<text x="500" y="218" font-size="15" text-anchor="middle" fill="#ffffff" style="{FONT}">conversation + live board</text>',
          f'<text x="500" y="256" font-size="13" text-anchor="middle" fill="#ffffff" opacity=".9" style="{FONT}">watch · hand out work · answer prompts</text>']
    # legend, bottom left and right of the docker panel
    for i, st in enumerate(("working", "waiting", "finished")):
        s += [f'<circle cx="{30}" cy="{450 + i * 24}" r="5" fill="{c[st]}"/>',
              f'<text x="{42}" y="{454 + i * 24}" font-size="12.5" fill="{c["soft"]}" style="{FONT}">{st}</text>']
    s += [f'<text x="980" y="{450 + k * 20}" font-size="12.5" text-anchor="end" fill="{c["soft"]}" style="{FONT}">{t}</text>'
          for k, t in enumerate(["one card =", "one Claude Code", "conversation"])]
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" '
            f'aria-label="One Main conversation in the middle controls many Claude Code conversations on your PC, a GPU server over SSH, and a docker container on another server">\n'
            + "\n".join(s) + "\n</svg>\n")


if __name__ == "__main__":
    d = sys.argv[1]
    for name, c in THEMES.items():
        open(os.path.join(d, f"main-{name}.svg"), "w").write(draw(c))
