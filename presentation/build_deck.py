"""Build the 12/15 Part II-D presentation deck (python-pptx).

Usage:  <python with python-pptx> presentation/build_deck.py   (rebuild steps: top of working-plan.md)
Output: presentation/DS-Final-PartD-Presentation.pptx
Crops:  regenerated on every build from presentation/assets/source_*.png (see CROPS)
Style contract and source map: presentation/working-plan.md
"""
import copy
from pathlib import Path

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE, PP_PLACEHOLDER
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

from notes_zh import NOTES

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"
OUT = HERE / "DS-Final-PartD-Presentation.pptx"

LATIN = "Times New Roman"
EA = "PMingLiU"

BG = RGBColor(0xF4, 0xF6, 0xF8)
TEXT = RGBColor(0x18, 0x22, 0x2B)
ACCENT = RGBColor(0x25, 0x4F, 0x68)
SECOND = RGBColor(0x58, 0x63, 0x6C)
FILL = RGBColor(0xBC, 0xCB, 0xD4)
BORDER = RGBColor(0x64, 0x7A, 0x88)
TINT = RGBColor(0xE8, 0xF0, 0xF4)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
WARN = RGBColor(0xD5, 0x5E, 0x00)

SLIDE_W, SLIDE_H = Inches(13.333), Inches(7.5)

# Screenshot crops: output file -> (source copy in assets/, pixel box left, top, right, bottom).
# Sources are copies of app/frontend/e2e-real/screenshots/ at commit f16b037 (2026-12-13, new UI wording).
CROPS = {
    "timeline_chart_2013.png": ("source_02-timeline-2013.png", (44, 180, 1236, 746)),    # chart card
    "ai_card_2013.png": ("source_02-timeline-2013.png", (716, 764, 1236, 1090)),         # 轉向解讀 card
    "lineage_map_word2vec.png": ("source_03a-vertical-all-llm.png", (40, 740, 1240, 1530)),  # 脈絡圖 card
}


def make_crops():
    for out, (src, box) in CROPS.items():
        Image.open(ASSETS / src).convert("RGB").crop(box).save(ASSETS / out)


# ---------- low-level helpers ----------

def set_run_font(run, size=20, bold=False, color=TEXT, italic=False):
    f = run.font
    f.size = Pt(size)
    f.bold = bold
    f.italic = italic
    f.color.rgb = color
    f.name = LATIN
    rpr = run._r.get_or_add_rPr()
    latin = rpr.find(qn("a:latin"))
    for old in rpr.findall(qn("a:ea")):
        rpr.remove(old)
    ea = rpr.makeelement(qn("a:ea"), {"typeface": EA})
    latin.addnext(ea)


def fill_tf(tf, paras, size=20, color=TEXT, bold=False, align=PP_ALIGN.LEFT,
            space_after=6, line_spacing=1.1):
    """paras: list of str | list[(text, opts)] ; opts keys: bold,color,size,italic."""
    tf.word_wrap = True
    first = True
    for para in paras:
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.alignment = align
        p.space_after = Pt(space_after)
        p.line_spacing = line_spacing
        runs = [(para, {})] if isinstance(para, str) else para
        for text, opts in runs:
            r = p.add_run()
            r.text = text
            set_run_font(r, size=opts.get("size", size), bold=opts.get("bold", bold),
                         color=opts.get("color", color), italic=opts.get("italic", False))


def tb(slide, x, y, w, h, paras, size=20, color=TEXT, bold=False, align=PP_ALIGN.LEFT,
       anchor=MSO_ANCHOR.TOP, space_after=6, line_spacing=1.1, margin=0.05):
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.vertical_anchor = anchor
    for side in ("left", "right", "top", "bottom"):
        setattr(tf, f"margin_{side}", Inches(margin))
    fill_tf(tf, paras, size, color, bold, align, space_after, line_spacing)
    return box


