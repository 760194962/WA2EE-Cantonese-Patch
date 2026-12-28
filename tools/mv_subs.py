"""Burn the Cantonese subtitle lines into the game's movies (IC\\mv*.pak are plain WMV files).
   python tools/mv_subs.py mv01 [--install]
For each movie: the subtitle cues of the given styles inside the movie's span of the subtitle video, shifted by the
movie's start time there (found once by matching frames, see MOVIES), written as an .ass at 1280x720 and burnt in
with ffmpeg/libass. The Japanese in the picture stays; the Cantonese goes at the bottom centre.
Lines the subtitles build up piece by piece ({\\an1} + the same start, e.g. 噉究竟，/ 噉究竟，係咩原因，...) grow
rightwards from one start so the text does not jump; the finished line is centred.
Font: 俊羽圓體 ExtraLight (what the subtitle style asks for); characters it lacks come from 源泉圓體 L.
Output: output/mv/IC/<name>.pak (HD x0 and SD x1); --install copies them into the game (originals in backup_original/ic)."""
import os, sys, re, shutil, subprocess, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths
from PIL import ImageFont

# movie id -> (subtitle file, styles, movie start in the subtitle video (s), files)
MOVIES = {
    "mv01": ("White Album 2 (ic) - 01.ass", ("Prologue",), 20.767, ("mv010.pak", "mv011.pak")),
}
# --font: yupearl = 俊羽圓體 ExtraLight (the subtitle style) with 源泉圓體 L for the characters it lacks;
#         L / R / M = 源泉圓體 TC in that weight for everything (it has every character, no fallback needed)
FONTS = {
    "yupearl": (os.path.join(paths.FONT_DIR, "YuPearl-1.011", "tw", "YuPearl-ExtraLight.ttf"), "俊羽圓體ExtraLight",
                os.path.join(paths.FONT_DIR, "GenSenRounded2TC-L.otf"), "GenSenRounded2 TC L"),
    **{w: (os.path.join(paths.FONT_DIR, "GenSenRounded2TC-%s.otf" % w), "GenSenRounded2 TC %s" % w, None, None) for w in "LRM"},
}
FONT, FONT_NAME, FALLBACK, FALLBACK_NAME = FONTS["yupearl"]
FONTS_DIR = os.path.join(paths.WORK, "mv_fonts")          # libass reads one folder: the fonts are copied there
W, H, SIZE, MARGIN_V = 1280, 720, 40, 28                   # layout in the 1280x720 frame (SD gets the same layout, scaled)
BS = "\\"

def sec(t):
    h, m, s = t.split(":"); return int(h) * 3600 + int(m) * 60 + float(s)

