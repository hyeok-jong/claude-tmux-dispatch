"""Cut a tmux capture (`capture-pane -e -p`) to a column range and a line range, keeping its colours.

  python3 crop_ansi.py <in.ansi> <out.ansi> <first col> [<last col>] [--lines A:B]

Columns count from 0 in visible cells (escape codes take none). Used to keep only the board pane of a screen.
"""
import re, sys, unicodedata

ESC = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def crop(line, a, b):
    out, col, i = [], 0, 0
    while i < len(line):
        m = ESC.match(line, i)
        if m:
            out.append(m.group()); i = m.end(); continue
        ch = line[i]
        w = 2 if unicodedata.east_asian_width(ch) in "WF" else 1
        if a <= col and (b is None or col + w <= b):
            out.append(ch)
        col += w; i += 1
    return "".join(out) + "\x1b[0m"


args = sys.argv[1:]
lines = None
if "--lines" in args:
    k = args.index("--lines"); lines = args[k + 1]; args = args[:k] + args[k + 2:]
src, dst, a = args[0], args[1], int(args[2])
b = int(args[3]) if len(args) > 3 else None
rows = open(src, encoding="utf-8").read().split("\n")
if lines:
    s, e = (int(x) if x else None for x in lines.split(":"))
    rows = rows[s:e]
open(dst, "w", encoding="utf-8").write("\n".join(crop(r, a, b) for r in rows))
assert crop("\x1b[31mab\x1b[0mcd", 1, 3) == "\x1b[31mb\x1b[0mc\x1b[0m"