def rect(slide, x, y, w, h, fill=TINT, border=BORDER, shape=MSO_SHAPE.RECTANGLE,
         paras=None, size=20, color=TEXT, bold=False, align=PP_ALIGN.LEFT,
         anchor=MSO_ANCHOR.MIDDLE, border_w=1.25, margin=0.12, space_after=4):
    s = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    if shape == MSO_SHAPE.ROUNDED_RECTANGLE:
        s.adjustments[0] = 0.08
    s.shadow.inherit = False
    if fill is None:
        s.fill.background()
    else:
        s.fill.solid()
        s.fill.fore_color.rgb = fill
    if border is None:
        s.line.fill.background()
    else:
        s.line.color.rgb = border
        s.line.width = Pt(border_w)
    tf = s.text_frame
    tf.vertical_anchor = anchor
    for side in ("left", "right", "top", "bottom"):
        setattr(tf, f"margin_{side}", Inches(margin))
    if paras:
        fill_tf(tf, paras, size, color, bold, align, space_after)
    return s


def arrow(slide, x, y, w=0.32, h=0.34, color=BORDER):
    a = slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, Inches(x), Inches(y), Inches(w), Inches(h))
    a.shadow.inherit = False
    a.fill.solid()
    a.fill.fore_color.rgb = color
    a.line.fill.background()
    return a


def picture(slide, path, x, y, w=None, h=None, border=BORDER):
    pic = slide.shapes.add_picture(str(path), Inches(x), Inches(y),
                                   Inches(w) if w else None, Inches(h) if h else None)
    pic.line.color.rgb = border
    pic.line.width = Pt(1)
    return pic


def table(slide, x, y, col_w, rows, size=18, header_fill=ACCENT, row_h=0.5,
          first_col_bold=True, fills=(WHITE, TINT)):
    nrows, ncols = len(rows), len(rows[0])
    gs = slide.shapes.add_table(nrows, ncols, Inches(x), Inches(y),
                                Inches(sum(col_w)), Inches(row_h * nrows))
    tbl = gs.table
    # plain look: no banding style flags
    tblPr = tbl._tbl.tblPr
    for attr in ("bandRow", "firstRow"):
        tblPr.set(attr, "0")
    for j, w in enumerate(col_w):
        tbl.columns[j].width = Inches(w)
    for i in range(nrows):
        tbl.rows[i].height = Inches(row_h)
        for j in range(ncols):
            cell = tbl.cell(i, j)
            cell.margin_left = cell.margin_right = Inches(0.1)
            cell.margin_top = cell.margin_bottom = Inches(0.05)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            if i == 0:
                cell.fill.fore_color.rgb = header_fill
                c, b = WHITE, True
            else:
                cell.fill.fore_color.rgb = fills[(i - 1) % 2]
                c, b = TEXT, (first_col_bold and j == 0)
            val = rows[i][j]
            tf = cell.text_frame
            tf.paragraphs[0].text = ""
            paras = val if isinstance(val, list) else [val]
            fill_tf(tf, paras, size=size, color=c, bold=b, space_after=2, line_spacing=1.0)
    return gs


# ---------- slide scaffolding ----------

def add_slide_number(slide):
    """Copy the layout's sldNum placeholder (slidenum field) onto the slide; restyle it."""
    for ph in slide.slide_layout.placeholders:
        if ph.placeholder_format.type == PP_PLACEHOLDER.SLIDE_NUMBER:
            el = copy.deepcopy(ph._element)
            el.find(qn("p:nvSpPr")).find(qn("p:cNvPr")).set("id", str(slide.shapes._next_shape_id))
            slide.shapes._spTree.insert_element_before(el, "p:extLst")
            shp = slide.shapes[-1]
            shp.left, shp.top = Inches(12.0), Inches(6.95)
            shp.width, shp.height = Inches(1.0), Inches(0.42)
            for p in shp.text_frame.paragraphs:
                p.alignment = PP_ALIGN.RIGHT
                for fld in p._p.findall(qn("a:fld")):
                    rpr = fld.find(qn("a:rPr"))
                    if rpr is None:
                        rpr = fld.makeelement(qn("a:rPr"), {"lang": "en-US"})
                        fld.insert(0, rpr)
                    for child in list(rpr):
                        rpr.remove(child)
                    rpr.set("sz", "1800")
                    sf = rpr.makeelement(qn("a:solidFill"), {})
                    clr = sf.makeelement(qn("a:srgbClr"), {"val": "58636C"})
                    sf.append(clr)
                    rpr.append(sf)
                    rpr.append(rpr.makeelement(qn("a:latin"), {"typeface": LATIN}))
                    rpr.append(rpr.makeelement(qn("a:ea"), {"typeface": EA}))
            return True
    raise RuntimeError("layout has no slide-number placeholder")


