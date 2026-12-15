"""The demo deck: one screenshot per slide, with a title and a caption, from the onboarding story
(docs/demo/onboarding-story.yaml), in the look of docs/demo/template.pptx.
  python -m scripts.demo.deck [--out OUT.pptx]       (default .local/demo/deck.pptx)
  python -m scripts.demo.deck --into DECK.pptx --after "<slide title>" [--replace "<title>" ...] [--out OUT.pptx]
Pictures are .local/demo/shots/<id>.png (mise run demo-shots); a missing one is a grey box with the shot id."""
import argparse
import datetime
from pathlib import Path

from PIL import Image, ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR
from pptx.util import Inches, Pt

from scripts.demo import story

ROOT = Path(__file__).resolve().parents[2]
HOME = ROOT / ".local" / "demo"
OUT = HOME / "deck.pptx"
FONT_FILE = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"  # wider than the pptx font (Arial), so the fit check is conservative
FONT_BOLD_FILE = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
FONT_NAME = "Arial"

BG = "1e1e2e"
TEXT = "e6e6f0"
ACCENT = "89b4fa"
MUTED = "a6adc8"
W, H = 13.333, 7.5  # inches
MARGIN = 0.6
TITLE_PT = 40
LINE = 1.25  # line height as a multiple of the font size
PARA_GAP_PT = 10
BOX_INSET = 0.1  # inches, each side

SHOTS = HOME / "shots"
BASE = ROOT / "docs" / "demo" / "template.pptx"
GENERATED_ENV = ROOT / ".generated.env"
FULL_W = W - 2 * MARGIN
TOP = 1.5
CAPTION_H = 0.95
PLACEHOLDER = "585b70"


def font(size_pt, bold=False):
    return ImageFont.truetype(FONT_BOLD_FILE if bold else FONT_FILE, round(size_pt * 100 / 72))  # 100 px per inch


def wrap(text, fnt, width_in):
    """Word-wrap text to width_in inches; returns the lines."""
    max_px = width_in * 100
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if fnt.getlength(trial) <= max_px:
            line = trial
        else:
            lines.append(line)
            line = word
    lines.append(line)
    return lines


def text_layout(paragraphs, size_pt, bold, width_in, height_in, label, bullet=False):
    """Wrap paragraphs, raise if they do not fit the box. Returns the wrapped lines per paragraph."""
    fnt = font(size_pt, bold)
    inner = width_in - 2 * BOX_INSET - (0.4 if bullet else 0)
    wrapped = [wrap(p, fnt, inner) for p in paragraphs]
    lines = sum(len(w) for w in wrapped)
    used = (lines * size_pt * LINE + max(len(wrapped) - 1, 0) * PARA_GAP_PT) / 72 + 2 * BOX_INSET
    if used > height_in:
        raise SystemExit(f"text overflow on '{label}': needs {used:.2f} in, box is {height_in:.2f} in")
    return wrapped


def rgb(hex_):
    return RGBColor.from_string(hex_.upper())


def add_text(shape_tf, paragraphs, size_pt, bold, color, bullet):
    shape_tf.word_wrap = True
    shape_tf.vertical_anchor = MSO_ANCHOR.TOP
    for i, text in enumerate(paragraphs):
        p = shape_tf.paragraphs[0] if i == 0 else shape_tf.add_paragraph()
        p.space_after = Pt(PARA_GAP_PT)
        p.line_spacing = 1.0
        run = p.add_run()
        run.text = ("•  " if bullet else "") + text
        run.font.size = Pt(size_pt)
        run.font.bold = bold
        run.font.name = FONT_NAME
        run.font.color.rgb = rgb(color)


def textbox(slide, box, paragraphs, size_pt, bold, color, label):
    x, y, w, h = box
    text_layout(paragraphs, size_pt, bold, w, h, label)
    tb = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    add_text(tb.text_frame, paragraphs, size_pt, bold, color, False)


def new_slide(prs, title, title_pt, title_box, say):
    slide = prs.slides.add_slide(next(l for l in prs.slide_layouts if l.name == "Blank"))
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = rgb(BG)
    _, y, _, h = title_box
    bar = slide.shapes.add_shape(1, Inches(0.25), Inches(y + 0.1), Inches(0.12), Inches(h - 0.3))
    bar.fill.solid()
    bar.fill.fore_color.rgb = rgb(ACCENT)
    bar.line.fill.background()
    _, _, w, h = title_box
    while True:  # long titles step down from title_pt until they fit the box
        try:
            textbox(slide, title_box, [title], title_pt, True, TEXT, f"title '{title}'")
            break
        except SystemExit:
            title_pt -= 4
            assert title_pt >= 36, f"title too long for 36pt, shorten it in the story: {title}"
    if say:
        slide.notes_slide.notes_text_frame.text = say
    return slide