def ts(x):
    x = max(0.0, x); h = int(x // 3600); m = int(x % 3600 // 60); s = x % 60
    return "%d:%02d:%05.2f" % (h, m, s)

def cmap(path):
    from fontTools.ttLib import TTFont
    return set(TTFont(path).getBestCmap())

def with_fallback(text, have):
    """wrap runs of characters the main font lacks in {\\fn<fallback>} ... {\\fn}"""
    out = ""; fb = False
    for ch in text:
        need = FALLBACK is not None and ord(ch) > 0x2000 and ord(ch) not in have
        if need != fb:
            out += "{" + BS + "fn" + FALLBACK_NAME + "}" if need else "{" + BS + "fn}"
            fb = need
        out += ch
    return out + ("{" + BS + "fn}" if fb else "")

def cues(ass, styles, start, length):
    out = []
    for l in open(os.path.join(paths.ASS_DIR, ass), encoding="utf-8-sig"):
        if not l.startswith("Dialogue:"): continue
        p = l.rstrip("\r\n").split(",", 9)
        if p[3] not in styles: continue
        a, b = sec(p[1]) - start, sec(p[2]) - start
        if b <= 0 or a >= length: continue
        raw = p[9]
        grow = (BS + "an1") in raw
        text = re.sub(r"\{[^}]*\}", "", raw)
        if grow: text = text.lstrip(" 　")          # the leading spaces only positioned the line in the subtitle video
        out.append(dict(a=a, b=min(b, length), text=text, grow=grow))
    return out

def write_ass(cs, path):
    f = ImageFont.truetype(FONT, SIZE); have = cmap(FONT)
    lines = ["[Script Info]", "ScriptType: v4.00+", "PlayResX: %d" % W, "PlayResY: %d" % H, "WrapStyle: 2",
             "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
             "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
             "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
             "Style: Yue,%s,%d,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2,1,2,10,10,%d,1" % (FONT_NAME, SIZE, MARGIN_V),
             "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    def ev(c, prefix=""):
        lines.append("Dialogue: 0,%s,%s,Yue,,0,0,0,,%s%s" % (ts(c["a"]), ts(c["b"]), prefix, with_fallback(c["text"], have)))
    i = 0
    while i < len(cs):
        c = cs[i]
        if c["grow"]:
            j = i
            while j + 1 < len(cs) and cs[j + 1]["grow"] and cs[j + 1]["text"].startswith(cs[j]["text"]): j += 1
            x0 = int(round((W - f.getlength(cs[j]["text"])) / 2))          # centre the finished line
            for k in range(i, j + 1): ev(cs[k], "{%san1%spos(%d,%d)}" % (BS, BS, x0, H - MARGIN_V))
            i = j + 1; continue
        ev(c); i += 1
    open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")

def esc(p):
    return p.replace("\\", "/").replace(":", "\\:")

def burn(src, ass, dst):
    """WMV in, WMV (wmv2 video, the original audio) out; libass draws the subtitles at the video's own size"""
    os.makedirs(FONTS_DIR, exist_ok=True)
    for fp in (FONT, FALLBACK):
        if fp is None: continue
        d = os.path.join(FONTS_DIR, os.path.basename(fp))
        if not os.path.exists(d): shutil.copyfile(fp, d)
    vf = "subtitles=filename='%s':fontsdir='%s':original_size=%dx%d" % (esc(ass), esc(FONTS_DIR), W, H)
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", src, "-vf", vf, "-c:v", "wmv2", "-q:v", "2",
           "-fps_mode", "passthrough", "-c:a", "copy", "-f", "asf", dst]
    subprocess.run(cmd, check=True)

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("movie"); ap.add_argument("--install", action="store_true")
    ap.add_argument("--font", default="yupearl", choices=sorted(FONTS))
    a = ap.parse_args()
    FONT, FONT_NAME, FALLBACK, FALLBACK_NAME = FONTS[a.font]
    ass_name, styles, start, files = MOVIES[a.movie]
    bk = os.path.join(paths.BACKUP, "ic"); os.makedirs(bk, exist_ok=True)
    for n in files:                                        # keep the originals once, before anything is overwritten
        if not os.path.exists(os.path.join(bk, n)): shutil.copyfile(os.path.join(paths.GAME, "IC", n), os.path.join(bk, n))
    src0 = os.path.join(bk, files[0])
    length = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", src0],
                                  capture_output=True, text=True).stdout)
    cs = cues(ass_name, styles, start, length)
    out = os.path.join(paths.OUTPUT, "mv" if a.font == "yupearl" else "mv_" + a.font, "IC"); os.makedirs(out, exist_ok=True)
    ass = os.path.join(paths.WORK, "%s_yue_%s.ass" % (a.movie, a.font)); write_ass(cs, ass)
    print("%s: %d lines" % (a.movie, len(cs)))
    for n in files:
        burn(os.path.join(bk, n), ass, os.path.join(out, n))
        print("  %s -> %s (%d bytes)" % (n, os.path.join(out, n), os.path.getsize(os.path.join(out, n))))
        if a.install:
            shutil.copyfile(os.path.join(out, n), os.path.join(paths.GAME, "IC", n)); print("  installed", n)