def new_slide(prs, kicker=None, title=None, number=True):
    layout = prs.slide_layouts[6]  # Blank
    s = prs.slides.add_slide(layout)
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = BG
    if kicker:
        tb(s, 0.6, 0.32, 9.0, 0.4, [kicker.upper()], size=18, color=ACCENT, bold=True)
    if title:
        tb(s, 0.6, 0.68, 12.1, 0.75, [title], size=30, bold=True, anchor=MSO_ANCHOR.TOP)
        line = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.6), Inches(1.45),
                                  Inches(12.13), Inches(0.03))
        line.fill.solid()
        line.fill.fore_color.rgb = BORDER
        line.line.fill.background()
        line.shadow.inherit = False
    if number:
        add_slide_number(s)
    return s


def set_notes(slide, text):
    tf = slide.notes_slide.notes_text_frame
    tf.text = text
    for p in tf.paragraphs:
        for r in p.runs:
            r.font.size = Pt(14)
            r.font.name = LATIN
            rpr = r._r.get_or_add_rPr()
            latin = rpr.find(qn("a:latin"))
            latin.addnext(rpr.makeelement(qn("a:ea"), {"typeface": EA}))


def set_theme_fonts(prs):
    theme_part = prs.slide_master.part.part_related_by(RT.THEME)
    xml = theme_part.blob.decode("utf-8")
    for tag in ("majorFont", "minorFont"):
        start = xml.index(f"<a:{tag}>")
        end = xml.index(f"</a:{tag}>")
        block = xml[start:end]
        import re
        block = re.sub(r'<a:latin typeface="[^"]*"', f'<a:latin typeface="{LATIN}"', block, count=1)
        block = re.sub(r'<a:ea typeface="[^"]*"', f'<a:ea typeface="{EA}"', block, count=1)
        xml = xml[:start] + block + xml[end:]
    theme_part._blob = xml.encode("utf-8")


B = {"bold": True}
ACC = {"bold": True, "color": ACCENT}


# ---------- slides ----------

def s01_title(prs):
    s = new_slide(prs, number=False)
    band = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, Inches(0), Inches(0.28), SLIDE_H)
    band.fill.solid(); band.fill.fore_color.rgb = ACCENT; band.line.fill.background(); band.shadow.inherit = False
    tb(s, 1.0, 1.35, 11.5, 0.45, ["DATA SCIENCE FINAL PROJECT · PART II-D APPLICATION"], size=18, color=ACCENT, bold=True)
    tb(s, 1.0, 1.95, 11.5, 1.0, ["Research Timeline Explorer"], size=44, bold=True)
    tb(s, 1.0, 3.0, 11.3, 1.2, ["See when a research field turned — then trace one paper backward and forward"],
       size=26, color=TEXT)
    tb(s, 1.0, 4.35, 11.3, 0.5, ["Filtered vector search over 2,138,591 arXiv paper titles"], size=22, color=SECOND)
    # Speaker names are not in any source: placeholder in its own text box, fill in before presenting.
    who = tb(s, 1.0, 5.35, 11.3, 0.5, ["Presenter: [Name]"], size=20, color=TEXT)
    who.name = "Presenter placeholder"
    tb(s, 1.0, 5.9, 11.3, 0.5, ["Final presentation · 2026-12-15"], size=20, color=SECOND)
    return s


