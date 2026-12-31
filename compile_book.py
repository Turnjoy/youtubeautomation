"""Compile Awakening chapter Markdown into a designed 6x9 PDF."""
from __future__ import annotations

import json
import hashlib
import re
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import inch
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch as unit
from reportlab.platypus import BaseDocTemplate, Frame, Image, PageTemplate, Paragraph, PageBreak, Spacer
from reportlab.platypus.tableofcontents import TableOfContents
from run import gemini, gemini_json, load_env
from pipeline.lessons import load_active_lessons

ROOT = Path(__file__).resolve().parent
ORDER = [ROOT / "book_chapters" / "00_origin", ROOT / "book_chapters" / "01_episodes"]
CTA = re.compile(r"(?im)^.*(?:subscribe|like this video|comment below|watch next|in the next episode|stay tuned|our next video).*$")


def files():
    return [p for d in ORDER if d.exists() for p in sorted(d.glob("*.md"))]


def clean(md):
    lines = []
    for line in md.splitlines():
        if CTA.match(line.strip()):
            continue
        line = re.sub(r"\[[^\]]*\]\([^)]*\)", lambda m: m.group(0).split("](")[0][1:], line)
        line = escape(line)
        line = re.sub(r"\*\*(.*?)\*\*|__(.*?)__", lambda m: f"<b>{m.group(1) or m.group(2)}</b>", line)
        line = re.sub(r"\*(.*?)\*|_(.*?)_", lambda m: f"<i>{m.group(1) or m.group(2)}</i>", line)
        lines.append(line.strip())
    return "\n".join(lines)


def make_spec():
    prompt = "Return JSON style specification for a literary nonfiction PDF branded Awakening (@Awakening-f1x): serif body, clean display headings, local TTF/OTF fallback, 6x9 trim, sensible margins, line height, running headers/footers, drop caps, section page breaks, and no Awakening on Chapter 1. Keys: trim, body_font, display_font, fallback, margins_inches, line_height, running_header, footer, drop_caps, chapter_page_breaks, chapter_1_has_awakening."
    try:
        spec = gemini_json(prompt, max_tokens=1000)
    except Exception as exc:
        print(f"Typography spec fallback: {exc}")
        spec = {"trim": "6x9", "body_font": "serif", "display_font": "clean sans", "fallback": "ReportLab Times-Roman and Helvetica", "margins_inches": {"inside": 0.82, "outside": 0.65, "top": 0.7, "bottom": 0.72}, "line_height": 15, "running_header": "Awakening • @Awakening-f1x", "footer": "page number", "drop_caps": False, "chapter_page_breaks": True, "chapter_1_has_awakening": False}
    (ROOT / "build").mkdir(exist_ok=True)
    (ROOT / "build" / "style_spec.json").write_text(json.dumps(spec, indent=2) + "\n", encoding="utf-8")
    return spec


def expand_chapter(path, markdown):
    prompt = ("Edit and naturally expand this material into a coherent book chapter. Preserve ideas and evidence; do not invent sources or claims. "
              "Remove YouTube CTAs, cliffhangers, spoken narration cues, and clichés. Use thoughtful book prose and preserve clear section structure. "
              "Chapter 1 combines origin material as one continuous chapter and has no Awakening section. Later topic chapters have exactly five separately titled sections: Religion, Economics, Politics, Debt, Awakening. "
              "Begin the book with a calm statement of belief in God, distinguish living faith/conscience from man-made institutional control, and state ‘we are here to free the mind.’ Return Markdown only.\n\n" + markdown)
    return gemini(prompt, max_tokens=10000, json_mode=False)