def add_shot(slide, shot, x, y, w, h, caption_pt):
    """Picture (16:9, as large as fits the w x h box, centred) with its caption under it."""
    pic_w = min(w, h * 16 / 9)
    pic_h = pic_w * 9 / 16
    px = x + (w - pic_w) / 2
    png = SHOTS / f"{shot['id']}.png"
    if png.exists():
        assert Image.open(png).size == (1920, 1080), f"{png} is not 1920x1080"
        slide.shapes.add_picture(str(png), Inches(px), Inches(y), Inches(pic_w), Inches(pic_h))
    else:
        box = slide.shapes.add_shape(1, Inches(px), Inches(y), Inches(pic_w), Inches(pic_h))
        box.fill.solid()
        box.fill.fore_color.rgb = rgb(PLACEHOLDER)
        box.line.fill.background()
        add_text(box.text_frame, [shot["id"]], 20, False, TEXT, False)
    textbox(slide, (x, y + pic_h + 0.05, w, CAPTION_H), [shot["caption"]], caption_pt, False, MUTED, f"caption {shot['id']}")


def chart_version():
    for line in GENERATED_ENV.read_text().splitlines():
        if line.startswith("FN_CHART_VERSION="):
            return line.split("=", 1)[1].strip().strip("'\"")
    raise SystemExit(f"no FN_CHART_VERSION in {GENERATED_ENV}, run mise run build")


def add_story(prs):
    """Append the story's slides; returns how many."""
    count = 0
    for n, chapter in enumerate(story.load()):
        slide = new_slide(prs, chapter["title"], 48, (MARGIN, 2.2, FULL_W, 1.2), None)
        textbox(slide, (MARGIN, 3.6, FULL_W, 1.0), [chapter["who"]], 28, False, MUTED, f"who '{chapter['title']}'")
        if n == 0:
            stamp = f"Chart {chart_version()}, recorded {datetime.date.today().isoformat()}"
            textbox(slide, (MARGIN, 4.7, FULL_W, 0.6), [stamp], 20, False, MUTED, "recorded stamp")
        count += 1
        for item in chapter["slides"]:
            # One slide per shot, each with the story slide's title; its spoken line goes on the first one
            for i, shot in enumerate(item["shots"]):
                slide = new_slide(prs, item["title"], TITLE_PT, (MARGIN, 0.35, FULL_W, 1.0), item["say"] if i == 0 else None)
                add_shot(slide, shot, MARGIN, TOP, FULL_W, H - TOP - 0.2 - CAPTION_H, 24)
                count += 1
    return count


def slide_title(slide):
    return next((s.text_frame.text for s in slide.shapes if s.has_text_frame and s.text_frame.text), "")


def find(prs, title):
    for sld_id in prs.slides._sldIdLst:
        if slide_title(prs.slides.get(int(sld_id.get("id")))) == title:
            return sld_id
    raise SystemExit(f"no slide titled '{title}' in the deck")


def delete(prs, sld_id):
    prs.part.drop_rel(sld_id.rId)
    prs.slides._sldIdLst.remove(sld_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--into", metavar="DECK.pptx")
    parser.add_argument("--after")
    parser.add_argument("--replace", action="append", default=[])
    parser.add_argument("--out")
    args = parser.parse_args()
    if not args.into:
        prs = Presentation(BASE)
        for sld_id in list(prs.slides._sldIdLst):
            delete(prs, sld_id)
        out = args.out or str(OUT)
        count = add_story(prs)
    else:
        if not args.after:
            raise SystemExit("--into needs --after")
        prs = Presentation(args.into)
        anchor = find(prs, args.after)
        replaced = [find(prs, title) for title in args.replace]
        before = len(prs.slides._sldIdLst)
        count = add_story(prs)
        sld_ids = list(prs.slides._sldIdLst)
        for new in reversed(sld_ids[before:]):
            anchor.addnext(new)
        for sld_id in replaced:
            delete(prs, sld_id)
        out = args.out or args.into
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    prs.save(out)
    print(f"{count} slides, {len(prs.slides._sldIdLst)} in {out}")


if __name__ == "__main__":
    main()