def s02_problem(prs):
    s = new_slide(prs, "Motivation", "A keyword search returns a list, not a history")
    tb(s, 0.6, 1.7, 12.1, 0.5,
       [[("Target users: ", B), ("graduate students entering a new field; researchers writing a related-work section", {})]],
       size=20, color=TEXT)
    tb(s, 0.6, 2.35, 6.0, 0.5, ["What they need to know"], size=22, color=ACCENT, bold=True)
    qs = ["When did this topic start — and when did it turn?",
          "Which papers defined each period?",
          "What came before this paper, and what built on it?"]
    for i, q in enumerate(qs):
        y = 2.95 + i * 0.95
        rect(s, 0.6, y, 0.6, 0.6, fill=ACCENT, border=None, shape=MSO_SHAPE.OVAL,
             paras=[str(i + 1)], size=20, color=WHITE, bold=True, align=PP_ALIGN.CENTER, margin=0.02)
        tb(s, 1.35, y - 0.05, 5.2, 0.8, [q], size=22, anchor=MSO_ANCHOR.MIDDLE)
    rect(s, 6.95, 2.35, 5.78, 2.95, fill=WHITE, border=BORDER, anchor=MSO_ANCHOR.TOP, margin=0.2,
         paras=[[("What a keyword search gives", {"bold": True, "color": SECOND, "size": 22})],
                "•  A ranked list (by relevance or citations)",
                "•  No time structure: turns and periods stay invisible",
                "•  Tracing back / forward = manual citation chasing, one paper at a time"],
         size=21, space_after=10)
    rect(s, 0.6, 5.75, 12.13, 0.95, fill=ACCENT, border=None,
         paras=[[("Gap: ", {"bold": True, "color": WHITE}),
                 ("no single view links when a field turned to where one paper sits in its lineage.",
                  {"color": WHITE})]], size=22)
    return s


def s03_needs(prs):
    s = new_slide(prs, "User needs → design", "Four user needs drive four design decisions")
    rows = [
        ["User need", "Design decision", "Seen in demo"],
        ["N1  See when the field turned",
         "Per-year paper counts + shift level (major / moderate / stable) + era labels from title terms",
         "Timeline"],
        ["N2  Find the papers that define a year",
         "20 papers nearest the year's topic centroid, re-ranked by citation rank within the same year & category (OpenAlex counts)",
         "Representative papers"],
        ["N3  Trace back and forward from one paper",
         "Seed title vector + date filter: first upload earlier / later than the seed; all arXiv or same category",
         "Earlier / later work"],
        ["N4  Trust what the tool says",
         "Plain-language query line + technical details (filter JSON); every AI point cites a paper [n]",
         "Query line, shift interpretation"],
    ]
    table(s, 0.6, 1.75, [3.45, 6.0, 2.68], rows, size=19, row_h=0.9)
    tb(s, 0.6, 6.55, 12.1, 0.45,
       ["Needs come from our design persona (wiki §04), not from a user study — see Limitations."],
       size=18, color=SECOND)
    return s


def s04_flow(prs):
    s = new_slide(prs, "How it works", "One flow: field → timeline → year → seed → lineage")
    steps = [
        ("1  Pick a field", "e.g. cs.CL\n38,147 papers", "filter: labels ∋ cs.CL"),
        ("2  Timeline", "papers per year\n+ shift level", "per-year centroid vs. previous year; 1,000-shuffle test"),
        ("3  Key papers", "click a year", "query: year centroid\nfilter: field ∧ year\ntop-20 → re-rank by citations → 5"),
        ("4  Pick a seed", "click a paper", "query vector = the seed's title vector"),
        ("5  Lineage", "before | after", "filter: first upload before / after the seed\nscope: all arXiv | field\nk = 10 each"),
    ]
    w, gap, x0 = 2.17, 0.32, 0.6
    for i, (name, sub, q) in enumerate(steps):
        x = x0 + i * (w + gap)
        rect(s, x, 1.85, w, 1.35, fill=FILL, border=BORDER, shape=MSO_SHAPE.ROUNDED_RECTANGLE,
             paras=[[(name, {"bold": True, "size": 20})]] + [[(t, {"size": 18})] for t in sub.split("\n")],
             align=PP_ALIGN.CENTER, margin=0.08, space_after=2)
        rect(s, x, 3.45, w, 2.15, fill=TINT, border=BORDER, anchor=MSO_ANCHOR.TOP,
             paras=[[("Query", {"size": 16, "bold": True, "color": ACCENT})]]
             + [[(t, {"size": 16})] for t in q.split("\n")], margin=0.1, space_after=3)
        if i < len(steps) - 1:
            arrow(s, x + w + 0.02, 2.37, w=0.28, h=0.32)
    rect(s, 0.6, 5.75, 12.13, 0.95, fill=ACCENT, border=None,
         paras=[[("Every screen = query vector + filter → ranked results, ", {"bold": True, "color": WHITE}),
                 ("and it shows all three. One timeline view needs dozens of filtered queries.", {"color": WHITE})]],
         size=21)
    return s