def image_manifest(paths):
    entries = []
    seen = set()
    for path in paths:
        candidates = list((ROOT / "output").glob(f"{path.stem}/scene_*.jpg"))
        for image in sorted(candidates):
            digest = image.stat().st_size
            if digest < 1024 or (image.name, digest) in seen:
                continue
            seen.add((image.name, digest))
            entries.append({"chapter": path.stem, "image": str(image.relative_to(ROOT)), "placement": "after chapter opening", "caption": "A symbolic scene from the Awakening documentary."})
    data = {"plates": entries, "missing_art_chapters": [p.stem for p in paths if not any(e["chapter"] == p.stem for e in entries)]}
    try:
        audited = gemini_json("Audit these local rendered image plate records for duplicate, off-tone, or missing art. Keep approved paths unchanged. Return JSON only with keys plates and missing_art_chapters. Records: " + json.dumps(data), max_tokens=1600)
        if isinstance(audited.get("plates"), list) and isinstance(audited.get("missing_art_chapters"), list):
            data = audited
    except Exception as exc:
        print(f"Image audit fallback: {exc}")
    (ROOT / "build" / "image_manifest.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data


class BookDoc(BaseDocTemplate):
    def __init__(self, path, **kw):
        super().__init__(str(path), **kw)
        frame = Frame(self.leftMargin, self.bottomMargin, self.width, self.height, id="normal")
        self.addPageTemplates([PageTemplate(id="book", frames=frame, onPage=self.decorate)])
    def decorate(self, canvas, doc):
        canvas.saveState()
        if doc.page > 1:
            canvas.setFont("Helvetica", 8)
            canvas.setFillColor(colors.HexColor("#6c6256"))
            canvas.drawString(doc.leftMargin, doc.pagesize[1] - 0.42 * unit, "AWAKENING  •  @Awakening-f1x")
            canvas.drawRightString(doc.pagesize[0] - doc.rightMargin, 0.4 * unit, str(doc.page))
        canvas.restoreState()
    def afterFlowable(self, flowable):
        if isinstance(flowable, Paragraph) and flowable.style.name in ("Chapter", "Section"):
            text = flowable.getPlainText()
            level = 0 if flowable.style.name == "Chapter" else 1
            key = f"h{self.page}_{abs(hash(text))}"
            self.canv.bookmarkPage(key)
            self.notify("TOCEntry", (level, text, self.page, key))


def _main():
    load_env()
    from pipeline.relay_state import load_state, run_role, save_state, start_topic
    topic = "Awakening companion book"
    relay = load_state()
    start_topic(relay, topic, "book")
    paths = files()
    if not paths:
        raise SystemExit("No chapter Markdown found under book_chapters/")
    fingerprint = hashlib.sha256()
    for source in paths:
        fingerprint.update(source.relative_to(ROOT).as_posix().encode("utf-8"))
        fingerprint.update(source.read_bytes())
    fingerprint_value = fingerprint.hexdigest()
    inputs_changed = relay.get("book_input_fingerprint") != fingerprint_value
    if inputs_changed:
        relay["completed_roles"] = []
        relay["failed_role"] = ""
        relay["last_error"] = ""
        relay["book_input_fingerprint"] = fingerprint_value
        relay["package_status"] = "running"
        save_state(relay)
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    spec_path = build / "style_spec.json"
    if "Book Typography Designer" in relay["completed_roles"] and spec_path.is_file():
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    else:
        if "Book Typography Designer" in relay["completed_roles"]:
            relay["completed_roles"].remove("Book Typography Designer")
        spec = run_role(relay, "Book Typography Designer", "book", topic, make_spec)
    sections = []
    origin_paths = [p for p in paths if p.parent.name == "00_origin"]
    episode_paths = [p for p in paths if p.parent.name != "00_origin"]
    expanded_path = build / "expanded_chapters.json"
    if "Book Chapter Expander" in relay["completed_roles"] and expanded_path.is_file():
        expanded = json.loads(expanded_path.read_text(encoding="utf-8"))
    else:
        if "Book Chapter Expander" in relay["completed_roles"]:
            relay["completed_roles"].remove("Book Chapter Expander")
        def expand_all():
            results = {}
            if origin_paths:
                output = build / "expanded_chapter_1.md"
                if output.is_file() and not inputs_changed:
                    origin = output.read_text(encoding="utf-8")
                else:
                    combined = []
                    for i, path in enumerate(origin_paths):
                        raw = clean(path.read_text(encoding="utf-8"))
                        headings = re.findall(r"(?m)^##\s+(.+)$", raw)
                        if any("awakening" in h.casefold() for h in headings):
                            raise SystemExit(f"Origin chapter must not have an Awakening section: {path.name}")
                        combined.append(raw if i == 0 else re.sub(r"(?m)^# .+$", "", raw, count=1).strip())
                    origin = expand_chapter(origin_paths[0], "\n\n".join(combined))
                    output.write_text(origin.strip() + "\n", encoding="utf-8")
                results["origin"] = origin
            for path in episode_paths:
                output = build / f"expanded_{path.stem}.md"
                if output.is_file() and not inputs_changed:
                    value = output.read_text(encoding="utf-8")
                else:
                    value = expand_chapter(path, clean(path.read_text(encoding="utf-8")))
                    output.write_text(value.strip() + "\n", encoding="utf-8")
                results[f"episode:{path.stem}"] = value
            expanded_path.write_text(json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            return results
        expanded = run_role(relay, "Book Chapter Expander", "book", topic, expand_all)
    if origin_paths:
        sections.append((origin_paths[0], clean(expanded["origin"])))
    for path in episode_paths:
        sections.append((path, clean(expanded[f"episode:{path.stem}"])))
    manifest_path = build / "image_manifest.json"
    if "Book Art Auditor" in relay["completed_roles"] and manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    else:
        if "Book Art Auditor" in relay["completed_roles"]:
            relay["completed_roles"].remove("Book Art Auditor")
        manifest = run_role(relay, "Book Art Auditor", "book", topic, image_manifest, paths)
    plates = {}
    for entry in manifest["plates"]:
        plates.setdefault(entry["chapter"], []).append(entry)
    try:
        trim_w, trim_h = [float(v) for v in spec["trim"].lower().split("x", 1)]
        margins = spec["margins_inches"]
        left, right = float(margins["inside"]), float(margins["outside"])
        top, bottom = float(margins["top"]), float(margins["bottom"])
        leading = float(spec["line_height"])
    except (KeyError, TypeError, ValueError):
        trim_w, trim_h, left, right, top, bottom, leading = 6, 9, 0.82, 0.65, 0.7, 0.72, 15
    width, height = trim_w * unit, trim_h * unit
    layout_path = build / "layout_settings.json"
    if "Book Layout Designer" in relay["completed_roles"] and layout_path.is_file():
        settings = json.loads(layout_path.read_text(encoding="utf-8"))
    else:
        if "Book Layout Designer" in relay["completed_roles"]:
            relay["completed_roles"].remove("Book Layout Designer")
        settings = run_role(relay, "Book Layout Designer", "book", topic,
                            lambda: {"pagesize": [width, height], "margins": [left, right, top, bottom]})
        layout_path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    doc = BookDoc(build / "Awakening_Volume_1.pdf", pagesize=tuple(settings["pagesize"]),
                  leftMargin=settings["margins"][0] * unit, rightMargin=settings["margins"][1] * unit,
                  topMargin=settings["margins"][2] * unit, bottomMargin=settings["margins"][3] * unit,
                  title="Awakening: Volume 1", author="Awakening (@Awakening-f1x)")
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="Chapter", parent=styles["Heading1"], fontName="Helvetica-Bold", fontSize=24, leading=29, textColor=colors.HexColor("#3e2b19"), spaceAfter=20, alignment=TA_LEFT, keepWithNext=True))
    styles.add(ParagraphStyle(name="Section", parent=styles["Heading2"], fontName="Helvetica-Bold", fontSize=15, leading=19, textColor=colors.HexColor("#805522"), spaceBefore=18, spaceAfter=9, keepWithNext=True))
    styles.add(ParagraphStyle(name="BookBody", parent=styles["BodyText"], fontName="Times-Roman", fontSize=10.5, leading=leading, alignment=TA_JUSTIFY, spaceAfter=8, firstLineIndent=14, allowWidows=0, allowOrphans=0))
    story = [Paragraph("AWAKENING", ParagraphStyle("Cover", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=29, textColor=colors.HexColor("#6f491d"), alignment=TA_CENTER, spaceAfter=20)), Paragraph("Volume 1", ParagraphStyle("Sub", parent=styles["Normal"], alignment=TA_CENTER, fontName="Times-Italic", fontSize=16)), Spacer(1, 16), Paragraph("A treatise on freedom, institutions, and the human mind", ParagraphStyle("Deck", parent=styles["Normal"], alignment=TA_CENTER, fontName="Times-Roman", fontSize=12)), Spacer(1, 8), Paragraph("@Awakening-f1x", ParagraphStyle("Brand", parent=styles["Normal"], alignment=TA_CENTER, fontName="Helvetica", fontSize=9)), PageBreak(), Paragraph("Contents", styles["Chapter"])]
    toc = TableOfContents()
    toc.levelStyles = [ParagraphStyle(name="TOC0", fontName="Helvetica-Bold", fontSize=10, leading=16, leftIndent=0), ParagraphStyle(name="TOC1", fontName="Times-Roman", fontSize=9, leading=13, leftIndent=18)]
    story += [toc, PageBreak()]
    chapter_count = 0
    for path, raw in sections:
        if chapter_count:
            story.append(PageBreak())
        chapter_count += 1
        if path.parent.name == "00_origin":
            related = [p for p in paths if p.parent.name == "00_origin"]
        else:
            related = [path]
        chapter_plates = [plate for source in related for plate in plates.get(source.stem, [])[:1]]
        lines = raw.splitlines()
        first = True
        paragraph = []
        for line in lines:
            line = line.strip()
            if not line:
                if paragraph:
                    story.append(Paragraph(" ".join(paragraph), styles["BookBody"]))
                    paragraph = []
                continue
            if line.startswith("# "):
                if paragraph:
                    story.append(Paragraph(" ".join(paragraph), styles["BookBody"]))
                    paragraph = []
                story.append(Paragraph(line[2:], styles["Chapter"])); first = False
                for plate in chapter_plates:
                    story.append(Image(str(ROOT / plate["image"]), width=4.6 * unit, height=2.6 * unit, hAlign="CENTER"))
                    story.append(Paragraph(plate["caption"], ParagraphStyle("Caption", parent=styles["Normal"], fontName="Times-Italic", fontSize=8, alignment=TA_CENTER, spaceAfter=10)))
                chapter_plates = []
            elif line.startswith("## "):
                if paragraph:
                    story.append(Paragraph(" ".join(paragraph), styles["BookBody"])); paragraph = []
                story.append(Paragraph(line[3:], styles["Section"]))
            elif line.startswith("### "):
                if paragraph:
                    story.append(Paragraph(" ".join(paragraph), styles["BookBody"])); paragraph = []
                story.append(Paragraph(line[4:], styles["Heading3"]))
            elif line.startswith("- "):
                if paragraph:
                    story.append(Paragraph(" ".join(paragraph), styles["BookBody"])); paragraph = []
                story.append(Paragraph("• " + line[2:], styles["BookBody"]))
            else:
                paragraph.append(line)
        if paragraph:
            story.append(Paragraph(" ".join(paragraph), styles["BookBody"]))
    pdf_path = build / "Awakening_Volume_1.pdf"
    if "Book PDF Compiler" in relay["completed_roles"] and pdf_path.is_file():
        print(f"Book PDF already compiled at {pdf_path}")
    else:
        if "Book PDF Compiler" in relay["completed_roles"]:
            relay["completed_roles"].remove("Book PDF Compiler")
        run_role(relay, "Book PDF Compiler", "book", topic, doc.multiBuild, story)
    print(f"Compiled {doc.page} pages to {build / 'Awakening_Volume_1.pdf'}")
    if not 100 <= doc.page <= 130:
        print("Note: volume currently falls outside the 100–130 page target; add developed chapter material over the planned 3–6 week schedule.")
    relay["package_status"] = "ready"
    relay["current_role"] = ""
    save_state(relay)


def main():
    load_env()
    load_active_lessons()
    from pipeline.relay_state import RelayRoleFailed
    try:
        _main()
    except RelayRoleFailed as error:
        print(str(error))
        print("The book relay checkpoint is saved for the next run.")


if __name__ == "__main__":
    main()
