"""Slides from the onboarding story (docs/demo/onboarding-story.yaml), in the look of docs/demo/deck.pptx.
  python -m scripts.demo.story_deck --new OUT.pptx
  python -m scripts.demo.story_deck --into DECK.pptx --after "<slide title>" [--replace "<title>" ...] [--out OUT.pptx]
Pictures are .local/demo/shots/<id>.png; a missing one is a grey box with the shot id."""
import argparse
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.util import Inches

from scripts.demo import story
from scripts.demo.deck import ACCENT, BG, FONT_NAME, H, MARGIN, MUTED, ROOT, TEXT, TITLE_PT, W, add_text, rgb, text_layout

SHOTS = ROOT / ".local" / "demo" / "shots"
BASE = ROOT / "docs" / "demo" / "deck.pptx"
FULL_W = W - 2 * MARGIN
TOP = 1.5
CAPTION_H = 0.95
GAP = 0.4
PLACEHOLDER = "585b70"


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


def add_story(prs):
    """Append the story's slides; returns how many."""
    count = 0
    for chapter in story.load():
        slide = new_slide(prs, chapter["title"], 48, (MARGIN, 2.2, FULL_W, 1.2), None)
        textbox(slide, (MARGIN, 3.6, FULL_W, 1.0), [chapter["who"]], 28, False, MUTED, f"who '{chapter['title']}'")
        count += 1
        for item in chapter["slides"]:
            slide = new_slide(prs, item["title"], TITLE_PT, (MARGIN, 0.35, FULL_W, 1.0), item["say"])
            shots = item["shots"]
            avail_h = H - TOP - 0.2 - CAPTION_H
            if len(shots) == 1:
                add_shot(slide, shots[0], MARGIN, TOP, FULL_W, avail_h, 24)
            else:
                cw = (FULL_W - GAP) / 2
                for i, shot in enumerate(shots):
                    add_shot(slide, shot, MARGIN + i * (cw + GAP), TOP, cw, avail_h, 20)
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
    parser.add_argument("--new", metavar="OUT.pptx")
    parser.add_argument("--into", metavar="DECK.pptx")
    parser.add_argument("--after")
    parser.add_argument("--replace", action="append", default=[])
    parser.add_argument("--out")
    args = parser.parse_args()
    if bool(args.new) == bool(args.into):
        raise SystemExit("give exactly one of --new or --into")
    if args.new:
        prs = Presentation(BASE)
        for sld_id in list(prs.slides._sldIdLst):
            delete(prs, sld_id)
        out = args.new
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
    prs.save(out)
    print(f"{count} story slides, {len(prs.slides._sldIdLst)} in {out}")


if __name__ == "__main__":
    main()