def s05_shift(prs):
    s = new_slide(prs, "Method", "A “turn” = the topic centroid moved more than chance")
    steps = [
        ("Centroid per year: ", "mean of the year's title vectors (L2-normalized)"),
        ("Observed drift: ", "1 − cos(centroid of year t−1, centroid of year t)"),
        ("Chance drift: ", "pool both years, split at random into two same-size groups, repeat 1,000×"),
        ("Score: ", "ratio = observed ÷ mean chance drift;  p = (1 + #chance ≥ observed) ÷ 1,001"),
    ]
    for i, (k, v) in enumerate(steps):
        y = 1.75 + i * 1.08
        rect(s, 0.6, y + 0.17, 0.55, 0.55, fill=ACCENT, border=None, shape=MSO_SHAPE.OVAL,
             paras=[str(i + 1)], size=20, color=WHITE, bold=True, align=PP_ALIGN.CENTER, margin=0.02)
        rect(s, 1.3, y, 5.9, 0.92, fill=WHITE, border=BORDER, paras=[[(k, B), (v, {})]], size=19)
    rows = [["Level shown", "Rule"],
            ["Major  ▲", "ratio ≥ 3  and  p ≤ 0.01"],
            ["Moderate", "ratio ≥ 1.5  and  p ≤ 0.05"],
            ["Stable", "otherwise"]]
    table(s, 7.6, 1.75, [2.0, 3.13], rows, size=19, row_h=0.5)
    rect(s, 7.6, 3.85, 5.13, 1.95, fill=TINT, border=BORDER, anchor=MSO_ANCHOR.TOP,
         paras=[[("What changed? ", B), ("Title terms ranked by log-odds with an informative Dirichlet prior "
                                         "(Monroe et al., 2008) — no LLM. Eras split at ≤ 3 major years.", {})]],
         size=18)
    rect(s, 0.6, 6.12, 12.13, 0.78, fill=WHITE, border=WARN, border_w=2.5,
         paras=[[("Caveat: ", {"bold": True, "color": WARN}),
                 ("the ratio grows with paper count, so it means “how sure it is not chance”, not "
                  "“how big the change”. We show levels and never rank years by ratio.", {})]],
         size=19)
    return s


def s06_demo(prs):
    s = new_slide(prs, "Live demo · ~2 min", "Live demo: cs.CL → 2013 → word2vec → before / after")
    rows = [["", "Do", "Watch for"],
            ["1", "Search “cs.CL”, Enter", "Opens at 2015; 38,147 papers, 1994–2022"],
            ["2", "Read the timeline", "Major turns 2015, 2019, 2020, 2021; era strip; “Calculation method” card"],
            ["3", "Click 2013, run AI shift reading", "333 papers; query line with filter + time; each 2012 → 2013 point cites a paper"],
            ["4", "word2vec → earlier / later work", "All arXiv; technical details; AI relation tags → lineage map"],
            ["5", "cs.CL only, tag again; tick top 4 earlier", "AI-drafted related work: 3-group outline, numbered citations"]]
    table(s, 0.6, 1.75, [0.55, 3.15, 5.4], rows, size=19, row_h=0.78, first_col_bold=True)
    rect(s, 9.95, 1.75, 2.78, 3.6, fill=TINT, border=BORDER, anchor=MSO_ANCHOR.TOP, margin=0.15,
         paras=[[("If live fails", {"bold": True, "color": ACCENT, "size": 20})],
                "Offline replay: cached citations and AI output, no network (DEMO_OFFLINE=1)",
                "Then: screenshots on the next two slides"],
         size=18, space_after=10)
    return s


