"""Render tmux pane captures (`tmux capture-pane -e -p`) to PNG, and PNG frames to a GIF, for the README.

  python3 render.py png  <capture.ansi> <out.png> [--redact <file of FROM=TO lines>]
  python3 render.py gif  <out.gif> <frame.png> ... [--ms 900]

Redaction runs on the raw capture before rendering, then the plain text is checked again and the run fails if a
redacted string survived (split by a colour code, say). Needs Google Chrome (headless) and Pillow.
"""
import html, os, re, subprocess, sys, tempfile

CHROME = os.environ.get("CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
BG, FG = (30, 31, 34), "#d8d9dc"
BASE = ["#1e1f22", "#e06c75", "#98c379", "#e5c07b", "#61afef", "#c678dd", "#56b6c2", "#d8d9dc",
        "#5c6370", "#ef8a91", "#b5e08f", "#f0d090", "#8cc4f8", "#d9a0ea", "#7fd3dc", "#ffffff"]


def xterm(n):
    if n < 16:
        return BASE[n]
    if n < 232:
        n -= 16
        v = [0, 95, 135, 175, 215, 255]
        return "#%02x%02x%02x" % (v[n // 36], v[n // 6 % 6], v[n % 6])
    g = 8 + (n - 232) * 10
    return "#%02x%02x%02x" % (g, g, g)


def to_html(ansi):
    out, st = [], {}
    pos = 0
    for m in re.finditer(r"\x1b\[([0-9;]*)m", ansi):
        out.append(span(ansi[pos:m.start()], st))
        pos = m.end()
        codes = [int(c) if c else 0 for c in m.group(1).split(";")]
        i = 0
        while i < len(codes):
            c = codes[i]
            if c == 0: st = {}
            elif c == 1: st["b"] = 1
            elif c == 2: st["dim"] = 1
            elif c == 3: st["i"] = 1
            elif c == 4: st["u"] = 1
            elif c == 7: st["inv"] = 1
            elif c == 22: st.pop("b", None); st.pop("dim", None)
            elif c == 23: st.pop("i", None)
            elif c == 24: st.pop("u", None)
            elif c == 27: st.pop("inv", None)
            elif 30 <= c <= 37: st["fg"] = BASE[c - 30]
            elif 90 <= c <= 97: st["fg"] = BASE[c - 82]
            elif c == 39: st.pop("fg", None)
            elif 40 <= c <= 47: st["bg"] = BASE[c - 40]
            elif 100 <= c <= 107: st["bg"] = BASE[c - 92]
            elif c == 49: st.pop("bg", None)
            elif c in (38, 48) and i + 1 < len(codes):
                key = "fg" if c == 38 else "bg"
                if codes[i + 1] == 5 and i + 2 < len(codes):
                    st[key] = xterm(codes[i + 2]); i += 2
                elif codes[i + 1] == 2 and i + 4 < len(codes):
                    st[key] = "#%02x%02x%02x" % tuple(codes[i + 2:i + 5]); i += 4
            i += 1
    out.append(span(ansi[pos:], st))
    return "".join(out)


def span(text, st):
    if not text:
        return ""
    text = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", text)
    fg, bg = st.get("fg"), st.get("bg")
    if st.get("inv"):
        fg, bg = bg or "#1e1f22", fg or FG
    css = [f"color:{fg}" if fg else "", f"background:{bg}" if bg else "", "font-weight:700" if st.get("b") else "",
           "opacity:.6" if st.get("dim") else "", "font-style:italic" if st.get("i") else "",
           "text-decoration:underline" if st.get("u") else ""]
    css = ";".join(c for c in css if c)
    # symbols and blocks come from fallback fonts of another width: pin each to one cell so columns line up
    t = "".join(f'<i class="c">{html.escape(ch)}</i>' if ord(ch) >= 0x2190 else html.escape(ch) for ch in text)
    return f'<span style="{css}">{t}</span>' if css else t


def keep_width(line, redact):
    """Replace, then pad with the cells it lost at the next run of two spaces, so columns to the right stay put."""
    for a, b in redact:
        while a in line:
            i = line.index(a)
            line = line[:i] + b + line[i + len(a):]
            gap = len(a) - len(b)
            j = line.find("  ", i + len(b))
            if gap > 0 and j >= 0:
                line = line[:j] + " " * gap + line[j:]
    return line


def png(src, dst, redact):
    ansi = open(src, encoding="utf-8", errors="replace").read()
    ansi = re.sub(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)", "", ansi)  # OSC 8 hyperlinks and titles
    lines = [keep_width(l, redact) for l in ansi.split("\n")]
    ansi = "\n".join(lines)
    plain = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", ansi)
    left = [a for a, _ in redact if a in plain]
    if left:
        sys.exit(f"redaction failed in {src}: {left}")
    lines = ansi.rstrip("\n").split("\n")
    page = ('<!doctype html><meta charset="utf-8"><style>body{margin:0;background:rgb%s}'
            'pre{margin:0;padding:18px 22px;color:%s;font:13px/17px Menlo,"SF Mono",monospace;white-space:pre}'
            'pre div{height:17px}span{display:inline-block;height:17px;vertical-align:top}'
            'i.c{font-style:normal;display:inline-block;width:1ch;overflow:visible;text-align:center}</style><pre>%s</pre>'
            % (str(BG), FG, "".join("<div>%s</div>" % (to_html(l) or " ") for l in lines)))
    with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8") as f:
        f.write(page)
    width = 44 + 8 * max(len(l) for l in plain.split("\n"))
    height = 36 + 17 * len(lines) + 40
    subprocess.run([CHROME, "--headless=new", "--hide-scrollbars", "--force-device-scale-factor=2",
                    f"--window-size={min(width, 2400)},{height}", f"--screenshot={os.path.abspath(dst)}", "file://" + f.name],
                   check=True, capture_output=True)
    os.unlink(f.name)
    from PIL import Image, ImageChops
    im = Image.open(dst).convert("RGB")
    box = ImageChops.difference(im, Image.new("RGB", im.size, BG)).getbbox()
    if box:
        m = 36
        im.crop((max(0, box[0] - m), max(0, box[1] - m), min(im.width, box[2] + m), min(im.height, box[3] + m))).save(dst)


def gif(dst, frames, ms):
    from PIL import Image
    ims = [Image.open(f).convert("RGB") for f in frames]
    w, h = max(i.width for i in ims), max(i.height for i in ims)
    canvas = []
    for i in ims:
        c = Image.new("RGB", (w, h), BG)
        c.paste(i, (0, 0))
        canvas.append(c.resize((1200, h * 1200 // w), Image.LANCZOS).quantize(colors=128))  # README width
    canvas[0].save(dst, save_all=True, append_images=canvas[1:], duration=ms, loop=0, optimize=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    red = []
    if "--redact" in a:  # a file of FROM=TO lines (kept out of the repository: it holds what must not be shown)
        k = a.index("--redact")
        red = [tuple(x.split("=", 1)) for x in open(a[k + 1], encoding="utf-8").read().splitlines() if "=" in x]
        a = a[:k] + a[k + 2:]
    if a[0] == "png":
        png(a[1], a[2], red)
    elif a[0] == "gif":
        ms = 900
        if "--ms" in a:
            k = a.index("--ms"); ms = int(a[k + 1]); a = a[:k] + a[k + 2:]
        gif(a[1], a[2:], ms)