def s07_cp1(prs):
    s = new_slide(prs, "Demo checkpoint 1", "The timeline shows when cs.CL turned")
    picture(s, ASSETS / "timeline_chart_2013.png", 0.6, 1.7, w=8.1)
    picture(s, ASSETS / "ai_card_2013.png", 8.95, 1.7, w=3.78)
    tb(s, 0.6, 5.62, 8.1, 1.2,
       [[("▲ Major turns: ", B), ("2015, 2019, 2020, 2021", {})],
        [("Eras: ", B), ("≤2014 grammars · statistical | 2015–18 recurrent neural · deep | 2019–22 language models · transformer", {})]],
       size=18)
    tb(s, 8.95, 4.25, 3.78, 2.5,
       [[("AI shift reading, 2012 → 2013: ", B), ("“From lexical resources to large-scale word vectors” (translated)", {})],
        "Each point cites a paper [n]; click a number to jump to it."],
       size=18)
    tb(s, 0.6, 6.92, 10.0, 0.4, ["Screenshots: real backend, 2026-12-13 (UI in Traditional Chinese)."], size=18, color=SECOND)
    return s


def s08_cp2(prs):
    s = new_slide(prs, "Demo checkpoint 2", "word2vec’s lineage, found among 2.1M papers")
    picture(s, ASSETS / "lineage_map_word2vec.png", 0.6, 1.7, w=7.25)
    x = 8.15
    tb(s, x, 1.7, 4.6, 1.3,
       [[("Seed: ", B), ("Efficient Estimation of Word Representations in Vector Space (Mikolov et al., 2013)", {})]],
       size=18)
    rows = [["Column", "Eligible", "Time*"],
            ["Earlier", "814,595", "433 ms"],
            ["Later", "1,323,995", "289 ms"]]
    table(s, x, 3.05, [1.2, 1.65, 1.73], rows, size=18, row_h=0.48)
    tb(s, x, 4.65, 4.6, 2.2,
       [[("AI relation tags: ", B), ("3\u00a0method predecessors · 7\u00a0extensions\u00a0/\u00a0applications · 6\u00a0same problem", {})],
        "4 literal look-alikes are left out of the map.",
        [("Scope: ", B), ("all arXiv, top 10 per column", {})]],
       size=18)
    tb(s, 0.6, 6.92, 11.2, 0.4, ["Screenshot: real backend, 2026-12-13.  *This one run; times vary across runs (slide 10)."],
       size=18, color=SECOND)
    return s


def s09_finding(prs):
    s = new_slide(prs, "Result", "cs.CL turned twice: neural (2015), then transformer (2019 on)")
    eras = [("≤ 2014", "grammars · statistical", 5.2),
            ("2015–18", "recurrent neural · deep", 3.4),
            ("2019–22", "language models · transformer", 3.53)]
    x = 0.6
    for i, (yr, lab, w) in enumerate(eras):
        rect(s, x, 1.85, w, 1.05, fill=FILL if i != 2 else TINT, border=BORDER,
             paras=[[(yr, {"bold": True, "size": 20})], [(lab, {"size": 19})]], align=PP_ALIGN.CENTER,
             margin=0.06, space_after=0)
        x += w
    tb(s, 5.8 - 0.05, 2.95, 3.2, 0.4, ["▲ 2015 major"], size=18, color=WARN, bold=True)
    tb(s, 9.2 - 0.05, 2.95, 3.6, 0.4, ["▲ 2019, 2020, 2021 major"], size=18, color=WARN, bold=True)
    tb(s, 0.6, 2.95, 5.0, 0.4, ["1995–2014: no major turn"], size=18, color=SECOND)
    rect(s, 0.6, 3.6, 6.6, 2.55, fill=WHITE, border=BORDER, anchor=MSO_ANCHOR.TOP, margin=0.16,
         paras=[[("Compare 2015–18 (8,651) → 2019–22 (26,505)", {"bold": True, "color": ACCENT})],
                [("↓ ", B), ("recurrent neural · convolutional · deep · statistical · memory", {})],
                [("↑ ", B), ("language models · transformer · pre-trained · pre-training · generation", {})]],
         size=19, space_after=10)
    rect(s, 7.5, 3.6, 5.23, 2.55, fill=TINT, border=BORDER, anchor=MSO_ANCHOR.TOP, margin=0.16,
         paras=[[("Check across 4 fields", {"bold": True, "color": ACCENT})],
                "cs.CL, cs.CV, cs.LG, stat.ML: in 11 of the 12 top-3 ratio years, the terms name a method shift.",
                "Key papers surfaced: word2vec (2013), XLNet (2019)."],
         size=19, space_after=8)
    tb(s, 0.6, 6.35, 12.1, 0.5,
       ["Our reading: the two turns match the neural and transformer waves in NLP. Terms come from titles only (no LLM)."],
       size=18, color=SECOND)
    return s


def s10_speed(prs):
    s = new_slide(prs, "Feasibility & evidence", "Each click runs filtered searches over 2.1M titles")
    tb(s, 0.6, 1.65, 6.4, 0.45, ["Measured in the app (exact engine, 3 runs)"], size=20, color=ACCENT, bold=True)
    rows = [["Query", "Eligible", "Time"],
            ["cs.CL 2013 key papers", "333", "1.8–5.0 ms"],
            ["Earlier than word2vec", "814,595", "161–433 ms"],
            ["Later than word2vec", "1,323,995", "86–289 ms"]]
    table(s, 0.6, 2.12, [3.05, 1.65, 1.7], rows, size=18, row_h=0.47)
    tb(s, 0.6, 4.15, 6.4, 0.45, ["Part C benchmark (course queries: 1,000, k = 10)"], size=20, color=ACCENT, bold=True)
    rows2 = [["Method", "Recall@10", "Mean"],
             ["Exact", "1.0000", "43.3 ms"],
             ["HNSW post-filter", "0.3250", "1.97 ms"],
             ["Our FilterRouter", "1.0000", "1.22 ms"]]
    table(s, 0.6, 4.62, [3.05, 1.65, 1.7], rows2, size=18, row_h=0.47)
    tb(s, 0.6, 6.55, 6.5, 0.4, ["Next: plug FilterRouter into the app."], size=18, color=SECOND)
    rect(s, 7.35, 1.65, 5.38, 5.15, fill=WHITE, border=BORDER, anchor=MSO_ANCHOR.TOP, margin=0.18,
         paras=[[("On screen, the user can check", {"bold": True, "color": ACCENT, "size": 20})],
                [("Query: ", B), ("plain-language line + technical details (filter JSON, k, engine, time)", {})],
                [("Sources: ", B), ("citation badges, seed-citation evidence; every AI point cites a paper [n]", {})],
                [("Behind it (not labeled on screen)", {"bold": True, "color": ACCENT, "size": 20})],
                [("Citations: ", B), ("OpenAlex lookup of all 2,138,591 papers; 2 not found, 0 errors, $0", {})],
                [("Citation rank ", B), ("shown only if ≥ 90% of its year × category is fetched", {})],
                [("AI: ", B), ("claude-opus-5-5, schema-checked JSON; cached → offline demo", {})]],
         size=18, space_after=7)
    return s


def s11_limits(prs):
    s = new_slide(prs, "Limitations & next steps", "What the prototype cannot claim yet")
    rows = [["Limitation", "Evidence", "Next step"],
            ["Ratio grows with paper count",
             "cs.LG 2021: 6.14×, 2012: 3.27× — yet the noise-subtracted gap is 11× larger in 2012",
             "Levels only; equal-size resampling"],
            ["High ratio ≠ topic shift",
             "stat.ML 2021: 23.98× from cross-listing (89–95% of 2018–20 papers also cs.LG; 2021 count −59%)",
             "Flag composition changes"],
            ["Titles only → literal matches",
             "“Attention Is All You Need” → “A Random Attention Model” (econ.EM, 0.648)",
             "Same-category scope; AI tags literal look-alikes"],
            ["Term noise",
             "Bigrams cut trigrams (“recurrent neural”); terms with digits dropped (word2vec, gpt-3)",
             "UI notes the terms may be noisy"],
            ["Not built / not evaluated",
             "Author timeline designed, not implemented; no user study yet",
             "Author view; 2-rater P@5 relevance study"]]
    table(s, 0.6, 1.7, [3.05, 6.0, 3.08], rows, size=18, row_h=0.86)
    return s


def s12_takeaway(prs):
    s = new_slide(prs, "Takeaway", "From a list to a history")
    cards = [("WHEN", "The timeline shows when a field turned, with a chance-calibrated test and era labels."),
             ("WHERE", "One click places a paper between its predecessors and successors across 2.1M titles."),
             ("WHY TRUST IT", "Each result shows its query and filter; each AI point cites a paper.")]
    w, gap = 3.85, 0.29
    for i, (k, v) in enumerate(cards):
        x = 0.6 + i * (w + gap)
        rect(s, x, 1.9, w, 2.55, fill=WHITE, border=BORDER, anchor=MSO_ANCHOR.TOP, margin=0.22,
             paras=[[(k, {"bold": True, "color": ACCENT, "size": 22})], v], size=21, space_after=12)
    tb(s, 0.6, 5.0, 12.1, 0.9, ["Questions?"], size=36, bold=True, color=ACCENT, align=PP_ALIGN.CENTER)
    return s


def s13_refs(prs):
    s = new_slide(prs, None, "References")
    refs = [
        "Monroe, B. L., Colaresi, M. P., & Quinn, K. M. (2008). Fightin’ words: Lexical feature selection and evaluation "
        "for identifying the content of political conflict. Political Analysis, 16(4), 372–403.",
        "Priem, J., Piwowar, H., & Orr, R. (2022). OpenAlex: A fully-open index of scholarly works, authors, venues, "
        "institutions, and concepts. arXiv:2205.01833. Data accessed Dec 2026 (CC0).",
        "Reimers, N., & Gurevych, I. (2019). Sentence-BERT: Sentence embeddings using Siamese BERT-networks. "
        "EMNLP-IJCNLP. (Title vectors: all-MiniLM-L6-v2, 384-d, course dataset.)",
        "Mikolov, T., Chen, K., Corrado, G., & Dean, J. (2013). Efficient estimation of word representations in "
        "vector space. arXiv:1301.3781. (Demo seed.)",
        "AI shift reading, relation tags and related-work draft: Anthropic Claude, model claude-opus-5-5, cached responses.",
        "Project evidence: wiki §04, §07, §08; reports/2026-12-11-shift-metric-evaluation.md; "
        "OpenAlex crawl log (Dec 12).",
        "App screenshots: app/frontend/e2e-real/screenshots (Dec 13, 2026); query times from three runs on Dec 12–13.",
    ]
    tb(s, 0.6, 1.7, 12.1, 5.2, refs, size=18, space_after=9, line_spacing=1.0)
    return s


def main():
    make_crops()
    prs = Presentation()
    prs.slide_width, prs.slide_height = SLIDE_W, SLIDE_H
    set_theme_fonts(prs)
    builders = [s01_title, s02_problem, s03_needs, s04_flow, s05_shift, s06_demo, s07_cp1,
                s08_cp2, s09_finding, s10_speed, s11_limits, s12_takeaway, s13_refs]
    assert len(builders) == len(NOTES)
    for build, note in zip(builders, NOTES):
        slide = build(prs)
        set_notes(slide, note)
    prs.core_properties.title = "Research Timeline Explorer — Part II-D"
    prs.save(OUT)
    print("saved", OUT)


if __name__ == "__main__":
    main()
