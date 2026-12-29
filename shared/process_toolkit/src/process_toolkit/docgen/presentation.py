"""Professional, executive-ready PowerPoint presentation deck generator (.pptx)
for architecture, FinOps, process engineering, and technical governance deliverables.

Generates 16:9 widescreen presentation decks featuring:
- C-level executive summaries and metric callout cards (KPI tiles)
- Native PowerPoint charts (Clustered Bar/Column, Horizon gap analysis)
- Polished tables with status badges and zebra striping
- Orthogonal 5-lens capability diagnostic breakdowns
- Phased implementation roadmap cards (30-60-90-180 days)
"""

import math
import os
import re
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import pptx
from pptx.oxml import parse_xml
from pptx.util import Inches, Pt
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION

from process_toolkit import paths
from process_toolkit.filenames import safe_filename_component
from process_toolkit.docgen.finops_charts import (
    extract_lens_scores_0_to_20,
    generate_finops_chart_bundle,
)
from process_toolkit.docgen.itsm_maturity_charts import (
    extract_dimension_scores_0_to_20,
    generate_itsm_maturity_chart_bundle,
    has_inherited_ratings,
)
from process_toolkit.schema.process_json import detect_schema_type_from_disk
from process_toolkit.schema.finops_json import load_master_finops_json
from process_toolkit.schema.itsm_maturity_json import load_master_itsm_maturity_json
from process_toolkit.schema.design_json import load_master_design_json
from process_toolkit.schema.process_json import load_master_process_json
from process_toolkit.schema.ea_json import load_master_ea_json
from process_toolkit.schema.itsm_json import load_master_itsm_json

logger = logging.getLogger("ProcessArchitect.PresentationGen")

# Widescreen 16:9 standard dimensions
SLIDE_WIDTH = Inches(13.333)
SLIDE_HEIGHT = Inches(7.5)

# Executive Color Palette
COLOR_DARK_NAVY = RGBColor(15, 23, 42)     # #0F172A
COLOR_DARK_SLATE = RGBColor(30, 41, 59)    # #1E293B
COLOR_MID_SLATE = RGBColor(71, 85, 105)    # #475569
COLOR_LIGHT_BG = RGBColor(248, 250, 252)   # #F8FAFC
COLOR_CARD_BG = RGBColor(241, 245, 249)    # #F1F5F9
COLOR_CARD_BORDER = RGBColor(203, 213, 225)# #CBD5E1
COLOR_PRIMARY_BLUE = RGBColor(37, 99, 235) # #2563EB
COLOR_ROYAL_BLUE = RGBColor(30, 58, 138)   # #1E3A8A
COLOR_TEAL = RGBColor(13, 148, 136)        # #0D9488
COLOR_INDIGO = RGBColor(79, 70, 229)       # #4F46E5
COLOR_WHITE = RGBColor(255, 255, 255)
COLOR_TEXT_DARK = RGBColor(15, 23, 42)
COLOR_TEXT_MUTED = RGBColor(100, 116, 139) # #64748B

# Status Pill Colors
COLOR_GREEN_FILL = RGBColor(220, 252, 231) # #DCFCE7
COLOR_GREEN_TEXT = RGBColor(22, 101, 52)   # #166534
COLOR_AMBER_FILL = RGBColor(254, 243, 199) # #FEF3C7
COLOR_AMBER_TEXT = RGBColor(146, 64, 14)   # #92400E
COLOR_RED_FILL = RGBColor(254, 226, 226)   # #FEE2E2
COLOR_RED_TEXT = RGBColor(153, 27, 27)     # #991B1B


def _init_widescreen_presentation() -> pptx.Presentation:
    """Initializes a blank 16:9 widescreen PowerPoint presentation."""
    prs = pptx.Presentation()
    prs.slide_width = SLIDE_WIDTH
    prs.slide_height = SLIDE_HEIGHT
    return prs


# ==============================================================================
# SPACE-AWARE TYPOGRAPHY & AUTO-FIT ENGINE
# ==============================================================================

_EMU_PER_PT = 12700.0
_NARROW_CHARS = set("iIlj1!|.,;:'\"()[]")
_SEMI_NARROW_CHARS = set("ftr- /")
_WIDE_CHARS = set("mwWMQO@%&")


def _estimate_text_width_pt(text: str, font_pt: float, bold: bool = False) -> float:
    """Estimates rendered width (in points) of a single line of Arial text."""
    if not text:
        return 0.0
    total = 0.0
    for ch in text:
        if ch in _NARROW_CHARS:
            total += 0.30
        elif ch in _SEMI_NARROW_CHARS:
            total += 0.38
        elif ch in _WIDE_CHARS:
            total += 0.84
        elif ch.isupper():
            total += 0.67
        else:
            total += 0.54
    bold_mult = 1.07 if bold else 1.0
    # 1.05 cross-platform metric safety factor (PowerPoint macOS / Windows / Google Slides)
    return total * font_pt * bold_mult * 1.05


def _count_wrapped_lines(text: str, avail_w_pt: float, font_pt: float, bold: bool = False) -> int:
    """Counts wrapped lines word-by-word for a paragraph within `avail_w_pt`."""
    if not text:
        return 0
    avail = max(24.0, avail_w_pt)
    space_w = _estimate_text_width_pt(" ", font_pt, bold)
    total_lines = 0
    for segment in re.split(r"[\n\x0b]", text):
        words = segment.split()
        if not words:
            total_lines += 1
            continue
        lines = 1
        cur_w = 0.0
        for w in words:
            ww = _estimate_text_width_pt(w, font_pt, bold)
            if cur_w == 0.0:
                if ww > avail:
                    extra = int(math.ceil(ww / avail)) - 1
                    lines += extra
                    cur_w = ww - extra * avail
                else:
                    cur_w = ww
            elif cur_w + space_w + ww <= avail:
                cur_w += space_w + ww
            else:
                lines += 1
                if ww > avail:
                    extra = int(math.ceil(ww / avail)) - 1
                    lines += extra
                    cur_w = ww - extra * avail
                else:
                    cur_w = ww
        total_lines += lines
    return max(1, total_lines)


_NON_SENTENCE_ABBREVS = frozenset({
    "u.s.", "u.k.", "e.g.", "i.e.", "vs.", "etc.", "ltd.", "inc.", "corp.",
    "dr.", "mr.", "mrs.", "ms.", "no.", "fig.", "al.", "st.", "co.", "approx.",
    "est.", "dept.", "govt.", "rev.", "ref.", "sec.", "vol.", "ch.",
})


def _split_sentences(text: str) -> List[str]:
    """Splits prose into complete sentences without breaking on abbreviations (`U.S.`,
    `e.g.`, `i.e.`, `Ltd.`, `vs.`), single-letter initials / multi-dot acronyms, numbered
    list prefixes (`1.`), or periods inside open parentheses."""
    s = text.strip()
    if not s:
        return []
    out: List[str] = []
    start = 0
    paren_depth = 0
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == "(":
            paren_depth += 1
        elif ch == ")" and paren_depth > 0:
            paren_depth -= 1
        elif ch in ".!?" and paren_depth == 0:
            # Must be followed by whitespace (or end-of-string) to end a sentence.
            j = i + 1
            while j < n and s[j] in "\"')]":
                j += 1
            if j < n and s[j].isspace():
                token_start = i
                while token_start > start and not s[token_start - 1].isspace():
                    token_start -= 1
                token = s[token_start : i + 1].lstrip("([\"'")
                tok_low = token.lower()
                is_abbrev = (
                    tok_low in _NON_SENTENCE_ABBREVS
                    or bool(re.fullmatch(r"\d+\.", token))
                    or bool(re.fullmatch(r"(?:[A-Za-z]\.){1,}", token))
                )
                if not is_abbrev:
                    seg = s[start:j].strip()
                    if seg:
                        out.append(seg)
                    while j < n and s[j].isspace():
                        j += 1
                    start = j
                    i = j
                    continue
        i += 1
    tail = s[start:].strip()
    if tail:
        out.append(tail)
    return out


def _summarize_for_slide(text: Any, max_chars: int = 240) -> str:
    """Returns full text when it fits within `max_chars`, or a clean complete-sentence /
    complete-clause summary without ever chopping mid-word with an ellipsis (`...`/`…`)
    or mangling prose commas into `+N more areas`."""
    s = re.sub(r"\s+", " ", str(text or "").strip())
    if not s:
        return "—"
    if len(s) <= max_chars:
        return s

    # 1. Prefer keeping complete sentences up to max_chars.
    sentences = _split_sentences(s)
    if len(sentences) > 1:
        kept: List[str] = []
        running = ""
        for sent in sentences:
            cand = f"{running} {sent}" if running else sent
            if len(cand) > max_chars and kept:
                break
            running = cand
            kept.append(sent)
        if kept and len(running) <= int(max_chars * 1.25):
            return running

    # 2. Single sentence: if close to max_chars, keep it intact so slide autofit wraps cleanly.
    first = sentences[0] if sentences else s
    if len(first) <= int(max_chars * 1.35):
        return first

    # 3. Strip parenthetical detail if that brings the sentence inside budget.
    no_parens = re.sub(r"\s*\([^)]*\)", "", first).strip()
    no_parens = re.sub(r"\s+([,.;:])", r"\1", no_parens)
    if no_parens and len(no_parens) <= int(max_chars * 1.25):
        return no_parens if no_parens[-1] in ".!?" else no_parens.rstrip(",;:- ") + "."

    # 4. Otherwise break at a clean major clause boundary (semicolon, em-dash, colon).
    for sep in ("; ", " — ", " – ", ": "):
        idx = first.find(sep)
        if int(max_chars * 0.45) <= idx <= int(max_chars * 1.15):
            clause = first[:idx].rstrip(",;:- ")
            return clause if clause and clause[-1] in ".!?" else clause + "."

    # 5. Last resort: keep the full first sentence rather than producing broken mid-phrase ellipses.
    return first


def _truncate_word_boundary(text: Any, limit: int = 26) -> str:
    """Shortens `text` cleanly using complete-text / sentence-boundary summarization."""
    return _summarize_for_slide(text, max_chars=limit)


def _summarize_list_like_text(text: Any, max_chars: int = 160) -> str:
    """Shortens ONLY genuine comma-separated list fields (e.g. a cover-slide scope list)
    when they exceed `max_chars` by keeping whole items cleanly, without mid-item ellipses."""
    s = re.sub(r"\s+", " ", str(text or "").strip())
    if not s:
        return "—"
    if len(s) <= max_chars:
        return s
    parts = [p.strip() for p in s.split(",") if p.strip()]
    # Only treat as a flat list if it actually looks like short list items (not prose sentences).
    if len(parts) < 3 or any(len(p) > 55 or any(ch in p for ch in ".!?") for p in parts):
        return _summarize_for_slide(s, max_chars)
    kept: List[str] = []
    running = ""
    for part in parts:
        candidate = f"{running}, {part}" if running else part
        if len(candidate) > max_chars and kept:
            break
        running = candidate
        kept.append(part)
    remaining = len(parts) - len(kept)
    return f"{running} (+{remaining} more)" if remaining > 0 else running


def _autofit_single_line_pt(
    text: str,
    avail_w_pt: float,
    min_pt: float = 11.0,
    max_pt: float = 26.0,
    bold: bool = True,
) -> float:
    """Returns the largest 0.5pt-step font size where `text` fits cleanly on 1 line."""
    best = min_pt
    steps = int(round((max_pt - min_pt) * 2))
    for i in range(steps, -1, -1):
        cand = min_pt + i * 0.5
        if _estimate_text_width_pt(text, cand, bold) <= avail_w_pt * 0.94:
            best = cand
            break
    return best


def _extract_paragraph_spec(p: Any, default_pt: float = 10.0) -> Tuple[str, float, bool, float, float]:
    """Extracts (text, font_pt, is_bold, space_before_pt, space_after_pt) from a paragraph."""
    txt = p.text or ""
    fs = (p.font.size / _EMU_PER_PT) if p.font.size else None
    is_bold = bool(p.font.bold)
    if fs is None and p.runs:
        run_sizes = [(r.font.size / _EMU_PER_PT) for r in p.runs if r.font.size]
        if run_sizes:
            fs = max(run_sizes)
        if any(r.font.bold for r in p.runs):
            is_bold = True
    if fs is None:
        fs = default_pt
    sb = (p.space_before / _EMU_PER_PT) if p.space_before else 0.0
    sa = (p.space_after / _EMU_PER_PT) if p.space_after else 0.0
    return txt, fs, is_bold, sb, sa


def _estimate_shape_text_height_pt(
    shape: Any,
    scale: float = 1.0,
    spacing_boost: float = 1.0,
    min_pt: float = 6.5,
) -> Tuple[float, float]:
    """Returns (estimated_text_height_pt, available_interior_height_pt) for a shape's text_frame."""
    tf = shape.text_frame
    m_left = (tf.margin_left if tf.margin_left is not None else 91440) / _EMU_PER_PT
    m_right = (tf.margin_right if tf.margin_right is not None else 91440) / _EMU_PER_PT
    m_top = (tf.margin_top if tf.margin_top is not None else 45720) / _EMU_PER_PT
    m_bot = (tf.margin_bottom if tf.margin_bottom is not None else 45720) / _EMU_PER_PT

    avail_w = max(24.0, shape.width / _EMU_PER_PT - m_left - m_right)
    avail_h = max(12.0, shape.height / _EMU_PER_PT - m_top - m_bot)

    total_h = 0.0
    for idx, p in enumerate(tf.paragraphs):
        txt, fs, is_bold, sb, sa = _extract_paragraph_spec(p)
        if not txt.strip():
            continue
        scaled_fs = max(min_pt, round(fs * scale * 2.0) / 2.0)
        lines = _count_wrapped_lines(txt, avail_w, scaled_fs, is_bold)
        eff_sb = (sb * scale * spacing_boost) if idx > 0 else 0.0
        eff_sa = sa * scale * spacing_boost
        total_h += eff_sb + lines * (scaled_fs * 1.28) + eff_sa
    return total_h, avail_h


def _apply_scale_to_shape(
    shape: Any,
    scale: float,
    spacing_boost: float = 1.0,
    min_pt: float = 7.0,
) -> None:
    """Applies a proportional font & spacing scale factor cleanly to a shape's text_frame
    and ensures non-centered AutoShapes don't silently leave paragraph[0] center-aligned."""
    tf = shape.text_frame
    enforce_left = (tf.vertical_anchor == MSO_ANCHOR.TOP)
    for idx, p in enumerate(tf.paragraphs):
        if not (p.text or "").strip():
            continue
        if enforce_left and p.alignment is None:
            p.alignment = PP_ALIGN.LEFT
        if p.font.size:
            orig_pt = p.font.size / _EMU_PER_PT
            new_pt = max(min_pt, round(orig_pt * scale * 2.0) / 2.0)
            p.font.size = Pt(new_pt)
        for r in p.runs:
            if r.font.size:
                r_pt = r.font.size / _EMU_PER_PT
                r.font.size = Pt(max(min_pt, round(r_pt * scale * 2.0) / 2.0))
        if idx > 0 and p.space_before:
            sb_pt = p.space_before / _EMU_PER_PT
            p.space_before = Pt(round(sb_pt * scale * spacing_boost, 1))
        if p.space_after:
            sa_pt = p.space_after / _EMU_PER_PT
            p.space_after = Pt(round(sa_pt * scale * spacing_boost, 1))


def _set_paragraph_indent(paragraph: Any, left_in: float = 0.22, hanging_in: float = 0.0) -> None:
    """Sets clean OOXML left margin (`marL`) and optional hanging indent (`indent`) on a paragraph
    so bullet markers and multi-line descriptions align cleanly on the same vertical axis."""
    pPr = paragraph._p.get_or_add_pPr()
    pPr.set("marL", str(int(round(left_in * 914400))))
    if hanging_in > 0:
        pPr.set("indent", str(-int(round(hanging_in * 914400))))
    else:
        pPr.set("indent", "0")


def _add_dissolve_animations(
    slide: Any,
    steps: List[Tuple[List[Any], int]],
    duration_ms: int = 850,
    click_steps: Optional[List[List[Any]]] = None,
) -> None:
    """Adds ECMA-376 / Microsoft PowerPoint canonical 'Dissolve In' entrance animations
    (`<p:timing>`) to strategic graphics and callouts on `slide`.

    - `steps`: list of `(shapes_list, delay_ms)` auto-triggered on slide entry using
      explicit cumulative Level-2 offsets (e.g., 1500ms, 3850ms, 6200ms) with zero
      fragile `evt="onEnd"` references.
    - `click_steps`: optional list of `shapes_list` groups that each dissolve in on
      presenter key click / remote advance (`delay="indefinite"`, `nodeType="clickEffect"`,
      co-animated shapes `nodeType="withEffect"`). Ideal for revealing executive
      callout banners ("Key Takeaway", "Strategic Implication", "Bottom-Line Impact")
      once the main visual diagram is already showing.
    """
    valid_steps: List[Tuple[List[int], int]] = []
    for shape_group, delay_ms in steps:
        spids = [s.shape_id for s in shape_group if s is not None]
        if spids:
            valid_steps.append((spids, max(1, int(delay_ms))))

    valid_click_steps: List[List[int]] = []
    for shape_group in (click_steps or []):
        spids = [s.shape_id for s in shape_group if s is not None]
        if spids:
            valid_click_steps.append(spids)

    if not valid_steps and not valid_click_steps:
        return

    # Remove any existing <p:timing> element cleanly before inserting
    sld_el = slide._element
    ns_p = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
    existing = sld_el.find(f"{ns_p}timing")
    if existing is not None:
        sld_el.remove(existing)

    ctn_id = 2  # 1 = tmRoot, 2 = mainSeq
    main_seq_children: List[str] = []
    bld_xml_parts: List[str] = []

    def _build_shape_par(spid: int, node_type: str) -> str:
        nonlocal ctn_id
        ctn_id += 1
        eff_ctn_id = ctn_id
        ctn_id += 1
        set_ctn_id = ctn_id
        ctn_id += 1
        anim_ctn_id = ctn_id
        bld_xml_parts.append(f'<p:bldP spid="{spid}" grpId="0"/>')
        return (
            f'<p:par>'
            f'  <p:cTn id="{eff_ctn_id}" presetID="9" presetClass="entr" presetSubtype="0" fill="hold" grpId="0" nodeType="{node_type}">'
            f'    <p:stCondLst><p:cond delay="0"/></p:stCondLst>'
            f'    <p:childTnLst>'
            f'      <p:set>'
            f'        <p:cBhvr>'
            f'          <p:cTn id="{set_ctn_id}" dur="1" fill="hold">'
            f'            <p:stCondLst><p:cond delay="0"/></p:stCondLst>'
            f'          </p:cTn>'
            f'          <p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl>'
            f'          <p:attrNameLst><p:attrName>style.visibility</p:attrName></p:attrNameLst>'
            f'        </p:cBhvr>'
            f'        <p:to><p:strVal val="visible"/></p:to>'
            f'      </p:set>'
            f'      <p:animEffect transition="in" filter="dissolve">'
            f'        <p:cBhvr>'
            f'          <p:cTn id="{anim_ctn_id}" dur="{duration_ms}"/>'
            f'          <p:tgtEl><p:spTgt spid="{spid}"/></p:tgtEl>'
            f'        </p:cBhvr>'
            f'      </p:animEffect>'
            f'    </p:childTnLst>'
            f'  </p:cTn>'
            f'</p:par>'
        )

    # 1. Auto-triggered group on slide entry (e.g., 1.5s delayed graphic dissolve)
    if valid_steps:
        ctn_id += 1
        auto_group_id = ctn_id
        step_xml_parts: List[str] = []
        cursor_ms = 0
        for spids, delay_ms in valid_steps:
            start_ms = cursor_ms + delay_ms
            cursor_ms = start_ms + duration_ms
            ctn_id += 1
            outer_id = ctn_id
            inner_pars = [
                _build_shape_par(spid, "afterEffect" if sh_idx == 0 else "withEffect")
                for sh_idx, spid in enumerate(spids)
            ]
            step_xml_parts.append(
                f'<p:par>'
                f'  <p:cTn id="{outer_id}" fill="hold">'
                f'    <p:stCondLst><p:cond delay="{start_ms}"/></p:stCondLst>'
                f'    <p:childTnLst>{"".join(inner_pars)}</p:childTnLst>'
                f'  </p:cTn>'
                f'</p:par>'
            )
        main_seq_children.append(
            f'<p:par>'
            f'  <p:cTn id="{auto_group_id}" fill="hold">'
            f'    <p:stCondLst><p:cond delay="0"/></p:stCondLst>'
            f'    <p:childTnLst>{"".join(step_xml_parts)}</p:childTnLst>'
            f'  </p:cTn>'
            f'</p:par>'
        )

    # 2. On-click reveal groups (e.g., executive callouts on presenter click)
    for spids in valid_click_steps:
        ctn_id += 1
        click_group_id = ctn_id
        ctn_id += 1
        outer_id = ctn_id
        inner_pars = [
            _build_shape_par(spid, "clickEffect" if sh_idx == 0 else "withEffect")
            for sh_idx, spid in enumerate(spids)
        ]
        main_seq_children.append(
            f'<p:par>'
            f'  <p:cTn id="{click_group_id}" fill="hold">'
            f'    <p:stCondLst><p:cond delay="indefinite"/></p:stCondLst>'
            f'    <p:childTnLst>'
            f'      <p:par>'
            f'        <p:cTn id="{outer_id}" fill="hold">'
            f'          <p:stCondLst><p:cond delay="0"/></p:stCondLst>'
            f'          <p:childTnLst>{"".join(inner_pars)}</p:childTnLst>'
            f'        </p:cTn>'
            f'      </p:par>'
            f'    </p:childTnLst>'
            f'  </p:cTn>'
            f'</p:par>'
        )

    timing_xml = (
        '<p:timing xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
        '          xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        '  <p:tnLst>'
        '    <p:par>'
        '      <p:cTn id="1" dur="indefinite" restart="never" nodeType="tmRoot">'
        '        <p:childTnLst>'
        '          <p:seq concurrent="1" nextAc="seek">'
        '            <p:cTn id="2" dur="indefinite" nodeType="mainSeq">'
        f'              <p:childTnLst>{"".join(main_seq_children)}</p:childTnLst>'
        '            </p:cTn>'
        '            <p:prevCondLst><p:cond evt="onPrev" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:prevCondLst>'
        '            <p:nextCondLst><p:cond evt="onNext" delay="0"><p:tgtEl><p:sldTgt/></p:tgtEl></p:cond></p:nextCondLst>'
        '          </p:seq>'
        '        </p:childTnLst>'
        '      </p:cTn>'
        '    </p:par>'
        '  </p:tnLst>'
        f'  <p:bldLst>{"".join(bld_xml_parts)}</p:bldLst>'
        '</p:timing>'
    )
    timing_el = parse_xml(timing_xml)

    # ECMA-376 <p:sld> child order: cSld, clrMapOvr, transition, timing, extLst
    ext_lst = sld_el.find(f"{ns_p}extLst")
    if ext_lst is not None:
        ext_lst.addprevious(timing_el)
    else:
        sld_el.append(timing_el)


def _autofit_card_group(
    shapes: List[Any],
    min_body_pt: float = 9.5,
    max_body_pt: float = 13.5,
    max_header_pt: float = 16.0,
    max_fill: float = 0.86,
    allow_spacing_boost: bool = True,
) -> float:
    """Synchronously scales typography across a group of sibling cards/boxes to the LARGEST
    readable executive font size that fills each box comfortably without overflowing.

    Preserves relative hierarchy (headers vs. body) and keeps all sibling cards identical
    in font scale for cohesive executive visual rhythm.
    """
    valid = [s for s in shapes if s is not None and s.has_text_frame and s.text_frame.text.strip()]
    if not valid:
        return 1.0

    # Discover smallest (body) and largest (header) font sizes across the group
    all_sizes: List[float] = []
    for s in valid:
        for p in s.text_frame.paragraphs:
            txt, fs, _, _, _ = _extract_paragraph_spec(p)
            if txt.strip():
                all_sizes.append(fs)
    if not all_sizes:
        return 1.0

    ref_min = min(all_sizes)
    ref_max = max(all_sizes)

    eff_min_pt = min(7.0, min_body_pt)
    min_scale = max(0.65, min_body_pt / max(ref_min, 1.0))
    max_scale_by_body = max_body_pt / max(ref_min, 1.0)
    max_scale_by_hdr = max_header_pt / max(ref_max, 1.0)
    max_scale = max(min_scale, min(max_scale_by_body, max_scale_by_hdr))

    # Search from largest candidate scale down in 0.025 increments until ALL cards fit cleanly
    chosen_scale = min_scale
    steps = max(1, int(round((max_scale - min_scale) / 0.025)))
    for i in range(steps, -1, -1):
        cand = min_scale + i * ((max_scale - min_scale) / steps)
        fits_all = True
        for s in valid:
            est_h, avail_h = _estimate_shape_text_height_pt(s, scale=cand, min_pt=eff_min_pt)
            if est_h > avail_h * max_fill:
                fits_all = False
                break
        if fits_all:
            chosen_scale = cand
            break
    else:
        # Shrink down to the legibility floor before ever dropping sentences.
        absolute_floor = 0.55
        if min_scale > absolute_floor:
            extra_steps = max(1, int(round((min_scale - absolute_floor) / 0.025)))
            for i in range(extra_steps, -1, -1):
                cand = absolute_floor + i * ((min_scale - absolute_floor) / extra_steps)
                if all(
                    _estimate_shape_text_height_pt(s, scale=cand, min_pt=eff_min_pt)[0]
                    <= _estimate_shape_text_height_pt(s, scale=cand, min_pt=eff_min_pt)[1] * max_fill
                    for s in valid
                ):
                    chosen_scale = cand
                    break

    # If cards still have significant unused vertical space even at max_scale, gently open paragraph spacing
    spacing_boost = 1.0
    if allow_spacing_boost:
        max_ratio = 0.0
        for s in valid:
            est_h, avail_h = _estimate_shape_text_height_pt(s, scale=chosen_scale, min_pt=eff_min_pt)
            max_ratio = max(max_ratio, est_h / max(avail_h, 1.0))
        if max_ratio < 0.65:
            for cand_boost in (1.55, 1.40, 1.25, 1.15):
                if all(
                    _estimate_shape_text_height_pt(s, scale=chosen_scale, spacing_boost=cand_boost, min_pt=eff_min_pt)[0]
                    <= _estimate_shape_text_height_pt(s, scale=chosen_scale, spacing_boost=cand_boost, min_pt=eff_min_pt)[1] * max_fill
                    for s in valid
                ):
                    spacing_boost = cand_boost
                    break

    for s in valid:
        _apply_scale_to_shape(s, chosen_scale, spacing_boost=spacing_boost, min_pt=eff_min_pt)

    # Last-resort fallback: if any card still overflows even at the smallest readable scale,
    # step down cleanly or drop whole trailing sentences (never leaving mid-phrase ellipses).
    for s in valid:
        est_h, avail_h = _estimate_shape_text_height_pt(s, scale=1.0, spacing_boost=spacing_boost, min_pt=eff_min_pt)
        if est_h <= avail_h * max_fill:
            continue
        _truncate_overflowing_paragraph(s, 1.0, spacing_boost, avail_h, max_fill)

    return chosen_scale


_SHORTENED = " (shortened)"


def _shorten_marked(text: str, max_chars: int) -> str:
    """Cuts `text` between words and says so: a cut sentence must not read as if it were complete."""
    words = text.split()
    kept: List[str] = []
    room = max_chars - len(_SHORTENED)
    for word in words:
        if kept and len(" ".join(kept)) + 1 + len(word) > room:
            break
        kept.append(word)
    if len(kept) == len(words):
        return text
    return " ".join(kept).rstrip(",;:-–— ") + _SHORTENED


def _truncate_overflowing_paragraph(
    shape: Any, scale: float, spacing_boost: float, avail_h_pt: float, max_fill: float,
) -> None:
    """Fits an overflowing shape: drops whole trailing sentences, then steps the font down (to a
    6.5pt floor), then shortens the longest paragraphs in turn, marked with "(shortened)"."""
    tf = shape.text_frame
    m_left = (tf.margin_left if tf.margin_left is not None else 91440) / _EMU_PER_PT
    m_right = (tf.margin_right if tf.margin_right is not None else 91440) / _EMU_PER_PT
    avail_w = max(24.0, shape.width / _EMU_PER_PT - m_left - m_right)

    paras = [p for p in tf.paragraphs if (p.text or "").strip()]
    if not paras:
        return

    def _lines_for(p: Any) -> int:
        txt, fs, is_bold, _, _ = _extract_paragraph_spec(p)
        scaled_fs = max(6.5, round(fs * scale * 2.0) / 2.0)
        return _count_wrapped_lines(txt, avail_w, scaled_fs, is_bold)

    def _fits(boost: float) -> bool:
        return _estimate_shape_text_height_pt(shape, scale=scale, spacing_boost=boost, min_pt=6.5)[0] <= avail_h_pt * max_fill

    # 1. Drop whole trailing sentences (abbreviation-aware), always from the longest paragraph that has more than one.
    while not _fits(spacing_boost):
        several = [p for p in paras if len(_split_sentences(p.text)) > 1]
        if not several:
            break
        target = max(several, key=_lines_for)
        target.text = " ".join(_split_sentences(target.text)[:-1])
    if _fits(spacing_boost):
        return

    # 2. Step down font size relative to snapshotted sizes (down to 6.5pt floor) without compounding.
    snap = [
        (
            p,
            (p.font.size / _EMU_PER_PT) if p.font.size else None,
            [(r, (r.font.size / _EMU_PER_PT) if r.font.size else None) for r in p.runs],
        )
        for p in tf.paragraphs
    ]
    for factor in (0.92, 0.85, 0.78):
        for p, orig_pt, run_snaps in snap:
            if orig_pt is not None:
                p.font.size = Pt(max(6.5, round(orig_pt * factor * 2.0) / 2.0))
            for r, r_pt in run_snaps:
                if r_pt is not None:
                    r.font.size = Pt(max(6.5, round(r_pt * factor * 2.0) / 2.0))
        if _fits(1.0):
            return

    # 3. Last resort: take one line at a time from whichever paragraph is longest. A one-line paragraph is never cut.
    originals = [p.text.strip() for p in paras]
    budgets = [len(text) for text in originals]
    for _ in range(400):
        if _fits(1.0):
            return
        k = max(range(len(paras)), key=lambda n: _lines_for(paras[n]))
        lines = _lines_for(paras[k])
        if lines <= 1:
            return
        budgets[k] = int(budgets[k] * (lines - 0.5) / lines)
        paras[k].text = _shorten_marked(originals[k], budgets[k])


def _shorten_table_cells(table: Any, col_avail_w: List[float], body_pt: float, fits: Any) -> None:
    """Shortens the longest cells of the tallest rows, marked with "(shortened)", until `fits()` or every cell has at most two lines."""
    originals: Dict[Tuple[int, int, int], str] = {}
    budgets: Dict[Tuple[int, int, int], int] = {}

    def _lines(r: int, c: int) -> int:
        return _count_wrapped_lines(table.cell(r, c).text_frame.text or "", col_avail_w[c], body_pt)

    for _ in range(600):
        if fits():
            return
        lines, r, c = max((_lines(r, c), r, c) for r in range(1, len(table.rows)) for c in range(len(col_avail_w)))
        if lines <= 2:
            return
        paragraphs = table.cell(r, c).text_frame.paragraphs
        n = max(range(len(paragraphs)), key=lambda k: len(paragraphs[k].text))
        key = (r, c, n)
        original = originals.setdefault(key, paragraphs[n].text)
        budgets[key] = int(budgets.get(key, len(original)) * (lines - 0.5) / lines)
        shortened = _shorten_marked(original, budgets[key])
        if budgets[key] < len(_SHORTENED) + 4:
            return
        paragraphs[n].text = shortened


def _autofit_table_fonts(
    table_shape: Any,
    min_pt: float = 9.0,
    max_pt: float = 11.5,
    max_fill: float = 0.94,
) -> float:
    """Computes the largest readable font size for a PowerPoint table that fits all wrapped
    rows comfortably inside `table_shape.height`, and distributes row heights proportionally."""
    table = table_shape.table
    n_rows = len(table.rows)
    n_cols = len(table.columns)
    if n_rows == 0 or n_cols == 0:
        return min_pt

    col_avail_w = [max(24.0, (table.columns[c].width / _EMU_PER_PT) - 10.0) for c in range(n_cols)]
    avail_total_h = table_shape.height / _EMU_PER_PT

    def _row_heights_for(body_pt: float) -> List[float]:
        hdr_pt = body_pt + 0.5
        heights: List[float] = []
        for r in range(n_rows):
            is_hdr = (r == 0)
            f_pt = hdr_pt if is_hdr else body_pt
            max_lines = 1
            for c in range(n_cols):
                txt = table.cell(r, c).text_frame.text or ""
                lines = _count_wrapped_lines(txt, col_avail_w[c], f_pt, bold=is_hdr)
                if lines > max_lines:
                    max_lines = lines
            pad = 8.0 if is_hdr else 7.0
            heights.append(max_lines * (f_pt * 1.28) + pad)
        return heights

    chosen_pt = min_pt
    chosen_heights = _row_heights_for(min_pt)
    cand = max_pt
    while cand >= min_pt - 1e-6:
        c_pt = round(max(min_pt, cand), 2)
        rh = _row_heights_for(c_pt)
        if sum(rh) <= avail_total_h * max_fill:
            chosen_pt = c_pt
            chosen_heights = rh
            break
        cand -= 0.5

    # PowerPoint grows a row to fit its text, so a table that is too long even at min_pt would run over what is below it.
    if sum(chosen_heights) > avail_total_h:
        _shorten_table_cells(table, col_avail_w, min_pt, lambda: sum(_row_heights_for(min_pt)) <= avail_total_h)
        chosen_heights = _row_heights_for(min_pt)

    # Apply solved font sizes
    hdr_pt = chosen_pt + 0.5
    for r in range(n_rows):
        f_pt = hdr_pt if r == 0 else chosen_pt
        for c in range(n_cols):
            for p in table.cell(r, c).text_frame.paragraphs:
                p.font.size = Pt(f_pt)

    # Distribute row heights smoothly to fill the allocated table height cleanly (capped so rows never look stretched)
    raw_sum = sum(chosen_heights)
    if raw_sum > 0:
        target_sum = min(avail_total_h, raw_sum * 1.22)
        ratio = target_sum / raw_sum
        for r, h_pt in enumerate(chosen_heights):
            table.rows[r].height = int(round(h_pt * ratio * _EMU_PER_PT))

    return chosen_pt


def _autofit_slide_cards(slide: Any) -> None:
    """Automatically scales sibling rounded-rectangle content cards on a slide so legacy
    and generic decks (Design, Process, TOGAF, ITSM) also get crisp, space-aware typography."""
    # Group rounded-rectangle content cards by rounded (width, height) dimensions
    groups: Dict[Tuple[int, int], List[Any]] = {}
    for sh in slide.shapes:
        if not sh.has_text_frame or not sh.text_frame.text.strip():
            continue
        # Only target AutoShape content cards (height >= 1.2in and width >= 2.5in, not full-slide backgrounds)
        w_in = sh.width / 914400.0
        h_in = sh.height / 914400.0
        if w_in < 2.5 or h_in < 0.75 or h_in > 6.2:
            continue
        if sh.shape_type != 1:  # MSO_SHAPE_TYPE.AUTO_SHAPE == 1
            continue
        # Skip KPI cards (already auto-fitted by _add_kpi_card)
        tf = sh.text_frame
        non_empty_ps = [p for p in tf.paragraphs if p.text.strip()]
        if h_in <= 1.65 and len(non_empty_ps) <= 3 and non_empty_ps and non_empty_ps[0].alignment == PP_ALIGN.CENTER:
            continue
        # Ensure clean margins & top anchoring for taller multi-paragraph cards
        if h_in >= 1.6 and len(non_empty_ps) >= 3:
            if tf.margin_top is None or tf.margin_top < Inches(0.5):
                tf.vertical_anchor = MSO_ANCHOR.TOP
                tf.margin_top = Inches(0.14)
                tf.margin_bottom = Inches(0.10)
            tf.margin_left = Inches(0.18)
            tf.margin_right = Inches(0.18)
        key = (int(round(w_in * 4)), int(round(h_in * 4)))
        groups.setdefault(key, []).append(sh)

    for (w_q, h_q), card_list in groups.items():
        h_in = h_q / 4.0
        if h_in <= 1.25:
            # Banner strips
            _autofit_card_group(card_list, min_body_pt=9.5, max_body_pt=12.0, max_header_pt=13.5, max_fill=0.86, allow_spacing_boost=False)
        else:
            # Multi-item content cards
            _autofit_card_group(card_list, min_body_pt=9.5, max_body_pt=12.5, max_header_pt=15.0, max_fill=0.86, allow_spacing_boost=True)


def _polish_deck_slides(prs: pptx.Presentation) -> None:
    """Applies space-aware typography auto-fitting to all body content slides
    (skipping Cover, Agenda, and closing Summary slides which self-fit) and adds
    subtle 1.5s dissolve-in entrance animations to primary visual charts."""
    slides = list(prs.slides)
    for slide in slides[2:-1]:
        _autofit_slide_cards(slide)
        charts = [sh for sh in slide.shapes if sh.has_chart]
        if charts:
            _add_dissolve_animations(slide, [(charts, 1500)])


def _add_executive_callout_banner(
    slide: Any,
    left: float,
    top: float,
    width: float,
    height: float,
    headline: str,
    detail: str = "",
) -> Any:
    """Adds a high-contrast royal-blue executive callout banner ('Key Takeaway',
    'Strategic Implication', or 'Bottom-Line Impact') beneath a visual diagram."""
    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
    box.fill.solid()
    box.fill.fore_color.rgb = COLOR_ROYAL_BLUE
    box.line.color.rgb = RGBColor(56, 189, 248)  # Crisp sky-blue callout accent border
    box.line.width = Pt(1.75)
    tf = box.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = Inches(0.18)
    tf.margin_right = Inches(0.18)
    tf.margin_top = Inches(0.06)
    tf.margin_bottom = Inches(0.06)

    p1 = tf.paragraphs[0]
    p1.text = headline
    p1.font.name = "Arial"
    p1.font.bold = True
    p1.font.size = Pt(9.5)
    p1.font.color.rgb = COLOR_WHITE
    p1.alignment = PP_ALIGN.LEFT

    if detail:
        p2 = tf.add_paragraph()
        p2.text = detail
        p2.font.name = "Arial"
        p2.font.size = Pt(8.8)
        p2.font.color.rgb = RGBColor(0xE2, 0xE8, 0xF0)
        p2.space_before = Pt(3)
        p2.alignment = PP_ALIGN.LEFT

    _autofit_card_group([box], min_body_pt=9.5, max_body_pt=11.5, max_header_pt=12.0, max_fill=0.86, allow_spacing_boost=False)
    _append_speaker_note(slide, headline + (f"\n{detail}" if detail else ""))
    return box


def _append_speaker_note(slide: Any, text: str) -> None:
    """Appends `text` to `slide`'s speaker notes (creating the notes slide on
    first use), separated by a blank line from whatever's already there.
    Lets a presenter who didn't build the deck get the slide's key takeaway
    without having to re-derive it from the visuals -- every content slide
    gets at least its own title/category via _add_content_slide, and slides
    with an executive callout banner (the large majority) get that banner's
    headline/detail appended on top."""
    if not text:
        return
    tf = slide.notes_slide.notes_text_frame
    existing = tf.text.strip()
    tf.text = f"{existing}\n\n{text}" if existing else text


def _add_cover_slide(
    prs: pptx.Presentation,
    title: str,
    subtitle: str,
    category_kicker: str = "EXECUTIVE ASSESSMENT & STRATEGY OVERVIEW",
    metadata_items: Optional[List[Tuple[str, str]]] = None,
    badge_text: Optional[str] = None,
    footnote: Optional[str] = None,
) -> Any:
    """Adds a dark navy executive cover slide."""
    blank_layout = prs.slide_layouts[6]
    slide = prs.slides.add_slide(blank_layout)

    # Full background fill
    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, SLIDE_WIDTH, SLIDE_HEIGHT)
    bg.fill.solid()
    bg.fill.fore_color.rgb = COLOR_DARK_NAVY
    bg.line.color.rgb = COLOR_DARK_NAVY

    # Decorative top accent band
    band = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, SLIDE_WIDTH, Inches(0.15))
    band.fill.solid()
    band.fill.fore_color.rgb = COLOR_PRIMARY_BLUE
    band.line.color.rgb = COLOR_PRIMARY_BLUE

    # Category kicker
    tx_kicker = slide.shapes.add_textbox(Inches(1.0), Inches(1.2), Inches(11.3), Inches(0.5))
    tf_k = tx_kicker.text_frame
    tf_k.word_wrap = True
    p_k = tf_k.paragraphs[0]
    p_k.text = category_kicker.upper()
    p_k.font.name = "Arial"
    p_k.font.size = Pt(11)
    p_k.font.bold = True
    p_k.font.color.rgb = COLOR_TEAL

    # Main Title (auto-fitted from 36pt down to 24pt so long org/assessment titles never overflow)
    tx_title = slide.shapes.add_textbox(Inches(1.0), Inches(1.7), Inches(11.3), Inches(1.8))
    tf_t = tx_title.text_frame
    tf_t.word_wrap = True
    p_t = tf_t.paragraphs[0]
    p_t.text = title
    p_t.font.name = "Arial"
    p_t.font.bold = True
    p_t.font.color.rgb = COLOR_WHITE
    title_pt = 36.0
    while title_pt > 24.0:
        p_t.font.size = Pt(title_pt)
        est_t, avail_t = _estimate_shape_text_height_pt(tx_title, scale=1.0, min_pt=24.0)
        if est_t <= avail_t * 0.96:
            break
        title_pt -= 2.0
    p_t.font.size = Pt(title_pt)

    # Subtitle
    tx_sub = slide.shapes.add_textbox(Inches(1.0), Inches(3.6), Inches(11.3), Inches(0.9))
    tf_s = tx_sub.text_frame
    tf_s.word_wrap = True
    p_s = tf_s.paragraphs[0]
    p_s.text = subtitle
    p_s.font.name = "Arial"
    p_s.font.size = Pt(16)
    p_s.font.color.rgb = RGBColor(203, 213, 225)

    # Optional Badge Pill (full canvas width so long maturity + benchmark badges never overflow)
    if badge_text:
        badge = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(1.0), Inches(4.62), Inches(11.3), Inches(0.62))
        badge.fill.solid()
        badge.fill.fore_color.rgb = COLOR_ROYAL_BLUE
        badge.line.color.rgb = COLOR_PRIMARY_BLUE
        tf_b = badge.text_frame
        tf_b.word_wrap = True
        tf_b.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf_b.margin_left = Inches(0.2)
        tf_b.margin_right = Inches(0.2)
        tf_b.margin_top = Inches(0.06)
        tf_b.margin_bottom = Inches(0.06)
        p_b = tf_b.paragraphs[0]
        p_b.text = f"★  {badge_text}"
        p_b.font.name = "Arial"
        badge_avail_w = (Inches(11.3) - Inches(0.4)) / _EMU_PER_PT
        p_b.font.size = Pt(_autofit_single_line_pt(p_b.text, badge_avail_w, min_pt=10.5, max_pt=14.0, bold=True))
        p_b.font.bold = True
        p_b.font.color.rgb = COLOR_WHITE
        p_b.alignment = PP_ALIGN.CENTER

    # Metadata Cards at Bottom
    if metadata_items:
        card_w = Inches(2.65)
        card_h = Inches(1.32)
        start_x = Inches(1.0)
        gap = Inches(0.23)
        y_pos = Inches(5.52)
        meta_cards = []

        for idx, (label, val) in enumerate(metadata_items[:4]):
            x_pos = start_x + idx * (card_w + gap)
            m_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x_pos, y_pos, card_w, card_h)
            m_card.fill.solid()
            m_card.fill.fore_color.rgb = COLOR_DARK_SLATE
            m_card.line.color.rgb = RGBColor(51, 65, 85)

            tf_m = m_card.text_frame
            tf_m.word_wrap = True
            tf_m.vertical_anchor = MSO_ANCHOR.TOP
            tf_m.margin_left = Inches(0.14)
            tf_m.margin_right = Inches(0.14)
            tf_m.margin_top = Inches(0.10)
            tf_m.margin_bottom = Inches(0.08)
            p_lbl = tf_m.paragraphs[0]
            p_lbl.text = label.upper()
            p_lbl.font.name = "Arial"
            p_lbl.font.size = Pt(8.5)
            p_lbl.font.bold = True
            p_lbl.font.color.rgb = COLOR_TEXT_MUTED

            val_str = str(val)
            p_val = tf_m.add_paragraph()
            p_val.text = val_str
            p_val.font.name = "Arial"
            p_val.font.size = Pt(11.0)
            p_val.font.bold = True
            p_val.font.color.rgb = COLOR_WHITE
            p_val.space_before = Pt(4)
            meta_cards.append(m_card)

        _autofit_card_group(meta_cards, min_body_pt=7.5, max_body_pt=10.0, max_header_pt=12.5, max_fill=0.92, allow_spacing_boost=False)

    if footnote:
        tx_fn = slide.shapes.add_textbox(Inches(1.0), Inches(6.92), Inches(11.3), Inches(0.50))
        tf_fn = tx_fn.text_frame
        tf_fn.word_wrap = True
        tf_fn.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf_fn.margin_left = Inches(0.0)
        tf_fn.margin_right = Inches(0.0)
        tf_fn.margin_top = Inches(0.01)
        tf_fn.margin_bottom = Inches(0.01)
        p_fn = tf_fn.paragraphs[0]
        p_fn.text = footnote
        p_fn.font.name = "Arial"
        p_fn.font.color.rgb = RGBColor(148, 163, 184)
        p_fn.alignment = PP_ALIGN.LEFT
        fn_pt = 7.5
        while fn_pt > 6.0:
            p_fn.font.size = Pt(fn_pt)
            est_f, avail_f = _estimate_shape_text_height_pt(tx_fn, scale=1.0, min_pt=6.0)
            if est_f <= avail_f * 0.98:
                break
            fn_pt -= 0.5
        p_fn.font.size = Pt(fn_pt)

    _append_speaker_note(slide, f"{category_kicker}\n{title}\n{subtitle}" + (f"\n{badge_text}" if badge_text else ""))
    return slide


_DEFAULT_CONTENT_FOOTER = "Enterprise Architecture & FinOps Advisory | Confidential"


def _apply_deck_footer(prs: pptx.Presentation, footer_text: str) -> None:
    """Replaces the default content-slide footer across every non-cover slide in `prs`
    so domain-specific attribution/licensing footnotes wrap cleanly inside the slide width
    without ever clipping or overlapping the slide number."""
    for slide in list(prs.slides)[1:]:
        for sh in slide.shapes:
            if sh.has_text_frame and sh.text_frame.text.strip() == _DEFAULT_CONTENT_FOOTER:
                sh.top = Inches(7.03)
                sh.width = Inches(10.85)
                sh.height = Inches(0.40)
                tf = sh.text_frame
                tf.word_wrap = True
                tf.vertical_anchor = MSO_ANCHOR.MIDDLE
                tf.margin_top = Inches(0.01)
                tf.margin_bottom = Inches(0.01)
                p = tf.paragraphs[0]
                p.text = footer_text
                p.font.name = "Arial"
                p.font.size = Pt(6.8 if len(footer_text) > 105 else (7.4 if len(footer_text) > 70 else 8.0))
                p.font.color.rgb = COLOR_TEXT_MUTED
                break


def _add_contained_picture(
    slide: Any,
    image_path: str,
    x: float,
    y: float,
    max_w: float,
    max_h: float,
    center_y: bool = False,
) -> Any:
    """Adds a chart PNG scaled proportionally to fit strictly within (max_w, max_h)
    and horizontally centered inside [x, x + max_w], preventing chart/callout collisions."""
    pic = slide.shapes.add_picture(image_path, x, y, width=max_w)
    if pic.height > max_h:
        ratio = max_h / pic.height
        pic.height = int(max_h)
        pic.width = int(pic.width * ratio)
    pic.left = int(x + (max_w - pic.width) / 2)
    if center_y and pic.height < max_h:
        pic.top = int(y + (max_h - pic.height) / 2)
    return pic


def _render_finding_cards(
    slide: Any,
    x: float,
    y: float,
    w: float,
    obs_list: List[Dict[str, Any]],
    default_prefix: str = "FIND",
) -> List[Any]:
    """Renders up to 6 critical findings/gaps cleanly on a single slide:
    - 1-4 findings: classic 2x2 grid
    - 5 findings: 3 cards on top row + 2 wider cards on bottom row (all 5 visible!)
    - 6 findings: balanced 3x2 grid."""
    items = list(obs_list[:6])
    n = len(items)
    if n == 0:
        return []

    gap_x = Inches(0.24) if n > 4 else Inches(0.35)
    gap_y = Inches(0.22)
    card_h = Inches(2.55)
    gap_cards = []

    for idx, item in enumerate(items):
        if n <= 4:
            cols_in_row = 2
            row_idx = idx // 2
            col_idx = idx % 2
        elif n == 5:
            if idx < 3:
                cols_in_row = 3
                row_idx = 0
                col_idx = idx
            else:
                cols_in_row = 2
                row_idx = 1
                col_idx = idx - 3
        else:
            cols_in_row = 3
            row_idx = idx // 3
            col_idx = idx % 3

        row_gap_x = gap_x if cols_in_row == 3 else Inches(0.30)
        card_w = (w - row_gap_x * (cols_in_row - 1)) / cols_in_row
        gx = x + col_idx * (card_w + row_gap_x)
        gy = y + row_idx * (card_h + gap_y)

        sev = str(item.get("severity") or "Medium")
        is_high = sev.lower() in ("high", "critical")
        gcard = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, gx, gy, card_w, card_h)
        gcard.fill.solid()
        gcard.fill.fore_color.rgb = COLOR_RED_FILL if is_high else COLOR_AMBER_FILL
        gcard.line.color.rgb = COLOR_RED_TEXT if is_high else COLOR_AMBER_TEXT

        tf_g = gcard.text_frame
        tf_g.word_wrap = True
        tf_g.vertical_anchor = MSO_ANCHOR.TOP
        tf_g.margin_left = Inches(0.14 if cols_in_row == 3 else 0.16)
        tf_g.margin_right = Inches(0.14 if cols_in_row == 3 else 0.16)
        tf_g.margin_top = Inches(0.10)
        tf_g.margin_bottom = Inches(0.08)

        p_h = tf_g.paragraphs[0]
        p_h.text = f"[{item.get('id', f'{default_prefix}-{idx + 1:02d}')}]  {item.get('title', 'Observation')}  ({sev.upper()})"
        p_h.font.bold = True
        p_h.font.size = Pt(8.6 if cols_in_row == 3 else 9.2)
        p_h.font.color.rgb = COLOR_RED_TEXT if is_high else COLOR_AMBER_TEXT

        def _has_text(val: Any) -> bool:
            if val is None or isinstance(val, bool):
                return False
            s = str(val).strip()
            return bool(s) and s.lower() not in ("none", "null", "n/a", "na", "tbd", "unknown", "-", "—")

        dom_imp_parts = []
        if _has_text(item.get("domain")):
            dom_imp_parts.append(f"Domain: {item['domain']}")
        if _has_text(item.get("business_impact")):
            dom_imp_parts.append(f"Impact: {item['business_impact']}")
        if dom_imp_parts:
            p_dom = tf_g.add_paragraph()
            p_dom.text = " | ".join(dom_imp_parts)
            p_dom.font.size = Pt(7.6 if cols_in_row == 3 else 8.2)
            p_dom.font.bold = True
            p_dom.font.color.rgb = COLOR_DARK_NAVY
            p_dom.space_before = Pt(3)

        if _has_text(item.get("description")):
            p_desc = tf_g.add_paragraph()
            p_desc.text = str(item["description"])
            p_desc.font.size = Pt(7.6 if cols_in_row == 3 else 8.2)
            p_desc.font.color.rgb = COLOR_MID_SLATE
            p_desc.space_before = Pt(3)

        gap_cards.append(gcard)

    _autofit_card_group(
        gap_cards,
        min_body_pt=8.0 if n > 4 else 9.5,
        max_body_pt=10.5 if n > 4 else 12.0,
        max_header_pt=11.5 if n > 4 else 13.5,
        max_fill=0.88,
    )
    return gap_cards


def _add_content_slide(
    prs: pptx.Presentation,
    title: str,
    category: str = "EXECUTIVE OVERVIEW",
    slide_num: Optional[int] = None,
) -> Tuple[Any, float, float, float, float]:
    """Adds a standard content slide with branded header and returns (slide, x, y, width, height) of content canvas."""
    blank_layout = prs.slide_layouts[6]
    slide = prs.slides.add_slide(blank_layout)

    # Clean background
    bg = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, SLIDE_WIDTH, SLIDE_HEIGHT)
    bg.fill.solid()
    bg.fill.fore_color.rgb = COLOR_LIGHT_BG
    bg.line.fill.background()

    # Header Top Bar Accent
    top_bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, SLIDE_WIDTH, Inches(0.08))
    top_bar.fill.solid()
    top_bar.fill.fore_color.rgb = COLOR_PRIMARY_BLUE
    top_bar.line.fill.background()

    # Category Kicker
    tx_cat = slide.shapes.add_textbox(Inches(0.8), Inches(0.4), Inches(11.7), Inches(0.3))
    tf_c = tx_cat.text_frame
    p_c = tf_c.paragraphs[0]
    p_c.text = category.upper()
    p_c.font.name = "Arial"
    p_c.font.size = Pt(9)
    p_c.font.bold = True
    p_c.font.color.rgb = COLOR_PRIMARY_BLUE

    # Slide Title
    tx_t = slide.shapes.add_textbox(Inches(0.8), Inches(0.68), Inches(11.7), Inches(0.6))
    tf_t = tx_t.text_frame
    p_t = tf_t.paragraphs[0]
    p_t.text = title
    p_t.font.name = "Arial"
    p_t.font.size = Pt(20)
    p_t.font.bold = True
    p_t.font.color.rgb = COLOR_DARK_NAVY

    # Footer (side-by-side left caption with word_wrap and right-aligned slide number so text never clips/overlaps)
    tx_f = slide.shapes.add_textbox(Inches(0.8), Inches(7.04), Inches(10.85), Inches(0.38))
    tf_f = tx_f.text_frame
    tf_f.word_wrap = True
    tf_f.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf_f.margin_top = Inches(0.01)
    tf_f.margin_bottom = Inches(0.01)
    p_f = tf_f.paragraphs[0]
    p_f.text = _DEFAULT_CONTENT_FOOTER
    p_f.font.name = "Arial"
    p_f.font.size = Pt(8)
    p_f.font.color.rgb = COLOR_TEXT_MUTED

    if slide_num:
        tx_n = slide.shapes.add_textbox(Inches(11.75), Inches(7.04), Inches(0.75), Inches(0.38))
        tf_n = tx_n.text_frame
        tf_n.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf_n.margin_top = Inches(0.01)
        tf_n.margin_bottom = Inches(0.01)
        p_num = tf_n.paragraphs[0]
        p_num.text = str(slide_num)
        p_num.font.name = "Arial"
        p_num.font.size = Pt(8)
        p_num.font.bold = True
        p_num.alignment = PP_ALIGN.RIGHT
        p_num.font.color.rgb = COLOR_TEXT_MUTED

    _append_speaker_note(slide, f"{category.upper()}: {title}")

    # Available Content Canvas: Left 0.8", Top 1.35", Width 11.7", Height 5.5"
    return slide, Inches(0.8), Inches(1.35), Inches(11.7), Inches(5.5)


def _add_kpi_card(
    slide: Any,
    left: float,
    top: float,
    width: float,
    height: float,
    value_text: str,
    label_text: str,
    sub_text: Optional[str] = None,
    accent_color: RGBColor = COLOR_PRIMARY_BLUE,
    max_val_pt: float = 25.0,
) -> Any:
    """Renders a styled executive KPI metric card."""
    card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
    card.fill.solid()
    card.fill.fore_color.rgb = COLOR_CARD_BG
    card.line.color.rgb = COLOR_CARD_BORDER

    # Top indicator stripe
    stripe = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left + Inches(0.1), top, width - Inches(0.2), Inches(0.06))
    stripe.fill.solid()
    stripe.fill.fore_color.rgb = accent_color
    stripe.line.fill.background()

    tf = card.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf.margin_left = Inches(0.08)
    tf.margin_right = Inches(0.08)
    tf.margin_top = Inches(0.10)
    tf.margin_bottom = Inches(0.05)

    p_val = tf.paragraphs[0]
    p_val.text = value_text
    p_val.font.name = "Arial"
    kpi_avail_w = (width - Inches(0.16)) / _EMU_PER_PT
    p_val.font.size = Pt(_autofit_single_line_pt(str(value_text), kpi_avail_w, min_pt=12.5, max_pt=max_val_pt, bold=True))
    p_val.font.bold = True
    p_val.font.color.rgb = accent_color
    p_val.alignment = PP_ALIGN.CENTER

    p_lbl = tf.add_paragraph()
    p_lbl.text = label_text.upper()
    p_lbl.font.name = "Arial"
    p_lbl.font.size = Pt(9.2)
    p_lbl.font.bold = True
    p_lbl.font.color.rgb = COLOR_DARK_NAVY
    p_lbl.alignment = PP_ALIGN.CENTER
    p_lbl.space_before = Pt(4)

    if sub_text:
        p_sub = tf.add_paragraph()
        p_sub.text = sub_text
        p_sub.font.name = "Arial"
        p_sub.font.size = Pt(8.5)
        p_sub.font.color.rgb = COLOR_TEXT_MUTED
        p_sub.alignment = PP_ALIGN.CENTER
        p_sub.space_before = Pt(2)
        # Auto-fit long KPI subtitles so they never overflow compact KPI cards
        sub_pt = 8.5
        while sub_pt > 6.5:
            p_sub.font.size = Pt(sub_pt)
            est_k, avail_k = _estimate_shape_text_height_pt(card, scale=1.0, min_pt=6.5)
            if est_k <= avail_k * 0.94:
                break
            sub_pt -= 0.5
        p_sub.font.size = Pt(sub_pt)

    return card


def _add_styled_table(
    slide: Any,
    left: float,
    top: float,
    width: float,
    height: float,
    headers: List[str],
    rows_data: List[List[str]],
    col_widths: Optional[List[float]] = None,
    col_alignments: Optional[List[Any]] = None,
    min_pt: float = 7.2,
    max_pt: float = 11.5,
    max_fill: float = 0.94,
) -> Any:
    """Renders a clean executive table with dark navy headers and zebra striping."""
    rows_count = len(rows_data) + 1
    cols_count = len(headers)

    table_shape = slide.shapes.add_table(rows_count, cols_count, left, top, width, height)
    table = table_shape.table

    if col_widths and len(col_widths) == cols_count:
        for idx, w in enumerate(col_widths):
            table.columns[idx].width = w

    # Resolve alignment consistently per column (never mixed within a column).
    if col_alignments and len(col_alignments) == cols_count:
        resolved_alignments = list(col_alignments)
    else:
        resolved_alignments = []
        for c_idx in range(cols_count):
            col_vals = [
                str(row[c_idx]).strip()
                for row in rows_data
                if c_idx < len(row) and str(row[c_idx]).strip()
            ]
            if col_vals and all(len(v) <= 12 for v in col_vals):
                resolved_alignments.append(PP_ALIGN.CENTER)
            else:
                resolved_alignments.append(PP_ALIGN.LEFT)

    # Format Header Row
    for idx, h_text in enumerate(headers):
        cell = table.cell(0, idx)
        cell.fill.solid()
        cell.fill.fore_color.rgb = COLOR_DARK_NAVY
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        cell.margin_top = Pt(3)
        cell.margin_bottom = Pt(3)
        cell.margin_left = Pt(5)
        cell.margin_right = Pt(5)
        cell.text_frame.word_wrap = True
        p = cell.text_frame.paragraphs[0]
        p.text = h_text
        p.font.name = "Arial"
        p.font.size = Pt(8.5)
        p.font.bold = True
        p.font.color.rgb = COLOR_WHITE
        p.alignment = PP_ALIGN.CENTER

    # Format Data Rows
    for r_idx, row_values in enumerate(rows_data, start=1):
        is_even = (r_idx % 2 == 0)
        row_bg = COLOR_WHITE if is_even else COLOR_CARD_BG

        for c_idx, val in enumerate(row_values):
            cell = table.cell(r_idx, c_idx)
            cell.fill.solid()
            cell.fill.fore_color.rgb = row_bg
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.margin_top = Pt(2.5)
            cell.margin_bottom = Pt(2.5)
            cell.margin_left = Pt(5)
            cell.margin_right = Pt(5)
            cell.text_frame.word_wrap = True

            p = cell.text_frame.paragraphs[0]
            p.text = str(val)
            p.font.name = "Arial"
            p.font.size = Pt(8.0)

            # Apply pill highlighting if status keyword
            val_lower = str(val).lower()
            if val_lower in ("run", "p1", "high", "good"):
                p.font.bold = True
                p.font.color.rgb = COLOR_GREEN_TEXT
            elif val_lower in ("walk", "p2", "medium", "needs work"):
                p.font.bold = True
                p.font.color.rgb = COLOR_AMBER_TEXT
            elif val_lower in ("crawl", "p3", "critical gap", "critical"):
                p.font.bold = True
                p.font.color.rgb = COLOR_RED_TEXT
            else:
                p.font.color.rgb = COLOR_DARK_NAVY

            p.alignment = resolved_alignments[c_idx] if c_idx < len(resolved_alignments) else PP_ALIGN.LEFT

    _autofit_table_fonts(table_shape, min_pt=min_pt, max_pt=max_pt, max_fill=max_fill)
    return table_shape


def _add_clustered_column_chart(
    slide: Any,
    left: float,
    top: float,
    width: float,
    height: float,
    categories: List[str],
    series_list: List[Tuple[str, Any]],
) -> Any:
    """Adds a clean native PowerPoint clustered column chart."""
    chart_data = CategoryChartData()
    chart_data.categories = categories
    for s_name, s_vals in series_list:
        chart_data.add_series(s_name, s_vals)
    chart_shape = slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, left, top, width, height, chart_data
    )
    chart = chart_shape.chart
    chart.has_legend = True
    chart.legend.position = XL_LEGEND_POSITION.TOP
    chart.legend.include_in_layout = False
    return chart_shape


def _add_agenda_slide(
    prs: pptx.Presentation,
    items: List[str],
    category: str,
    slide_num: int,
) -> None:
    """Adds a numbered agenda slide listing the deck's remaining content
    sections, in order. Always Slide 2, right after the cover.
    Automatically splits into 2 balanced columns when > 10 items so text never overflows."""
    slide, x, y, w, h = _add_content_slide(prs, "Agenda", category, slide_num)

    if len(items) > 10:
        mid = (len(items) + 1) // 2
        col_gap = Inches(0.3)
        col_w = (w - col_gap) / 2
        columns = [
            (x, items[:mid], 0),
            (x + col_w + col_gap, items[mid:], mid),
        ]
        agenda_boxes = []
        for cx, col_items, offset in columns:
            box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, cx, y, col_w, h)
            box.fill.solid()
            box.fill.fore_color.rgb = COLOR_CARD_BG
            box.line.color.rgb = COLOR_CARD_BORDER
            tf = box.text_frame
            tf.word_wrap = True
            tf.vertical_anchor = MSO_ANCHOR.TOP
            tf.margin_left = Inches(0.35)
            tf.margin_right = Inches(0.25)
            tf.margin_top = Inches(0.28)
            tf.margin_bottom = Inches(0.20)
            for idx_c, item in enumerate(col_items):
                p = tf.paragraphs[0] if idx_c == 0 else tf.add_paragraph()
                p.text = f"{offset + idx_c + 1:02d}   {item}"
                p.font.name = "Arial"
                p.font.size = Pt(12.0)
                p.font.bold = True
                p.font.color.rgb = COLOR_DARK_NAVY
                p.space_before = Pt(0) if idx_c == 0 else Pt(11)
                p.alignment = PP_ALIGN.LEFT
            agenda_boxes.append(box)
        _autofit_card_group(agenda_boxes, min_body_pt=11.0, max_body_pt=14.0, max_header_pt=14.0, max_fill=0.86)
        return

    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h)
    box.fill.solid()
    box.fill.fore_color.rgb = COLOR_CARD_BG
    box.line.color.rgb = COLOR_CARD_BORDER

    tf = box.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.TOP
    tf.margin_left = Inches(0.5)
    tf.margin_top = Inches(0.35)
    tf.margin_right = Inches(0.5)
    tf.margin_bottom = Inches(0.2)

    for i, item in enumerate(items):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.text = f"{i + 1:02d}   {item}"
        p.font.name = "Arial"
        if len(items) > 8:
            p.font.size = Pt(13.5)
            p.space_before = Pt(0) if i == 0 else Pt(11)
        else:
            p.font.size = Pt(15.5)
            p.space_before = Pt(0) if i == 0 else Pt(16)
        p.font.bold = True
        p.font.color.rgb = COLOR_DARK_NAVY
        p.alignment = PP_ALIGN.LEFT


def _add_summary_qa_slide(
    prs: pptx.Presentation,
    headline: str,
    takeaways: List[str],
    category: str,
    slide_num: int,
) -> None:
    """Adds the deck's closing Summary, Conclusion & Q&A slide: a headline
    banner, a key-takeaways card, and a Q&A callout. Always the final slide."""
    slide, x, y, w, h = _add_content_slide(prs, "Summary, Conclusion & Q&A", category, slide_num)

    headline_h = Inches(0.95)
    banner = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, headline_h)
    banner.fill.solid()
    banner.fill.fore_color.rgb = COLOR_ROYAL_BLUE
    banner.line.color.rgb = COLOR_PRIMARY_BLUE
    tf_b = banner.text_frame
    tf_b.word_wrap = True
    tf_b.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf_b.margin_left = Inches(0.22)
    tf_b.margin_right = Inches(0.22)
    tf_b.margin_top = Inches(0.08)
    tf_b.margin_bottom = Inches(0.08)
    p_b = tf_b.paragraphs[0]
    p_b.text = headline
    p_b.font.name = "Arial"
    p_b.font.bold = True
    p_b.font.size = Pt(12 if len(headline) > 120 else 13)
    p_b.font.color.rgb = COLOR_WHITE
    p_b.alignment = PP_ALIGN.LEFT

    takeaway_y = y + headline_h + Inches(0.22)
    takeaway_h = Inches(3.05)
    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, takeaway_y, w, takeaway_h)
    box.fill.solid()
    box.fill.fore_color.rgb = COLOR_CARD_BG
    box.line.color.rgb = COLOR_CARD_BORDER
    tf_t = box.text_frame
    tf_t.word_wrap = True
    tf_t.vertical_anchor = MSO_ANCHOR.TOP
    tf_t.margin_left = Inches(0.24)
    tf_t.margin_right = Inches(0.24)
    tf_t.margin_top = Inches(0.16)
    tf_t.margin_bottom = Inches(0.12)
    p_th = tf_t.paragraphs[0]
    p_th.text = "KEY TAKEAWAYS"
    p_th.font.name = "Arial"
    p_th.font.bold = True
    p_th.font.size = Pt(10.5)
    p_th.font.color.rgb = COLOR_ROYAL_BLUE
    for item in takeaways:
        p = tf_t.add_paragraph()
        p.text = f"•  {item}"
        p.font.name = "Arial"
        p.font.size = Pt(10.5 if len(takeaways) <= 5 else 9.5)
        p.font.color.rgb = COLOR_DARK_NAVY
        p.space_before = Pt(8 if len(takeaways) <= 4 else 5.5)

    qa_y = takeaway_y + takeaway_h + Inches(0.20)
    qa_h = y + h - qa_y
    qa_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, qa_y, w, qa_h)
    qa_box.fill.solid()
    qa_box.fill.fore_color.rgb = COLOR_DARK_NAVY
    qa_box.line.color.rgb = COLOR_DARK_SLATE
    tf_q = qa_box.text_frame
    tf_q.word_wrap = True
    tf_q.vertical_anchor = MSO_ANCHOR.MIDDLE
    tf_q.margin_top = Inches(0.06)
    tf_q.margin_bottom = Inches(0.06)
    p_q = tf_q.paragraphs[0]
    p_q.text = "QUESTIONS & DISCUSSION"
    p_q.font.name = "Arial"
    p_q.font.bold = True
    p_q.font.size = Pt(16)
    p_q.font.color.rgb = COLOR_WHITE
    p_q.alignment = PP_ALIGN.CENTER
    p_qs = tf_q.add_paragraph()
    p_qs.text = "Thank you — we welcome your questions and feedback."
    p_qs.font.name = "Arial"
    p_qs.font.size = Pt(11)
    p_qs.font.color.rgb = RGBColor(203, 213, 225)
    p_qs.alignment = PP_ALIGN.CENTER

    _autofit_card_group([banner], min_body_pt=11.0, max_body_pt=14.5, max_header_pt=14.5, max_fill=0.84, allow_spacing_boost=False)
    _autofit_card_group([box], min_body_pt=10.5, max_body_pt=13.5, max_header_pt=14.5, max_fill=0.85, allow_spacing_boost=True)


def _add_confidence_assumptions_gaps_slide(
    prs: pptx.Presentation,
    schema_type: str,
    data: Dict[str, Any],
    slide_num: int,
    section_label: str = "CONFIDENCE & ASSUMPTIONS",
) -> None:
    """Renders a standardized 16:9 executive slide showing:
    1. Current assessment confidence level and why,
    2. Key assumptions made during the assessment,
    3. Evidence gaps to close and the resulting confidence level once closed.
    """
    from process_toolkit.assessment.confidence_report import build_assessment_confidence_profile

    report = build_assessment_confidence_profile(schema_type, data)
    cur = report["current_confidence"]
    proj = report["projected_confidence"]
    assumptions = report.get("assumptions") or []
    gaps = report.get("confidence_gaps") or []

    slide, x, y, w, h = _add_content_slide(
        prs,
        "Assessment Confidence, Assumptions & Evidence Gaps",
        section_label,
        slide_num,
    )

    cur_accent = (
        COLOR_TEAL if cur["label"] == "High"
        else (COLOR_AMBER_TEXT if cur["label"] == "Medium" else COLOR_RED_TEXT)
    )

    # Top KPI Strip (3 cards) — sized + capped so vertical text height fits with generous headroom
    kpi_h = Inches(1.00)
    kpi_gap = Inches(0.18)
    kpi_w = (w - kpi_gap * 2) / 3
    scope_sub = f"{cur['assessed_items_count']}/{cur['total_items_count']} {cur['item_label']} · {cur['evidence_count']} evidence"
    c1 = _add_kpi_card(
        slide, x, y, kpi_w, kpi_h,
        f"{cur['pct']:.0f}% ({cur['label']})",
        "Current Confidence",
        scope_sub,
        cur_accent,
        max_val_pt=17.5,
    )
    top_cat = assumptions[0]["category"] if assumptions else "Standard scope rules"
    c2 = _add_kpi_card(
        slide, x + kpi_w + kpi_gap, y, kpi_w, kpi_h,
        f"{len(assumptions)} Documented",
        "Key Assumptions Made",
        top_cat,
        COLOR_ROYAL_BLUE,
        max_val_pt=17.5,
    )
    delta_int = int(round(proj["delta_pct"]))
    if delta_int > 0:
        delta_txt = f"+{delta_int} pts if {len(gaps)} gap{'s' if len(gaps) != 1 else ''} closed"
    elif gaps:
        delta_txt = f"{len(gaps)} scope/maintenance item{'s' if len(gaps) != 1 else ''}"
    else:
        delta_txt = f"{cur['label']} level verified"
    c3 = _add_kpi_card(
        slide, x + (kpi_w + kpi_gap) * 2, y, kpi_w, kpi_h,
        f"{proj['pct']:.0f}% ({proj['label']})",
        "Resulting Confidence",
        delta_txt,
        COLOR_TEAL if proj["label"] == "High" else COLOR_AMBER_TEXT,
        max_val_pt=17.5,
    )

    # Middle split: Left card (Why + Assumptions) | Right table (Gaps -> Resulting Confidence)
    mid_y = y + kpi_h + Inches(0.10)
    mid_h = Inches(3.40)
    left_w = Inches(4.35)
    right_x = x + left_w + Inches(0.16)
    right_w = w - left_w - Inches(0.16)

    left_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, mid_y, left_w, mid_h)
    left_card.adjustments[0] = 0.04
    left_card.fill.solid()
    left_card.fill.fore_color.rgb = COLOR_CARD_BG
    left_card.line.color.rgb = COLOR_CARD_BORDER
    accent_bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, x + Inches(0.02), mid_y + Inches(0.10), Inches(0.06), mid_h - Inches(0.20))
    accent_bar.fill.solid()
    accent_bar.fill.fore_color.rgb = COLOR_PRIMARY_BLUE
    accent_bar.line.fill.background()

    tf = left_card.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.TOP
    tf.margin_left = Inches(0.18)
    tf.margin_right = Inches(0.14)
    tf.margin_top = Inches(0.10)
    tf.margin_bottom = Inches(0.08)

    p0 = tf.paragraphs[0]
    p0.text = "WHY THIS CONFIDENCE LEVEL"
    p0.alignment = PP_ALIGN.LEFT
    p0.font.name = "Arial"
    p0.font.size = Pt(9.2)
    p0.font.bold = True
    p0.font.color.rgb = COLOR_ROYAL_BLUE

    for r_txt in (cur.get("rationale") or [])[:3]:
        pr = tf.add_paragraph()
        pr.text = f"•  {_summarize_for_slide(r_txt, max_chars=240)}"
        pr.alignment = PP_ALIGN.LEFT
        pr.font.name = "Arial"
        pr.font.size = Pt(8.5)
        pr.font.color.rgb = COLOR_DARK_NAVY
        pr.space_before = Pt(3.0)

    p_ah = tf.add_paragraph()
    p_ah.text = "KEY ASSUMPTIONS MADE"
    p_ah.alignment = PP_ALIGN.LEFT
    p_ah.font.name = "Arial"
    p_ah.font.size = Pt(9.2)
    p_ah.font.bold = True
    p_ah.font.color.rgb = COLOR_ROYAL_BLUE
    p_ah.space_before = Pt(7.0)

    for a in assumptions[:3]:
        pa = tf.add_paragraph()
        pa.text = f"•  {a['category']}: {_summarize_for_slide(a['assumption'], max_chars=220)}"
        pa.alignment = PP_ALIGN.LEFT
        pa.font.name = "Arial"
        pa.font.size = Pt(8.3)
        pa.font.color.rgb = COLOR_DARK_SLATE
        pa.space_before = Pt(2.8)

    _autofit_card_group([left_card], min_body_pt=7.0, max_body_pt=9.2, max_header_pt=9.6, max_fill=0.94, allow_spacing_boost=False)

    # Right table: Gaps & Resulting Confidence — full complete text, single autofit pass inside mid_h
    def _concise_row_action(area_name: str, action_text: str) -> str:
        act = _summarize_for_slide(action_text, max_chars=200)
        # Avoid repeating the Area column's exact name verbatim inside the Action cell.
        quoted = f"'{area_name}'"
        if quoted in act:
            act = re.sub(rf"\b(Verify|Validate)\s+{re.escape(quoted)}\s+(controls\s+)?", r"\1 \2", act).strip()
            act = re.sub(r"\s{2,}", " ", act)
        return act

    g_headers = ["Area", "Gap & Verification Action", "Resulting"]
    if gaps:
        g_rows = [
            [
                str(g["area"]).strip(),
                f"{_summarize_for_slide(g['gap'], max_chars=180)}\nAction: {_concise_row_action(str(g['area']).strip(), g['action_to_close'])}",
                (
                    f"+{g['confidence_gain_pct']:.0f} → {g['resulting_confidence_pct']:.0f}% ({g['resulting_confidence_label']})"
                    if g["confidence_gain_pct"] > 0
                    else f"{g['resulting_confidence_pct']:.0f}% ({g['resulting_confidence_label']})"
                ),
            ]
            for g in gaps[:5]
        ]
    else:
        g_rows = [[
            "All Assessed Areas",
            f"Verified telemetry and artifacts are attached. Schedule periodic re-verification to sustain {cur['label']} confidence.",
            f"{cur['pct']:.0f}% ({cur['label']})",
        ]]
    g_widths = [Inches(1.42), right_w - Inches(2.68), Inches(1.26)]
    g_tbl = _add_styled_table(
        slide, right_x, mid_y, right_w, mid_h, g_headers, g_rows, g_widths,
        min_pt=7.0, max_pt=9.2, max_fill=0.94,
    )

    # Bottom Executive Callout Banner
    banner_y = mid_y + mid_h + Inches(0.10)
    banner_h = max(Inches(0.80), y + h - banner_y)
    if delta_int > 0 and gaps:
        banner_title = (
            f"CONFIDENCE UPLIFT (ESTIMATE): Closing {len(gaps)} gap{'s' if len(gaps) != 1 else ''} could raise confidence "
            f"from {cur['pct']:.0f}% ({cur['label']}) → {proj['pct']:.0f}% ({proj['label']}) (+{delta_int} pts)"
        )
        banner_body = f"First verification priority ({gaps[0]['id']} — {gaps[0]['area']}): {_summarize_for_slide(gaps[0]['action_to_close'], max_chars=240)}"
    elif gaps:
        banner_title = f"SCOPE & MAINTENANCE: Assessed areas at {cur['pct']:.0f}% ({cur['label']}) — {len(gaps)} item{'s' if len(gaps) != 1 else ''} to broaden coverage"
        banner_body = proj["summary"]
    else:
        banner_title = f"EVIDENCE CONFIDENCE: {cur['pct']:.0f}% ({cur['label']}) — No Material Verification Gaps Outstanding"
        banner_body = proj["summary"]

    callout = _add_executive_callout_banner(slide, x, banner_y, w, banner_h, banner_title, banner_body)
    _add_dissolve_animations(slide, [([c1, c2, c3, left_card, accent_bar, g_tbl], 1500)], click_steps=[[callout]])

    # Rich presenter notes
    notes_lines = [
        f"Current Confidence: {cur['pct']:.0f}% ({cur['label']}) -> Resulting Confidence: {proj['pct']:.0f}% ({proj['label']}).",
        "Rationale: " + " | ".join(cur.get("rationale") or []),
    ]
    if assumptions:
        notes_lines.append("Assumptions: " + " | ".join(f"{a['category']}: {a['assumption']}" for a in assumptions))
    if gaps:
        notes_lines.append(
            "Gaps: " + " | ".join(
                f"{g['id']} {g['area']} (+{g['confidence_gain_pct']:.0f} -> {g['resulting_confidence_pct']:.0f}%): {g['action_to_close']}"
                for g in gaps
            )
        )
    _append_speaker_note(slide, "\n".join(notes_lines))


# ==============================================================================
# BESPOKE DECK GENERATORS
# ==============================================================================

def generate_finops_deck(data: Dict[str, Any], process_name: str = "FinOps") -> str:
    """Builds an Executive PowerPoint presentation for a Cloud FinOps Maturity &
    Optimization Assessment (adapted from the FinOps Foundation Framework & Playbook
    under CC BY 4.0).

    Strictly renders ONLY slides, KPIs, tables, charts, and bullets backed by data
    actually captured in ``data``. Validates critical required fields upfront and
    raises ``FinOpsMissingCriticalDataError`` if critical data is missing.
    """
    from process_toolkit.finops.validation import (
        get_captured_organization_name,
        format_savings_usd,
        get_captured_roadmap_phases,
        has_captured_adoption_playbook,
        has_captured_executive_summary,
        has_captured_value,
        normalize_captured_domains,
        validate_finops_critical_data,
        with_standard_item_fields,
    )
    from process_toolkit.finops.weights import format_domain_weights_note, resolve_weights

    validate_finops_critical_data(data, artifact_label="FinOps executive deck")
    data = with_standard_item_fields(data)

    prs = _init_widescreen_presentation()

    meta = data.get("document_metadata") if isinstance(data.get("document_metadata"), dict) else {}
    assess_meta = data.get("assessment_metadata") if isinstance(data.get("assessment_metadata"), dict) else {}
    org_name = get_captured_organization_name(data) or process_name
    title = f"{org_name} — Cloud FinOps Assessment"
    subtitle = "FinOps Maturity Evaluation & Prioritized Action Plan"

    chart_bundle = None
    try:
        chart_bundle = generate_finops_chart_bundle(data)
    except Exception:
        logger.exception("Failed to generate FinOps visual chart bundle for PowerPoint deck.")

    try:
        profile = (chart_bundle or {}).get("profile") or {}
        resolved_weights = profile.get("weights") or resolve_weights(data)
        weights_note = profile.get("weights_note") or format_domain_weights_note(resolved_weights)
        sc_area_w = resolved_weights.get("scorecard_area_weights") or {}
        exec_summary = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}

        # Extract ONLY captured metrics (None when not captured — never fabricate defaults)
        overall_mat: Optional[str] = profile.get("overall_current_maturity") or (
            str(exec_summary["overall_maturity"]).strip() if has_captured_value(exec_summary.get("overall_maturity")) else None
        )
        mat_score_num = profile.get("overall_current")
        if mat_score_num is None and isinstance(exec_summary.get("maturity_score"), (int, float)):
            mat_score_num = round(float(exec_summary["maturity_score"]), 1)
        mat_score: Optional[str] = f"{mat_score_num}" if mat_score_num is not None else None

        target_score_num = profile.get("overall_target")
        if target_score_num is None and isinstance(exec_summary.get("target_maturity_score"), (int, float)):
            target_score_num = round(float(exec_summary["target_maturity_score"]), 1)
        target_score: Optional[str] = f"{target_score_num}" if target_score_num is not None else None

        bench_score_num = profile.get("overall_benchmark")
        if bench_score_num is None and isinstance(exec_summary.get("industry_benchmark_score"), (int, float)):
            bench_score_num = round(float(exec_summary["industry_benchmark_score"]), 1)
        bench_score: Optional[str] = f"{bench_score_num}" if bench_score_num is not None else None

        unweighted_num = profile.get("unweighted_current")
        unweighted_score: Optional[str] = f"{unweighted_num}" if unweighted_num is not None else mat_score

        raw_spend = exec_summary.get("annual_cloud_spend_estimate") or exec_summary.get("annual_cloud_spend")
        spend: Optional[str] = str(raw_spend).strip() if has_captured_value(raw_spend) else None
        if not spend:
            typed_spend = exec_summary.get("annual_cloud_spend_usd")
            if isinstance(typed_spend, (int, float)) and not isinstance(typed_spend, bool) and math.isfinite(typed_spend) and typed_spend >= 0:
                spend = f"${typed_spend:,.0f}"

        raw_savings = exec_summary.get("estimated_savings_percentage") or exec_summary.get("identified_savings_potential")
        savings: Optional[str] = str(raw_savings).strip() if has_captured_value(raw_savings) else None
        if not savings:
            p_min = exec_summary.get("estimated_savings_pct_min")
            p_max = exec_summary.get("estimated_savings_pct_max")
            valid_min = isinstance(p_min, (int, float)) and not isinstance(p_min, bool) and math.isfinite(p_min) and 0.0 <= p_min <= 100.0
            valid_max = isinstance(p_max, (int, float)) and not isinstance(p_max, bool) and math.isfinite(p_max) and 0.0 <= p_max <= 100.0
            if valid_min and valid_max:
                lo, hi = min(float(p_min), float(p_max)), max(float(p_min), float(p_max))
                savings = f"{lo:g}%" if lo == hi else f"{lo:g}% - {hi:g}%"
            elif valid_min:
                savings = f"{float(p_min):g}%"
            elif valid_max:
                savings = f"{float(p_max):g}%"

        savings_kpi_val = savings
        savings_kpi_sub = "Identified Waste & Rate Arbitrage"
        if savings and "(" in savings and ")" in savings:
            m_sav = re.match(r"^\s*([^(]+?)\s*\(([^)]+)\)\s*$", savings)
            if m_sav:
                savings_kpi_val = m_sav.group(1).strip()
                savings_kpi_sub = f"{m_sav.group(2).strip()} Before Validation"

        domains = normalize_captured_domains(data)
        rate_dom = domains.get("rate_optimization") if isinstance(domains.get("rate_optimization"), dict) else {}
        cov = str(rate_dom["commitment_coverage_percentage"]).strip() if has_captured_value(rate_dom.get("commitment_coverage_percentage")) else None
        util = str(rate_dom["commitment_utilization_percentage"]).strip() if has_captured_value(rate_dom.get("commitment_utilization_percentage")) else None

        # Pre-compute captured slide datasets so Agenda & slide numbers match 1:1
        bridge = (chart_bundle or {}).get("savings_bridge") or None
        # Some ratings are borrowed from a wider cloud domain, so the overall score is not final.
        score_provisional = any(
            cap.get("assessed") and cap.get("rating_inherited")
            for dom in profile.get("domains") or [] for cap in dom.get("capabilities") or []
        )
        recs_all = [r for r in (data.get("actionable_recommendations") or []) if isinstance(r, dict) and has_captured_value(r)]
        obs = [o for o in (data.get("observations_and_findings") or []) if isinstance(o, dict) and has_captured_value(o)]
        lens_assessments = [la for la in (data.get("lens_assessments") or []) if isinstance(la, dict) and has_captured_value(la)][:6]
        captured_roadmap = get_captured_roadmap_phases(data)

        # Build captured Domain Evaluations rows ONLY for domains present in data["domains"]
        def _domain_action_hint(dom_dict: Dict[str, Any], keywords: Tuple[str, ...]) -> str:
            if has_captured_value(dom_dict.get("recommendations")):
                return _summarize_for_slide(str(dom_dict["recommendations"]).strip(), 180)
            def _matches_kw(text: str) -> bool:
                for kw in keywords:
                    # Use word boundary for short tokens like "ai" so they never match inside "Raise"
                    if len(kw) <= 3:
                        if re.search(rf"\b{re.escape(kw)}\b", text):
                            return True
                    elif kw in text:
                        return True
                return False
            # Check specific capability / title first, then broader domain label
            for r in recs_all:
                r_cap_title = f"{r.get('capability') or ''} {r.get('title') or ''}".lower()
                if _matches_kw(r_cap_title):
                    t = str(r.get("title") or "").strip()
                    if t:
                        return _summarize_for_slide(t, 180)
            for r in recs_all:
                r_dom = str(r.get("domain") or "").lower()
                if _matches_kw(r_dom):
                    t = str(r.get("title") or "").strip()
                    if t:
                        return _summarize_for_slide(t, 180)
            return "—"

        from process_toolkit.finops.taxonomy import legacy_domain_effective_weight

        # Use each legacy domain's exact non-overlapping effective weight. CAP-002 (FOCUS 1.1
        # Ingestion & Anomaly Management) has no legacy domain of its own, so its weight is
        # folded into the "Cost Allocation & FOCUS" row -- dropping it would make the domain
        # weight column fall short of 100%.
        w_uuc = round(
            legacy_domain_effective_weight("cost_allocation_and_metadata", sc_area_w)
            + float(sc_area_w.get("CAP-002", 10.0)),
            1,
        )
        w_ai = round(legacy_domain_effective_weight("ai_and_data_platforms", sc_area_w), 1)
        w_bud = round(legacy_domain_effective_weight("budgeting_and_forecasting", sc_area_w), 1)
        w_ue = round(legacy_domain_effective_weight("unit_economics_and_kpis", sc_area_w), 1)
        w_rate = round(legacy_domain_effective_weight("rate_optimization", sc_area_w), 1)
        w_work = round(legacy_domain_effective_weight("workload_optimization", sc_area_w), 1)
        w_sust = round(legacy_domain_effective_weight("sustainability", sc_area_w), 1)
        w_net = round(legacy_domain_effective_weight("network_and_data_transfer", sc_area_w), 1)
        w_gov = round(legacy_domain_effective_weight("organizational_governance_and_culture", sc_area_w), 1)

        domain_rows: List[List[str]] = []
        if "cost_allocation_and_metadata" in domains:
            d = domains["cost_allocation_and_metadata"]
            alloc_pct = d.get("allocation_percentage") or d.get("allocated_spend_percentage")
            baseline = f"{alloc_pct} Allocated" if has_captured_value(alloc_pct) else (
                _truncate_word_boundary(str(d.get("tagging_policy_status")), 28) if has_captured_value(d.get("tagging_policy_status")) else "—"
            )
            mat = d.get("maturity") or d.get("maturity_level")
            domain_rows.append(["Understand Usage & Cost", "Cost Allocation & FOCUS", f"{w_uuc:.0f}%", str(mat) if has_captured_value(mat) else "—", baseline, _domain_action_hint(d, ("allocation", "tagging", "understand"))])
        if "budgeting_and_forecasting" in domains:
            d = domains["budgeting_and_forecasting"]
            var_val = d.get("historical_variance_percentage") or d.get("variance_percentage") or d.get("variance_threshold_percentage")
            baseline = f"{var_val} Variance" if has_captured_value(var_val) else (
                _truncate_word_boundary(str(d.get("forecasting_cadence")), 28) if has_captured_value(d.get("forecasting_cadence")) else "—"
            )
            mat = d.get("maturity") or d.get("maturity_level")
            domain_rows.append(["Quantify Business Value", "Forecasting & Budgeting", f"{w_bud:.0f}%", str(mat) if has_captured_value(mat) else "—", baseline, _domain_action_hint(d, ("forecast", "budget", "quantify"))])
        if "unit_economics_and_kpis" in domains:
            d = domains["unit_economics_and_kpis"]
            ue_val = d.get("primary_unit_metrics") or d.get("unit_economic_tracking_maturity")
            baseline = _truncate_word_boundary(str(ue_val), 28) if has_captured_value(ue_val) else "—"
            mat = d.get("maturity") or d.get("maturity_level")
            domain_rows.append(["Quantify Business Value", "Unit Economics & KPIs", f"{w_ue:.0f}%", str(mat) if has_captured_value(mat) else "—", baseline, _domain_action_hint(d, ("unit", "value", "kpi", "margin"))])
        if "rate_optimization" in domains:
            d = domains["rate_optimization"]
            baseline = f"{cov} Coverage" if cov else (f"{util} Util" if util else "—")
            mat = d.get("maturity") or d.get("maturity_level")
            domain_rows.append(["Optimize Usage & Cost", "Rate & Commitment Coverage", f"{w_rate:.0f}%", str(mat) if has_captured_value(mat) else "—", baseline, _domain_action_hint(d, ("rate", "commit", "savings plan"))])
        if "workload_optimization" in domains:
            d = domains["workload_optimization"]
            cpu = d.get("average_cpu_utilization")
            baseline = f"{cpu} Avg CPU" if has_captured_value(cpu) else (
                _truncate_word_boundary(str(d.get("compute_rightsizing_cadence")), 28) if has_captured_value(d.get("compute_rightsizing_cadence")) else "—"
            )
            mat = d.get("maturity") or d.get("maturity_level")
            domain_rows.append(["Optimize Usage & Cost", "Workload Rightsizing & Waste", f"{w_work:.0f}%", str(mat) if has_captured_value(mat) else "—", baseline, _domain_action_hint(d, ("usage optimization", "workload", "rightsizing", "waste"))])
        if "network_and_data_transfer" in domains:
            d = domains["network_and_data_transfer"]
            egr = d.get("egress_spend_percentage")
            baseline = f"{egr} Egress" if has_captured_value(egr) else (
                _truncate_word_boundary(str(d.get("private_connectivity_status")), 28) if has_captured_value(d.get("private_connectivity_status")) else "—"
            )
            mat = d.get("maturity") or d.get("maturity_level")
            domain_rows.append(["Optimize Usage & Cost", "Network & Egress", f"{w_net:.0f}%", str(mat) if has_captured_value(mat) else "—", baseline, _domain_action_hint(d, ("architecting", "network", "egress", "cross-az"))])
        if "ai_and_data_platforms" in domains:
            d = domains["ai_and_data_platforms"]
            ai_g = d.get("ai_spend_tracking_granularity") or d.get("ai_unit_cost_metric")
            baseline = _summarize_for_slide(str(ai_g), 75) if has_captured_value(ai_g) else "—"
            mat = d.get("maturity") or d.get("maturity_level")
            domain_rows.append(["Understand Usage & Cost", "AI & Data Platforms", f"{w_ai:.0f}%", str(mat) if has_captured_value(mat) else "—", baseline, _domain_action_hint(d, ("ai", "genai", "token", "data platform", "infracost"))])
        if "organizational_governance_and_culture" in domains:
            d = domains["organizational_governance_and_culture"]
            focp_raw = d.get("focp_certified_engineers_count") or d.get("finops_certified_practitioners_count") or d.get("finops_operating_model")
            if has_captured_value(focp_raw):
                focp_str = str(focp_raw).strip()
                m_focp = re.search(r"(\d+)\s+(?:Certified\s+)?Practitioners?", focp_str, re.IGNORECASE)
                if m_focp:
                    focp_display = f"{m_focp.group(1)} FOCP Certified"
                elif focp_str.isdigit() and (d.get("focp_certified_engineers_count") or d.get("finops_certified_practitioners_count")):
                    focp_display = f"{focp_str} FOCP Certified"
                else:
                    focp_display = _summarize_for_slide(focp_str, 75)
            else:
                focp_display = "—"
            mat = d.get("maturity") or d.get("maturity_level")
            domain_rows.append(["Manage the FinOps Practice", "Operating Model & Culture", f"{w_gov:.0f}%", str(mat) if has_captured_value(mat) else "—", focp_display, _domain_action_hint(d, ("governance", "culture", "practice", "tagging", "okr"))])
        if "sustainability" in domains:
            d = domains["sustainability"]
            em = d.get("emissions_tracking_status") or d.get("green_region_policy")
            em_s = str(em).strip() if has_captured_value(em) else ""
            baseline = _summarize_for_slide(em_s, 75) if em_s else "—"
            mat = d.get("maturity") or d.get("maturity_level")
            domain_rows.append(["Optimize Usage & Cost", "Sustainability & Carbon", f"{w_sust:.0f}%", str(mat) if has_captured_value(mat) else "—", baseline, _domain_action_hint(d, ("sustain", "carbon", "green", "esg"))])

        # Build captured KPI cards for Executive Summary slide
        exec_kpis: List[Tuple[str, str, str, Any]] = []
        if spend:
            exec_kpis.append((spend, "Annual Cloud Spend", "Captured Cloud Footprint", COLOR_ROYAL_BLUE))
        if mat_score or overall_mat:
            mat_val = f"{overall_mat} ({mat_score})" if (overall_mat and mat_score) else (overall_mat or f"{mat_score}/5.0")
            sub_parts = []
            if target_score:
                sub_parts.append(f"Target {target_score}")
            if bench_score:
                sub_parts.append(f"Bench {bench_score}")
            exec_kpis.append((mat_val, "Weighted Score (Provisional)" if score_provisional else "Weighted Maturity Score", " | ".join(sub_parts) or "FinOps Assessment", COLOR_PRIMARY_BLUE))
        if savings_kpi_val:
            exec_kpis.append((savings_kpi_val, "Est. Savings (Unvalidated)", savings_kpi_sub, COLOR_TEAL))
        if cov or util:
            cov_util_val = f"{cov} / {util}" if (cov and util) else (cov or util or "")
            cov_util_lbl = "Commitment Coverage / Util" if (cov and util) else ("Commitment Coverage" if cov else "Commitment Utilization")
            exec_kpis.append((cov_util_val, cov_util_lbl, "RI / Savings Plans / CUDs", COLOR_INDIGO))

        takeaway_captured = str(exec_summary["executive_takeaway"]).strip() if has_captured_value(exec_summary.get("executive_takeaway")) else None
        strengths_captured = [str(s).strip() for s in (exec_summary.get("key_strengths") or []) if has_captured_value(s)]
        gaps_captured = [str(g).strip() for g in (exec_summary.get("critical_gaps") or []) if has_captured_value(g)]

        # Captured governance points (strictly from captured governance domain / adoption_playbook)
        gov_dom = domains.get("organizational_governance_and_culture") if isinstance(domains.get("organizational_governance_and_culture"), dict) else {}
        pb_dict = data.get("adoption_playbook") if isinstance(data.get("adoption_playbook"), dict) else {}
        gov_points: List[Tuple[str, str]] = []
        for g_label, g_val in (
            ("FinOps Operating Model", pb_dict.get("organizational_home") or gov_dom.get("finops_operating_model")),
            ("Cross-Functional Alignment", gov_dom.get("cross_functional_alignment")),
            ("Cloud Policy Guardrails", gov_dom.get("cloud_policy_guardrails") or gov_dom.get("engineering_cost_visibility")),
            ("OCM & Federated Pacing", pb_dict.get("ocm_stage") or pb_dict.get("federated_pacing_notes") or gov_dom.get("ocm_and_federated_pacing")),
            ("Enablement & Certification", gov_dom.get("enablement_and_training") or gov_dom.get("finops_certified_practitioners_count")),
        ):
            if has_captured_value(g_val):
                gov_points.append((g_label, str(g_val).strip()))

        imm_actions: List[Tuple[str, str]] = []
        for r_i, rec_item in enumerate(recs_all[:4], start=1):
            r_title = str(rec_item.get("title") or "").strip()
            if not r_title:
                continue
            raw_plan = rec_item.get("action_plan")
            if isinstance(raw_plan, list):
                r_plan = [
                    str(
                        step.get("detail") or step.get("step") or step.get("description") or step.get("title") or step.get("action") or ""
                        if isinstance(step, dict)
                        else step
                    ).strip()
                    for step in raw_plan
                    if step is not None
                ]
                r_plan = [s for s in r_plan if s]
            else:
                r_plan = [s.strip() for s in str(raw_plan or "").strip().splitlines() if s.strip()]
            first_step = re.sub(r"^\s*\d+\.\s*", "", r_plan[0]).strip() if r_plan else ""
            r_imp = str(rec_item.get("financial_impact") or "").strip()
            r_hor = str(rec_item.get("horizon") or "").strip()
            r_desc = first_step or (f"Target impact: {r_imp}" + (f" ({r_hor})" if r_hor else "") if r_imp else "")
            if r_imp and r_desc and r_imp.lower() not in r_desc.lower():
                r_desc = f"{r_desc} ({r_imp})"
            imm_actions.append((f"{r_i}. {r_title}", r_desc))

        # Parse 5-lens data if captured
        parsed_lenses = [extract_lens_scores_0_to_20(la) for la in lens_assessments] if lens_assessments else []

        # Determine exact slides to include (no empty or fabricated slides!)
        include_exec_summary = has_captured_executive_summary(data) and bool(
            exec_kpis or takeaway_captured or strengths_captured or gaps_captured
        )
        include_maturity_overview = bool(chart_bundle and chart_bundle.get("executive_overview") and os.path.isfile(chart_bundle["executive_overview"]))
        include_weighting_model = bool(chart_bundle and chart_bundle.get("weighting_model") and os.path.isfile(chart_bundle["weighting_model"]))
        cap_grid_path = (chart_bundle or {}).get("capability_grid") or (chart_bundle or {}).get("full_dashboard")
        include_capability_grid = bool(cap_grid_path and os.path.isfile(cap_grid_path))
        include_waterfall = bool(bridge and chart_bundle and chart_bundle.get("savings_waterfall") and os.path.isfile(chart_bundle["savings_waterfall"]))
        include_efficiency_scenario = bool(chart_bundle and chart_bundle.get("efficiency_scenario") and os.path.isfile(chart_bundle["efficiency_scenario"]))
        include_domain_eval = bool(domain_rows)
        include_5lens_bar = bool(lens_assessments)
        include_5lens_radar = bool(parsed_lenses and chart_bundle and chart_bundle.get("lens_radar") and os.path.isfile(chart_bundle["lens_radar"]))
        include_gaps = bool(obs)
        include_roi_matrix = bool(recs_all and chart_bundle and chart_bundle.get("roi_matrix") and os.path.isfile(chart_bundle["roi_matrix"]))
        include_recs_table = bool(recs_all)
        include_roadmap = bool(captured_roadmap)
        include_adoption_playbook = bool(has_captured_adoption_playbook(data) and chart_bundle and chart_bundle.get("adoption_playbook") and os.path.isfile(chart_bundle["adoption_playbook"]))
        include_governance_next = bool(gov_points or imm_actions)

        # Build dynamic Agenda list matching ONLY the slides actually generated
        agenda_items: List[str] = []
        if include_exec_summary:
            agenda_items.append("Executive Summary & Cloud Financial Baseline")
        if include_maturity_overview:
            agenda_items.append("FinOps Foundation Maturity Overview vs. Illustrative Benchmark")
        if include_weighting_model:
            agenda_items.append("Scoring Methodology & Capability Weighting Model")
        if include_capability_grid:
            agenda_items.append("FinOps Capability Maturity Breakdown (Assessed Scope)")
        if include_waterfall:
            agenda_items.append("Savings Opportunity: Quantified vs. Not Yet Scoped")
        if include_efficiency_scenario:
            agenda_items.append("12-Month Modeled Efficiency Scenario")
        if include_domain_eval:
            agenda_items.append("FinOps Framework Domain Evaluations")
        if include_5lens_bar:
            agenda_items.append("5-Lens Capability Maturity: Current vs. Target Scores")
        if include_5lens_radar:
            agenda_items.append("5-Lens Maturity Radar & Root-Cause Bottleneck Dashboard")
        agenda_items.append("Assessment Confidence, Assumptions & Evidence Gaps")
        if include_gaps:
            agenda_items.append("Critical Vulnerabilities & Governance Gaps")
        if include_roi_matrix:
            agenda_items.append("ROI vs. Implementation Effort Prioritization Matrix")
        if include_recs_table:
            agenda_items.append("Prioritized Recommendations Backlog")
        if include_roadmap:
            agenda_items.append("Phased Implementation Timeline & Value Realization")
        if include_adoption_playbook:
            agenda_items.append("FinOps Adoption Playbook & Change Management (OCM)")
        if include_governance_next:
            agenda_items.append("Governance Framework & Immediate Next Steps")
        agenda_items.append("Summary, Conclusion & Q&A")

        # -------------------------------------------------------------------------
        # SLIDE 1: COVER
        # -------------------------------------------------------------------------
        metadata_cards: List[Tuple[str, str]] = [("Client / Organization", org_name)]
        assessor_val = meta.get("assessor") or meta.get("assessment_lead") or assess_meta.get("assessor")
        if has_captured_value(assessor_val):
            metadata_cards.append(("Lead Assessor", str(assessor_val)))
        date_val = meta.get("assessment_date") or assess_meta.get("assessment_date")
        if has_captured_value(date_val):
            metadata_cards.append(("Date", str(date_val)))
        scope_val = meta.get("scope") or meta.get("assessment_scope") or assess_meta.get("scope")
        if has_captured_value(scope_val):
            metadata_cards.append(("Cloud Scope", _summarize_list_like_text(scope_val, max_chars=160)))

        badge: Optional[str] = None
        if overall_mat and mat_score:
            badge_parts = [f"{overall_mat.upper()} MATURITY", f"{'Provisional' if score_provisional else 'Weighted'} {mat_score}"]
            if target_score:
                badge_parts[-1] += f" -> Target {target_score} / 5.0"
            else:
                badge_parts[-1] += " / 5.0"
            if bench_score:
                badge_parts[-1] += f"  (Benchmark {bench_score})"
            badge = "  |  ".join(badge_parts)
        elif overall_mat:
            badge = f"{overall_mat.upper()} MATURITY ASSESSMENT"
        elif spend:
            badge = f"ASSESSED CLOUD SPEND: {spend}"

        finops_cover_footnote = (
            "Attribution (CC BY 4.0): Framework taxonomy, maturity model, and adoption playbook concepts adapted from the "
            "FinOps Foundation (https://www.finops.org/) under Creative Commons Attribution 4.0 International (CC BY 4.0). "
            "Independent assessment output — not affiliated with, endorsed by, or certified by the FinOps Foundation."
        )
        finops_slide_footer = (
            "FinOps Advisory | Adapted from FinOps Foundation Framework & Playbook (CC BY 4.0) — Independent, not FinOps Foundation-endorsed"
        )
        _add_cover_slide(
            prs,
            title,
            subtitle,
            "CLOUD FINANCIAL MANAGEMENT (FINOPS ASSESSMENT)",
            metadata_cards,
            badge,
            footnote=finops_cover_footnote,
        )

        # -------------------------------------------------------------------------
        # SLIDE 2: DYNAMIC AGENDA
        # -------------------------------------------------------------------------
        _add_agenda_slide(prs, agenda_items, "CLOUD FINANCIAL MANAGEMENT (FINOPS)", 2)

        slide_num = 2

        def _next_slide_num() -> int:
            nonlocal slide_num
            slide_num += 1
            return slide_num

        assessed_prof_doms = [d for d in (profile.get("domains") or []) if d.get("assessed") and d.get("current_score") is not None]
        lowest_dom = min(assessed_prof_doms, key=lambda d: float(d["current_score"])) if assessed_prof_doms else None
        highest_dom = max(assessed_prof_doms, key=lambda d: float(d["current_score"])) if assessed_prof_doms else None
        dw_map = resolved_weights.get("domain_weights") or {}

        # -------------------------------------------------------------------------
        # EXECUTIVE SUMMARY & FINANCIAL KPI SCORECARD (only captured items)
        # -------------------------------------------------------------------------
        if include_exec_summary:
            slide, x, y, w, h = _add_content_slide(prs, "Executive Summary & Cloud Financial Baseline", "FINOPS OVERVIEW", _next_slide_num())

            cursor_y = y
            if exec_kpis:
                n_kpis = len(exec_kpis)
                gap_k = Inches(0.2)
                kpi_w = (w - gap_k * (n_kpis - 1)) / n_kpis
                kpi_h = Inches(1.22)
                for idx_k, (k_val, k_lbl, k_sub, k_col) in enumerate(exec_kpis):
                    _add_kpi_card(slide, x + (kpi_w + gap_k) * idx_k, cursor_y, kpi_w, kpi_h, k_val, k_lbl, k_sub, k_col)
                cursor_y += kpi_h + Inches(0.18)

            has_bottom_cards = bool(strengths_captured or gaps_captured)
            if takeaway_captured:
                h_narrative = Inches(1.74) if has_bottom_cards else (y + h - cursor_y)
                box_narrative = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, cursor_y, w, h_narrative)
                box_narrative.fill.solid()
                box_narrative.fill.fore_color.rgb = COLOR_CARD_BG
                box_narrative.line.color.rgb = COLOR_CARD_BORDER
                tf_n = box_narrative.text_frame
                tf_n.word_wrap = True
                tf_n.vertical_anchor = MSO_ANCHOR.TOP
                tf_n.margin_left = Inches(0.18)
                tf_n.margin_right = Inches(0.18)
                tf_n.margin_top = Inches(0.10)
                tf_n.margin_bottom = Inches(0.08)
                p_n_title = tf_n.paragraphs[0]
                p_n_title.text = "EXECUTIVE TAKEAWAY & STRATEGIC FINDINGS"
                p_n_title.font.name = "Arial"
                p_n_title.font.size = Pt(9.5)
                p_n_title.font.bold = True
                p_n_title.font.color.rgb = COLOR_ROYAL_BLUE
                p_n_body = tf_n.add_paragraph()
                p_n_body.text = takeaway_captured
                p_n_body.font.name = "Arial"
                p_n_body.font.size = Pt(9.2 if len(takeaway_captured) > 360 else 10.0)
                p_n_body.font.color.rgb = COLOR_DARK_NAVY
                p_n_body.space_before = Pt(4)
                _autofit_card_group([box_narrative], min_body_pt=10.0, max_body_pt=13.0, max_header_pt=13.5, max_fill=0.86)
                cursor_y += h_narrative + Inches(0.16)

            if has_bottom_cards:
                col_h = max(Inches(1.6), y + h - cursor_y)
                bottom_cards = []
                if strengths_captured and gaps_captured:
                    col_w = (w - Inches(0.3)) / 2
                    s_x, s_w = x, col_w
                    g_x, g_w = x + col_w + Inches(0.3), col_w
                elif strengths_captured:
                    s_x, s_w = x, w
                    g_x, g_w = x, 0
                else:
                    s_x, s_w = x, 0
                    g_x, g_w = x, w

                if strengths_captured:
                    box_s = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, s_x, cursor_y, s_w, col_h)
                    box_s.fill.solid()
                    box_s.fill.fore_color.rgb = COLOR_GREEN_FILL
                    box_s.line.color.rgb = COLOR_GREEN_TEXT
                    tf_s = box_s.text_frame
                    tf_s.word_wrap = True
                    tf_s.vertical_anchor = MSO_ANCHOR.TOP
                    tf_s.margin_left = Inches(0.16)
                    tf_s.margin_right = Inches(0.16)
                    tf_s.margin_top = Inches(0.10)
                    tf_s.margin_bottom = Inches(0.08)
                    p_s_h = tf_s.paragraphs[0]
                    p_s_h.text = "✓ KEY OBSERVED STRENGTHS"
                    p_s_h.font.bold = True
                    p_s_h.font.size = Pt(9.5)
                    p_s_h.font.color.rgb = COLOR_GREEN_TEXT
                    for s_item in strengths_captured[:3]:
                        p = tf_s.add_paragraph()
                        p.text = f"• {s_item}"
                        p.font.size = Pt(8.8)
                        p.font.color.rgb = COLOR_DARK_NAVY
                        p.space_before = Pt(4)
                    bottom_cards.append(box_s)

                if gaps_captured:
                    box_g = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, g_x, cursor_y, g_w, col_h)
                    box_g.fill.solid()
                    box_g.fill.fore_color.rgb = COLOR_RED_FILL
                    box_g.line.color.rgb = COLOR_RED_TEXT
                    tf_g = box_g.text_frame
                    tf_g.word_wrap = True
                    tf_g.vertical_anchor = MSO_ANCHOR.TOP
                    tf_g.margin_left = Inches(0.16)
                    tf_g.margin_right = Inches(0.16)
                    tf_g.margin_top = Inches(0.10)
                    tf_g.margin_bottom = Inches(0.08)
                    p_g_h = tf_g.paragraphs[0]
                    p_g_h.text = "⚠ CRITICAL VULNERABILITIES & BOTTLENECKS"
                    p_g_h.font.bold = True
                    p_g_h.font.size = Pt(9.5)
                    p_g_h.font.color.rgb = COLOR_RED_TEXT
                    for g_item in gaps_captured[:3]:
                        p = tf_g.add_paragraph()
                        p.text = f"• {g_item}"
                        p.font.size = Pt(8.8)
                        p.font.color.rgb = COLOR_DARK_NAVY
                        p.space_before = Pt(4)
                    bottom_cards.append(box_g)

                if bottom_cards:
                    _autofit_card_group(bottom_cards, min_body_pt=10.0, max_body_pt=12.5, max_header_pt=13.5, max_fill=0.86)

        # -------------------------------------------------------------------------
        # FINOPS MATURITY OVERVIEW vs. PEER BENCHMARK (VISUAL GAUGES)
        # -------------------------------------------------------------------------
        if include_maturity_overview:
            slide, x, y, w, h = _add_content_slide(
                prs, "FinOps Foundation Maturity Overview vs. Illustrative Benchmark", "BENCHMARKING", _next_slide_num()
            )
            pic_s4 = _add_contained_picture(slide, chart_bundle["executive_overview"], x, y - Inches(0.02), w, Inches(4.30))
            if mat_score_num is not None and bench_score_num is not None:
                if mat_score_num > bench_score_num:
                    bench_clause = f"you are ahead of the {bench_score} illustrative reference benchmark"
                elif mat_score_num < bench_score_num:
                    bench_clause = f"you are behind the {bench_score} illustrative reference benchmark"
                else:
                    bench_clause = f"you are at parity with the {bench_score} illustrative reference benchmark"
            else:
                bench_clause = "assessed maturity is summarized above"

            tgt_clause = f" toward your {target_score} goal" if target_score else ""
            s4_headline = (
                f"STRATEGIC IMPLICATION: At {mat_score} out of 5.0 ({overall_mat}), {bench_clause} — "
                f"improving {lowest_dom['title']} ({lowest_dom['current_score']:.1f}) offers the biggest jump{tgt_clause}."
                if (lowest_dom and mat_score and overall_mat)
                else f"STRATEGIC IMPLICATION: At {mat_score or overall_mat}, {bench_clause}{tgt_clause}."
            )
            s4_sub = (
                f"Scores reflect assessed domains ({len(assessed_prof_doms)} of 4 domains assessed; {weights_note})."
                if assessed_prof_doms
                else "Maturity ratings reflect captured executive summary scores."
            )
            callout_s4 = _add_executive_callout_banner(slide, x, y + Inches(4.36), w, Inches(1.06), s4_headline, s4_sub)
            _add_dissolve_animations(slide, [([pic_s4], 1500)], click_steps=[[callout_s4]])

        # -------------------------------------------------------------------------
        # SCORING METHODOLOGY & CAPABILITY WEIGHTING MODEL
        # -------------------------------------------------------------------------
        if include_weighting_model:
            slide, x, y, w, h = _add_content_slide(
                prs, "Scoring Methodology & Capability Weighting Model", "WEIGHTING MODEL", _next_slide_num()
            )
            pic_s5 = _add_contained_picture(slide, chart_bundle["weighting_model"], x, y - Inches(0.05), w, Inches(3.88))

            w_card_y = y + Inches(3.92)
            w_card_h = y + h - w_card_y
            w_col_w = (w - Inches(0.25)) / 2

            opt_w = float(dw_map.get("optimize_usage_and_cost", 30.0))
            uuc_w = float(dw_map.get("understand_usage_and_cost", 25.0))
            val_w = float(dw_map.get("quantify_business_value", 25.0))
            prac_w = float(dw_map.get("manage_finops_practice", 20.0))
            direct_spend_w = round(opt_w + uuc_w + val_w)

            w_left = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, w_card_y, w_col_w, w_card_h)
            w_left.fill.solid()
            w_left.fill.fore_color.rgb = COLOR_CARD_BG
            w_left.line.color.rgb = COLOR_PRIMARY_BLUE
            tf_wl = w_left.text_frame
            tf_wl.word_wrap = True
            tf_wl.vertical_anchor = MSO_ANCHOR.TOP
            tf_wl.margin_left = Inches(0.14)
            tf_wl.margin_right = Inches(0.14)
            tf_wl.margin_top = Inches(0.08)
            tf_wl.margin_bottom = Inches(0.06)

            pwl_h = tf_wl.paragraphs[0]
            pwl_h.text = (
                f"KEY TAKEAWAY — WEIGHTED SCORE {mat_score} vs. UNWEIGHTED {unweighted_score}"
                if (mat_score and unweighted_score)
                else "KEY TAKEAWAY — CAPABILITY WEIGHTING MODEL"
            )
            pwl_h.font.bold = True
            pwl_h.font.size = Pt(9.2)
            pwl_h.font.color.rgb = COLOR_ROYAL_BLUE
            pwl_h.alignment = PP_ALIGN.LEFT

            pwl_rat = tf_wl.add_paragraph()
            pwl_rat.text = (
                f"The three domains that directly control cloud spending carry {direct_spend_w:.0f}% of the weight, "
                f"while internal practice governance carries {prac_w:.0f}%. Unassessed capabilities are excluded and "
                f"remaining weights normalize automatically to 100%."
            )
            pwl_rat.font.size = Pt(8.5)
            pwl_rat.font.color.rgb = COLOR_DARK_NAVY
            pwl_rat.space_before = Pt(4)
            pwl_rat.alignment = PP_ALIGN.LEFT

            w_right = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x + w_col_w + Inches(0.25), w_card_y, w_col_w, w_card_h)
            w_right.fill.solid()
            w_right.fill.fore_color.rgb = COLOR_CARD_BG
            w_right.line.color.rgb = COLOR_TEAL
            tf_wr = w_right.text_frame
            tf_wr.word_wrap = True
            tf_wr.vertical_anchor = MSO_ANCHOR.TOP
            tf_wr.margin_left = Inches(0.14)
            tf_wr.margin_right = Inches(0.14)
            tf_wr.margin_top = Inches(0.08)
            tf_wr.margin_bottom = Inches(0.06)

            pwr_h = tf_wr.paragraphs[0]
            pwr_h.text = "BUILT-IN PROFILES & HOW TO ADJUST WEIGHTS"
            pwr_h.font.bold = True
            pwr_h.font.size = Pt(9.2)
            pwr_h.font.color.rgb = COLOR_TEAL
            pwr_h.alignment = PP_ALIGN.LEFT

            for pb_txt in (
                "Built-in profiles: Enterprise Default, Regulated Banking (higher governance weight), Cost Sprint (45% optimization), or Equal.",
                "Easy to tailor: Change any weight in Excel ('Capability Weights & Config') or ask the FinOps Consultant — totals stay at 100%.",
            ):
                p_b = tf_wr.add_paragraph()
                p_b.text = f"• {pb_txt}"
                p_b.font.size = Pt(8.5)
                p_b.font.color.rgb = COLOR_DARK_NAVY
                p_b.space_before = Pt(3)
                p_b.alignment = PP_ALIGN.LEFT

            _autofit_card_group([w_left, w_right], min_body_pt=9.0, max_body_pt=11.0, max_header_pt=11.5, max_fill=0.88)
            _add_dissolve_animations(slide, [([pic_s5], 1500)], click_steps=[[w_left, w_right]])

        # -------------------------------------------------------------------------
        # CAPABILITY MATURITY BREAKDOWN (ASSESSED CAPABILITIES)
        # -------------------------------------------------------------------------
        if include_capability_grid:
            assessed_cap_n = profile.get("assessed_capability_count", 0)
            assessed_dom_n = len(assessed_prof_doms)
            grid_title = (
                "FinOps Capability Maturity Breakdown (4 Domains × 22 Capabilities)"
                if assessed_dom_n == 4 and assessed_cap_n == 22
                else f"FinOps Capability Maturity Breakdown ({assessed_dom_n} Domain{'s' if assessed_dom_n != 1 else ''}, {assessed_cap_n} Assessed Capabilit{'ies' if assessed_cap_n != 1 else 'y'})"
            )
            slide, x, y, w, h = _add_content_slide(prs, grid_title, "CAPABILITY BREAKDOWN", _next_slide_num())
            pic_s6 = slide.shapes.add_picture(cap_grid_path, x, y - Inches(0.06), width=w)
            max_h_s6 = Inches(4.60)
            if pic_s6.height > max_h_s6:
                ratio = max_h_s6 / pic_s6.height
                pic_s6.height = int(max_h_s6)
                pic_s6.width = int(pic_s6.width * ratio)
            pic_s6.left = int(x + (w - pic_s6.width) / 2)
            if highest_dom and lowest_dom and highest_dom["key"] != lowest_dom["key"]:
                s6_headline = (
                    f"KEY TAKEAWAY: {highest_dom['title']} is your strongest assessed area ({highest_dom['current_score']:.1f}/5.0), "
                    f"while {lowest_dom['title']} ({lowest_dom['current_score']:.1f}/5.0) has the most room to improve."
                )
            elif highest_dom:
                s6_headline = f"KEY TAKEAWAY: {highest_dom['title']} scored {highest_dom['current_score']:.1f}/5.0 across assessed capabilities."
            else:
                s6_headline = "KEY TAKEAWAY: Blue bars show current maturity and Green bars show target goals across assessed capabilities."
            callout_s6 = _add_executive_callout_banner(
                slide, x, y + Inches(4.60), w, Inches(0.86),
                s6_headline,
                "How to read the bars: Blue shows current rating, Green shows target state, and the dark tick marks the illustrative reference benchmark.",
            )
            _add_dissolve_animations(slide, [([pic_s6], 1500)], click_steps=[[callout_s6]])

        # -------------------------------------------------------------------------
        # CFO CLOUD SPEND & ADDRESSABLE SAVINGS WATERFALL BRIDGE
        # -------------------------------------------------------------------------
        if include_waterfall:
            slide, x, y, w, h = _add_content_slide(
                prs, "Savings Opportunity: Quantified vs. Not Yet Scoped", "FINANCIAL IMPACT", _next_slide_num()
            )
            pic_s7 = _add_contained_picture(slide, chart_bundle["savings_waterfall"], x, y - Inches(0.02), w, Inches(4.42))
            b_rec = bridge.get("near_term_rec_savings_m", 0.0)
            savings_label = savings or bridge["savings_range_label"]
            s7_headline = (
                f"BOTTOM-LINE IMPACT: {format_savings_usd(b_rec * 1e6)}/yr gross is quantified in recommendations, out of an unvalidated estimate of {savings_label}."
                if b_rec > 0 else f"BOTTOM-LINE IMPACT: no savings are quantified in recommendations yet. The estimate of {savings_label} is unvalidated."
            )
            s7_body = (
                "Gross adds up the recommendations before any overlap is removed, so net savings may be lower. "
                "Leave the unscoped part out of budgets until a recommendation supports it."
            )
            callout_s7 = _add_executive_callout_banner(slide, x, y + Inches(4.50), w, Inches(0.92), s7_headline, s7_body)
            _add_dissolve_animations(slide, [([pic_s7], 1500)], click_steps=[[callout_s7]])

        # -------------------------------------------------------------------------
        # 12-MONTH MODELED EFFICIENCY SCENARIO (independent what-if simulation,
        # additive to -- never replacing -- the assessor-captured waterfall above)
        # -------------------------------------------------------------------------
        if include_efficiency_scenario:
            from process_toolkit.finops.simulation import simulate_finops_savings_and_risk

            slide, x, y, w, h = _add_content_slide(
                prs, "12-Month Modeled Efficiency Scenario", "MODELED SCENARIO", _next_slide_num()
            )
            pic_sc = _add_contained_picture(slide, chart_bundle["efficiency_scenario"], x, y - Inches(0.02), w, Inches(4.44))
            sim = simulate_finops_savings_and_risk(data)
            sim_pct = sim.get("effective_savings_percentage", "")
            sim_cash_k = float(sim.get("total_first_year_cash_savings", 0) or 0) / 1_000.0
            sim_head = (
                f"CONSERVATIVE WHAT-IF MODEL (Independent What-If Simulation — Workload + Netted Commitments to 80% Only): "
                f"${sim.get('projected_annual_savings', 0) / 1_000_000:.2f}M/yr exit run-rate ({sim_pct}) | "
                f"${sim_cash_k:,.0f}K Year-1 cumulative cash."
            )
            sim_body = (
                "Narrower scope than the Executive Summary's savings range: applies sequential netting (workload waste recapture first, "
                "then commitment gap to 80%) and excludes DB reservations, licensing, network egress, and architecture initiatives. "
                "Illustrative and does not override the Executive Summary's own assessor-captured savings range shown earlier in this deck."
            )
            callout_sc = _add_executive_callout_banner(slide, x, y + Inches(4.50), w, Inches(0.92), sim_head, sim_body)
            _add_dissolve_animations(slide, [([pic_sc], 1500)], click_steps=[[callout_sc]])

        # -------------------------------------------------------------------------
        # FINOPS FRAMEWORK DOMAIN EVALUATIONS (CAPTURED DOMAINS ONLY)
        # -------------------------------------------------------------------------
        if include_domain_eval:
            slide, x, y, w, h = _add_content_slide(prs, "FinOps Framework Domain Evaluations", "MATURITY MATRIX", _next_slide_num())

            t_headers = ["FinOps Domain", "Capability Scope", "Weight", "Maturity", "Observed Baseline", "Strategic Priority Action"]
            t_widths = [Inches(2.35), Inches(2.2), Inches(0.8), Inches(1.15), Inches(1.75), Inches(3.45)]
            t_alignments = [PP_ALIGN.LEFT, PP_ALIGN.LEFT, PP_ALIGN.CENTER, PP_ALIGN.CENTER, PP_ALIGN.LEFT, PP_ALIGN.LEFT]
            table_h = min(Inches(4.55), Inches(0.55 + len(domain_rows) * 0.50))
            _add_styled_table(slide, x, y, w, table_h, t_headers, domain_rows, t_widths, col_alignments=t_alignments)

            w7_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y + Inches(4.74), w, Inches(0.70))
            w7_box.fill.solid()
            w7_box.fill.fore_color.rgb = COLOR_CARD_BG
            w7_box.line.color.rgb = COLOR_CARD_BORDER
            tf_w7 = w7_box.text_frame
            tf_w7.word_wrap = True
            tf_w7.vertical_anchor = MSO_ANCHOR.MIDDLE
            tf_w7.margin_left = Inches(0.16)
            tf_w7.margin_right = Inches(0.16)
            tf_w7.margin_top = Inches(0.06)
            tf_w7.margin_bottom = Inches(0.06)
            pw7 = tf_w7.paragraphs[0]
            pw7.text = f"WEIGHTING NOTE: {weights_note} — Adjust weights anytime via the FinOps Consultant Agent or Excel 'Capability Weights & Config' tab."
            pw7.font.size = Pt(8.2)
            pw7.font.bold = True
            pw7.font.color.rgb = COLOR_ROYAL_BLUE
            pw7.alignment = PP_ALIGN.LEFT
            _autofit_card_group([w7_box], min_body_pt=9.0, max_body_pt=11.0, max_header_pt=11.0, max_fill=0.84, allow_spacing_boost=False)

        # -------------------------------------------------------------------------
        # 5-LENS CAPABILITY MATURITY ANALYSIS (ONLY WHEN CAPTURED)
        # -------------------------------------------------------------------------
        if include_5lens_bar:
            slide, x, y, w, h = _add_content_slide(
                prs, "5-Lens Capability Maturity: Current vs. Target Scores (0-20 pts)", "5-LENS ASSESSMENT", _next_slide_num()
            )
            raw_cap_names = [str(la.get("capability") or f"Capability {i + 1}").strip() for i, la in enumerate(lens_assessments)]
            cap_counts: Dict[str, int] = {}
            for cn in raw_cap_names:
                cap_counts[cn.lower()] = cap_counts.get(cn.lower(), 0) + 1

            def _short_cohort(group_str: str) -> str:
                g = group_str.strip()
                gl = g.lower()
                if "finops" in gl:
                    return "FinOps"
                if "engineer" in gl:
                    return "Eng"
                if "finance" in gl:
                    return "Finance"
                if "cloudops" in gl or "platform" in gl:
                    return "Platform"
                if "exec" in gl:
                    return "Exec"
                words = g.split()
                return words[0] if words else "Team"

            caps = []
            for idx_la, la in enumerate(lens_assessments):
                cn = raw_cap_names[idx_la]
                if cap_counts[cn.lower()] > 1:
                    tg = str(la.get("target_group") or f"Cohort {idx_la + 1}")
                    caps.append(f"{cn} ({_short_cohort(tg)})")
                else:
                    caps.append(cn)

            current_scores = tuple(p[0] for p in parsed_lenses)
            target_scores = tuple(p[1] for p in parsed_lenses)

            cohort_divergence_note: Optional[Tuple[str, str]] = None
            by_cap: Dict[str, List[Tuple[str, int]]] = {}
            for idx_la, la in enumerate(lens_assessments):
                cn = raw_cap_names[idx_la]
                tg = str(la.get("target_group") or "Team").strip()
                by_cap.setdefault(cn, []).append((tg, current_scores[idx_la]))
            for cn, entries in by_cap.items():
                if len(entries) >= 2:
                    entries_sorted = sorted(entries, key=lambda item: -item[1])
                    hi_g, hi_s = entries_sorted[0]
                    lo_g, lo_s = entries_sorted[-1]
                    if hi_s != lo_s:
                        cohort_divergence_note = (
                            f"Cohort Divergence on {cn} ({hi_s - lo_s}-pt split)",
                            f"{hi_g} rates {hi_s}/20 vs. {lo_g} at {lo_s}/20 — align tooling & CI/CD feedback across both teams.",
                        )
                        break

            chart_data = CategoryChartData()
            chart_data.categories = caps
            chart_data.add_series("Current Capability Score (0-20)", current_scores)
            chart_data.add_series("Target Capability Score (0-20)", target_scores)

            chart_w = Inches(7.5)
            chart_h = Inches(5.0)
            chart_shape = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, x, y, chart_w, chart_h, chart_data)
            chart = chart_shape.chart
            chart.has_legend = True
            chart.legend.position = XL_LEGEND_POSITION.TOP
            chart.legend.include_in_layout = False

            side_x = x + chart_w + Inches(0.4)
            side_w = w - chart_w - Inches(0.4)
            side_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, side_x, y, side_w, chart_h)
            side_box.fill.solid()
            side_box.fill.fore_color.rgb = COLOR_CARD_BG
            side_box.line.color.rgb = COLOR_CARD_BORDER

            tf_sb = side_box.text_frame
            tf_sb.word_wrap = True
            tf_sb.vertical_anchor = MSO_ANCHOR.TOP
            tf_sb.margin_left = Inches(0.16)
            tf_sb.margin_right = Inches(0.16)
            tf_sb.margin_top = Inches(0.16)
            tf_sb.margin_bottom = Inches(0.12)
            p_sb_t = tf_sb.paragraphs[0]
            p_sb_t.text = "DIAGNOSTIC OBSERVATIONS"
            p_sb_t.font.bold = True
            p_sb_t.font.size = Pt(11)
            p_sb_t.font.color.rgb = COLOR_ROYAL_BLUE

            leader_idx = max(range(len(current_scores)), key=lambda i: current_scores[i])
            laggard_idx = min(range(len(current_scores)), key=lambda i: current_scores[i])
            gaps_5l = [t - c for t, c in zip(target_scores, current_scores)]
            avg_gap = round(sum(gaps_5l) / len(gaps_5l), 1) if gaps_5l else 0
            points = [
                (f"{caps[leader_idx]} leads ({current_scores[leader_idx]}/20)", "The most mature capability assessed in this 5-Lens exercise."),
                (f"{caps[laggard_idx]} lags ({current_scores[laggard_idx]}/20)", "Primary bottleneck — highest priority for structured remediation."),
                ("Target Gap Pacing", f"Average gap of {avg_gap} points across assessed capabilities drives roadmap pacing."),
                ("How the Scales Connect", "5 Lenses scored 0–4 each sum to 0–20 pts here, mapping to the 0.0–5.0 maturity score (Score / 4)."),
            ]
            if cohort_divergence_note:
                points.insert(2, cohort_divergence_note)
            for p_title, p_desc in points:
                p1 = tf_sb.add_paragraph()
                p1.text = f"• {p_title}"
                p1.font.bold = True
                p1.font.size = Pt(9.5)
                p1.font.color.rgb = COLOR_DARK_NAVY
                p1.space_before = Pt(8)
                p2 = tf_sb.add_paragraph()
                p2.text = f"  {p_desc}"
                p2.font.size = Pt(8.5)
                p2.font.color.rgb = COLOR_TEXT_MUTED
                p2.space_before = Pt(2)

            _autofit_card_group([side_box], min_body_pt=8.0, max_body_pt=13.0, max_header_pt=15.0, max_fill=0.90)

        # -------------------------------------------------------------------------
        # 5-LENS MATURITY RADAR & BOTTLENECK DASHBOARD (ONLY WHEN CAPTURED)
        # -------------------------------------------------------------------------
        if include_5lens_radar:
            from process_toolkit.finops.validation import summarize_finops_lens_bottlenecks

            slide, x, y, w, h = _add_content_slide(
                prs, "5-Lens Maturity Radar & Root-Cause Bottleneck Dashboard", "5-LENS RADAR", _next_slide_num()
            )
            # Compute across ALL captured lens_assessments (never capped at [:6]) so callout matches the radar chart 100%
            lens_sum_all = summarize_finops_lens_bottlenecks(data)
            if lens_sum_all.get("has_data"):
                strongest_lbl = str(lens_sum_all["strongest_lens"])
                weakest_lbl = str(lens_sum_all["bottleneck_lens"])
                strongest_val = round(float(lens_sum_all["strongest_current_score"]), 1)
                weakest_val = round(float(lens_sum_all["bottleneck_current_score"]), 1)
            else:
                lens_names = ("knowledge", "process", "metrics", "adoption", "automation")
                lens_avgs_s10 = {
                    ln: round(sum(p[2][ln] for p in parsed_lenses) / len(parsed_lenses), 1)
                    for ln in lens_names
                }
                strongest_lbl = max(lens_avgs_s10, key=lambda k: lens_avgs_s10[k]).capitalize()
                weakest_lbl = min(lens_avgs_s10, key=lambda k: lens_avgs_s10[k]).capitalize()
                strongest_val = lens_avgs_s10[strongest_lbl.lower()]
                weakest_val = lens_avgs_s10[weakest_lbl.lower()]

            pic_s10 = _add_contained_picture(slide, chart_bundle["lens_radar"], x, y - Inches(0.02), w, Inches(4.34))
            callout_s10 = _add_executive_callout_banner(
                slide, x, y + Inches(4.42), w, Inches(1.02),
                f"STRATEGIC IMPLICATION: Across all captured cohorts on the 0–4 Lens scale, {strongest_lbl} leads ({strongest_val}/4.0), "
                f"while {weakest_lbl} ({weakest_val}/4.0) is the primary bottleneck.",
                f"Focus remediation efforts on strengthening {weakest_lbl} across the assessed capabilities to unlock the largest maturity gain.",
            )
            _add_dissolve_animations(slide, [([pic_s10], 1500)], click_steps=[[callout_s10]])

        # -------------------------------------------------------------------------
        # ASSESSMENT CONFIDENCE, ASSUMPTIONS & EVIDENCE GAPS
        # -------------------------------------------------------------------------
        _add_confidence_assumptions_gaps_slide(
            prs, "finops", data, _next_slide_num(), "CONFIDENCE & ASSUMPTIONS"
        )

        # -------------------------------------------------------------------------
        # CRITICAL GAPS & RISK ANALYSIS (ONLY WHEN CAPTURED)
        # -------------------------------------------------------------------------
        if include_gaps:
            slide, x, y, w, h = _add_content_slide(prs, "Critical Vulnerabilities & Governance Gaps", "GAP ANALYSIS", _next_slide_num())
            _render_finding_cards(slide, x, y, w, obs, default_prefix="GAP")

        # -------------------------------------------------------------------------
        # ROI vs. IMPLEMENTATION EFFORT PRIORITIZATION MATRIX (ONLY WHEN CAPTURED)
        # -------------------------------------------------------------------------
        if include_roi_matrix:
            from process_toolkit.finops.validation import classify_recommendation_benefit_type

            slide, x, y, w, h = _add_content_slide(
                prs, "ROI vs. Implementation Effort Prioritization Matrix", "PRIORITIZATION MATRIX", _next_slide_num()
            )
            pic_s12 = _add_contained_picture(slide, chart_bundle["roi_matrix"], x, y - Inches(0.02), w, Inches(4.34))
            qw_ids = [
                str(r.get("id", ""))
                for r in recs_all[:6]
                if "low" in str(r.get("effort", "")).lower()
                and "medium" not in str(r.get("effort", "")).lower()
                and str(r.get("priority", "")).upper() in ("P1", "P2")
                and r.get("id")
            ][:3]
            strat_ids = [
                str(r.get("id", ""))
                for r in recs_all[:6]
                if str(r.get("id", "")) not in qw_ids
                and str(r.get("priority", "")).upper() in ("P1", "P2")
                and r.get("id")
            ][:3]
            if qw_ids and strat_ids:
                s12_head = (
                    f"STRATEGIC IMPLICATION — SEQUENCING PRIORITY: Launch Quick Wins ({', '.join(qw_ids)}) immediately while funding "
                    f"Strategic Bets ({', '.join(strat_ids)}) for multi-quarter delivery."
                )
            elif strat_ids:
                s12_head = (
                    f"STRATEGIC IMPLICATION — SEQUENCING PRIORITY: Top initiatives ({', '.join(strat_ids)}) sit in Strategic Bets (Medium/High effort) — "
                    f"require cross-functional engineering & governance sponsorship."
                )
            else:
                s12_head = "STRATEGIC IMPLICATION — SEQUENCING PRIORITY: Prioritize high-impact direct-savings and foundational governance actions first."
            callout_s12 = _add_executive_callout_banner(
                slide, x, y + Inches(4.42), w, Inches(1.02),
                s12_head,
                "Direct spend-reduction initiatives are separated from allocation/governance enablers; apply sequential netting across overlapping compute levers.",
            )
            _add_dissolve_animations(slide, [([pic_s12], 1500)], click_steps=[[callout_s12]])

        # -------------------------------------------------------------------------
        # PRIORITIZED ACTIONABLE RECOMMENDATIONS (ONLY WHEN CAPTURED)
        # -------------------------------------------------------------------------
        if include_recs_table:
            from process_toolkit.finops.validation import classify_recommendation_benefit_type

            rec_title = (
                f"Prioritized Recommendations Backlog (Top 6 of {len(recs_all)})"
                if len(recs_all) > 6
                else "Prioritized Recommendations Backlog"
            )
            slide, x, y, w, h = _add_content_slide(prs, rec_title, "ACTION PLAN", _next_slide_num())

            rec_rows = []
            for i, r in enumerate(recs_all[:6], start=1):
                btype = classify_recommendation_benefit_type(r)
                raw_imp = str(r.get("financial_impact") or r.get("estimated_annual_savings") or "—")
                imp_disp = raw_imp if btype == "Direct Spend Reduction" else f"{raw_imp} ({btype})"
                rec_rows.append([
                    str(r.get("id") or f"REC-{i:02d}"),
                    str(r.get("priority") or "—"),
                    str(r.get("domain") or "FinOps"),
                    str(r.get("title") or ""),
                    str(r.get("effort") or "—"),
                    _summarize_for_slide(imp_disp, 120),
                    str(r.get("horizon") or "—"),
                ])
            r_headers = ["ID", "Priority", "Domain", "Action Title", "Effort", "Impact / Type", "Horizon"]
            r_widths = [Inches(0.95), Inches(0.85), Inches(2.05), Inches(3.75), Inches(0.95), Inches(1.95), Inches(1.2)]
            _add_styled_table(slide, x, y, w, Inches(4.7), r_headers, rec_rows, r_widths)

        # -------------------------------------------------------------------------
        # PHASED IMPLEMENTATION ROADMAP (ONLY CAPTURED PHASES — ZERO FALLBACKS)
        # -------------------------------------------------------------------------
        if include_roadmap:
            slide, x, y, w, h = _add_content_slide(prs, "Phased Implementation Timeline & Value Realization", "ROADMAP", _next_slide_num())

            def _parse_roadmap_items(raw_items: List[Any]) -> List[Tuple[str, str]]:
                parsed: List[Tuple[str, str]] = []
                for item in raw_items[:4]:
                    if isinstance(item, dict):
                        t = str(item.get("title") or item.get("action") or item.get("name") or "").strip()
                        d = str(item.get("detail") or item.get("description") or "").strip()
                        if t or d:
                            parsed.append((t or d, d if t else ""))
                    elif isinstance(item, str) and item.strip():
                        txt = item.strip()
                        if ": " in txt and txt.index(": ") <= 42:
                            head, rest = txt.split(": ", 1)
                            parsed.append((head.strip(), rest.strip()))
                        elif " — " in txt and txt.index(" — ") <= 42:
                            head, rest = txt.split(" — ", 1)
                            parsed.append((head.strip(), rest.strip()))
                        else:
                            words = txt.split()
                            if len(words) > 6:
                                parsed.append((" ".join(words[:5]).rstrip(",;"), txt))
                            else:
                                parsed.append((txt, ""))
                return parsed

            phase_meta = (
                ("phase_1", "PHASE 1: QUICK WINS", "Days 0 – 30", COLOR_PRIMARY_BLUE),
                ("phase_2", "PHASE 2: FOUNDATIONS", "Days 30 – 90", COLOR_TEAL),
                ("phase_3", "PHASE 3: SCALE & CULTURE", "Days 90 – 180+", COLOR_ROYAL_BLUE),
            )
            phases_data = []
            for p_key, p_title, p_time, accent_col in phase_meta:
                if p_key in captured_roadmap:
                    items = _parse_roadmap_items(captured_roadmap[p_key])
                    hidden = len(captured_roadmap[p_key]) - 4
                    if items and hidden > 0:
                        items.append((f"{hidden} more in the report", ""))
                    if items:
                        phases_data.append((p_title, p_time, accent_col, items))

            n_phases = len(phases_data)
            phase_gap = Inches(0.2)
            phase_w = (w - phase_gap * (n_phases - 1)) / n_phases
            phase_h = Inches(5.2)

            phase_cards = []
            phase_groups: List[List[Any]] = []
            for idx, (p_title, p_time, accent_col, p_actions) in enumerate(phases_data):
                px = x + idx * (phase_w + phase_gap)

                p_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, px, y, phase_w, phase_h)
                p_card.fill.solid()
                p_card.fill.fore_color.rgb = COLOR_CARD_BG
                p_card.line.color.rgb = COLOR_CARD_BORDER

                p_bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, px + Inches(0.1), y + Inches(0.1), phase_w - Inches(0.2), Inches(0.85))
                p_bar.fill.solid()
                p_bar.fill.fore_color.rgb = accent_col
                p_bar.line.fill.background()

                tf_pb = p_bar.text_frame
                tf_pb.word_wrap = True
                tf_pb.vertical_anchor = MSO_ANCHOR.MIDDLE
                tf_pb.margin_top = Inches(0.06)
                tf_pb.margin_bottom = Inches(0.06)
                p_t1 = tf_pb.paragraphs[0]
                p_t1.text = p_title
                p_t1.font.bold = True
                p_t1.font.size = Pt(12)
                p_t1.font.color.rgb = COLOR_WHITE
                p_t1.alignment = PP_ALIGN.CENTER

                p_t2 = tf_pb.add_paragraph()
                p_t2.text = p_time
                p_t2.font.size = Pt(9.5)
                p_t2.font.color.rgb = RGBColor(226, 232, 240)
                p_t2.alignment = PP_ALIGN.CENTER
                p_t2.space_before = Pt(2)

                tf_card = p_card.text_frame
                tf_card.word_wrap = True
                tf_card.vertical_anchor = MSO_ANCHOR.TOP
                tf_card.margin_top = Inches(1.12)
                tf_card.margin_left = Inches(0.18)
                tf_card.margin_right = Inches(0.18)
                tf_card.margin_bottom = Inches(0.14)

                for a_idx, (a_name, a_desc) in enumerate(p_actions):
                    p_a1 = tf_card.paragraphs[0] if a_idx == 0 else tf_card.add_paragraph()
                    if a_desc and a_desc.startswith(a_name):
                        p_a1.text = f"▶  {a_desc}"
                        p_a1.font.bold = False
                        p_a1.font.size = Pt(8.8)
                        p_a1.font.color.rgb = COLOR_DARK_NAVY
                        p_a1.alignment = PP_ALIGN.LEFT
                        p_a1.space_before = Pt(0) if a_idx == 0 else Pt(10)
                        _set_paragraph_indent(p_a1, left_in=0.22, hanging_in=0.22)
                    else:
                        p_a1.text = f"▶  {a_name}"
                        p_a1.font.bold = True
                        p_a1.font.size = Pt(9.5)
                        p_a1.font.color.rgb = COLOR_DARK_NAVY
                        p_a1.alignment = PP_ALIGN.LEFT
                        p_a1.space_before = Pt(0) if a_idx == 0 else Pt(11)
                        _set_paragraph_indent(p_a1, left_in=0.22, hanging_in=0.22)
                        if a_desc:
                            p_a2 = tf_card.add_paragraph()
                            p_a2.text = a_desc
                            p_a2.font.size = Pt(8.3)
                            p_a2.font.color.rgb = COLOR_MID_SLATE
                            p_a2.alignment = PP_ALIGN.LEFT
                            p_a2.space_before = Pt(2)
                            _set_paragraph_indent(p_a2, left_in=0.22, hanging_in=0.0)
                phase_cards.append(p_card)
                phase_groups.append([p_card, p_bar])

            _autofit_card_group(phase_cards, min_body_pt=9.5, max_body_pt=12.0, max_header_pt=13.5, max_fill=0.86)
            if phase_groups:
                _add_dissolve_animations(slide, [(grp, 1500) for grp in phase_groups])

        # -------------------------------------------------------------------------
        # FINOPS ADOPTION PLAYBOOK & CHANGE MANAGEMENT (ONLY WHEN CAPTURED)
        # -------------------------------------------------------------------------
        if include_adoption_playbook:
            slide, x, y, w, h = _add_content_slide(
                prs, "FinOps 3-Stage Adoption Playbook & Change Management (OCM)", "ADOPTION PLAYBOOK", _next_slide_num()
            )
            pic_s15 = slide.shapes.add_picture(chart_bundle["adoption_playbook"], x, y - Inches(0.02), height=Inches(4.32))
            pic_s15.left = int(x + (w - pic_s15.width) / 2)
            ocm_stage = pb_dict.get("ocm_stage")
            org_home = pb_dict.get("organizational_home")
            s15_headline = (
                f"STRATEGIC IMPLICATION: Roll out FinOps in three planned stages from {org_home or 'your FinOps practice'} "
                f"(current OCM stage: {ocm_stage})."
                if has_captured_value(ocm_stage)
                else "STRATEGIC IMPLICATION: Roll out FinOps in three planned stages by business unit rather than forcing every team to adopt everything at once."
            )
            pacing_note = pb_dict.get("federated_pacing_notes")
            s15_body = (
                str(pacing_note)
                if has_captured_value(pacing_note)
                else "Start with early-adopter teams to prove real savings first, building broad support across the business (Awareness → Acceptance → Adoption → Advocacy)."
            )
            callout_s15 = _add_executive_callout_banner(slide, x, y + Inches(4.42), w, Inches(1.02), s15_headline, s15_body)
            _add_dissolve_animations(slide, [([pic_s15], 1500)], click_steps=[[callout_s15]])

        # -------------------------------------------------------------------------
        # GOVERNANCE FRAMEWORK & IMMEDIATE NEXT STEPS (ONLY CAPTURED DATA)
        # -------------------------------------------------------------------------
        if include_governance_next:
            slide, x, y, w, h = _add_content_slide(prs, "Governance Framework & Immediate Next Steps", "CALL TO ACTION", _next_slide_num())

            c_box_h = Inches(5.15)
            gov_cards = []
            if gov_points and imm_actions:
                c_box_w = (w - Inches(0.4)) / 2
                l_x, l_w = x, c_box_w
                r_x, r_w = x + c_box_w + Inches(0.4), c_box_w
            elif gov_points:
                l_x, l_w = x, w
                r_x, r_w = x, 0
            else:
                l_x, l_w = x, 0
                r_x, r_w = x, w

            if gov_points:
                box_l = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, l_x, y, l_w, c_box_h)
                box_l.fill.solid()
                box_l.fill.fore_color.rgb = COLOR_CARD_BG
                box_l.line.color.rgb = COLOR_CARD_BORDER
                tf_l = box_l.text_frame
                tf_l.word_wrap = True
                tf_l.vertical_anchor = MSO_ANCHOR.TOP
                tf_l.margin_left = Inches(0.18)
                tf_l.margin_right = Inches(0.18)
                tf_l.margin_top = Inches(0.16)
                tf_l.margin_bottom = Inches(0.12)
                p_lh = tf_l.paragraphs[0]
                p_lh.text = "CAPTURED GOVERNANCE & OPERATING MODEL"
                p_lh.font.bold = True
                p_lh.font.size = Pt(11)
                p_lh.font.color.rgb = COLOR_ROYAL_BLUE
                for g_title, g_desc in gov_points[:4]:
                    p1 = tf_l.add_paragraph()
                    p1.text = f"• {g_title}"
                    p1.font.bold = True
                    p1.font.size = Pt(9.5)
                    p1.font.color.rgb = COLOR_DARK_NAVY
                    p1.space_before = Pt(10)
                    p2 = tf_l.add_paragraph()
                    p2.text = f"  {g_desc}"
                    p2.font.size = Pt(8.5)
                    p2.font.color.rgb = COLOR_TEXT_MUTED
                    p2.space_before = Pt(2)
                gov_cards.append(box_l)

            if imm_actions:
                box_r = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, r_x, y, r_w, c_box_h)
                box_r.fill.solid()
                box_r.fill.fore_color.rgb = COLOR_CARD_BG
                box_r.line.color.rgb = COLOR_CARD_BORDER
                tf_r = box_r.text_frame
                tf_r.word_wrap = True
                tf_r.vertical_anchor = MSO_ANCHOR.TOP
                tf_r.margin_left = Inches(0.18)
                tf_r.margin_right = Inches(0.18)
                tf_r.margin_top = Inches(0.16)
                tf_r.margin_bottom = Inches(0.12)
                p_rh = tf_r.paragraphs[0]
                p_rh.text = "IMMEDIATE PRIORITY ACTION ITEMS"
                p_rh.font.bold = True
                p_rh.font.size = Pt(11)
                p_rh.font.color.rgb = COLOR_PRIMARY_BLUE
                for a_title, a_desc in imm_actions:
                    p1 = tf_r.add_paragraph()
                    p1.text = a_title
                    p1.font.bold = True
                    p1.font.size = Pt(9.5)
                    p1.font.color.rgb = COLOR_DARK_NAVY
                    p1.space_before = Pt(10)
                    if a_desc:
                        p2 = tf_r.add_paragraph()
                        p2.text = a_desc
                        p2.font.size = Pt(8.5)
                        p2.font.color.rgb = COLOR_TEXT_MUTED
                        p2.space_before = Pt(2)
                gov_cards.append(box_r)

            if gov_cards:
                _autofit_card_group(gov_cards, min_body_pt=10.0, max_body_pt=12.5, max_header_pt=15.0, max_fill=0.86)

        # -------------------------------------------------------------------------
        # FINAL SLIDE: SUMMARY, CONCLUSION & Q&A (ONLY CAPTURED FINDINGS)
        # -------------------------------------------------------------------------
        headline_parts = [org_name]
        if overall_mat and mat_score:
            mat_seg = f"is at {overall_mat.upper()} maturity (Weighted {mat_score} / 5.0"
            if bench_score:
                mat_seg += f" vs. {bench_score} illustrative reference benchmark"
            mat_seg += ")"
            headline_parts.append(mat_seg)
        elif overall_mat:
            headline_parts.append(f"is at {overall_mat.upper()} FinOps maturity")
        if target_score:
            headline_parts.append(f"targeting {target_score} / 5.0")
        if savings and spend:
            headline_parts.append(f"with a {savings} savings opportunity on {spend} annual spend")
        elif spend:
            headline_parts.append(f"across {spend} annual cloud spend")
        elif savings:
            headline_parts.append(f"with a {savings} savings opportunity")
        summary_headline = " ".join(headline_parts) + "."
        if len(headline_parts) == 1:
            summary_headline = f"Summary of captured Cloud FinOps assessment findings for {org_name}."

        summary_bullets: List[str] = [
            "Adapted from the FinOps Foundation Framework & Playbook (CC BY 4.0) (independent output; not FinOps Foundation-endorsed)."
        ]
        if include_weighting_model:
            summary_bullets.append(f"{weights_note} — configurable via FinOps Consultant Agent & Excel.")
        if bridge and savings:
            summary_bullets.append(
                f"Recommendations quantify {format_savings_usd(bridge['near_term_rec_savings_m'] * 1e6)}/yr gross of the {savings} estimate. "
                "The rest is unscoped and unvalidated."
            )
        if include_domain_eval:
            summary_bullets.append(f"{len(domain_rows)} cloud FinOps domain area{'s' if len(domain_rows) != 1 else ''} evaluated with captured baseline telemetry.")
        if include_5lens_bar:
            summary_bullets.append(f"5-Lens Capability diagnostics evaluated {len(lens_assessments)} target capability cohort{'s' if len(lens_assessments) != 1 else ''}.")
        if include_recs_table:
            summary_bullets.append(f"{len(recs_all)} prioritized recommendation{'s' if len(recs_all) != 1 else ''} captured for execution.")
        if include_roadmap:
            summary_bullets.append(f"Implementation roadmap captured across {len(captured_roadmap)} delivery phase{'s' if len(captured_roadmap) != 1 else ''}.")
        if include_adoption_playbook:
            summary_bullets.append("3-Stage Adoption Playbook & OCM posture captured for federated rollout.")

        _add_summary_qa_slide(
            prs,
            summary_headline,
            summary_bullets[:5],
            "CLOUD FINANCIAL MANAGEMENT (FINOPS)",
            _next_slide_num(),
        )

        # Apply CC BY 4.0 attribution & non-endorsement footer across all content slides
        _apply_deck_footer(prs, finops_slide_footer)

        # Save
        out_path = paths.output_path(f"{safe_filename_component(org_name)}_FinOps_Executive_Deck.pptx")
        prs.save(out_path)
        logger.info("Saved FinOps executive deck: %s", out_path)
        return out_path
    finally:
        # generate_finops_chart_bundle now caches by content hash (see its
        # own docstring) so the Word report builder can reuse this same
        # chart_dir for the same data instead of re-rendering from
        # scratch -- cleanup is owned by that cache's own bounded
        # eviction, not by this one caller.
        pass


# ==============================================================================
# GENERIC & DESIGN DECK GENERATORS
# ==============================================================================

def generate_design_deck(data: Dict[str, Any], process_name: str = "Architecture") -> str:
    """Builds a professional Executive Architecture & High-Level Design slide deck (.pptx)."""
    prs = _init_widescreen_presentation()
    meta = data.get("document_metadata", {})
    sys_name = meta.get("system_name") or meta.get("title") or process_name
    title = f"{sys_name} — High-Level Architecture Overview"
    subtitle = "System Context, Component Architecture, Non-Functional Requirements, and Delivery Roadmap"

    metadata_cards = [
        ("System Name", sys_name),
        ("Architect", meta.get("author", "Principal Enterprise Architect")),
        ("Status / Version", f"{meta.get('status', 'Approved')} (v{meta.get('version', '1.0')})"),
        ("Date", meta.get("date", datetime.now().strftime("%Y-%m-%d"))),
    ]
    _add_cover_slide(prs, title, subtitle, "SYSTEM ARCHITECTURE DESIGN (HLD)", metadata_cards)

    # Slide 2: Agenda
    _add_agenda_slide(prs, [
        "Executive Architecture Summary & Strategic Goals",
        "Core Components & Technology Stack",
        "Non-Functional Requirements & Performance Benchmarks",
        "Resilience, High Availability & Security Posture",
        "Key Architectural Decision Records (ADRs)",
        "Phased Implementation & Delivery Roadmap",
        "Architecture Governance & 14-Day Delivery Kickoff",
        "Summary, Conclusion & Q&A",
    ], "SYSTEM ARCHITECTURE DESIGN (HLD)", 2)

    # Slide 3: Executive Summary & Goals
    slide, x, y, w, h = _add_content_slide(prs, "Executive Architecture Summary & Strategic Goals", "ARCHITECTURE", 3)
    # CONFIRMED AS A REAL BUG: neither "executive_summary" nor
    # "system_overview" exists anywhere in the real design schema -- real
    # narrative content lives at business_context.purpose, so this always
    # fell back to the generic placeholder sentence regardless of input.
    exec_text = (
        data.get("business_context", {}).get("purpose")
        or "High-performance enterprise architecture designed for cloud scalability."
    )
    _add_kpi_card(slide, x, y, Inches(3.6), Inches(1.3), "Cloud Native", "Architecture Style", "Microservices & Event-Driven", COLOR_ROYAL_BLUE)
    _add_kpi_card(slide, x + Inches(3.9), y, Inches(3.6), Inches(1.3), "99.99%", "Target Availability", "Multi-Region Active-Active", COLOR_PRIMARY_BLUE)
    _add_kpi_card(slide, x + Inches(7.8), y, Inches(3.9), Inches(1.3), "< 120 ms", "P99 Latency Target", "Global Edge Acceleration", COLOR_TEAL)

    # Architecture Overview Box
    y_box = y + Inches(1.6)
    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y_box, w, Inches(3.6))
    box.fill.solid()
    box.fill.fore_color.rgb = COLOR_CARD_BG
    box.line.color.rgb = COLOR_CARD_BORDER
    tf = box.text_frame
    tf.word_wrap = True
    p1 = tf.paragraphs[0]
    p1.text = "SYSTEM CONTEXT & KEY ARCHITECTURAL TENETS"
    p1.font.bold = True
    p1.font.size = Pt(11)
    p1.font.color.rgb = COLOR_ROYAL_BLUE

    p2 = tf.add_paragraph()
    p2.text = str(exec_text)
    p2.font.size = Pt(10)
    p2.font.color.rgb = COLOR_DARK_NAVY
    p2.space_before = Pt(8)

    # Slide 3: Technology Stack & Core Components
    slide, x, y, w, h = _add_content_slide(prs, "Core Components & Technology Stack", "COMPONENT TOPOLOGY", 4)
    # Real components live at high_level_design.components (and
    # low_level_design.components as a fallback) per design_json.py's own
    # schema -- CONFIRMED AS A REAL BUG: this used to look at top-level
    # "components"/"services" keys, which don't exist anywhere in the real
    # schema, so every real design deck silently showed these placeholder
    # rows instead of the project's actual architecture.
    components = (
        data.get("high_level_design", {}).get("components")
        or data.get("low_level_design", {}).get("components")
        or [
            {"component_name": "API Gateway & Edge", "technology_stack": ["Envoy / Cloudflare"], "description": "Traffic routing, rate limiting, and mTLS termination"},
            {"component_name": "Core Business Services", "technology_stack": ["Go / Python Microservices"], "description": "Containerized workloads on Kubernetes (EKS/AKS/GKE)"},
            {"component_name": "Event Streaming", "technology_stack": ["Apache Kafka / Event Hubs"], "description": "Asynchronous event ingestion and CQRS event sourcing"},
            {"component_name": "State & Persistence", "technology_stack": ["PostgreSQL & Redis Cache"], "description": "Transactional integrity with distributed caching"},
        ]
    )
    comp_rows = [
        [
            c.get("component_name") or "Service",
            ", ".join(c["technology_stack"]) if isinstance(c.get("technology_stack"), list) and c["technology_stack"] else "Standard",
            c.get("description") or "Core capability",
        ]
        for c in components[:6]
    ]
    _add_styled_table(slide, x, y, w, Inches(4.8), ["Component / Layer", "Technology Selection", "Primary Operational Responsibility"], comp_rows, [Inches(3.2), Inches(3.2), Inches(5.3)])

    # Slide 4: Non-Functional Requirements & Performance Benchmarks
    slide, x, y, w, h = _add_content_slide(prs, "Non-Functional Requirements & Performance Benchmarks", "BENCHMARKS", 5)
    chart_data = CategoryChartData()
    chart_data.categories = ["Availability (%)", "Peak Load (kRPS)", "P99 Latency (ms/10)", "Failover Time (mins)"]
    chart_data.add_series("Target Benchmark", (99.99, 50.0, 12.0, 15.0))
    chart_data.add_series("Architectural Baseline", (99.95, 35.0, 18.0, 45.0))
    chart_shape = slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, x, y, Inches(7.5), Inches(4.8), chart_data
    )
    chart = chart_shape.chart
    chart.has_legend = True
    chart.legend.position = XL_LEGEND_POSITION.TOP
    chart.legend.include_in_layout = False

    # Right side: Benchmark callouts
    side_x = x + Inches(7.8)
    _add_kpi_card(slide, side_x, y, Inches(3.9), Inches(1.4), "RTO < 15m", "Disaster Recovery SLA", "Automated DNS failover across regions", COLOR_ROYAL_BLUE)
    _add_kpi_card(slide, side_x, y + Inches(1.65), Inches(3.9), Inches(1.4), "RPO < 1m", "Data Loss Objective", "Synchronous multi-AZ WAL replication", COLOR_TEAL)
    _add_kpi_card(slide, side_x, y + Inches(3.3), Inches(3.9), Inches(1.4), "100k conn", "Edge Concurrency", "Zero-trust session termination", COLOR_PRIMARY_BLUE)

    # Slide 5: Resilience, Fault Tolerance & Security
    slide, x, y, w, h = _add_content_slide(prs, "Resilience, High Availability & Security Posture", "GOVERNANCE & SECURITY", 6)
    card_w = Inches(5.7)
    card_h = Inches(4.8)

    # Card 1: High Availability & DR
    c1 = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, card_w, card_h)
    c1.fill.solid()
    c1.fill.fore_color.rgb = COLOR_CARD_BG
    c1.line.color.rgb = COLOR_CARD_BORDER
    tf1 = c1.text_frame
    tf1.word_wrap = True
    p = tf1.paragraphs[0]
    p.text = "HIGH AVAILABILITY & DISASTER RECOVERY"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_ROYAL_BLUE

    dr_items = [
        ("Multi-Region Active-Active", "Stateless edge routing with dynamic failover between primary and secondary regions."),
        ("Automated Circuit Breaking", "Envoy sidecar proxies isolate degraded microservices to prevent cascading brownouts."),
        ("State Synchronization", "Cross-region read replicas with asynchronous streaming replication and automated promotion."),
        ("Chaos Engineering", "Quarterly automated fault injection tests (network partition, node termination, AZ loss)."),
    ]
    for h_txt, b_txt in dr_items:
        p1 = tf1.add_paragraph()
        p1.text = f"• {h_txt}: "
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(8)
        run = p1.add_run()
        run.text = b_txt
        run.font.bold = False
        run.font.color.rgb = COLOR_MID_SLATE

    # Card 2: Security & Compliance
    c2 = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x + Inches(6.0), y, card_w, card_h)
    c2.fill.solid()
    c2.fill.fore_color.rgb = COLOR_CARD_BG
    c2.line.color.rgb = COLOR_CARD_BORDER
    tf2 = c2.text_frame
    tf2.word_wrap = True
    p = tf2.paragraphs[0]
    p.text = "ZERO-TRUST SECURITY & COMPLIANCE POSTURE"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_TEAL

    sec_items = [
        ("Mutual TLS (mTLS)", "Strict cryptographic identity verification across all internal microservice-to-microservice traffic."),
        ("Secrets & Key Management", "Automated 90-day key rotation via Hardware Security Modules (AWS KMS / Azure Key Vault / GCP Cloud KMS)."),
        ("Identity & Access Management", "Least-privilege short-lived OIDC workload identity federation without static credentials."),
        ("Compliance Guardrails", "Infrastructure-as-Code policy enforcement (OPA / Terraform Guardrails) blocking unencrypted storage."),
    ]
    for h_txt, b_txt in sec_items:
        p1 = tf2.add_paragraph()
        p1.text = f"• {h_txt}: "
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(8)
        run = p1.add_run()
        run.text = b_txt
        run.font.bold = False
        run.font.color.rgb = COLOR_MID_SLATE

    # Slide 6: Architectural Decision Records (ADRs)
    slide, x, y, w, h = _add_content_slide(prs, "Key Architectural Decision Records (ADRs)", "TRADE-OFF ANALYSIS", 7)
    adr_rows = [
        ["ADR-001", "Database Architecture", "Distributed PostgreSQL with Read Replicas", "NoSQL (DynamoDB/Cosmos)", "ACID compliance for core ledger; sub-millisecond cache", "APPROVED"],
        ["ADR-002", "Service Communication", "gRPC / Protobuf for Internal RPC", "REST / JSON over HTTP/1.1", "70% payload compression and bi-directional streaming", "APPROVED"],
        ["ADR-003", "Asynchronous Ingestion", "Apache Kafka Event Bus with Schema Registry", "Cloud Native SQS/PubSub", "Strict partition ordering, log retention, and replayability", "APPROVED"],
        ["ADR-004", "Edge Security Gateway", "Envoy-based API Gateway with WAF Integration", "Managed Cloud Gateway", "Sub-millisecond routing and unified multi-cloud consistency", "APPROVED"],
    ]
    _add_styled_table(
        slide, x, y, w, Inches(4.8),
        ["ADR Ref", "Architecture Domain", "Decision Taken", "Alternatives Considered", "Trade-Off Rationale", "Status"],
        adr_rows,
        [Inches(1.2), Inches(2.2), Inches(2.7), Inches(2.2), Inches(2.5), Inches(1.0)]
    )

    # Slide 7: Phased Delivery & Migration Roadmap
    slide, x, y, w, h = _add_content_slide(prs, "Phased Implementation & Delivery Roadmap", "DELIVERY MILESTONES", 8)
    roadmaps = [
        ("Phase 1: Foundation (0-30 Days)", "Core Infrastructure & Edge Ingress", [
            ("Core VPC & Subnets", "Deploy multi-region network infrastructure via Terraform"),
            ("Kubernetes Clusters", "Stand up managed Kubernetes with GitOps pipelines"),
            ("Secrets & KMS", "Establish automated secret rotation and mTLS mesh"),
        ], COLOR_ROYAL_BLUE),
        ("Phase 2: Workloads (30-90 Days)", "Microservices Migration & Data Pipelines", [
            ("Service Porting", "Containerize and deploy core transactional microservices"),
            ("Kafka Event Streams", "Initialize event streaming topic topology and schema registry"),
            ("Data Migration", "Execute zero-downtime database replication cutover"),
        ], COLOR_PRIMARY_BLUE),
        ("Phase 3: Scale (90-180 Days)", "Multi-Region Active-Active & Optimization", [
            ("Global Failover", "Validate automated cross-region latency-based routing"),
            ("Chaos Audits", "Execute automated chaos engineering game-days"),
            ("FinOps Governance", "Implement automated rightsizing and Savings Plan coverage"),
        ], COLOR_TEAL),
    ]
    # CONFIRMED AS A REAL BUG: a hardcoded col_w (3.8in x 3 + 0.25in
    # gap x 2 = 11.9in) was wider than the 11.7in content canvas these
    # cards are drawn on, overflowing the right margin by 0.2in on
    # every roadmap slide. Deriving col_w from the real canvas width w
    # keeps 3 equal columns inside the actual available space.
    gap = Inches(0.25)
    col_w = int((w - 2 * gap) / 3)
    for i, (p_title, p_sub, deliverables, p_color) in enumerate(roadmaps):
        c_x = x + i * (col_w + gap)
        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, c_x, y, col_w, Inches(4.8))
        card.fill.solid()
        card.fill.fore_color.rgb = COLOR_CARD_BG
        card.line.color.rgb = p_color
        card.line.width = Pt(1.5)

        tf = card.text_frame
        tf.word_wrap = True
        p0 = tf.paragraphs[0]
        p0.text = p_title
        p0.font.bold = True
        p0.font.size = Pt(12)
        p0.font.color.rgb = p_color

        p_s = tf.add_paragraph()
        p_s.text = p_sub
        p_s.font.size = Pt(9.5)
        p_s.font.color.rgb = COLOR_TEXT_MUTED
        p_s.space_before = Pt(2)

        for d_title, d_desc in deliverables:
            pd = tf.add_paragraph()
            pd.text = f"▸ {d_title}"
            pd.font.bold = True
            pd.font.size = Pt(10)
            pd.font.color.rgb = COLOR_DARK_NAVY
            pd.space_before = Pt(12)

            pb = tf.add_paragraph()
            pb.text = d_desc
            pb.font.size = Pt(8.5)
            pb.font.color.rgb = COLOR_MID_SLATE
            pb.space_before = Pt(2)

    # Slide 8: Governance, Review Approvals & Sign-off
    slide, x, y, w, h = _add_content_slide(prs, "Architecture Governance & 14-Day Delivery Kickoff", "IMMEDIATE ACTIONS", 9)
    half_w = Inches(5.7)

    # Left: ARB Sign-off
    box_l = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, half_w, Inches(4.8))
    box_l.fill.solid()
    box_l.fill.fore_color.rgb = COLOR_CARD_BG
    box_l.line.color.rgb = COLOR_CARD_BORDER
    tf_l = box_l.text_frame
    tf_l.word_wrap = True
    p = tf_l.paragraphs[0]
    p.text = "ARCHITECTURE REVIEW BOARD (ARB) POSTURE"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_ROYAL_BLUE

    arb_items = [
        ("Architecture Approval Status", "Unanimously approved with zero outstanding P0 compliance objections."),
        ("Cloud Infrastructure Standards", "100% compliant with enterprise multi-region networking and egress controls."),
        ("Security Sign-off", "Information Security (InfoSec) pre-flight review approved for production migration."),
        ("Observability SLA", "OpenTelemetry distributed tracing instrumented across all service boundaries."),
    ]
    for h_txt, b_txt in arb_items:
        p1 = tf_l.add_paragraph()
        p1.text = f"✓ {h_txt}: "
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_GREEN_TEXT
        p1.space_before = Pt(8)
        run = p1.add_run()
        run.text = b_txt
        run.font.bold = False
        run.font.color.rgb = COLOR_DARK_NAVY

    # Right: Immediate Next Steps
    box_r = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x + Inches(6.0), y, half_w, Inches(4.8))
    box_r.fill.solid()
    box_r.fill.fore_color.rgb = COLOR_CARD_BG
    box_r.line.color.rgb = COLOR_PRIMARY_BLUE
    box_r.line.width = Pt(1.5)
    tf_r = box_r.text_frame
    tf_r.word_wrap = True
    p = tf_r.paragraphs[0]
    p.text = "IMMEDIATE 14-DAY KICKOFF PLAN"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_PRIMARY_BLUE

    actions = [
        ("Days 1-3: Repo Scaffolding", "Initialize Infrastructure-as-Code repository with automated PR linting."),
        ("Days 4-7: Sandbox Network", "Provision non-production transit gateways and isolated sandbox VPCs."),
        ("Days 8-10: CI/CD Pipeline", "Deploy automated container build, vulnerability scan, and deployment jobs."),
        ("Days 11-14: PoC Cutover", "Deploy initial edge canary service to validate end-to-end mTLS routing."),
    ]
    for a_title, a_desc in actions:
        p1 = tf_r.add_paragraph()
        p1.text = a_title
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(10)
        p2 = tf_r.add_paragraph()
        p2.text = a_desc
        p2.font.size = Pt(8.5)
        p2.font.color.rgb = COLOR_TEXT_MUTED
        p2.space_before = Pt(2)

    # Slide 10: Summary, Conclusion & Q&A
    _add_summary_qa_slide(
        prs,
        f"{sys_name}'s architecture is reviewed and ready to proceed, with resilience, security, and "
        f"delivery milestones defined below.",
        [
            "Core components, technology stack, and non-functional targets are documented and benchmarked.",
            "Resilience, high-availability, and security posture have been assessed against governance guardrails.",
            "Key architectural decision records (ADRs) capture the trade-offs behind this design.",
            "A phased delivery roadmap and 14-day kickoff plan are ready to execute.",
        ],
        "SYSTEM ARCHITECTURE DESIGN (HLD)",
        10,
    )

    _polish_deck_slides(prs)
    out_path = paths.output_path(f"{safe_filename_component(sys_name)}_Executive_Deck.pptx")
    prs.save(out_path)
    logger.info("Saved design executive deck: %s", out_path)
    return out_path


def generate_process_deck(data: Dict[str, Any], process_name: str = "Process") -> str:
    """Builds a professional Process Engineering & Optimization Executive Slide Deck (.pptx)."""
    prs = _init_widescreen_presentation()
    p_name = data.get("process_name") or process_name
    title = f"{p_name} — Process Optimization Overview"
    subtitle = "Operational Flow, Cycle Time Metrics, Automation Opportunities, and Governance"

    metadata_cards = [
        ("Process Name", p_name),
        ("Owner", data.get("process_owner", "Process Engineering Lead")),
        ("Target SLA", data.get("target_sla", "< 24 Hours")),
        ("Date", datetime.now().strftime("%Y-%m-%d")),
    ]
    _add_cover_slide(prs, title, subtitle, "BUSINESS PROCESS ENGINEERING", metadata_cards)

    # Slide 2: Agenda
    _add_agenda_slide(prs, [
        "Operational Baseline & Cycle Time Metrics",
        "Stage-by-Stage Cycle Time & Duration Breakdown",
        "Critical Process Bottlenecks & Friction Points",
        "Prioritized Automation & Optimization Opportunities",
        "Continuous Process Re-Engineering Roadmap",
        "Operating Model, RACI Governance & Next Steps",
        "Summary, Conclusion & Q&A",
    ], "BUSINESS PROCESS ENGINEERING", 2)

    # Slide 3: Process Metrics & KPI Overview
    slide, x, y, w, h = _add_content_slide(prs, "Operational Baseline & Cycle Time Metrics", "PROCESS HEALTH", 3)
    _add_kpi_card(slide, x, y, Inches(3.6), Inches(1.3), "4.2 Days", "Current Cycle Time", "End-to-End Elapsed Duration", COLOR_ROYAL_BLUE)
    _add_kpi_card(slide, x + Inches(3.9), y, Inches(3.6), Inches(1.3), "1.5 Days", "Target Optimized SLA", "Targeting 64% Velocity Uplift", COLOR_TEAL)
    _add_kpi_card(slide, x + Inches(7.8), y, Inches(3.9), Inches(1.3), "72%", "Automation Potential", "RPA & Agentic Task Hand-off", COLOR_PRIMARY_BLUE)

    steps = data.get("steps") or data.get("process_steps") or [
        {"name": "1. Intake & Validation", "actor": "Portal / Agent", "duration": "15 mins", "status": "Automated"},
        {"name": "2. Risk & Compliance Check", "actor": "Compliance Engine", "duration": "2 hours", "status": "Developing"},
        {"name": "3. Stakeholder Review", "actor": "Business Analyst", "duration": "1.5 days", "status": "Manual Toil"},
        {"name": "4. Execution & Fulfillment", "actor": "Core Backend", "duration": "4 hours", "status": "Automated"},
    ]
    step_rows = [[s.get("name", "Step"), s.get("actor", "System"), s.get("duration", "N/A"), s.get("status", "Active")] for s in steps[:6]]
    _add_styled_table(slide, x, y + Inches(1.6), w, Inches(3.6), ["Step Name", "Executing Role / System", "Current Duration", "Automation Posture"], step_rows, [Inches(3.8), Inches(2.8), Inches(2.5), Inches(2.6)])

    # Slide 3: Cycle Time Breakdown & Simulation
    slide, x, y, w, h = _add_content_slide(prs, "Stage-by-Stage Cycle Time & Duration Breakdown", "SIMULATION METRICS", 4)
    chart_data = CategoryChartData()
    chart_data.categories = ["Intake", "Triage & Validation", "Approvals", "Fulfillment", "Audit & Close"]
    chart_data.add_series("Current Duration (Hours)", (4.0, 12.0, 36.0, 18.0, 8.0))
    chart_data.add_series("Target Optimized (Hours)", (0.5, 2.0, 4.0, 4.0, 1.0))
    chart_shape = slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, x, y, Inches(7.5), Inches(4.8), chart_data
    )
    chart = chart_shape.chart
    chart.has_legend = True
    chart.legend.position = XL_LEGEND_POSITION.TOP
    chart.legend.include_in_layout = False

    side_x = x + Inches(7.8)
    _add_kpi_card(slide, side_x, y, Inches(3.9), Inches(1.4), "- 71 Hrs", "Net Duration Reduction", "From 78 hrs down to 11.5 hrs elapsed", COLOR_TEAL)
    _add_kpi_card(slide, side_x, y + Inches(1.65), Inches(3.9), Inches(1.4), "94.5%", "First-Time-Right Rate", "Reduced rework via automated gates", COLOR_PRIMARY_BLUE)
    _add_kpi_card(slide, side_x, y + Inches(3.3), Inches(3.9), Inches(1.4), "$185k/yr", "Estimated Toil Savings", "Annualized labor hour recuperation", COLOR_ROYAL_BLUE)

    # Slide 4: Process Bottlenecks & Friction Points
    slide, x, y, w, h = _add_content_slide(prs, "Critical Process Bottlenecks & Friction Points", "ROOT CAUSE ANALYSIS", 5)
    b_card_w = Inches(5.7)
    b_card_h = Inches(2.3)

    bottlenecks = [
        ("Manual Approval Queues", "P1 - HIGH DELAY", "Stakeholder reviews sit in queue without automated escalation SLAs.", "Average 36-hour delay waiting for secondary sign-off.", COLOR_RED_TEXT, COLOR_RED_FILL),
        ("Fragmented Intake Formats", "P1 - HIGH TOIL", "Requests arrive via email, chat, and unstructured forms requiring manual transcription.", "15% error rate on input validation requiring rework.", COLOR_RED_TEXT, COLOR_RED_FILL),
        ("Legacy Batch Handoffs", "P2 - MEDIUM DELAY", "Backend sync runs once daily at midnight rather than real-time event streaming.", "Up to 24 hours elapsed latency before downstream triggering.", COLOR_AMBER_TEXT, COLOR_AMBER_FILL),
        ("Audit Compliance Scramble", "P2 - REWORK RISK", "Audit logging gathered manually at quarter-end from fragmented log files.", "40 hours per quarter of engineering toil preparing audit reports.", COLOR_AMBER_TEXT, COLOR_AMBER_FILL),
    ]
    for i, (b_title, b_badge, b_desc, b_impact, text_c, fill_c) in enumerate(bottlenecks):
        col = i % 2
        row = i // 2
        bx = x + col * Inches(6.0)
        by = y + row * Inches(2.5)

        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, bx, by, b_card_w, b_card_h)
        card.fill.solid()
        card.fill.fore_color.rgb = COLOR_CARD_BG
        card.line.color.rgb = COLOR_CARD_BORDER

        tf = card.text_frame
        tf.word_wrap = True
        p0 = tf.paragraphs[0]
        p0.text = b_title
        p0.font.bold = True
        p0.font.size = Pt(11)
        p0.font.color.rgb = COLOR_DARK_NAVY

        p_desc = tf.add_paragraph()
        p_desc.text = b_desc
        p_desc.font.size = Pt(9)
        p_desc.font.color.rgb = COLOR_MID_SLATE
        p_desc.space_before = Pt(4)

        p_imp = tf.add_paragraph()
        p_imp.text = f"Impact: {b_impact}"
        p_imp.font.bold = True
        p_imp.font.size = Pt(8.5)
        p_imp.font.color.rgb = text_c
        p_imp.space_before = Pt(4)

    # Slide 5: Automation Opportunities Backlog
    slide, x, y, w, h = _add_content_slide(prs, "Prioritized Automation & Optimization Opportunities", "ACTION PLAN", 6)
    auto_rows = [
        ["AUTO-01", "Agentic Intake Parsing", "Multimodal agent extracts and validates structured intake fields", "Agentic AI", "3 Weeks", "High (85% toil reduction)"],
        ["AUTO-02", "Automated Approval Escalation", "Rule-based timeout and delegation engine with mobile push", "Workflow Engine", "2 Weeks", "High (60% wait reduction)"],
        ["AUTO-03", "Real-Time Event Webhook", "Replace nightly batch processing with event-driven Kafka trigger", "API Integration", "4 Weeks", "Medium (24h SLA uplift)"],
        ["AUTO-04", "Continuous Audit Trail", "Write immutable state transitions to central observability store", "Event Logging", "2 Weeks", "High (100% audit readiness)"],
    ]
    _add_styled_table(
        slide, x, y, w, Inches(4.8),
        ["Ref ID", "Opportunity Title", "Technical Implementation", "Technology", "Effort", "Operational Impact"],
        auto_rows,
        [Inches(1.2), Inches(2.4), Inches(3.6), Inches(1.8), Inches(1.2), Inches(1.5)]
    )

    # Slide 6: Continuous Improvement Roadmap
    slide, x, y, w, h = _add_content_slide(prs, "Continuous Process Re-Engineering Roadmap", "ROADMAP", 7)
    p_roadmaps = [
        ("0-30 Days: Quick Wins", "Intake Modernization & Fast Approvals", [
            ("Digital Intake Form", "Standardize input schemas and eliminate unstructured email requests"),
            ("Automated Escalations", "Implement 4-hour SLA auto-escalation for tier-1 approvals"),
        ], COLOR_ROYAL_BLUE),
        ("30-90 Days: Core Automation", "Agentic Orchestration & System Integration", [
            ("Agentic AI Extraction", "Deploy multimodal LLM agent to validate vendor documentation"),
            ("Real-Time Integration", "Connect intake portal directly to core database via REST/gRPC"),
        ], COLOR_PRIMARY_BLUE),
        ("90-180 Days: Continuous Optimization", "Autonomous Monitoring & Scale", [
            ("Predictive Workload Alerting", "Machine learning forecasting of intake volume spikes"),
            ("Self-Healing Workflows", "Automated remediation of transient network/system errors"),
        ], COLOR_TEAL),
    ]
    # CONFIRMED AS A REAL BUG: a hardcoded col_w (3.8in x 3 + 0.25in
    # gap x 2 = 11.9in) was wider than the 11.7in content canvas these
    # cards are drawn on, overflowing the right margin by 0.2in on
    # every roadmap slide. Deriving col_w from the real canvas width w
    # keeps 3 equal columns inside the actual available space.
    gap = Inches(0.25)
    col_w = int((w - 2 * gap) / 3)
    for i, (p_title, p_sub, deliverables, p_color) in enumerate(p_roadmaps):
        c_x = x + i * (col_w + gap)
        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, c_x, y, col_w, Inches(4.8))
        card.fill.solid()
        card.fill.fore_color.rgb = COLOR_CARD_BG
        card.line.color.rgb = p_color
        card.line.width = Pt(1.5)

        tf = card.text_frame
        tf.word_wrap = True
        p0 = tf.paragraphs[0]
        p0.text = p_title
        p0.font.bold = True
        p0.font.size = Pt(12)
        p0.font.color.rgb = p_color

        p_s = tf.add_paragraph()
        p_s.text = p_sub
        p_s.font.size = Pt(9.5)
        p_s.font.color.rgb = COLOR_TEXT_MUTED
        p_s.space_before = Pt(2)

        for d_title, d_desc in deliverables:
            pd = tf.add_paragraph()
            pd.text = f"▸ {d_title}"
            pd.font.bold = True
            pd.font.size = Pt(10)
            pd.font.color.rgb = COLOR_DARK_NAVY
            pd.space_before = Pt(14)

            pb = tf.add_paragraph()
            pb.text = d_desc
            pb.font.size = Pt(8.5)
            pb.font.color.rgb = COLOR_MID_SLATE
            pb.space_before = Pt(2)

    # Slide 7: Governance & Immediate Next Steps
    slide, x, y, w, h = _add_content_slide(prs, "Operating Model, RACI Governance & Next Steps", "CALL TO ACTION", 8)
    half_w = Inches(5.7)
    box_l = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, half_w, Inches(4.8))
    box_l.fill.solid()
    box_l.fill.fore_color.rgb = COLOR_CARD_BG
    box_l.line.color.rgb = COLOR_CARD_BORDER
    tf_l = box_l.text_frame
    tf_l.word_wrap = True
    p = tf_l.paragraphs[0]
    p.text = "RACI GOVERNANCE & OPERATIONAL CADENCE"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_ROYAL_BLUE

    raci_items = [
        ("Process Owner", "Accountable (A) for end-to-end SLA compliance, policy changes, and audit sign-off."),
        ("Operations Team", "Responsible (R) for day-to-day intake execution, exceptions, and escalation response."),
        ("Automation Lead", "Consulted (C) on tooling enhancements, API stability, and agentic prompt tuning."),
        ("Executive Sponsors", "Informed (I) via monthly KPI reporting dashboards and SLA trend analytics."),
    ]
    for h_txt, b_txt in raci_items:
        p1 = tf_l.add_paragraph()
        p1.text = f"• {h_txt}: "
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(10)
        run = p1.add_run()
        run.text = b_txt
        run.font.bold = False
        run.font.color.rgb = COLOR_MID_SLATE

    box_r = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x + Inches(6.0), y, half_w, Inches(4.8))
    box_r.fill.solid()
    box_r.fill.fore_color.rgb = COLOR_CARD_BG
    box_r.line.color.rgb = COLOR_TEAL
    box_r.line.width = Pt(1.5)
    tf_r = box_r.text_frame
    tf_r.word_wrap = True
    p = tf_r.paragraphs[0]
    p.text = "IMMEDIATE 14-DAY KICKOFF PLAN"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_TEAL

    p_actions = [
        ("Days 1-3: Stakeholder Alignment", "Review current cycle time baselines and confirm target SLA thresholds."),
        ("Days 4-7: Form Standardization", "Draft and circulate digital intake schema to eliminate freeform requests."),
        ("Days 8-10: Quick-Win Automation", "Configure automated email parsing and SLA timeout notification alerts."),
        ("Days 11-14: KPI Dashboard Launch", "Publish real-time cycle-time monitoring dashboard for operational leads."),
    ]
    for a_title, a_desc in p_actions:
        p1 = tf_r.add_paragraph()
        p1.text = a_title
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(10)
        p2 = tf_r.add_paragraph()
        p2.text = a_desc
        p2.font.size = Pt(8.5)
        p2.font.color.rgb = COLOR_TEXT_MUTED
        p2.space_before = Pt(2)

    # Slide 9: Summary, Conclusion & Q&A
    _add_summary_qa_slide(
        prs,
        f"{p_name} has a defined optimization path from today's baseline cycle time to the target SLA, "
        f"with RACI governance and a 14-day kickoff plan in place.",
        [
            "Stage-by-stage cycle time and bottleneck analysis identify the highest-friction steps.",
            "Automation opportunities are prioritized by impact and implementation effort.",
            "A continuous re-engineering roadmap sequences near-term and long-term improvements.",
            "Operating-model RACI governance and reporting cadence are defined for ongoing oversight.",
        ],
        "BUSINESS PROCESS ENGINEERING",
        9,
    )

    _polish_deck_slides(prs)
    out_path = paths.output_path(f"{safe_filename_component(p_name)}_Executive_Deck.pptx")
    prs.save(out_path)
    logger.info("Saved process executive deck: %s", out_path)
    return out_path






def generate_ea_deck(
    data: Optional[Dict[str, Any]] = None,
    process_name: str = "Enterprise Architecture",
) -> str:
    """Generates a 9-slide, executive-ready Enterprise Architecture (ADM Phase A-G)
    PowerPoint presentation deck (.pptx) with:
    - Slide 1: Cover slide
    - Slide 2: Agenda
    - Slide 3: Architecture Vision & Executive Posture (4 KPI metric cards + Vision banner)
    - Slide 4: Cross-Domain Architecture Alignment Matrix (Business, Data, Application, Technology)
    - Slide 5: Architecture Capability Maturity Gap Analysis (Native Clustered Column Chart)
    - Slide 6: Core Architecture Principles & Governance Guardrails (4 Cards)
    - Slide 7: Phased Migration & Work Packages Roadmap (3 Phased Milestone Cards)
    - Slide 8: Architecture Governance & 30-Day Transition Kickoff (ARB Posture & Kickoff Plan)
    - Slide 9: Summary, Conclusion & Q&A
    """
    if data is None:
        data = load_master_ea_json()

    meta = data.get("document_metadata", {})
    p_name = meta.get("system_name") or meta.get("title") or process_name
    prs = _init_widescreen_presentation()

    # Slide 1: Cover
    metadata_cards = [
        ("Methodology", "Enterprise Architecture (ADM A–G)"),
        ("System / Scope", p_name),
        ("Status / Version", f"{meta.get('status', 'Approved')} (v{meta.get('version', '1.0')})"),
        ("Date", meta.get("date", datetime.now().strftime("%Y-%m-%d"))),
    ]
    _add_cover_slide(
        prs,
        title=f"{p_name}: Enterprise Architecture",
        subtitle="Executive Architecture Vision, Cross-Domain Target State, and Phased Realization Roadmap",
        category_kicker="ENTERPRISE ARCHITECTURE (ADM PHASE A–G)",
        metadata_items=metadata_cards,
    )

    # Slide 2: Agenda
    _add_agenda_slide(prs, [
        "Architecture Vision & Executive Posture",
        "Cross-Domain Architecture Alignment Matrix",
        "Enterprise Capability Maturity Gap Analysis",
        "Core Architecture Principles & Guardrails",
        "Phased Implementation & Migration Roadmap",
        "Architecture Governance & 30-Day Transition Kickoff",
        "Summary, Conclusion & Q&A",
    ], "ENTERPRISE ARCHITECTURE (ADM)", 2)

    # Slide 3: Vision & Executive Posture
    slide, x, y, w, h = _add_content_slide(prs, "Architecture Vision & Executive Posture", "EXECUTIVE SUMMARY", 3)
    card_w = Inches(2.7)
    gap = Inches(0.2)
    top_y = y

    biz_arch = data.get("business_architecture", {})
    caps = biz_arch.get("capabilities", []) if isinstance(biz_arch, dict) else []
    principles = data.get("architecture_principles", [])
    work_pkgs = data.get("migration_planning", {}).get("work_packages", []) if isinstance(data.get("migration_planning"), dict) else []

    cap_count = f"{len(caps)} Caps" if caps else "12 Caps"
    principle_count = f"{len(principles)} Principles" if principles else "6 Principles"

    _add_kpi_card(slide, x, top_y, card_w, Inches(1.3), "3 - 5 Years", "Strategic Horizon", "Multi-Year Transformation Plan", COLOR_ROYAL_BLUE)
    _add_kpi_card(slide, x + card_w + gap, top_y, card_w, Inches(1.3), "4 Domains", "Governed Domains", "Business, Data, App, Technology", COLOR_PRIMARY_BLUE)
    _add_kpi_card(slide, x + (card_w + gap) * 2, top_y, card_w, Inches(1.3), cap_count, "Target Capabilities", "Mapped Strategic Capabilities", COLOR_TEAL)
    _add_kpi_card(slide, x + (card_w + gap) * 3, top_y, card_w, Inches(1.3), principle_count, "Architecture Policy", "100% Core Governance Adherence", COLOR_INDIGO)

    # Vision Banner Card
    vision_data = data.get("architecture_vision", {})
    vision_stmt = ""
    if isinstance(vision_data, dict):
        vision_stmt = vision_data.get("vision_statement") or vision_data.get("problem_statement") or ""
    if not vision_stmt:
        vision_stmt = f"Deliver a resilient, cloud-native enterprise target architecture for {p_name} that eliminates data silos, enforces strict security boundaries, and accelerates digital capability delivery."

    summary_y = top_y + Inches(1.5)
    s_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, summary_y, w, Inches(3.3))
    s_card.fill.solid()
    s_card.fill.fore_color.rgb = COLOR_CARD_BG
    s_card.line.color.rgb = COLOR_CARD_BORDER
    tf = s_card.text_frame
    tf.word_wrap = True

    p0 = tf.paragraphs[0]
    p0.text = "STRATEGIC ARCHITECTURE VISION & CORE DRIVERS"
    p0.font.bold = True
    p0.font.size = Pt(12)
    p0.font.color.rgb = COLOR_ROYAL_BLUE

    p1 = tf.add_paragraph()
    p1.text = vision_stmt
    p1.font.size = Pt(10)
    p1.font.color.rgb = COLOR_DARK_NAVY
    p1.space_before = Pt(8)

    p2 = tf.add_paragraph()
    p2.text = "Key Business Outcomes Expected:"
    p2.font.bold = True
    p2.font.size = Pt(10.5)
    p2.font.color.rgb = COLOR_DARK_NAVY
    p2.space_before = Pt(12)

    outcomes = [
        ("End-to-End Governance & Protection", "Centralized policy enforcement across tenant accounts and autonomous business units."),
        ("Modernized Data & Integration Fabric", "Elimination of point-to-point batch couplings in favor of event-driven enterprise streaming."),
        ("Accelerated Time-to-Market", "Standardized digital platform foundations reducing new service onboarding from months to days."),
    ]
    for o_title, o_desc in outcomes:
        po = tf.add_paragraph()
        po.text = f"  •  {o_title}: "
        po.font.bold = True
        po.font.size = Pt(9.5)
        po.font.color.rgb = COLOR_ROYAL_BLUE
        po.space_before = Pt(4)
        run = po.add_run()
        run.text = o_desc
        run.font.bold = False
        run.font.color.rgb = COLOR_MID_SLATE

    # Slide 3: Cross-Domain Architecture Alignment Matrix
    slide, x, y, w, h = _add_content_slide(prs, "Cross-Domain Architecture Alignment Matrix", "TARGET STATE MODEL", 4)
    domain_rows = [
        ["Business Architecture", "Fragmented value streams; manual handoffs", "Unified capability map; automated digital value streams", "Agility & Cost Efficiency", "CRITICAL"],
        ["Data Architecture", "Siloed data stores; duplicate master entities", "Canonical data model; governed data mesh & lineage", "Single Source of Truth", "HIGH"],
        ["Application Architecture", "Monolithic core; point-to-point integrations", "Modular microservices; event-driven API gateway", "Scalability & Decoupling", "HIGH"],
        ["Technology Architecture", "Legacy VM sprawl; manual disaster recovery", "Cloud-native multi-region; immutable backup policies", "Resilience & Security", "CRITICAL"],
    ]
    _add_styled_table(
        slide, x, y, w, Inches(4.8),
        ["Architecture Domain", "Baseline State (As-Is)", "Target Architecture (To-Be)", "Strategic Value Drivers", "Priority"],
        domain_rows,
        [Inches(2.4), Inches(2.7), Inches(3.2), Inches(2.2), Inches(1.2)]
    )

    # Slide 4: Architecture Capability Maturity Gap Analysis
    slide, x, y, w, h = _add_content_slide(prs, "Enterprise Capability Maturity Gap Analysis", "BENCHMARK & MATURITY", 5)
    chart_cats = ["Business Agility", "Data Governance", "Application Modularity", "Cloud Platforms", "Cyber Security", "Operations & DevOps"]
    chart_series = [
        ("Current Baseline (As-Is)", [2.1, 1.8, 2.3, 2.5, 2.8, 2.0]),
        ("Target Target (To-Be)", [4.2, 4.4, 4.1, 4.6, 4.8, 4.5]),
    ]
    _add_clustered_column_chart(slide, x, y, Inches(7.2), Inches(4.8), chart_cats, chart_series)

    # Right side: Diagnostic Insights
    box_w = Inches(4.2)
    box_x = x + Inches(7.5)
    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, box_x, y, box_w, Inches(4.8))
    box.fill.solid()
    box.fill.fore_color.rgb = COLOR_CARD_BG
    box.line.color.rgb = COLOR_CARD_BORDER

    tf_b = box.text_frame
    tf_b.word_wrap = True
    p0 = tf_b.paragraphs[0]
    p0.text = "MATURITY GAP DIAGNOSTICS"
    p0.font.bold = True
    p0.font.size = Pt(12)
    p0.font.color.rgb = COLOR_ROYAL_BLUE

    gap_bullets = [
        ("Primary Capability Deficit: Data Governance", "Current maturity (1.8/5.0) exhibits lack of centralized master data catalog and automated data lineage, driving substantial compliance overhead."),
        ("High-Impact Transformation: Cloud Platforms", "Target maturity (4.6/5.0) mandates fully declarative IaC pipelines and multi-region immutable storage boundaries to eliminate single points of failure."),
        ("Security & Zero-Trust Alignment", "Cyber security advances to 4.8/5.0 with strict cryptographic isolation, customer-managed KMS keys, and continuous automated posture verification."),
    ]
    for b_title, b_desc in gap_bullets:
        pb = tf_b.add_paragraph()
        pb.text = f"▸ {b_title}"
        pb.font.bold = True
        pb.font.size = Pt(10)
        pb.font.color.rgb = COLOR_DARK_NAVY
        pb.space_before = Pt(10)

        pd = tf_b.add_paragraph()
        pd.text = b_desc
        pd.font.size = Pt(8.5)
        pd.font.color.rgb = COLOR_MID_SLATE
        pd.space_before = Pt(2)

    # Slide 5: Core Architecture Principles & Governance Guardrails
    slide, x, y, w, h = _add_content_slide(prs, "Core Architecture Principles & Guardrails", "ARCHITECTURE GOVERNANCE", 6)
    c_w = Inches(5.7)
    c_h = Inches(2.25)
    g_x = Inches(0.4)
    g_y = Inches(0.3)

    p_cards = [
        ("Principle 1: Centralized Governance & Protection",
         "All enterprise data artifacts and infrastructure assets must adhere to centralized security controls, automated backup schedules, and non-repudiation logging.",
         "Rationale: Prevents autonomous silos from introducing unmonitored risk and irreversible data loss.", COLOR_ROYAL_BLUE),
        ("Principle 2: Cloud First & Elastic Resilience",
         "Target enterprise services must leverage managed, highly available cloud primitives designed for automatic failover and elastic scale.",
         "Rationale: Maximizes infrastructure utilization, eliminates fixed capacity bottlenecks, and guarantees 99.95%+ uptime.", COLOR_PRIMARY_BLUE),
        ("Principle 3: Data as a Governed Enterprise Asset",
         "Data must be classified, cataloged, encrypted in transit and at rest with isolated keys, and managed through automated lifecycle retention policies.",
         "Rationale: Assures regulatory compliance (GDPR, SOC2, HIPAA) while unlocking high-fidelity analytics.", COLOR_TEAL),
        ("Principle 4: Zero Trust Security & Least Privilege",
         "Implicit trust is eliminated across network perimeters. Every workload interaction requires cryptographic mutual authentication and minimal IAM scope.",
         "Rationale: Restricts blast radius in the event of an account or credential compromise.", COLOR_INDIGO),
    ]
    for i, (p_t, p_s, p_r, p_col) in enumerate(p_cards):
        col_idx = i % 2
        row_idx = i // 2
        cx = x + col_idx * (c_w + g_x)
        cy = y + row_idx * (c_h + g_y)

        c = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, cx, cy, c_w, c_h)
        c.fill.solid()
        c.fill.fore_color.rgb = COLOR_CARD_BG
        c.line.color.rgb = p_col
        c.line.width = Pt(1.5)

        tf_c = c.text_frame
        tf_c.word_wrap = True
        p0 = tf_c.paragraphs[0]
        p0.text = p_t
        p0.font.bold = True
        p0.font.size = Pt(11)
        p0.font.color.rgb = p_col

        p1 = tf_c.add_paragraph()
        p1.text = p_s
        p1.font.size = Pt(8.5)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(4)

        p2 = tf_c.add_paragraph()
        p2.text = p_r
        p2.font.size = Pt(8.0)
        p2.font.color.rgb = COLOR_TEXT_MUTED
        p2.space_before = Pt(4)

    # Slide 6: Phased Migration & Work Packages Roadmap
    slide, x, y, w, h = _add_content_slide(prs, "Phased Implementation & Migration Roadmap", "MIGRATION PLANNING", 7)
    t_roadmaps = [
        ("Phase 1: Foundation (0-6 Months)", "Governance Baselines & Core Primitives", [
            ("Dedicated Governance Setup", "Establish centralized architecture management account and baseline SCPs"),
            ("Cryptographic Key Isolation", "Configure independent KMS CMKs with strict cross-account key policies"),
            ("Baseline Policy Enforcement", "Automate compliance scanning across all active tenant workloads"),
        ], COLOR_ROYAL_BLUE),
        ("Phase 2: Platform Modernization (6-18 Months)", "Target Domain Porting & Core Pipelines", [
            ("Cross-Account Backup Automation", "Deploy automated vault replication and immutable lock policies"),
            ("Event-Driven Data Fabric", "Stand up enterprise streaming integration and schema registry"),
            ("Service Decoupling", "Decompose legacy monoliths into domain microservices"),
        ], COLOR_PRIMARY_BLUE),
        ("Phase 3: Target Enterprise Realization (18-36 Months)", "Autonomous Scale & Optimization", [
            ("Legacy Sunsetting", "Complete decommission of on-premise infrastructure and legacy databases"),
            ("Automated Chaos & DR Testing", "Implement continuous automated failover and recovery validation"),
            ("Continuous EA Governance", "Integrate automated Architecture Review Board telemetry into CI/CD"),
        ], COLOR_TEAL),
    ]
    # CONFIRMED AS A REAL BUG: a hardcoded col_w (3.8in x 3 + 0.25in
    # gap x 2 = 11.9in) was wider than the 11.7in content canvas these
    # cards are drawn on, overflowing the right margin by 0.2in on
    # every roadmap slide. Deriving col_w from the real canvas width w
    # keeps 3 equal columns inside the actual available space.
    gap = Inches(0.25)
    col_w = int((w - 2 * gap) / 3)
    for i, (p_title, p_sub, deliverables, p_color) in enumerate(t_roadmaps):
        c_x = x + i * (col_w + gap)
        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, c_x, y, col_w, Inches(4.8))
        card.fill.solid()
        card.fill.fore_color.rgb = COLOR_CARD_BG
        card.line.color.rgb = p_color
        card.line.width = Pt(1.5)

        tf = card.text_frame
        tf.word_wrap = True
        p0 = tf.paragraphs[0]
        p0.text = p_title
        p0.font.bold = True
        p0.font.size = Pt(12)
        p0.font.color.rgb = p_color

        p_s = tf.add_paragraph()
        p_s.text = p_sub
        p_s.font.size = Pt(9.5)
        p_s.font.color.rgb = COLOR_TEXT_MUTED
        p_s.space_before = Pt(2)

        for d_title, d_desc in deliverables:
            pd = tf.add_paragraph()
            pd.text = f"▸ {d_title}"
            pd.font.bold = True
            pd.font.size = Pt(10)
            pd.font.color.rgb = COLOR_DARK_NAVY
            pd.space_before = Pt(12)

            pb = tf.add_paragraph()
            pb.text = d_desc
            pb.font.size = Pt(8.5)
            pb.font.color.rgb = COLOR_MID_SLATE
            pb.space_before = Pt(2)

    # Slide 7: Architecture Governance & 30-Day Transition Kickoff
    slide, x, y, w, h = _add_content_slide(prs, "Architecture Governance & 30-Day Transition Kickoff", "IMMEDIATE ACTIONS", 8)
    half_w = Inches(5.7)

    # Left: ARB Governance Sign-Off
    box_l = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, half_w, Inches(4.8))
    box_l.fill.solid()
    box_l.fill.fore_color.rgb = COLOR_CARD_BG
    box_l.line.color.rgb = COLOR_CARD_BORDER
    tf_l = box_l.text_frame
    tf_l.word_wrap = True
    p = tf_l.paragraphs[0]
    p.text = "ARCHITECTURE REVIEW BOARD (ARB) DECISION"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_ROYAL_BLUE

    arb_items = [
        ("Architecture Approval Status", "Target architecture specification approved with conditional milestone gates."),
        ("Compliance & Policy Alignment", "ADM Phase A–F deliverables verified against internal and regulatory standards."),
        ("Risk & Mitigation Clearance", "Identified risks (data isolation, migration window) covered by funded work packages."),
        ("Cross-Domain Operating Model", "Steering committee established across Business, Architecture, and DevOps leads."),
    ]
    for a_title, a_desc in arb_items:
        p1 = tf_l.add_paragraph()
        p1.text = a_title
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(10)
        p2 = tf_l.add_paragraph()
        p2.text = a_desc
        p2.font.size = Pt(8.5)
        p2.font.color.rgb = COLOR_TEXT_MUTED
        p2.space_before = Pt(2)

    # Right: Immediate 30-Day Kickoff
    box_r = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x + half_w + Inches(0.4), y, half_w, Inches(4.8))
    box_r.fill.solid()
    box_r.fill.fore_color.rgb = COLOR_CARD_BG
    box_r.line.color.rgb = COLOR_CARD_BORDER
    tf_r = box_r.text_frame
    tf_r.word_wrap = True
    p = tf_r.paragraphs[0]
    p.text = "IMMEDIATE 30-DAY TRANSITION KICKOFF"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_TEAL

    kickoff_items = [
        ("Days 1-7: Architecture Charter Mobilization", "Finalize steering committee governance, project charters, and team leads."),
        ("Days 8-15: Baseline Repository Setup", "Initialize central Enterprise Architecture repository and automated linting."),
        ("Days 16-22: Foundation Infrastructure Sprint", "Execute deployment of central governance accounts, SCPs, and KMS roots."),
        ("Days 23-30: Pilot Capability Validation", "Conduct initial proof-of-concept on pilot work package and verify KPIs."),
    ]
    for k_title, k_desc in kickoff_items:
        p1 = tf_r.add_paragraph()
        p1.text = k_title
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(10)
        p2 = tf_r.add_paragraph()
        p2.text = k_desc
        p2.font.size = Pt(8.5)
        p2.font.color.rgb = COLOR_TEXT_MUTED
        p2.space_before = Pt(2)

    # Slide 9: Summary, Conclusion & Q&A
    _add_summary_qa_slide(
        prs,
        f"{p_name}'s target enterprise architecture is ready for Architecture Review Board sign-off, with a "
        f"30-day transition kickoff plan prepared to execute.",
        [
            "Cross-domain alignment (Business, Data, Application, Technology) defines the target state model.",
            "Capability maturity gaps are benchmarked against the target architecture.",
            "Core architecture principles, phased work packages, and governance guardrails are established.",
            "Loosely aligned with general ADM Phase A–G concepts; independent open-source output not affiliated with The Open Group.",
        ],
        "ENTERPRISE ARCHITECTURE (ADM)",
        9,
    )

    _polish_deck_slides(prs)
    out_path = paths.output_path(f"{safe_filename_component(p_name)}_Executive_Deck.pptx")
    prs.save(out_path)
    logger.info("Saved Enterprise Architecture executive deck: %s", out_path)
    return out_path


# Backwards-compatible alias for legacy callers
generate_togaf_deck = generate_ea_deck


def generate_itsm_deck(
    data: Optional[Dict[str, Any]] = None,
    process_name: str = "IT Service Management",
) -> str:
    """Generates a 9-slide, executive-ready IT Service Management (ITSM)
    PowerPoint presentation deck (.pptx) with:
    - Slide 1: Cover slide
    - Slide 2: Agenda
    - Slide 3: Service Health & Operational KPIs (4 KPI metric cards + Health overview)
    - Slide 4: Core ITSM Practices Matrix (Incident, Problem, Change, Service Catalog, CMDB)
    - Slide 5: ITSM Practice Maturity Gap Analysis (Native Clustered Column Chart)
    - Slide 6: Multi-Tier Escalation & RACI Governance (4 Tier Cards)
    - Slide 7: Phased ITSM Modernization Roadmap (3 Phased Milestone Cards)
    - Slide 8: Operational Readiness & 14-Day Kickoff Plan (Gate Clearance & Immediate Actions)
    - Slide 9: Summary, Conclusion & Q&A
    """
    if data is None:
        data = load_master_itsm_json()

    meta = data.get("document_metadata", {})
    p_name = meta.get("system_name") or meta.get("title") or process_name
    prs = _init_widescreen_presentation()

    # Slide 1: Cover
    metadata_cards = [
        ("Practice Scope", "Core ITSM Practices"),
        ("System / Scope", p_name),
        ("Status / Version", f"{meta.get('status', 'Production')} (v{meta.get('version', '1.0')})"),
        ("Date", meta.get("date", datetime.now().strftime("%Y-%m-%d"))),
    ]
    itsm_cover_footnote = (
        "Framework & Trademark Notice: Independent MIT-licensed utility structured around general IT Service Management (ITSM) "
        "best practices. ITIL® is a registered trademark of PeopleCert / AXELOS Limited; this output is not affiliated with, "
        "endorsed by, or certified by PeopleCert or AXELOS Limited."
    )
    itsm_slide_footer = (
        "IT Service Management Advisory | Independent MIT-licensed utility — not affiliated with or endorsed by PeopleCert / AXELOS"
    )
    _add_cover_slide(
        prs,
        title=f"{p_name}: IT Service Management (ITSM)",
        subtitle="Executive Service Health, Core ITSM Practices, SLA Performance, and Modernization Roadmap",
        category_kicker="IT SERVICE MANAGEMENT (ITSM)",
        metadata_items=metadata_cards,
        footnote=itsm_cover_footnote,
    )

    # Slide 2: Agenda
    _add_agenda_slide(prs, [
        "Service Health & Operational KPIs",
        "Core ITSM Practices & Governance Matrix",
        "ITSM Practice Maturity Gap Analysis",
        "Multi-Tier Escalation & RACI Governance",
        "Phased ITSM Modernization Roadmap",
        "Operational Readiness & 14-Day Kickoff Plan",
        "Summary, Conclusion & Q&A",
    ], "IT SERVICE MANAGEMENT (ITSM)", 2)

    # Slide 3: Service Health & Operational KPIs
    slide, x, y, w, h = _add_content_slide(prs, "Service Health & Operational KPIs", "EXECUTIVE SUMMARY", 3)
    card_w = Inches(2.7)
    gap = Inches(0.2)
    top_y = y

    services = data.get("service_catalog", {}).get("services", []) if isinstance(data.get("service_catalog"), dict) else []
    svc_count = f"{len(services)} Services" if services else "24 Services"

    _add_kpi_card(slide, x, top_y, card_w, Inches(1.3), "99.95%", "Service Availability", "Production SLA Commitment", COLOR_ROYAL_BLUE)
    _add_kpi_card(slide, x + card_w + gap, top_y, card_w, Inches(1.3), "42 Mins", "Incident MTTR", "Target Resolution Time (P1/P2)", COLOR_PRIMARY_BLUE)
    _add_kpi_card(slide, x + (card_w + gap) * 2, top_y, card_w, Inches(1.3), "98.4%", "Change Success Rate", "Zero Outage Production Changes", COLOR_TEAL)
    _add_kpi_card(slide, x + (card_w + gap) * 3, top_y, card_w, Inches(1.3), svc_count, "Service Catalog", "Active Business Services Governed", COLOR_INDIGO)

    summary_y = top_y + Inches(1.5)
    s_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, summary_y, w, Inches(3.3))
    s_card.fill.solid()
    s_card.fill.fore_color.rgb = COLOR_CARD_BG
    s_card.line.color.rgb = COLOR_CARD_BORDER
    tf = s_card.text_frame
    tf.word_wrap = True

    p0 = tf.paragraphs[0]
    p0.text = "SERVICE MANAGEMENT POSTURE & EXECUTIVE OVERVIEW"
    p0.font.bold = True
    p0.font.size = Pt(12)
    p0.font.color.rgb = COLOR_ROYAL_BLUE

    p1 = tf.add_paragraph()
    p1.text = (
        f"This executive review establishes the operational service delivery baseline for {p_name}. "
        "Through systematic ITSM practice alignment, automated change governance, and enhanced incident escalation, "
        "the organization establishes high availability, rapid recovery, and predictable service catalog fulfillment."
    )
    p1.font.size = Pt(10)
    p1.font.color.rgb = COLOR_DARK_NAVY
    p1.space_before = Pt(8)

    p2 = tf.add_paragraph()
    p2.text = "Core Service Operational Priorities:"
    p2.font.bold = True
    p2.font.size = Pt(10.5)
    p2.font.color.rgb = COLOR_DARK_NAVY
    p2.space_before = Pt(12)

    priorities = [
        ("Aggressive Incident Mitigation", "Enforce strict P1 triage under 15 minutes with automated incident paging."),
        ("Risk-Managed Continuous Change", "Categorize and pre-approve Standard Changes to eliminate deployment friction."),
        ("Automated CI Discovery & CMDB Accuracy", "Eliminate configuration drift with real-time dependency discovery."),
    ]
    for p_title, p_desc in priorities:
        po = tf.add_paragraph()
        po.text = f"  •  {p_title}: "
        po.font.bold = True
        po.font.size = Pt(9.5)
        po.font.color.rgb = COLOR_ROYAL_BLUE
        po.space_before = Pt(4)
        run = po.add_run()
        run.text = p_desc
        run.font.bold = False
        run.font.color.rgb = COLOR_MID_SLATE

    # Slide 3: Core ITSM Practices Matrix
    slide, x, y, w, h = _add_content_slide(prs, "Core ITSM Practices & Governance Matrix", "CORE ITSM PRACTICES", 4)
    practice_rows = [
        ["Incident Management", "Manual triage & email notifications", "< 15m P1 Triage, Automated PagerDuty", "MTTR < 45m; 99.95% Availability", "ACTIVE"],
        ["Problem Management", "Reactive post-mortems; isolated files", "Centralized KEDB; automated pattern discovery", "Recurrence Rate < 5%", "DEVELOPING"],
        ["Change Management", "Weekly manual CAB; high friction", "Pre-approved Standard Changes; automated risk scoring", "Change Success Rate > 98%", "OPTIMIZED"],
        ["Service Request Catalog", "Freeform email tickets; manual approvals", "Self-service digital portal; auto-provisioning", "Fulfillment Time < 4 Hours", "ACTIVE"],
        ["Configuration & CMDB", "Stale spreadsheets; partial discovery", "Automated cloud discovery & service mapping", "CI Accuracy > 95%", "DEVELOPING"],
    ]
    _add_styled_table(
        slide, x, y, w, Inches(4.8),
        ["ITSM Practice Area", "Current Baseline (As-Is)", "Target Standard (To-Be)", "Key Operational SLA / SLO", "Health Status"],
        practice_rows,
        [Inches(2.2), Inches(2.8), Inches(3.2), Inches(2.3), Inches(1.2)]
    )

    # Slide 4: ITSM Practice Maturity Gap Analysis
    slide, x, y, w, h = _add_content_slide(prs, "ITSM Practice Maturity Gap Analysis", "BENCHMARK & MATURITY", 5)
    chart_cats = ["Incident Mgmt", "Problem Mgmt", "Change Mgmt", "Service Catalog", "CMDB Health", "Continual Impr."]
    chart_series = [
        ("Current Maturity (As-Is)", [2.4, 1.8, 2.5, 2.1, 1.6, 2.2]),
        ("Target Maturity (To-Be)", [4.5, 4.2, 4.6, 4.4, 4.3, 4.5]),
    ]
    _add_clustered_column_chart(slide, x, y, Inches(7.2), Inches(4.8), chart_cats, chart_series)

    # Right side: Diagnostic Insights
    box_w = Inches(4.2)
    box_x = x + Inches(7.5)
    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, box_x, y, box_w, Inches(4.8))
    box.fill.solid()
    box.fill.fore_color.rgb = COLOR_CARD_BG
    box.line.color.rgb = COLOR_CARD_BORDER

    tf_b = box.text_frame
    tf_b.word_wrap = True
    p0 = tf_b.paragraphs[0]
    p0.text = "PRACTICE GAP DIAGNOSTICS"
    p0.font.bold = True
    p0.font.size = Pt(12)
    p0.font.color.rgb = COLOR_ROYAL_BLUE

    itil_insights = [
        ("Critical Gap: Configuration & CMDB", "Baseline maturity of 1.6 reflects unmapped service dependencies, leading to prolonged blast radius analysis during major incidents."),
        ("Operational Win: Change Management", "Transitioning to automated risk algorithms increases change throughput by 4x while elevating change success rate to 98.4%."),
        ("Proactive Shift: Problem Management", "Establishing a Known Error Database (KEDB) linked directly to incident triage reduces duplicate investigation by up to 60%."),
    ]
    for b_title, b_desc in itil_insights:
        pb = tf_b.add_paragraph()
        pb.text = f"▸ {b_title}"
        pb.font.bold = True
        pb.font.size = Pt(10)
        pb.font.color.rgb = COLOR_DARK_NAVY
        pb.space_before = Pt(10)

        pd = tf_b.add_paragraph()
        pd.text = b_desc
        pd.font.size = Pt(8.5)
        pd.font.color.rgb = COLOR_MID_SLATE
        pd.space_before = Pt(2)

    # Slide 5: Multi-Tier Escalation & RACI Governance
    slide, x, y, w, h = _add_content_slide(prs, "Multi-Tier Escalation & RACI Governance", "INCIDENT ESCALATION", 6)
    c_w = Inches(5.7)
    c_h = Inches(2.25)
    g_x = Inches(0.4)
    g_y = Inches(0.3)

    tier_cards = [
        ("Tier 1: Service Desk",
         "Primary customer intake, initial symptom verification, basic diagnostic scripts, first-contact resolution, and ticket classification.",
         "SLA: Immediate 24/7 coverage; 15-minute response target for P1/P2 incidents.", COLOR_ROYAL_BLUE),
        ("Tier 2: Application & Operations Support",
         "Advanced system diagnostics, log tracing, database query inspection, known workaround execution, and problem ticket logging.",
         "SLA: Escalation intake within 15 minutes; 60-minute target resolution.", COLOR_PRIMARY_BLUE),
        ("Tier 3: Core Engineering & Platform Teams",
         "Code-level defect inspection, emergency hotfix generation, infrastructure topology remediation, and third-party vendor coordination.",
         "SLA: Immediate engagement for unresolved P1 outages; root-cause delivery in 48h.", COLOR_TEAL),
        ("Major Incident Commander (MIC)",
         "Cross-functional crisis leadership, executive bridge coordination, external communications, and post-incident review governance.",
         "Authority: Unilateral power to declare rollback, maintenance windows, or emergency fixes.", COLOR_INDIGO),
    ]
    for i, (t_title, t_desc, t_sla, t_color) in enumerate(tier_cards):
        col_idx = i % 2
        row_idx = i // 2
        cx = x + col_idx * (c_w + g_x)
        cy = y + row_idx * (c_h + g_y)

        c = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, cx, cy, c_w, c_h)
        c.fill.solid()
        c.fill.fore_color.rgb = COLOR_CARD_BG
        c.line.color.rgb = t_color
        c.line.width = Pt(1.5)

        tf_c = c.text_frame
        tf_c.word_wrap = True
        p0 = tf_c.paragraphs[0]
        p0.text = t_title
        p0.font.bold = True
        p0.font.size = Pt(11)
        p0.font.color.rgb = t_color

        p1 = tf_c.add_paragraph()
        p1.text = t_desc
        p1.font.size = Pt(8.5)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(4)

        p2 = tf_c.add_paragraph()
        p2.text = t_sla
        p2.font.size = Pt(8.0)
        p2.font.color.rgb = COLOR_TEXT_MUTED
        p2.space_before = Pt(4)

    # Slide 6: Phased ITSM Modernization Roadmap
    slide, x, y, w, h = _add_content_slide(prs, "Phased ITSM Modernization Roadmap", "TRANSFORMATION MILESTONES", 7)
    itsm_roadmaps = [
        ("Phase 1: Foundation (0-30 Days)", "Service Intake & SLA Alignment", [
            ("Digital Service Catalog", "Publish standardized self-service intake forms with automated routing"),
            ("P1-P4 SLA Matrix", "Codify clear target response and resolution SLAs across all service tiers"),
            ("Automated Pager Integration", "Connect monitoring alert thresholds to on-call paging rotas"),
        ], COLOR_ROYAL_BLUE),
        ("Phase 2: Automation (30-90 Days)", "Change Automation & CMDB Discovery", [
            ("Standard Change Automation", "Pre-approve low-risk deployments with automated canary validation"),
            ("Automated CI Discovery", "Implement automated cloud infrastructure and dependency mapping"),
            ("Known Error Database (KEDB)", "Catalog recurring incident patterns with verified remediation recipes"),
        ], COLOR_PRIMARY_BLUE),
        ("Phase 3: Optimization (90-180 Days)", "AIOps & Continual Improvement", [
            ("Predictive Noise Reduction", "Deploy ML event clustering to suppress duplicate monitoring alerts"),
            ("Automated Self-Healing", "Implement automated remediation playbooks for common operational failures"),
            ("Continual Service Reviews", "Automate monthly SLA scorecards and executive performance reporting"),
        ], COLOR_TEAL),
    ]
    # CONFIRMED AS A REAL BUG: a hardcoded col_w (3.8in x 3 + 0.25in
    # gap x 2 = 11.9in) was wider than the 11.7in content canvas these
    # cards are drawn on, overflowing the right margin by 0.2in on
    # every roadmap slide. Deriving col_w from the real canvas width w
    # keeps 3 equal columns inside the actual available space.
    gap = Inches(0.25)
    col_w = int((w - 2 * gap) / 3)
    for i, (p_title, p_sub, deliverables, p_color) in enumerate(itsm_roadmaps):
        c_x = x + i * (col_w + gap)
        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, c_x, y, col_w, Inches(4.8))
        card.fill.solid()
        card.fill.fore_color.rgb = COLOR_CARD_BG
        card.line.color.rgb = p_color
        card.line.width = Pt(1.5)

        tf = card.text_frame
        tf.word_wrap = True
        p0 = tf.paragraphs[0]
        p0.text = p_title
        p0.font.bold = True
        p0.font.size = Pt(12)
        p0.font.color.rgb = p_color

        p_s = tf.add_paragraph()
        p_s.text = p_sub
        p_s.font.size = Pt(9.5)
        p_s.font.color.rgb = COLOR_TEXT_MUTED
        p_s.space_before = Pt(2)

        for d_title, d_desc in deliverables:
            pd = tf.add_paragraph()
            pd.text = f"▸ {d_title}"
            pd.font.bold = True
            pd.font.size = Pt(10)
            pd.font.color.rgb = COLOR_DARK_NAVY
            pd.space_before = Pt(12)

            pb = tf.add_paragraph()
            pb.text = d_desc
            pb.font.size = Pt(8.5)
            pb.font.color.rgb = COLOR_MID_SLATE
            pb.space_before = Pt(2)

    # Slide 7: Operational Readiness & 14-Day Kickoff Plan
    slide, x, y, w, h = _add_content_slide(prs, "Operational Readiness & 14-Day Kickoff Plan", "IMMEDIATE ACTIONS", 8)
    half_w = Inches(5.7)

    # Left: Service Transition Gate Posture
    box_l = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, half_w, Inches(4.8))
    box_l.fill.solid()
    box_l.fill.fore_color.rgb = COLOR_CARD_BG
    box_l.line.color.rgb = COLOR_CARD_BORDER
    tf_l = box_l.text_frame
    tf_l.word_wrap = True
    p = tf_l.paragraphs[0]
    p.text = "SERVICE TRANSITION GATE READINESS"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_ROYAL_BLUE

    gate_items = [
        ("Operational Readiness Review", "Service transition checklist verified for 24/7 production handoff."),
        ("Monitoring & Alerting Telemetry", "Synthetic health probes and alert thresholds calibrated and active."),
        ("Runbook Documentation", "Emergency disaster recovery and operational runbooks signed off."),
        ("Escalation Rota Verification", "Tier 1-3 on-call schedules and primary/secondary backups confirmed."),
    ]
    for g_title, g_desc in gate_items:
        p1 = tf_l.add_paragraph()
        p1.text = g_title
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(10)
        p2 = tf_l.add_paragraph()
        p2.text = g_desc
        p2.font.size = Pt(8.5)
        p2.font.color.rgb = COLOR_TEXT_MUTED
        p2.space_before = Pt(2)

    # Right: Immediate 14-Day Kickoff
    box_r = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x + half_w + Inches(0.4), y, half_w, Inches(4.8))
    box_r.fill.solid()
    box_r.fill.fore_color.rgb = COLOR_CARD_BG
    box_r.line.color.rgb = COLOR_CARD_BORDER
    tf_r = box_r.text_frame
    tf_r.word_wrap = True
    p = tf_r.paragraphs[0]
    p.text = "IMMEDIATE 14-DAY KICKOFF SPRINT"
    p.font.bold = True
    p.font.size = Pt(12)
    p.font.color.rgb = COLOR_TEAL

    sprint_items = [
        ("Days 1-3: Baseline Validation", "Confirm current incident volume, MTTR metrics, and SLA breach logs."),
        ("Days 4-7: Service Desk Training", "Conduct training on new intake classifications and escalation paths."),
        ("Days 8-10: Automated Pager Testing", "Execute simulated P1 outage to validate alert routing and commander bridge."),
        ("Days 11-14: Executive Dashboard Go-Live", "Publish operational SLA scorecard to leadership portal."),
    ]
    for s_title, s_desc in sprint_items:
        p1 = tf_r.add_paragraph()
        p1.text = s_title
        p1.font.bold = True
        p1.font.size = Pt(10)
        p1.font.color.rgb = COLOR_DARK_NAVY
        p1.space_before = Pt(10)
        p2 = tf_r.add_paragraph()
        p2.text = s_desc
        p2.font.size = Pt(8.5)
        p2.font.color.rgb = COLOR_TEXT_MUTED
        p2.space_before = Pt(2)

    # Slide 9: Summary, Conclusion & Q&A
    _add_summary_qa_slide(
        prs,
        f"{p_name}'s ITSM practices are benchmarked against target service-management goals, with service transition gates and a "
        f"14-day kickoff sprint ready for go-live.",
        [
            "Core ITSM practices (Incident, Problem, Change, Service Catalog, CMDB) are assessed end-to-end.",
            "ITSM practice maturity gaps are identified against target benchmarks.",
            "Multi-tier escalation paths and RACI governance are defined for operational handoff.",
            "A phased modernization roadmap and 14-day kickoff sprint are ready to execute.",
        ],
        "IT SERVICE MANAGEMENT (ITSM)",
        9,
    )

    _apply_deck_footer(prs, itsm_slide_footer)
    _polish_deck_slides(prs)
    out_path = paths.output_path(f"{safe_filename_component(p_name)}_Executive_Deck.pptx")
    prs.save(out_path)
    logger.info("Saved ITSM executive deck: %s", out_path)
    return out_path


def generate_itsm_maturity_deck(data: Dict[str, Any], process_name: str = "ITSM Maturity") -> str:
    """Builds an Executive PowerPoint presentation for a Vendor-Neutral IT Service
    Management (ITSM) Maturity Assessment (informed by general service-management
    best practices and ISO/IEC 20000-1 principles; independent and not affiliated
    with or endorsed by PeopleCert, AXELOS Limited, or ISO).

    Strictly renders ONLY slides, KPIs, tables, charts, and bullets backed by data
    actually captured in ``data``. Validates critical required fields upfront and
    raises ``ItsmMaturityMissingCriticalDataError`` if critical data is missing.
    """
    from process_toolkit.itsm_maturity.taxonomy import (
        TRADEMARK_NOTICE_FOOTER,
        TRADEMARK_NOTICE_FULL,
        domain_effective_weight,
    )
    from process_toolkit.finops.validation import format_savings_usd
    from process_toolkit.itsm_maturity.validation import (
        apply_platform_terminology,
        build_executive_top_10_qa,
        compute_assessment_confidence,
        compute_efficiency_position,
        correlate_capability_vs_performance,
        detect_fragile_heroics,
        enforce_itsm_maturity_consistency_gate,
        extract_top_risks,
        get_captured_organization_name,
        get_captured_roadmap_phases,
        has_captured_adoption_playbook,
        has_captured_executive_summary,
        has_captured_value,
        normalize_captured_domains,
        rank_recommendations_by_profile,
        resolve_benchmark_metadata,
        validate_itsm_maturity_critical_data,
    )
    from process_toolkit.itsm_maturity.weights import format_domain_weights_note, resolve_weights

    validate_itsm_maturity_critical_data(data, artifact_label="ITSM maturity executive deck")
    gate = enforce_itsm_maturity_consistency_gate(
        data,
        artifact_label="ITSM maturity executive deck",
        strict=True,
        auto_sync=True,
    )
    data = gate["data"]

    prs = _init_widescreen_presentation()

    meta = data.get("document_metadata") if isinstance(data.get("document_metadata"), dict) else {}
    assess_meta = data.get("assessment_metadata") if isinstance(data.get("assessment_metadata"), dict) else {}
    org_name = get_captured_organization_name(data) or process_name
    title = f"{org_name} — Enterprise ITSM Maturity Assessment"
    subtitle = "Vendor-Neutral Service Management Evaluation & Modernization Roadmap"

    chart_bundle = None
    try:
        chart_bundle = generate_itsm_maturity_chart_bundle(data)
    except Exception:
        logger.exception("Failed to generate ITSM maturity visual chart bundle for PowerPoint deck.")

    profile = (chart_bundle or {}).get("profile") or {}
    resolved_weights = profile.get("weights") or resolve_weights(data)
    weights_note = profile.get("weights_note") or format_domain_weights_note(resolved_weights)
    sc_area_w = resolved_weights.get("scorecard_area_weights") or {}
    exec_summary = data.get("executive_summary") if isinstance(data.get("executive_summary"), dict) else {}

    overall_mat: Optional[str] = profile.get("overall_current_maturity") or (
        str(exec_summary["overall_maturity"]).strip() if has_captured_value(exec_summary.get("overall_maturity")) else None
    )
    mat_score_num = profile.get("overall_current")
    if mat_score_num is None and isinstance(exec_summary.get("maturity_score"), (int, float)) and not isinstance(exec_summary.get("maturity_score"), bool):
        mat_score_num = round(float(exec_summary["maturity_score"]), 1)
    mat_score: Optional[str] = f"{mat_score_num}" if mat_score_num is not None else None

    target_score_num = profile.get("overall_target")
    if target_score_num is None and isinstance(exec_summary.get("target_maturity_score"), (int, float)) and not isinstance(exec_summary.get("target_maturity_score"), bool):
        target_score_num = round(float(exec_summary["target_maturity_score"]), 1)
    target_score: Optional[str] = f"{target_score_num}" if target_score_num is not None else None

    bench_score_num = profile.get("overall_benchmark")
    if bench_score_num is None and isinstance(exec_summary.get("industry_benchmark_score"), (int, float)) and not isinstance(exec_summary.get("industry_benchmark_score"), bool):
        bench_score_num = round(float(exec_summary["industry_benchmark_score"]), 1)
    bench_score: Optional[str] = f"{bench_score_num}" if bench_score_num is not None else None

    unweighted_num = profile.get("unweighted_current")
    unweighted_score: Optional[str] = f"{unweighted_num}" if unweighted_num is not None else mat_score

    raw_spend = exec_summary.get("annual_it_ops_spend_estimate")
    spend: Optional[str] = str(raw_spend).strip() if has_captured_value(raw_spend) else None
    if not spend:
        typed_spend = exec_summary.get("annual_it_ops_spend_usd")
        if isinstance(typed_spend, (int, float)) and not isinstance(typed_spend, bool) and math.isfinite(typed_spend) and typed_spend >= 0:
            spend = f"${typed_spend:,.0f}"

    raw_tickets = exec_summary.get("annual_ticket_volume")
    tickets: Optional[str] = str(raw_tickets).strip() if has_captured_value(raw_tickets) else None
    if not tickets:
        typed_tk = exec_summary.get("annual_ticket_volume_count")
        if isinstance(typed_tk, (int, float)) and not isinstance(typed_tk, bool) and math.isfinite(typed_tk) and typed_tk >= 0:
            tickets = f"{int(round(typed_tk)):,}/yr"

    raw_eff = exec_summary.get("estimated_efficiency_gain_percentage")
    eff_gain: Optional[str] = str(raw_eff).strip() if has_captured_value(raw_eff) else None
    if not eff_gain:
        p_min = exec_summary.get("estimated_efficiency_pct_min")
        p_max = exec_summary.get("estimated_efficiency_pct_max")
        valid_min = isinstance(p_min, (int, float)) and not isinstance(p_min, bool) and math.isfinite(p_min) and 0.0 <= p_min <= 100.0
        valid_max = isinstance(p_max, (int, float)) and not isinstance(p_max, bool) and math.isfinite(p_max) and 0.0 <= p_max <= 100.0
        if valid_min and valid_max:
            lo, hi = min(float(p_min), float(p_max)), max(float(p_min), float(p_max))
            eff_gain = f"{lo:g}%" if lo == hi else f"{lo:g}% - {hi:g}%"
        elif valid_min:
            eff_gain = f"{float(p_min):g}%"
        elif valid_max:
            eff_gain = f"{float(p_max):g}%"

    eff_kpi_val = eff_gain
    eff_kpi_sub = "Shift-Left, Deflection & Change Stability"
    if eff_gain and "(" in eff_gain and ")" in eff_gain:
        m_eff = re.match(r"^\s*([^(]+?)\s*\(([^)]+)\)\s*$", eff_gain)
        if m_eff:
            eff_kpi_val = m_eff.group(1).strip()
            eff_kpi_sub = f"{m_eff.group(2).strip()} Estimated Benefit"

    domains = normalize_captured_domains(data)
    sd_dom = domains.get("service_desk_and_experience") if isinstance(domains.get("service_desk_and_experience"), dict) else {}
    fcr = str(sd_dom["first_contact_resolution_percentage"]).strip() if has_captured_value(sd_dom.get("first_contact_resolution_percentage")) else None
    chg_dom = domains.get("change_and_release") if isinstance(domains.get("change_and_release"), dict) else {}
    cfr = str(chg_dom["change_failure_rate_percentage"]).strip() if has_captured_value(chg_dom.get("change_failure_rate_percentage")) else None

    bridge = (chart_bundle or {}).get("efficiency_bridge") or None
    # Some ratings are borrowed from a wider service area, so the overall score is not final.
    score_provisional = bool(profile) and has_inherited_ratings(profile)
    recs_all = rank_recommendations_by_profile(data)
    obs = [o for o in (data.get("observations_and_findings") or []) if isinstance(o, dict) and has_captured_value(o)]
    dim_assessments = [da for da in (data.get("dimension_assessments") or []) if isinstance(da, dict) and has_captured_value(da)][:6]
    captured_roadmap = get_captured_roadmap_phases(data)

    def _domain_action_hint(dom_dict: Dict[str, Any], keywords: Tuple[str, ...]) -> str:
        if has_captured_value(dom_dict.get("recommendations")):
            return _summarize_for_slide(str(dom_dict["recommendations"]).strip(), 180)
        def _matches_kw(text: str) -> bool:
            for kw in keywords:
                if len(kw) <= 3:
                    if re.search(rf"\b{re.escape(kw)}\b", text):
                        return True
                elif kw in text:
                    return True
            return False
        for r in recs_all:
            r_prac_title = f"{r.get('practice') or ''} {r.get('title') or ''}".lower()
            if _matches_kw(r_prac_title):
                t = str(r.get("title") or "").strip()
                if t:
                    return _summarize_for_slide(t, 180)
        for r in recs_all:
            r_dom = str(r.get("domain") or "").lower()
            if _matches_kw(r_dom):
                t = str(r.get("title") or "").strip()
                if t:
                    return _summarize_for_slide(t, 180)
        return "—"

    def _short_cohort_label(group_str: str) -> str:
        raw = str(group_str or "").strip()
        low = raw.lower()
        if "coe" in low or "governance" in low:
            return "ITSM CoE"
        if "devops" in low or "engineering" in low:
            return "App Eng/DevOps"
        if "service desk" in low or "support" in low:
            return "Service Desk"
        if "infra" in low or "cloud" in low:
            return "Infra & Cloud"
        if "security" in low or "secops" in low:
            return "SecOps"
        words = raw.split()
        return " ".join(words[:2]) if len(words) > 2 and len(raw) > 18 else (raw or "Team")

    domain_specs = [
        ("service_strategy_and_portfolio", "Strategy, Governance & Portfolio", "Portfolio, Catalog & Financial Mgmt", ("governance", "strategy", "portfolio", "catalog", "grc"), lambda d: f"{d['service_catalog_completeness']} Catalog" if has_captured_value(d.get("service_catalog_completeness")) else _truncate_word_boundary(d.get("service_portfolio_governance"), 26)),
        ("service_desk_and_experience", "Service Operations & Response", "Service Desk, KCS & Self-Service", ("service desk", "fcr", "deflection", "kcs", "request", "csat"), lambda d: f"{d['first_contact_resolution_percentage']} FCR" if has_captured_value(d.get("first_contact_resolution_percentage")) else (f"{d['self_service_deflection_percentage']} Deflect" if has_captured_value(d.get("self_service_deflection_percentage")) else "—")),
        ("incident_and_event_ops", "Service Operations & Response", "Incident, Major Incident & AIOps", ("incident", "mttr", "aiops", "monitoring", "event"), lambda d: f"{d['p1_mttr_minutes']}m P1 MTTR" if has_captured_value(d.get("p1_mttr_minutes")) else _truncate_word_boundary(d.get("major_incident_command_maturity"), 26)),
        ("problem_and_improvement", "Service Operations & Response", "Problem Mgmt, KEDB & Continual Improvement", ("problem", "repeat", "kedb", "csi", "continual"), lambda d: f"{d['repeat_incident_rate_percentage']} Repeat" if has_captured_value(d.get("repeat_incident_rate_percentage")) else "—"),
        ("change_and_release", "Transition, Change & Config", "Change Management & CI/CD", ("change", "release", "cab", "cfr", "ci/cd"), lambda d: f"{d['change_failure_rate_percentage']} CFR" if has_captured_value(d.get("change_failure_rate_percentage")) else "—"),
        ("cmdb_and_asset_mgmt", "Transition, Change & Config", "CMDB & IT Asset Mgmt (ITAM)", ("cmdb", "asset", "itam", "discovery", "configuration"), lambda d: f"{d['cmdb_accuracy_percentage']} CMDB Acc." if has_captured_value(d.get("cmdb_accuracy_percentage")) else "—"),
        ("service_levels_and_resilience", "Assurance & Resilience", "SLA/XLA, Availability & DR", ("sla", "xla", "availability", "capacity", "continuity", "resilience"), lambda d: f"{d['sla_attainment_percentage']} SLA" if has_captured_value(d.get("sla_attainment_percentage")) else "—"),
        ("supplier_and_security_ops", "Assurance & Resilience", "Supplier/SIAM & SecOps Access", ("supplier", "siam", "vendor", "security", "soc", "access"), lambda d: _summarize_for_slide(d.get("siam_multi_vendor_integration") or d.get("soc_itsm_security_integration"), 75)),
    ]

    domain_rows: List[List[str]] = []
    for d_key, d_group, d_scope, d_kws, baseline_fn in domain_specs:
        if d_key not in domains:
            continue
        d = domains[d_key]
        w_pct = round(domain_effective_weight(d_key, sc_area_w), 1)
        mat = d.get("maturity") or d.get("maturity_level")
        baseline = baseline_fn(d)
        domain_rows.append([
            d_group,
            d_scope,
            f"{w_pct:.0f}%",
            str(mat) if has_captured_value(mat) else "—",
            baseline,
            _domain_action_hint(d, d_kws),
        ])

    exec_kpis: List[Tuple[str, str, str, Any]] = []
    if mat_score or overall_mat:
        mat_val = f"{overall_mat} ({mat_score})" if (overall_mat and mat_score) else (overall_mat or f"{mat_score}/5.0")
        sub_parts = []
        if target_score:
            sub_parts.append(f"Target {target_score}")
        if bench_score:
            sub_parts.append(f"Bench {bench_score}")
        exec_kpis.append((mat_val, "Weighted Score (Provisional)" if score_provisional else "Weighted Maturity Score", " | ".join(sub_parts) or "ITSM Assessment", COLOR_PRIMARY_BLUE))
    if spend:
        exec_kpis.append((spend, "Annual IT Ops Spend", tickets or "Captured Operations Footprint", COLOR_ROYAL_BLUE))
    elif tickets:
        exec_kpis.append((tickets, "Annual Ticket Volume", "Captured Service Desk Demand", COLOR_ROYAL_BLUE))
    if eff_kpi_val:
        exec_kpis.append((eff_kpi_val, "Est. Opportunity (Unvalidated)", eff_kpi_sub, COLOR_TEAL))
    if fcr or cfr:
        ops_val = f"{fcr} / {cfr}" if (fcr and cfr) else (fcr or cfr or "")
        ops_lbl = "FCR / Change Failure Rate" if (fcr and cfr) else ("First Contact Resolution" if fcr else "Change Failure Rate")
        exec_kpis.append((ops_val, ops_lbl, "Observed Operational Baseline", COLOR_INDIGO))

    takeaway_captured = str(exec_summary["executive_takeaway"]).strip() if has_captured_value(exec_summary.get("executive_takeaway")) else None
    strengths_captured = [str(s).strip() for s in (exec_summary.get("key_strengths") or []) if has_captured_value(s)]
    gaps_captured = [str(g).strip() for g in (exec_summary.get("critical_gaps") or []) if has_captured_value(g)]

    gov_dom = domains.get("service_strategy_and_portfolio") if isinstance(domains.get("service_strategy_and_portfolio"), dict) else {}
    csi_dom = domains.get("problem_and_improvement") if isinstance(domains.get("problem_and_improvement"), dict) else {}
    pb_dict = data.get("adoption_playbook") if isinstance(data.get("adoption_playbook"), dict) else {}
    gov_points: List[Tuple[str, str]] = []
    for g_label, g_val in (
        ("Service Governance Model", pb_dict.get("organizational_home") or gov_dom.get("service_portfolio_governance")),
        ("Executive Sponsorship", pb_dict.get("executive_sponsorship") or gov_dom.get("service_owner_accountability")),
        ("Continual Improvement Cadence", csi_dom.get("continual_improvement_register") or csi_dom.get("proactive_problem_management")),
        ("OCM & Federated Rollout", pb_dict.get("ocm_stage") or pb_dict.get("federated_pacing_notes") or csi_dom.get("ocm_adoption_enablement")),
        ("GRC & Audit Controls", gov_dom.get("grc_audit_control_automation") or gov_dom.get("service_financial_transparency")),
    ):
        if has_captured_value(g_val):
            gov_points.append((g_label, str(g_val).strip()))

    imm_actions: List[Tuple[str, str]] = []
    for r_i, rec_item in enumerate(recs_all[:4], start=1):
        r_title = str(rec_item.get("title") or "").strip()
        if not r_title:
            continue
        raw_plan = rec_item.get("action_plan")
        if isinstance(raw_plan, list):
            r_plan = [
                str(
                    step.get("detail") or step.get("step") or step.get("description") or step.get("title") or step.get("action") or ""
                    if isinstance(step, dict) else step
                ).strip()
                for step in raw_plan if step is not None
            ]
            r_plan = [s for s in r_plan if s]
        else:
            r_plan = [s.strip() for s in str(raw_plan or "").strip().splitlines() if s.strip()]
        first_step = re.sub(r"^\s*\d+\.\s*", "", r_plan[0]).strip() if r_plan else ""
        r_imp = str(rec_item.get("operational_impact") or rec_item.get("financial_impact") or "").strip()
        r_hor = str(rec_item.get("horizon") or "").strip()
        r_desc = first_step or (f"Target impact: {r_imp}" + (f" ({r_hor})" if r_hor else "") if r_imp else "")
        if r_imp and r_desc and r_imp.lower() not in r_desc.lower():
            r_desc = f"{r_desc} ({r_imp})"
        imm_actions.append((f"{r_i}. {r_title}", r_desc))

    parsed_dims = [extract_dimension_scores_0_to_20(da) for da in dim_assessments] if dim_assessments else []
    conf_info = (chart_bundle or {}).get("confidence_info") or compute_assessment_confidence(data)
    bmeta = resolve_benchmark_metadata(data)
    corrs = correlate_capability_vs_performance(data)
    top_risks = extract_top_risks(data, limit=5)
    total_p_n = int(profile.get("total_practice_count") or 24)
    assessed_p_count = int(profile.get("assessed_practice_count") or 0)

    include_exec_summary = has_captured_executive_summary(data) and bool(
        exec_kpis or takeaway_captured or strengths_captured or gaps_captured
    )
    include_cio_qa = bool(include_exec_summary and (recs_all or obs))
    include_maturity_overview = bool(chart_bundle and chart_bundle.get("executive_overview") and os.path.isfile(chart_bundle["executive_overview"]))
    include_heatmap = bool(assessed_p_count >= 4 and chart_bundle and chart_bundle.get("maturity_heatmap") and os.path.isfile(chart_bundle["maturity_heatmap"]))
    include_lifecycle = bool(assessed_p_count >= 4 and chart_bundle and chart_bundle.get("lifecycle_coverage") and os.path.isfile(chart_bundle["lifecycle_coverage"]))
    include_journey = bool(assessed_p_count >= 4 and chart_bundle and chart_bundle.get("maturity_journey") and os.path.isfile(chart_bundle["maturity_journey"]))
    include_trend = bool(chart_bundle and chart_bundle.get("maturity_trend") and os.path.isfile(chart_bundle["maturity_trend"]))
    include_weighting_model = bool(chart_bundle and chart_bundle.get("weighting_model") and os.path.isfile(chart_bundle["weighting_model"]))
    full_dash_path = (chart_bundle or {}).get("report_dashboard") or (chart_bundle or {}).get("full_dashboard")
    include_practice_grid = bool(full_dash_path and os.path.isfile(full_dash_path))
    include_waterfall = bool(bridge and chart_bundle and chart_bundle.get("savings_by_recommendation") and os.path.isfile(chart_bundle["savings_by_recommendation"]))
    include_efficiency_scenario = bool(chart_bundle and chart_bundle.get("efficiency_scenario") and os.path.isfile(chart_bundle["efficiency_scenario"]))
    include_domain_eval = bool(domain_rows)
    include_confidence_kpi = bool(
        (len(corrs) >= 2 or (isinstance(data.get("assessment_confidence"), dict) and data["assessment_confidence"].get("by_area")))
        and chart_bundle
        and chart_bundle.get("confidence_summary")
        and os.path.isfile(chart_bundle["confidence_summary"])
    )
    include_5dim_bar = bool(dim_assessments)
    include_5dim_radar = bool(parsed_dims and chart_bundle and chart_bundle.get("dimension_radar") and os.path.isfile(chart_bundle["dimension_radar"]))
    include_gaps = bool(obs)
    include_top_risks = bool(len(top_risks) >= 2 and (obs or assessed_p_count >= 4))
    include_roi_matrix = bool(recs_all and chart_bundle and chart_bundle.get("roi_matrix") and os.path.isfile(chart_bundle["roi_matrix"]))
    include_recs_table = bool(recs_all)
    include_roadmap = bool(captured_roadmap)
    include_adoption_playbook = bool(has_captured_adoption_playbook(data) and chart_bundle and chart_bundle.get("adoption_playbook") and os.path.isfile(chart_bundle["adoption_playbook"]))
    include_governance_next = bool(gov_points or imm_actions)

    agenda_items: List[str] = []
    if include_exec_summary:
        agenda_items.append("Executive Summary & Service Operations Baseline")
    if include_cio_qa:
        agenda_items.append("CIO Executive Decision Briefing (Top 10 Questions)")
    if include_maturity_overview:
        agenda_items.append("ITSM Maturity Overview vs. Illustrative Benchmark")
    if include_heatmap:
        hm_label = (
            f"Practice Maturity Heatmap ({total_p_n} Practices)"
            if assessed_p_count >= total_p_n
            else f"Practice Maturity Heatmap ({assessed_p_count} Assessed Practices)"
        )
        agenda_items.append(hm_label)
    if include_lifecycle:
        agenda_items.append("Service Lifecycle Coverage (Strategize → Design → Transition → Operate → Assure → Improve)")
    if include_journey:
        agenda_items.append("Maturity Journey: Current → 12-Month Target → Strategic Vision (Aspirational)")
    if include_trend:
        agenda_items.append("Multi-Year Capability Maturity Trend Trajectory")
    if include_weighting_model:
        agenda_items.append("Industry Weighting Profile & Scoring Methodology")
    if include_practice_grid:
        assessed_d_cnt = sum(1 for d in (profile.get("domains") or []) if d.get("assessed") and d.get("current_score") is not None)
        grid_agenda = (
            f"Practice Maturity Breakdown (4 Domains × {total_p_n} Practices)"
            if assessed_d_cnt >= 4 and assessed_p_count >= total_p_n
            else f"Practice Maturity Breakdown ({assessed_d_cnt} Domain{'s' if assessed_d_cnt != 1 else ''} × {assessed_p_count} Assessed Practices)"
        )
        agenda_items.append(grid_agenda)
    if include_waterfall:
        agenda_items.append("Efficiency Opportunity by Recommendation")
    if include_efficiency_scenario:
        agenda_items.append("12-Month Modeled Efficiency Scenario")
    if include_domain_eval:
        agenda_items.append("Service Management Domain Evaluations")
    if include_confidence_kpi:
        agenda_items.append("Assessment Confidence & Capability-vs-KPI Correlation")
    agenda_items.append("Assessment Confidence, Assumptions & Evidence Gaps")
    if include_5dim_bar:
        agenda_items.append("5-Dimension Capability Maturity: Current vs. Target Scores")
    if include_5dim_radar:
        agenda_items.append("5-Dimension Maturity Radar & Root-Cause Bottlenecks")
    if include_top_risks:
        agenda_items.append("Top 5 Enterprise ITSM Operational Risks")
    if include_gaps:
        agenda_items.append("Critical Operational Gaps & Findings")
    if include_roi_matrix:
        agenda_items.append("Operational Impact vs. Implementation Effort Matrix")
    if include_recs_table:
        agenda_items.append("Prioritized Modernization Backlog (Benefit Ranges)")
    if include_roadmap:
        agenda_items.append("Phased Implementation Roadmap & Value Realization")
    if include_adoption_playbook:
        agenda_items.append("3-Stage ITSM Adoption Playbook & Change Management (OCM)")
    if include_governance_next:
        agenda_items.append("Service Governance & Immediate Next Steps")
    agenda_items.append("Summary, Conclusion & Q&A")

    # SLIDE 1: COVER
    metadata_cards: List[Tuple[str, str]] = [("Client / Organization", org_name)]
    assessor_val = meta.get("assessor") or meta.get("assessment_lead") or assess_meta.get("assessor")
    if has_captured_value(assessor_val):
        metadata_cards.append(("Lead Assessor", str(assessor_val)))
    date_val = meta.get("assessment_date") or assess_meta.get("assessment_date")
    if has_captured_value(date_val):
        metadata_cards.append(("Date", str(date_val)))
    scope_val = meta.get("scope") or meta.get("assessment_scope") or assess_meta.get("scope")
    if has_captured_value(scope_val):
        metadata_cards.append(("Assessment Scope", _summarize_list_like_text(scope_val, max_chars=160)))

    badge: Optional[str] = None
    if overall_mat and mat_score:
        badge_parts = [f"{overall_mat.upper()} MATURITY", f"{'Provisional' if score_provisional else 'Weighted'} {mat_score}"]
        if target_score:
            badge_parts[-1] += f" -> Target {target_score} / 5.0"
        else:
            badge_parts[-1] += " / 5.0"
        if bench_score:
            badge_parts[-1] += f"  (Benchmark {bench_score})"
        badge = "  |  ".join(badge_parts)
    elif overall_mat:
        badge = f"{overall_mat.upper()} MATURITY ASSESSMENT"
    elif spend:
        badge = f"ASSESSED IT OPS FOOTPRINT: {spend}"

    _add_cover_slide(
        prs,
        title,
        subtitle,
        "VENDOR-NEUTRAL IT SERVICE MANAGEMENT (ITSM MATURITY)",
        metadata_cards,
        badge,
        footnote=TRADEMARK_NOTICE_FULL,
    )

    # SLIDE 2: AGENDA
    _add_agenda_slide(prs, agenda_items, "ENTERPRISE ITSM MATURITY ASSESSMENT", 2)
    slide_num = 2

    def _next_slide_num() -> int:
        nonlocal slide_num
        slide_num += 1
        return slide_num

    assessed_prof_doms = [d for d in (profile.get("domains") or []) if d.get("assessed") and d.get("current_score") is not None]
    lowest_dom = min(assessed_prof_doms, key=lambda d: float(d["current_score"])) if assessed_prof_doms else None
    highest_dom = max(assessed_prof_doms, key=lambda d: float(d["current_score"])) if assessed_prof_doms else None
    dw_map = resolved_weights.get("domain_weights") or {}

    # SLIDE: EXECUTIVE SUMMARY
    if include_exec_summary:
        slide, x, y, w, h = _add_content_slide(prs, "Executive Summary & Service Operations Baseline", "ITSM OVERVIEW", _next_slide_num())
        cursor_y = y
        if exec_kpis:
            n_kpis = len(exec_kpis)
            gap_k = Inches(0.2)
            kpi_w = (w - gap_k * (n_kpis - 1)) / n_kpis
            kpi_h = Inches(1.22)
            for idx_k, (k_val, k_lbl, k_sub, k_col) in enumerate(exec_kpis):
                _add_kpi_card(slide, x + (kpi_w + gap_k) * idx_k, cursor_y, kpi_w, kpi_h, k_val, k_lbl, k_sub, k_col)
            cursor_y += kpi_h + Inches(0.18)

        has_bottom_cards = bool(strengths_captured or gaps_captured)
        if takeaway_captured:
            h_narrative = Inches(1.74) if has_bottom_cards else (y + h - cursor_y)
            box_n = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, cursor_y, w, h_narrative)
            box_n.fill.solid()
            box_n.fill.fore_color.rgb = COLOR_CARD_BG
            box_n.line.color.rgb = COLOR_CARD_BORDER
            tf_n = box_n.text_frame
            tf_n.word_wrap = True
            tf_n.vertical_anchor = MSO_ANCHOR.TOP
            tf_n.margin_left = Inches(0.18)
            tf_n.margin_right = Inches(0.18)
            tf_n.margin_top = Inches(0.10)
            tf_n.margin_bottom = Inches(0.08)
            p_nt = tf_n.paragraphs[0]
            p_nt.text = "EXECUTIVE TAKEAWAY & OPERATIONAL FINDINGS"
            p_nt.font.name = "Arial"
            p_nt.font.size = Pt(9.5)
            p_nt.font.bold = True
            p_nt.font.color.rgb = COLOR_ROYAL_BLUE
            p_nb = tf_n.add_paragraph()
            p_nb.text = takeaway_captured
            p_nb.font.name = "Arial"
            p_nb.font.size = Pt(9.2 if len(takeaway_captured) > 360 else 10.0)
            p_nb.font.color.rgb = COLOR_DARK_NAVY
            p_nb.space_before = Pt(4)
            _autofit_card_group([box_n], min_body_pt=10.0, max_body_pt=13.0, max_header_pt=13.5, max_fill=0.86)
            cursor_y += h_narrative + Inches(0.16)

        if has_bottom_cards:
            col_h = max(Inches(1.6), y + h - cursor_y)
            bottom_cards = []
            if strengths_captured and gaps_captured:
                col_w = (w - Inches(0.3)) / 2
                s_x, s_w, g_x, g_w = x, col_w, x + col_w + Inches(0.3), col_w
            elif strengths_captured:
                s_x, s_w, g_x, g_w = x, w, x, 0
            else:
                s_x, s_w, g_x, g_w = x, 0, x, w

            if strengths_captured:
                box_s = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, s_x, cursor_y, s_w, col_h)
                box_s.fill.solid()
                box_s.fill.fore_color.rgb = COLOR_GREEN_FILL
                box_s.line.color.rgb = COLOR_GREEN_TEXT
                tf_s = box_s.text_frame
                tf_s.word_wrap = True
                tf_s.vertical_anchor = MSO_ANCHOR.TOP
                tf_s.margin_left = Inches(0.16)
                tf_s.margin_right = Inches(0.16)
                tf_s.margin_top = Inches(0.10)
                tf_s.margin_bottom = Inches(0.08)
                p_sh = tf_s.paragraphs[0]
                p_sh.text = "✓ KEY OBSERVED STRENGTHS"
                p_sh.font.bold = True
                p_sh.font.size = Pt(9.5)
                p_sh.font.color.rgb = COLOR_GREEN_TEXT
                for s_item in strengths_captured[:3]:
                    p = tf_s.add_paragraph()
                    p.text = f"• {s_item}"
                    p.font.size = Pt(8.8)
                    p.font.color.rgb = COLOR_DARK_NAVY
                    p.space_before = Pt(4)
                bottom_cards.append(box_s)

            if gaps_captured:
                box_g = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, g_x, cursor_y, g_w, col_h)
                box_g.fill.solid()
                box_g.fill.fore_color.rgb = COLOR_RED_FILL
                box_g.line.color.rgb = COLOR_RED_TEXT
                tf_g = box_g.text_frame
                tf_g.word_wrap = True
                tf_g.vertical_anchor = MSO_ANCHOR.TOP
                tf_g.margin_left = Inches(0.16)
                tf_g.margin_right = Inches(0.16)
                tf_g.margin_top = Inches(0.10)
                tf_g.margin_bottom = Inches(0.08)
                p_gh = tf_g.paragraphs[0]
                p_gh.text = "⚠ CRITICAL SERVICE GAPS & BOTTLENECKS"
                p_gh.font.bold = True
                p_gh.font.size = Pt(9.5)
                p_gh.font.color.rgb = COLOR_RED_TEXT
                for g_item in gaps_captured[:3]:
                    p = tf_g.add_paragraph()
                    p.text = f"• {g_item}"
                    p.font.size = Pt(8.8)
                    p.font.color.rgb = COLOR_DARK_NAVY
                    p.space_before = Pt(4)
                bottom_cards.append(box_g)

            if bottom_cards:
                _autofit_card_group(bottom_cards, min_body_pt=10.0, max_body_pt=12.5, max_header_pt=13.5, max_fill=0.86)

    # SLIDE: CIO EXECUTIVE TOP-10 DECISION BRIEFING (Release Hardening #15)
    if include_cio_qa:
        slide, x, y, w, h = _add_content_slide(
            prs, "CIO Executive Decision Briefing — Top 10 Questions Answered", "EXECUTIVE Q&A", _next_slide_num()
        )
        qa_items = build_executive_top_10_qa(data, profile, bridge=bridge, conf_info=conf_info)
        col_gap = Inches(0.24)
        row_gap = Inches(0.11)
        qa_w = (w - col_gap) / 2
        qa_h = (h - row_gap * 4) / 5
        qa_cards = []
        for idx_q, qa in enumerate(qa_items[:10]):
            col_i = idx_q // 5
            row_i = idx_q % 5
            qx = x + col_i * (qa_w + col_gap)
            qy = y + row_i * (qa_h + row_gap)
            card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, qx, qy, qa_w, qa_h)
            card.fill.solid()
            card.fill.fore_color.rgb = COLOR_CARD_BG
            card.line.color.rgb = COLOR_PRIMARY_BLUE if col_i == 0 else COLOR_TEAL
            tf_q = card.text_frame
            tf_q.word_wrap = True
            tf_q.vertical_anchor = MSO_ANCHOR.TOP
            tf_q.margin_left = Inches(0.12)
            tf_q.margin_right = Inches(0.12)
            tf_q.margin_top = Inches(0.05)
            tf_q.margin_bottom = Inches(0.04)
            pq_h = tf_q.paragraphs[0]
            pq_h.text = f"Q{qa['num']}. {qa['question']}"
            pq_h.font.name = "Arial"
            pq_h.font.bold = True
            pq_h.font.size = Pt(8.2)
            pq_h.font.color.rgb = COLOR_ROYAL_BLUE if col_i == 0 else COLOR_TEAL
            pq_a = tf_q.add_paragraph()
            pq_a.text = str(qa["answer"]).strip()
            pq_a.font.name = "Arial"
            pq_a.font.size = Pt(7.0)
            pq_a.font.color.rgb = COLOR_DARK_NAVY
            pq_a.space_before = Pt(2)
            qa_cards.append(card)
        _autofit_card_group(qa_cards, min_body_pt=6.5, max_body_pt=7.8, max_header_pt=8.4, max_fill=0.92, allow_spacing_boost=False)

    # SLIDE: MATURITY OVERVIEW
    if include_maturity_overview:
        slide, x, y, w, h = _add_content_slide(prs, "ITSM Maturity Overview vs. Illustrative Benchmark", "BENCHMARKING", _next_slide_num())
        pic = _add_contained_picture(slide, chart_bundle["executive_overview"], x, y - Inches(0.02), w, Inches(4.30))
        if mat_score_num is not None and bench_score_num is not None:
            if mat_score_num > bench_score_num:
                bench_clause = f"you are ahead of the {bench_score} illustrative benchmark"
            elif mat_score_num < bench_score_num:
                bench_clause = f"you are behind the {bench_score} illustrative benchmark"
            else:
                bench_clause = f"you are at parity with the {bench_score} illustrative benchmark"
        else:
            bench_clause = "assessed maturity is summarized above"
        tgt_clause = f" toward your {target_score} target" if target_score else ""
        s_head = (
            f"STRATEGIC IMPLICATION: At {mat_score} out of 5.0 ({overall_mat}), {bench_clause} — "
            f"elevating {lowest_dom['title']} ({lowest_dom['current_score']:.1f}) unlocks the largest maturity gain{tgt_clause}."
            if (lowest_dom and mat_score and overall_mat)
            else f"STRATEGIC IMPLICATION: At {mat_score or overall_mat}, {bench_clause}{tgt_clause}."
        )
        s_sub = (
            f"Scores reflect assessed capability maturity ({len(assessed_prof_doms)} of 4 domains; {weights_note}). "
            f"Benchmark: {bmeta['source']} ({bmeta['date']})."
            if assessed_prof_doms else f"Benchmark: {bmeta['source']} ({bmeta['date']})."
        )
        callout = _add_executive_callout_banner(slide, x, y + Inches(4.36), w, Inches(1.06), s_head, s_sub)
        _add_dissolve_animations(slide, [([pic], 1500)], click_steps=[[callout]])

    # SLIDE: PRACTICE MATURITY HEATMAP (Item 12)
    if include_heatmap:
        hm_title = (
            f"Enterprise ITSM Practice Maturity Heatmap ({total_p_n} Practices)"
            if assessed_p_count >= total_p_n
            else f"ITSM Practice Maturity Heatmap ({assessed_p_count} Assessed Practices)"
        )
        slide, x, y, w, h = _add_content_slide(prs, hm_title, "HEATMAP", _next_slide_num())
        pic = slide.shapes.add_picture(chart_bundle["maturity_heatmap"], x + Inches(0.15), y - Inches(0.04), width=w - Inches(0.30))
        max_h_hm = Inches(4.65)
        if pic.height > max_h_hm:
            ratio = max_h_hm / pic.height
            pic.height = int(max_h_hm)
            pic.width = int(pic.width * ratio)
        pic.left = int(x + (w - pic.width) / 2)
        red_cnt = sum(1 for d in (profile.get("domains") or []) for p in d["practices"] if p["assessed"] and (p["current_score"] or 0) < 2.3)
        amb_cnt = sum(1 for d in (profile.get("domains") or []) for p in d["practices"] if p["assessed"] and 2.3 <= (p["current_score"] or 0) < 3.0)
        grn_cnt = sum(1 for d in (profile.get("domains") or []) for p in d["practices"] if p["assessed"] and (p["current_score"] or 0) >= 3.0)
        callout = _add_executive_callout_banner(
            slide, x, y + Inches(4.65), w, Inches(0.82),
            f"HEATMAP DISTRIBUTION: {red_cnt} Critical Gap (<2.3)  |  {amb_cnt} Developing/Defined (2.3–2.9)  |  {grn_cnt} Defined/Managed+ (>=3.0)",
            "Traffic-light view reflects Capability Maturity (Governance, Process, People, Automation, Metrics) independently of point-in-time KPI variance.",
        )
        _add_dissolve_animations(slide, [([pic], 1500)], click_steps=[[callout]])

    # SLIDE: SERVICE LIFECYCLE COVERAGE MAP (Item 10 & V2.1 Item 7)
    if include_lifecycle:
        slide, x, y, w, h = _add_content_slide(
            prs,
            "Service Lifecycle Coverage",
            "LIFECYCLE COVERAGE",
            _next_slide_num(),
        )
        pic = slide.shapes.add_picture(chart_bundle["lifecycle_coverage"], x + Inches(0.25), y - Inches(0.02), width=w - Inches(0.50))
        if pic.height > Inches(4.55):
            ratio = Inches(4.55) / pic.height
            pic.height = int(Inches(4.55))
            pic.width = int(pic.width * ratio)
        pic.left = int(x + (w - pic.width) / 2)
        lc_stages = profile.get("lifecycle_coverage") or []
        design_st = next((s for s in lc_stages if s["stage"] == "Design"), None)
        assure_st = next((s for s in lc_stages if s["stage"] == "Assure"), None)
        lc_head = (
            f"LIFECYCLE BALANCE: Service Design ({design_st['avg_current']:.2f}/5: Catalog, ORR) & Assure ({assure_st['avg_current']:.2f}/5: SLA/XLA, SRE, DR, Data, SIAM, Security) mapped cleanly."
            if (design_st and assure_st)
            else "LIFECYCLE BALANCE: Practices mapped across Strategize, Design, Transition, Operate, Assure, and Improve."
        )
        # CONFIRMED AS A REAL BUG: the callout sat at a fixed offset (y+4.58in)
        # regardless of the picture's actual rendered height. This chart's own
        # aspect ratio renders well under the 4.55in cap, so the fixed offset
        # left a large dead gap between the chart and the callout. Anchor to
        # the picture's real bottom edge instead.
        callout = _add_executive_callout_banner(
            slide, x, pic.top + pic.height + Inches(0.12), w, Inches(0.86),
            lc_head,
            "Placement Rationale: SRE, DR/Continuity & SLA/XLA sit in Assure (continuous live verification) distinct from Design/ORR and Operate. N/A practices auto-normalize to 100%.",
        )
        _add_dissolve_animations(slide, [([pic], 1500)], click_steps=[[callout]])

    # SLIDE: 3-HORIZON MATURITY JOURNEY VIEW (Item 14 & V2.1 Item 6)
    if include_journey:
        slide, x, y, w, h = _add_content_slide(prs, "Maturity Journey: Current → 12-Month Target → Strategic Vision", "MATURITY JOURNEY", _next_slide_num())
        pic = _add_contained_picture(slide, chart_bundle["maturity_journey"], x, y - Inches(0.02), w, Inches(4.46))
        fut_s = profile.get("overall_future") or 4.5
        callout = _add_executive_callout_banner(
            slide, x, y + Inches(4.52), w, Inches(0.92),
            f"3-HORIZON PROGRESSION: Current {mat_score or '—'} → 12-Month Target {target_score or '—'} → Strategic Vision (24m+ Aspirational) {fut_s:.1f} / 5.0.",
            "12-Month Target is the pragmatic delivery commitment; Strategic Vision (4.5+) reflects aspirational top-decile best practice.",
        )
        _add_dissolve_animations(slide, [([pic], 1500)], click_steps=[[callout]])

    # SLIDE: MULTI-YEAR MATURITY TREND TRAJECTORY (Release Hardening #14)
    if include_trend:
        slide, x, y, w, h = _add_content_slide(
            prs, "Multi-Year Capability Maturity Trend & Continual Tracking", "MATURITY TREND", _next_slide_num()
        )
        pic = _add_contained_picture(slide, chart_bundle["maturity_trend"], x, y - Inches(0.02), w, Inches(4.44))
        callout = _add_executive_callout_banner(
            slide, x, y + Inches(4.52), w, Inches(0.92),
            f"CONTINUAL ASSESSMENT PLATFORM: Tracks observed year-over-year progress into {mat_score or 'current'} baseline and through the {target_score or '12-month'} target horizon.",
            "Re-score the 5 orthogonal dimensions semi-annually to quantify sustained capability lift and narrow confidence uncertainty bands.",
        )
        _add_dissolve_animations(slide, [([pic], 1500)], click_steps=[[callout]])

    # SLIDE: WEIGHTING MODEL
    if include_weighting_model:
        slide, x, y, w, h = _add_content_slide(prs, "Scoring Methodology & Practice Weighting Model", "WEIGHTING MODEL", _next_slide_num())
        pic = _add_contained_picture(slide, chart_bundle["weighting_model"], x, y - Inches(0.05), w, Inches(3.90))
        w_card_y = y + Inches(3.92)
        w_card_h = y + h - w_card_y
        w_col_w = (w - Inches(0.25)) / 2
        ops_w = float(dw_map.get("service_operations_and_response", 30.0))
        trans_w = float(dw_map.get("service_transition_and_change", 25.0))
        assur_w = float(dw_map.get("service_assurance_and_resilience", 25.0))

        w_left = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, w_card_y, w_col_w, w_card_h)
        w_left.fill.solid()
        w_left.fill.fore_color.rgb = COLOR_CARD_BG
        w_left.line.color.rgb = COLOR_PRIMARY_BLUE
        tf_wl = w_left.text_frame
        tf_wl.word_wrap = True
        tf_wl.vertical_anchor = MSO_ANCHOR.TOP
        tf_wl.margin_left = Inches(0.14)
        tf_wl.margin_right = Inches(0.14)
        tf_wl.margin_top = Inches(0.08)
        tf_wl.margin_bottom = Inches(0.06)
        pwl_h = tf_wl.paragraphs[0]
        pwl_h.text = (
            f"KEY TAKEAWAY — WEIGHTED SCORE {mat_score} vs. UNWEIGHTED {unweighted_score}"
            if (mat_score and unweighted_score) else "KEY TAKEAWAY — PRACTICE WEIGHTING MODEL"
        )
        pwl_h.font.bold = True
        pwl_h.font.size = Pt(9.2)
        pwl_h.font.color.rgb = COLOR_ROYAL_BLUE
        pwl_b = tf_wl.add_paragraph()
        pwl_b.text = (
            f"Core day-to-day stability domains (Operations {ops_w:.0f}% + Transition & CMDB {trans_w:.0f}%) carry {ops_w + trans_w:.0f}% "
            f"of composite weight, while Service Assurance & Resilience carries {assur_w:.0f}%. Unassessed practices auto-normalize to 100%."
        )
        pwl_b.font.size = Pt(8.5)
        pwl_b.font.color.rgb = COLOR_DARK_NAVY
        pwl_b.space_before = Pt(4)

        w_right = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x + w_col_w + Inches(0.25), w_card_y, w_col_w, w_card_h)
        w_right.fill.solid()
        w_right.fill.fore_color.rgb = COLOR_CARD_BG
        w_right.line.color.rgb = COLOR_TEAL
        tf_wr = w_right.text_frame
        tf_wr.word_wrap = True
        tf_wr.vertical_anchor = MSO_ANCHOR.TOP
        tf_wr.margin_left = Inches(0.14)
        tf_wr.margin_right = Inches(0.14)
        tf_wr.margin_top = Inches(0.08)
        tf_wr.margin_bottom = Inches(0.06)
        pwr_h = tf_wr.paragraphs[0]
        pwr_h.text = "BUILT-IN PROFILES & CUSTOMIZATION"
        pwr_h.font.bold = True
        pwr_h.font.size = Pt(9.2)
        pwr_h.font.color.rgb = COLOR_TEAL
        ind_prof = profile.get("industry_profile") or {}
        for pb_txt in (
            f"Active Profile ({ind_prof.get('display_name', 'Enterprise Default')}): {ind_prof.get('profile_guidance', 'Balanced targets, risks & recommendations.')}",
            f"Benchmark & Target Construction: Reference ({bench_score or '2.63'}) = Σ(practice benchmark × weight); core risk controls target 4.0–4.2 vs emerging practices 3.5–3.8.",
        ):
            p_b = tf_wr.add_paragraph()
            p_b.text = f"• {pb_txt}"
            p_b.font.size = Pt(8.5)
            p_b.font.color.rgb = COLOR_DARK_NAVY
            p_b.space_before = Pt(3)
        _autofit_card_group([w_left, w_right], min_body_pt=9.0, max_body_pt=11.0, max_header_pt=11.5, max_fill=0.88)
        _add_dissolve_animations(slide, [([pic], 1500)], click_steps=[[w_left, w_right]])

    # SLIDE: PRACTICE MATURITY BREAKDOWN
    if include_practice_grid:
        assessed_p_n = profile.get("assessed_practice_count", 0)
        assessed_d_n = len(assessed_prof_doms)
        grid_title = (
            f"Service Management Practice Breakdown (4 Domains × {total_p_n} Practices)"
            if assessed_d_n == 4 and assessed_p_n == total_p_n
            else f"Service Management Practice Breakdown ({assessed_d_n} Domain{'s' if assessed_d_n != 1 else ''}, {assessed_p_n} Assessed Practice{'s' if assessed_p_n != 1 else ''})"
        )
        slide, x, y, w, h = _add_content_slide(prs, grid_title, "PRACTICE BREAKDOWN", _next_slide_num())
        pic = slide.shapes.add_picture(full_dash_path, x, y - Inches(0.06), width=w)
        max_h_p = Inches(4.60)
        if pic.height > max_h_p:
            ratio = max_h_p / pic.height
            pic.height = int(max_h_p)
            pic.width = int(pic.width * ratio)
        pic.left = int(x + (w - pic.width) / 2)
        if highest_dom and lowest_dom and highest_dom["key"] != lowest_dom["key"]:
            p_head = (
                f"KEY TAKEAWAY: {highest_dom['title']} is your strongest assessed domain ({highest_dom['current_score']:.1f}/5.0), "
                f"while {lowest_dom['title']} ({lowest_dom['current_score']:.1f}/5.0) represents the largest modernization opportunity."
            )
        elif highest_dom:
            p_head = f"KEY TAKEAWAY: {highest_dom['title']} scored {highest_dom['current_score']:.1f}/5.0 across assessed practices."
        else:
            p_head = "KEY TAKEAWAY: The bars compare current maturity with the target for each assessed practice."
        callout = _add_executive_callout_banner(
            slide, x, y + Inches(4.60), w, Inches(0.86),
            p_head,
            "Scale: 1.0 Initial → 2.0 Developing → 3.0 Defined → 4.0 Managed → 5.0 Optimizing (vendor-neutral service management rubric).",
        )
        _add_dissolve_animations(slide, [([pic], 1500)], click_steps=[[callout]])

    # SLIDE: EFFICIENCY OPPORTUNITY (what the recommendations quantify; no projected end-state spend)
    position = compute_efficiency_position(data) if include_waterfall else None
    if position:
        slide, x, y, w, h = _add_content_slide(prs, "Efficiency Opportunity by Recommendation", "VALUE MODEL", _next_slide_num())
        pic = _add_contained_picture(slide, chart_bundle["savings_by_recommendation"], x, y - Inches(0.02), w, Inches(4.44))
        eff_lbl = eff_gain or bridge["efficiency_range_label"]
        quantified = position["quantified_usd"]
        s_head = (
            f"BOTTOM-LINE IMPACT: {format_savings_usd(quantified)}/yr gross is quantified in recommendations, against an unvalidated estimate of {eff_lbl}."
            if quantified else f"BOTTOM-LINE IMPACT: no benefits are quantified in recommendations yet. The estimate of {eff_lbl} is unvalidated."
        )
        overlap = position["overlapping_recommendation_ids"]
        s_body = (
            "Gross adds up the recommendations before any overlap is removed, so the net benefit may be lower"
            + (f" ({', '.join(overlap)} address the same finding)" if overlap else "")
            + ". Benefits are largely released staff capacity, not a forecast of reduced spend."
        )
        callout = _add_executive_callout_banner(slide, x, y + Inches(4.50), w, Inches(0.92), s_head, s_body)
        _add_dissolve_animations(slide, [([pic], 1500)], click_steps=[[callout]])

    # SLIDE: 12-MONTH MODELED EFFICIENCY SCENARIO (independent what-if simulation,
    # additive to -- never replacing -- the assessor-captured estimate above)
    if include_efficiency_scenario:
        from process_toolkit.itsm_maturity.simulation import simulate_itsm_maturity_impact

        slide, x, y, w, h = _add_content_slide(prs, "12-Month Modeled Efficiency Scenario", "MODELED SCENARIO", _next_slide_num())
        pic = _add_contained_picture(slide, chart_bundle["efficiency_scenario"], x, y - Inches(0.02), w, Inches(4.44))
        sim = simulate_itsm_maturity_impact(data)
        sim_head = (
            f"MODELED SCENARIO (Independent What-If Simulation): a phased rollout of the levers at right could reach "
            f"{sim.get('projected_savings_range_label', 'an illustrative range')} in modeled yearly benefit by Month 12."
        )
        sim_body = (
            "Formula-driven simulation from captured baseline tickets/spend — illustrative, not a committed forecast, "
            "and does not override the Executive Summary's own assessor-captured benefit range shown earlier in this deck."
        )
        callout = _add_executive_callout_banner(slide, x, y + Inches(4.50), w, Inches(0.92), sim_head, sim_body)
        _add_dissolve_animations(slide, [([pic], 1500)], click_steps=[[callout]])

    # SLIDE: DOMAIN EVALUATIONS TABLE
    if include_domain_eval:
        slide, x, y, w, h = _add_content_slide(prs, "Service Management Domain Evaluations", "MATURITY MATRIX", _next_slide_num())
        t_headers = ["ITSM Domain", "Practice Area", "Weight", "Maturity", "Observed Baseline", "Strategic Priority Action"]
        t_widths = [Inches(2.35), Inches(2.2), Inches(0.8), Inches(1.15), Inches(1.75), Inches(3.45)]
        t_alignments = [PP_ALIGN.LEFT, PP_ALIGN.LEFT, PP_ALIGN.CENTER, PP_ALIGN.CENTER, PP_ALIGN.LEFT, PP_ALIGN.LEFT]
        table_h = min(Inches(4.55), Inches(0.55 + len(domain_rows) * 0.50))
        _add_styled_table(slide, x, y, w, table_h, t_headers, domain_rows, t_widths, col_alignments=t_alignments)

        w_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y + Inches(4.74), w, Inches(0.70))
        w_box.fill.solid()
        w_box.fill.fore_color.rgb = COLOR_CARD_BG
        w_box.line.color.rgb = COLOR_CARD_BORDER
        tf_w = w_box.text_frame
        tf_w.word_wrap = True
        tf_w.vertical_anchor = MSO_ANCHOR.MIDDLE
        tf_w.margin_left = Inches(0.16)
        tf_w.margin_right = Inches(0.16)
        pw = tf_w.paragraphs[0]
        pw.text = f"WEIGHTING NOTE: {weights_note} — Adjust weights anytime via the ITSM Maturity Consultant Agent or Excel 'Practice Weights & Config' tab."
        pw.font.size = Pt(8.2)
        pw.font.bold = True
        pw.font.color.rgb = COLOR_ROYAL_BLUE
        _autofit_card_group([w_box], min_body_pt=9.0, max_body_pt=11.0, max_header_pt=11.0, max_fill=0.84, allow_spacing_boost=False)

    # SLIDE: ASSESSMENT CONFIDENCE & CAPABILITY-VS-KPI CORRELATION (Items 1, 2 & 15)
    if include_confidence_kpi:
        slide, x, y, w, h = _add_content_slide(
            prs,
            f"Assessment Confidence ({conf_info['overall_confidence_pct']:.0f}%) & Capability vs. KPI Correlation",
            "CONFIDENCE & CORRELATION",
            _next_slide_num(),
        )
        left_w = Inches(5.85)
        pic = slide.shapes.add_picture(chart_bundle["confidence_summary"], x, y + Inches(0.05), width=left_w)
        if pic.height > Inches(4.25):
            ratio = Inches(4.25) / pic.height
            pic.height = int(Inches(4.25))
            pic.width = int(pic.width * ratio)

        rx = x + left_w + Inches(0.25)
        rw = w - left_w - Inches(0.25)
        if corrs:
            # Prioritize divergent findings (Fragile Heroics & Execution Lag first, then Priority Gaps)
            # so executive alerts referenced in the callout banner are always visible in the 6-row table.
            def _corr_priority(cr_item: Dict[str, Any]) -> int:
                st = str(cr_item.get("correlation_status") or "").lower()
                if "fragile" in st:
                    return 0
                if "lag" in st:
                    return 1
                if "priority" in st or "gap" in st:
                    return 2
                return 3

            def _fmt_kpi_obs(cr_item: Dict[str, Any]) -> str:
                obs_v = str(cr_item.get("kpi_observed") or "").strip()
                lbl_raw = str(cr_item.get("kpi_label") or "")
                short_lbl = lbl_raw.split("(")[0].strip()
                if "minutes" in lbl_raw.lower() and obs_v.replace(".", "", 1).isdigit():
                    obs_v = f"{obs_v} min"
                return f"{obs_v} ({short_lbl})"

            ordered_corrs = sorted(corrs, key=_corr_priority)[:6]
            c_hdrs = ["Practice", "Maturity", "KPI Observed", "Status"]
            c_rows = [
                [
                    cr["practice"],
                    f"{cr['capability_maturity']} ({cr['capability_score']:.1f})" if cr["capability_score"] is not None else cr["capability_maturity"],
                    _fmt_kpi_obs(cr),
                    cr["correlation_status"],
                ]
                for cr in ordered_corrs
            ]
            c_widths = [Inches(1.85), Inches(1.0), Inches(1.45), rw - Inches(4.30)]
            _add_styled_table(slide, rx, y + Inches(0.05), rw, Inches(4.25), c_hdrs, c_rows, c_widths)
        heroics = detect_fragile_heroics(data)
        low_conf_areas = [ca["area"] for ca in (conf_info.get("by_area") or []) if ca.get("confidence") in ("Low", "Assumed")]
        cw_s = profile.get("confidence_weighted_current")
        unc_s = profile.get("overall_uncertainty_band")
        cw_clause = f" | Confidence-Weighted: {cw_s:.2f} (±{unc_s:.2f})" if (cw_s is not None and unc_s is not None) else ""
        heroic_clause = (
            f"FRAGILE HEROICS (Rule: Capability <2.5 & KPI >= Benchmark): {heroics[0]['practice']} ({heroics[0]['kpi_observed']} KPI vs. {heroics[0]['capability_score']:.1f} maturity) relies on individual heroics."
            if heroics
            else "Formal Rule: Capability <2.5 & KPI >= Benchmark => Fragile Heroics; Capability >=3.0 & KPI < Benchmark => Execution/Tooling Lag."
        )
        low_conf_clause = f"  |  ⚠ Low-Confidence (±0.4): {', '.join(low_conf_areas)}" if low_conf_areas else ""
        callout = _add_executive_callout_banner(
            slide, x, y + Inches(4.52), w, Inches(0.90),
            f"EVIDENCE CONFIDENCE: {conf_info['overall_confidence_pct']:.0f}% ({conf_info['overall_confidence_label']}){cw_clause}{low_conf_clause}",
            heroic_clause,
        )
        _add_dissolve_animations(slide, [([pic], 1500)], click_steps=[[callout]])

    # SLIDE: ASSESSMENT CONFIDENCE, ASSUMPTIONS & EVIDENCE GAPS
    _add_confidence_assumptions_gaps_slide(
        prs, "itsm_maturity", data, _next_slide_num(), "CONFIDENCE & ASSUMPTIONS"
    )

    # SLIDE: 5-DIMENSION BAR CHART
    if include_5dim_bar:
        slide, x, y, w, h = _add_content_slide(
            prs, "5-Dimension Capability Maturity: Current vs. Target Scores (0-20 pts)", "5-DIMENSION ASSESSMENT", _next_slide_num()
        )
        raw_p_names = [str(da.get("practice") or f"Practice {i + 1}").strip() for i, da in enumerate(dim_assessments)]
        p_counts: Dict[str, int] = {}
        for pn in raw_p_names:
            p_counts[pn.lower()] = p_counts.get(pn.lower(), 0) + 1
        pracs = []
        for idx_da, da in enumerate(dim_assessments):
            pn = raw_p_names[idx_da]
            if p_counts[pn.lower()] > 1:
                tg = _short_cohort_label(str(da.get("target_group") or f"Cohort {idx_da + 1}"))
                pracs.append(f"{pn} ({tg})")
            else:
                pracs.append(pn)

        current_scores = tuple(float(p["current_total"] or 0.0) for p in parsed_dims)
        target_scores = tuple(float(p["target_total"] or 0.0) for p in parsed_dims)

        chart_data = CategoryChartData()
        chart_data.categories = pracs
        chart_data.add_series("Current Practice Score (0-20)", current_scores)
        chart_data.add_series("Target Practice Score (0-20)", target_scores)

        chart_w = Inches(7.5)
        chart_h = Inches(5.0)
        chart_shape = slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, x, y, chart_w, chart_h, chart_data)
        chart = chart_shape.chart
        chart.has_legend = True
        chart.legend.position = XL_LEGEND_POSITION.TOP
        chart.legend.include_in_layout = False

        side_x = x + chart_w + Inches(0.4)
        side_w = w - chart_w - Inches(0.4)
        side_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, side_x, y, side_w, chart_h)
        side_box.fill.solid()
        side_box.fill.fore_color.rgb = COLOR_CARD_BG
        side_box.line.color.rgb = COLOR_CARD_BORDER
        tf_sb = side_box.text_frame
        tf_sb.word_wrap = True
        tf_sb.vertical_anchor = MSO_ANCHOR.TOP
        tf_sb.margin_left = Inches(0.16)
        tf_sb.margin_right = Inches(0.16)
        tf_sb.margin_top = Inches(0.16)
        tf_sb.margin_bottom = Inches(0.12)
        p_sbt = tf_sb.paragraphs[0]
        p_sbt.text = "5-DIMENSION DIAGNOSTICS"
        p_sbt.font.bold = True
        p_sbt.font.size = Pt(11)
        p_sbt.font.color.rgb = COLOR_ROYAL_BLUE

        leader_idx = max(range(len(current_scores)), key=lambda i: current_scores[i])
        laggard_idx = min(range(len(current_scores)), key=lambda i: current_scores[i])
        gaps_5d = [t - c for t, c in zip(target_scores, current_scores)]
        avg_gap = round(sum(gaps_5d) / len(gaps_5d), 1) if gaps_5d else 0
        for p_title, p_desc in (
            (f"{pracs[leader_idx]} leads ({current_scores[leader_idx]}/20)", "Strongest assessed service practice in the 5-Dimension review."),
            (f"{pracs[laggard_idx]} lags ({current_scores[laggard_idx]}/20)", "Primary bottleneck — highest priority for structured remediation."),
            ("Target Gap Pacing", f"Average gap of {avg_gap} points across assessed practices drives roadmap pacing."),
            ("5 Orthogonal Dimensions", "Governance & Policy, Process & Workflow, People & Culture, Technology & Automation, Metrics & Continual Improvement (0–4 each)."),
        ):
            p1 = tf_sb.add_paragraph()
            p1.text = f"• {p_title}"
            p1.font.bold = True
            p1.font.size = Pt(9.5)
            p1.font.color.rgb = COLOR_DARK_NAVY
            p1.space_before = Pt(8)
            p2 = tf_sb.add_paragraph()
            p2.text = f"  {p_desc}"
            p2.font.size = Pt(8.5)
            p2.font.color.rgb = COLOR_TEXT_MUTED
            p2.space_before = Pt(2)
        _autofit_card_group([side_box], min_body_pt=8.0, max_body_pt=13.0, max_header_pt=15.0, max_fill=0.90)

    # SLIDE: 5-DIMENSION RADAR
    if include_5dim_radar:
        slide, x, y, w, h = _add_content_slide(
            prs, "5-Dimension Maturity Radar & Root-Cause Bottlenecks", "5-DIMENSION RADAR", _next_slide_num()
        )
        dim_labels = {
            "governance": "Governance & Policy",
            "process": "Process & Workflow",
            "people": "People & Culture",
            "automation": "Technology & Automation",
            "metrics": "Metrics & Continual Improvement",
        }
        dim_avgs = {}
        dim_tgt_avgs = {}
        for dk in dim_labels:
            vals = [float(p["current"][dk]) for p in parsed_dims if p["current"].get(dk) is not None]
            dim_avgs[dk] = round(sum(vals) / len(vals), 1) if vals else 0.0
            tvals = [float(p["target"][dk]) for p in parsed_dims if p["target"].get(dk) is not None]
            dim_tgt_avgs[dk] = round(sum(tvals) / len(tvals), 1) if tvals else None
        strongest_dk = max(dim_avgs, key=lambda k: dim_avgs[k])
        weakest_dk = min(dim_avgs, key=lambda k: dim_avgs[k])
        chart_h_16 = Inches(4.36)

        # A centered circular radar chart leaves large empty margins on both
        # sides of a wide slide. Shift it right and balance the layout with a
        # diagnostics panel on the left, mirroring the side-box pattern used
        # on the preceding 5-Dimension bar chart slide.
        side_w_16 = Inches(3.05)
        side_box_16 = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, side_w_16, chart_h_16)
        side_box_16.fill.solid()
        side_box_16.fill.fore_color.rgb = COLOR_CARD_BG
        side_box_16.line.color.rgb = COLOR_CARD_BORDER
        tf_16 = side_box_16.text_frame
        tf_16.word_wrap = True
        tf_16.vertical_anchor = MSO_ANCHOR.TOP
        tf_16.margin_left = Inches(0.16)
        tf_16.margin_right = Inches(0.16)
        tf_16.margin_top = Inches(0.16)
        tf_16.margin_bottom = Inches(0.12)
        p_16t = tf_16.paragraphs[0]
        p_16t.text = "5-DIMENSION RADAR DIAGNOSTICS"
        p_16t.font.bold = True
        p_16t.font.size = Pt(11)
        p_16t.font.color.rgb = COLOR_ROYAL_BLUE

        gap_clause = (
            f"{dim_tgt_avgs[weakest_dk] - dim_avgs[weakest_dk]:.1f}-point gap to its {dim_tgt_avgs[weakest_dk]}/4.0 target."
            if dim_tgt_avgs[weakest_dk] is not None
            else "No captured target for this dimension yet."
        )
        for p_title, p_desc in (
            (f"{dim_labels[strongest_dk]} leads ({dim_avgs[strongest_dk]}/4.0)", "Strongest orthogonal dimension across all assessed practices."),
            (f"{dim_labels[weakest_dk]} lags ({dim_avgs[weakest_dk]}/4.0)", f"Systemic bottleneck — {gap_clause}"),
            ("5 Orthogonal Dimensions", "Governance & Policy, Process & Workflow, People & Culture, Technology & Automation, Metrics & Continual Improvement (0-4 each)."),
            ("Reading the Radar", "Current (solid) vs. Target (dashed) shape per dimension — the widest gaps mark the fastest levers for maturity gain."),
        ):
            p1 = tf_16.add_paragraph()
            p1.text = f"• {p_title}"
            p1.font.bold = True
            p1.font.size = Pt(9.5)
            p1.font.color.rgb = COLOR_DARK_NAVY
            p1.space_before = Pt(8)
            p2 = tf_16.add_paragraph()
            p2.text = f"  {p_desc}"
            p2.font.size = Pt(8.5)
            p2.font.color.rgb = COLOR_TEXT_MUTED
            p2.space_before = Pt(2)
        _autofit_card_group([side_box_16], min_body_pt=8.0, max_body_pt=13.0, max_header_pt=15.0, max_fill=0.84)

        pic_x_16 = x + side_w_16 + Inches(0.3)
        pic_w_16 = w - side_w_16 - Inches(0.3)
        pic = _add_contained_picture(slide, chart_bundle["dimension_radar"], pic_x_16, y - Inches(0.02), pic_w_16, chart_h_16, center_y=True)
        callout = _add_executive_callout_banner(
            slide, x, y + Inches(4.42), w, Inches(1.02),
            f"STRATEGIC IMPLICATION: On the 0–4 Dimension scale, {dim_labels[strongest_dk]} leads ({dim_avgs[strongest_dk]}/4.0), "
            f"while {dim_labels[weakest_dk]} ({dim_avgs[weakest_dk]}/4.0) is the systemic bottleneck.",
            f"Targeted investment in {dim_labels[weakest_dk]} across priority practices will unlock the fastest jump in service reliability.",
        )
        _add_dissolve_animations(slide, [([side_box_16, pic], 1500)], click_steps=[[callout]])

    # SLIDE: TOP 5 OPERATIONAL RISKS (Item 13)
    if include_top_risks:
        slide, x, y, w, h = _add_content_slide(prs, "Top 5 Enterprise ITSM Operational Risks", "TOP 5 RISKS", _next_slide_num())

        def _short_itsm_domain(dom_label: Any) -> str:
            s = str(dom_label or "").strip()
            short_map = {
                "service transition, design & configuration": "Transition, Design & CMDB",
                "service operations & incident response": "Operations & Incident",
                "service assurance, reliability & insights": "Assurance & Insights",
                "service strategy, governance & value": "Strategy & Governance",
            }
            return short_map.get(s.lower(), s)

        rk_hdrs = ["Rank", "Operational Risk", "Domain", "Severity / Trace", "Business Exposure"]
        rk_rows = []
        for rk in top_risks[:5]:
            trace_parts = [p for p in (rk.get("finding_id"), rk.get("recommendation_id")) if p]
            sev_cell = f"{rk['severity']} ({' → '.join(trace_parts)})" if trace_parts else str(rk["severity"])
            rk_rows.append([
                f"#{rk['rank']}",
                str(rk["risk"]).strip(),
                _short_itsm_domain(rk["domain"]),
                sev_cell,
                str(rk["exposure"] or rk.get("mitigation") or "—").strip(),
            ])
        rk_widths = [Inches(0.65), Inches(3.20), Inches(1.90), Inches(1.65), w - Inches(7.40)]
        _add_styled_table(slide, x, y + Inches(0.06), w, Inches(4.32), rk_hdrs, rk_rows, rk_widths)
        callout = _add_executive_callout_banner(
            slide, x, y + Inches(4.56), w, Inches(0.86),
            "EXECUTIVE RISK POSTURE: Addressing the Top 3 risks in Phase 1-2 eliminates the primary drivers of unplanned outages and repeat ticket volume.",
            "Each ranked risk maps directly to findings (FIND-01..FIND-05), prioritized initiatives (REC-01..REC-06), and roadmap phases.",
        )
        _add_dissolve_animations(slide, [], click_steps=[[callout]])

    # SLIDE: CRITICAL GAPS (renders up to 6 findings with explicit R*/REC-* traceability tags!)
    if include_gaps:
        slide, x, y, w, h = _add_content_slide(prs, "Critical Operational Gaps & Service Risks", "GAP ANALYSIS", _next_slide_num())
        # Enrich finding display titles with explicit R* -> REC-* trace tags to reduce narrative repetition
        risk_by_fid: Dict[str, List[str]] = {}
        for rk in top_risks:
            fid_k = str(rk.get("finding_id") or "").strip()
            if fid_k and rk.get("risk_id"):
                risk_by_fid.setdefault(fid_k, []).append(str(rk["risk_id"]))
        rec_by_fid: Dict[str, List[str]] = {}
        for rc in recs_all:
            fid_k = str(rc.get("finding_id") or "").strip()
            if fid_k and rc.get("id"):
                rec_by_fid.setdefault(fid_k, []).append(str(rc["id"]))
        enriched_obs = []
        for item in obs:
            ec = dict(item)
            fid_k = str(ec.get("id") or "").strip()
            t_bits = []
            if fid_k in risk_by_fid:
                t_bits.append("/".join(risk_by_fid[fid_k]))
            if fid_k in rec_by_fid:
                t_bits.append("/".join(rec_by_fid[fid_k]))
            if t_bits and fid_k:
                ec["id"] = f"{fid_k} → {' → '.join(t_bits)}"
            enriched_obs.append(ec)
        _render_finding_cards(slide, x, y, w, enriched_obs, default_prefix="FIND")

    # SLIDE: ROI / IMPACT MATRIX
    if include_roi_matrix:
        slide, x, y, w, h = _add_content_slide(
            prs, "Operational Impact vs. Implementation Effort Matrix", "PRIORITIZATION MATRIX", _next_slide_num()
        )
        pic = _add_contained_picture(slide, chart_bundle["roi_matrix"], x, y - Inches(0.02), w, Inches(4.36))
        p1_ids = [str(r.get("id", "")) for r in recs_all if str(r.get("priority", "")).upper() == "P1" and r.get("id")][:3]
        p1_str = ", ".join(p1_ids) if p1_ids else "top P1 initiatives"
        callout = _add_executive_callout_banner(
            slide, x, y + Inches(4.42), w, Inches(1.02),
            f"EXECUTION PRIORITY: Launch top-left Quick Wins ({p1_str}) first — highest operational value for the lowest implementation friction.",
            "Sequence foundational CMDB and AIOps automation behind early wins to demonstrate rapid MTTR and ticket-deflection momentum.",
        )
        _add_dissolve_animations(slide, [([pic], 1500)], click_steps=[[callout]])

    # SLIDE: RECOMMENDATIONS BACKLOG
    if include_recs_table:
        slide, x, y, w, h = _add_content_slide(prs, "Prioritized Modernization Recommendations Backlog", "ACTION PLAN", _next_slide_num())

        def _fmt_rec_impact(rec: Dict[str, Any]) -> str:
            low_u = rec.get("benefit_low_usd")
            high_u = rec.get("benefit_high_usd")
            exp_u = rec.get("benefit_expected_usd")
            op_imp = str(rec.get("operational_impact") or "").strip()
            if isinstance(low_u, (int, float)) and isinstance(high_u, (int, float)) and low_u > 0 and high_u > 0:
                exp_s = f", Exp ${int(round(exp_u / 1000))}K" if isinstance(exp_u, (int, float)) and exp_u > 0 else ""
                ben_tag = f"${int(round(low_u / 1000))}K–${int(round(high_u / 1000))}K/yr{exp_s}"
                return f"{ben_tag} | {op_imp}" if op_imp else ben_tag
            return str(rec.get("financial_impact") or op_imp or "—")

        def _short_rec_dom(dom_val: Any) -> str:
            s = str(dom_val or "ITSM").strip()
            sm = {
                "service transition, design & configuration": "Transition, Design & CMDB",
                "service operations & incident response": "Operations & Incident",
                "service assurance, reliability & insights": "Assurance & Insights",
                "service strategy, governance & value": "Strategy & Governance",
            }
            return sm.get(s.lower(), s)

        rec_rows = []
        for i, r in enumerate(recs_all[:6], start=1):
            rid_base = str(r.get("id") or f"REC-{i:02d}")
            tr_bits = [x for x in (r.get("risk_id"), r.get("finding_id")) if x]
            rid_cell = f"{rid_base} ({'/'.join(tr_bits)})" if tr_bits else rid_base
            c_lbl = str(r.get("assessment_confidence") or "Medium")
            conf_cell = f"{c_lbl} (!)" if c_lbl in ("Low", "Assumed") else c_lbl
            rec_rows.append([
                rid_cell,
                f"{r.get('priority') or '—'} | {conf_cell}",
                _short_rec_dom(r.get("domain")),
                str(r.get("title") or "") + (f" (Owner: {r['owner']})" if has_captured_value(r.get("owner")) else ""),
                str(r.get("effort") or "—"),
                _fmt_rec_impact(r),
                str(r.get("horizon") or "—"),
            ])
        r_headers = ["ID & Trace", "Pri / Conf", "Domain", "Initiative & Owner", "Effort", "Benefit Range & Operational Impact", "Horizon"]
        r_widths = [Inches(1.18), Inches(1.06), Inches(1.58), Inches(2.90), Inches(0.76), Inches(3.02), Inches(1.20)]
        _add_styled_table(slide, x, y, w, Inches(4.85), r_headers, rec_rows, r_widths)

    # SLIDE: PHASED ROADMAP
    if include_roadmap:
        slide, x, y, w, h = _add_content_slide(prs, "Phased Implementation Roadmap & Value Realization", "ROADMAP", _next_slide_num())

        def _parse_rm_items(raw_items: List[Any]) -> List[Tuple[str, str]]:
            parsed: List[Tuple[str, str]] = []
            for item in raw_items[:4]:
                if isinstance(item, dict):
                    t = str(item.get("title") or item.get("action") or item.get("name") or "").strip()
                    d = str(item.get("detail") or item.get("description") or "").strip()
                    if t or d:
                        parsed.append((t or d, d if t else ""))
                elif isinstance(item, str) and item.strip():
                    txt = item.strip()
                    if ": " in txt and txt.index(": ") <= 58:
                        head, rest = txt.split(": ", 1)
                        parsed.append((head.strip(), rest.strip()))
                    elif " — " in txt and txt.index(" — ") <= 58:
                        head, rest = txt.split(" — ", 1)
                        parsed.append((head.strip(), rest.strip()))
                    else:
                        words = txt.split()
                        parsed.append((" ".join(words[:5]).rstrip(",;"), txt) if len(words) > 6 else (txt, ""))
            return parsed

        phase_meta = (
            ("phase_1_quick_wins", "PHASE 1: STABILIZE", "Days 0 – 30", COLOR_PRIMARY_BLUE),
            ("phase_2_foundations", "PHASE 2: STANDARDIZE", "Days 30 – 90", COLOR_TEAL),
            ("phase_3_scale_and_culture", "PHASE 3: OPTIMIZE & AUTOMATE", "Days 90 – 180+", COLOR_ROYAL_BLUE),
        )
        phases_data = []
        for p_key, p_title, p_time, accent_col in phase_meta:
            if p_key in captured_roadmap:
                items = _parse_rm_items(captured_roadmap[p_key])
                if items:
                    phases_data.append((p_title, p_time, accent_col, items))

        n_phases = len(phases_data)
        if n_phases == 0:
            n_phases = 1
        phase_gap = Inches(0.2)
        phase_w = (w - phase_gap * (n_phases - 1)) / n_phases
        phase_h = Inches(5.2)
        phase_cards = []
        phase_groups: List[List[Any]] = []
        for idx, (p_title, p_time, accent_col, p_actions) in enumerate(phases_data):
            px = x + idx * (phase_w + phase_gap)
            p_card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, px, y, phase_w, phase_h)
            p_card.fill.solid()
            p_card.fill.fore_color.rgb = COLOR_CARD_BG
            p_card.line.color.rgb = COLOR_CARD_BORDER
            p_bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, px + Inches(0.1), y + Inches(0.1), phase_w - Inches(0.2), Inches(0.85))
            p_bar.fill.solid()
            p_bar.fill.fore_color.rgb = accent_col
            p_bar.line.fill.background()
            tf_pb = p_bar.text_frame
            tf_pb.word_wrap = True
            tf_pb.vertical_anchor = MSO_ANCHOR.MIDDLE
            p_t1 = tf_pb.paragraphs[0]
            p_t1.text = p_title
            p_t1.font.bold = True
            p_t1.font.size = Pt(12)
            p_t1.font.color.rgb = COLOR_WHITE
            p_t1.alignment = PP_ALIGN.CENTER
            p_t2 = tf_pb.add_paragraph()
            p_t2.text = p_time
            p_t2.font.size = Pt(9.5)
            p_t2.font.color.rgb = RGBColor(226, 232, 240)
            p_t2.alignment = PP_ALIGN.CENTER
            p_t2.space_before = Pt(2)

            tf_card = p_card.text_frame
            tf_card.word_wrap = True
            tf_card.vertical_anchor = MSO_ANCHOR.TOP
            tf_card.margin_top = Inches(1.12)
            tf_card.margin_left = Inches(0.18)
            tf_card.margin_right = Inches(0.18)
            tf_card.margin_bottom = Inches(0.14)
            for a_idx, (a_name, a_desc) in enumerate(p_actions):
                # CONFIRMED AS A REAL BUG: paragraphs[0] is the ROUNDED_RECTANGLE
                # shape's pre-existing paragraph, which inherits the autoshape's
                # center-aligned default -- unlike add_paragraph()'s fresh (left)
                # default used for every later bullet. Set alignment explicitly
                # so the first bullet matches the rest.
                p_a1 = tf_card.paragraphs[0] if a_idx == 0 else tf_card.add_paragraph()
                p_a1.alignment = PP_ALIGN.LEFT
                if a_desc and a_desc.startswith(a_name):
                    p_a1.text = f"▶  {a_desc}"
                    p_a1.font.size = Pt(8.8)
                    p_a1.font.color.rgb = COLOR_DARK_NAVY
                    p_a1.space_before = Pt(0) if a_idx == 0 else Pt(10)
                    _set_paragraph_indent(p_a1, left_in=0.22, hanging_in=0.22)
                else:
                    p_a1.text = f"▶  {a_name}"
                    p_a1.font.bold = True
                    p_a1.font.size = Pt(9.5)
                    p_a1.font.color.rgb = COLOR_DARK_NAVY
                    p_a1.space_before = Pt(0) if a_idx == 0 else Pt(11)
                    _set_paragraph_indent(p_a1, left_in=0.22, hanging_in=0.22)
                    if a_desc:
                        p_a2 = tf_card.add_paragraph()
                        p_a2.text = a_desc
                        p_a2.font.size = Pt(8.3)
                        p_a2.font.color.rgb = COLOR_MID_SLATE
                        p_a2.space_before = Pt(2)
                        _set_paragraph_indent(p_a2, left_in=0.22, hanging_in=0.0)
            phase_cards.append(p_card)
            phase_groups.append([p_card, p_bar])
        _autofit_card_group(phase_cards, min_body_pt=9.5, max_body_pt=12.0, max_header_pt=13.5, max_fill=0.86)
        if phase_groups:
            _add_dissolve_animations(slide, [(grp, 1500) for grp in phase_groups])

    # SLIDE: ADOPTION PLAYBOOK
    if include_adoption_playbook:
        slide, x, y, w, h = _add_content_slide(
            prs, "3-Stage ITSM Adoption Playbook & Change Management (OCM)", "ADOPTION PLAYBOOK", _next_slide_num()
        )
        pic = slide.shapes.add_picture(chart_bundle["adoption_playbook"], x, y - Inches(0.02), height=Inches(4.32))
        pic.left = int(x + (w - pic.width) / 2)
        ocm_stage = pb_dict.get("ocm_stage")
        org_home = pb_dict.get("organizational_home")
        s_head = (
            f"STRATEGIC IMPLICATION: Roll out service-management modernization in three waves from {org_home or 'your ITSM governance team'} "
            f"(current OCM stage: {ocm_stage})."
            if has_captured_value(ocm_stage)
            else "STRATEGIC IMPLICATION: Roll out ITSM modernization incrementally across pilot service lines before enterprise-wide standardization."
        )
        pacing_note = pb_dict.get("federated_pacing_notes")
        s_body = (
            str(pacing_note) if has_captured_value(pacing_note)
            else "Build early practitioner advocacy through KCS shift-left wins and automated standard changes rather than top-down mandates."
        )
        callout = _add_executive_callout_banner(slide, x, y + Inches(4.42), w, Inches(1.02), s_head, s_body)
        _add_dissolve_animations(slide, [([pic], 1500)], click_steps=[[callout]])

    # SLIDE: GOVERNANCE & IMMEDIATE NEXT STEPS
    if include_governance_next:
        slide, x, y, w, h = _add_content_slide(prs, "Service Governance & Immediate Next Steps", "CALL TO ACTION", _next_slide_num())
        c_box_h = Inches(5.15)
        gov_cards = []
        if gov_points and imm_actions:
            c_box_w = (w - Inches(0.4)) / 2
            l_x, l_w, r_x, r_w = x, c_box_w, x + c_box_w + Inches(0.4), c_box_w
        elif gov_points:
            l_x, l_w, r_x, r_w = x, w, x, 0
        else:
            l_x, l_w, r_x, r_w = x, 0, x, w

        if gov_points:
            box_l = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, l_x, y, l_w, c_box_h)
            box_l.fill.solid()
            box_l.fill.fore_color.rgb = COLOR_CARD_BG
            box_l.line.color.rgb = COLOR_CARD_BORDER
            tf_l = box_l.text_frame
            tf_l.word_wrap = True
            tf_l.vertical_anchor = MSO_ANCHOR.TOP
            tf_l.margin_left = Inches(0.18)
            tf_l.margin_right = Inches(0.18)
            tf_l.margin_top = Inches(0.16)
            p_lh = tf_l.paragraphs[0]
            p_lh.text = "CAPTURED GOVERNANCE & OPERATING MODEL"
            p_lh.font.bold = True
            p_lh.font.size = Pt(11)
            p_lh.font.color.rgb = COLOR_ROYAL_BLUE
            for g_title, g_desc in gov_points[:4]:
                p1 = tf_l.add_paragraph()
                p1.text = f"• {g_title}"
                p1.font.bold = True
                p1.font.size = Pt(9.5)
                p1.font.color.rgb = COLOR_DARK_NAVY
                p1.space_before = Pt(10)
                p2 = tf_l.add_paragraph()
                p2.text = f"  {g_desc}"
                p2.font.size = Pt(8.5)
                p2.font.color.rgb = COLOR_TEXT_MUTED
                p2.space_before = Pt(2)
            gov_cards.append(box_l)

        if imm_actions:
            box_r = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, r_x, y, r_w, c_box_h)
            box_r.fill.solid()
            box_r.fill.fore_color.rgb = COLOR_CARD_BG
            box_r.line.color.rgb = COLOR_CARD_BORDER
            tf_r = box_r.text_frame
            tf_r.word_wrap = True
            tf_r.vertical_anchor = MSO_ANCHOR.TOP
            tf_r.margin_left = Inches(0.18)
            tf_r.margin_right = Inches(0.18)
            tf_r.margin_top = Inches(0.16)
            p_rh = tf_r.paragraphs[0]
            p_rh.text = "IMMEDIATE PRIORITY ACTION ITEMS"
            p_rh.font.bold = True
            p_rh.font.size = Pt(11)
            p_rh.font.color.rgb = COLOR_PRIMARY_BLUE
            for a_title, a_desc in imm_actions:
                p1 = tf_r.add_paragraph()
                p1.text = a_title
                p1.font.bold = True
                p1.font.size = Pt(9.5)
                p1.font.color.rgb = COLOR_DARK_NAVY
                p1.space_before = Pt(10)
                if a_desc:
                    p2 = tf_r.add_paragraph()
                    p2.text = a_desc
                    p2.font.size = Pt(8.5)
                    p2.font.color.rgb = COLOR_TEXT_MUTED
                    p2.space_before = Pt(2)
            gov_cards.append(box_r)
        if gov_cards:
            # CONFIRMED AS A REAL BUG: both boxes used a fixed 5.15in height
            # regardless of how much captured content they actually held, so a
            # box with only 2-3 points left most of its height as dead blank
            # space. _autofit_card_group picks the best-fitting font scale
            # first (unchanged, at the original generous height, so its own
            # search -- including its truncation-avoidance fallback -- is
            # never put under artificial pressure); only afterwards do we
            # measure the REAL resulting content height at the scale it
            # actually chose (_apply_scale_to_shape already wrote those final
            # sizes onto the paragraphs, so this must measure at scale=1.0 to
            # avoid double-scaling) and shrink both boxes down to match,
            # still kept equal to each other and capped at the original height.
            _autofit_card_group(gov_cards, min_body_pt=10.0, max_body_pt=12.5, max_header_pt=15.0, max_fill=0.86)
            content_h_pt = []
            for box in gov_cards:
                est_h, _ = _estimate_shape_text_height_pt(box, scale=1.0)
                tf_box = box.text_frame
                m_top_pt = (tf_box.margin_top if tf_box.margin_top is not None else 45720) / _EMU_PER_PT
                m_bot_pt = (tf_box.margin_bottom if tf_box.margin_bottom is not None else 45720) / _EMU_PER_PT
                content_h_pt.append(est_h + m_top_pt + m_bot_pt)
            # _estimate_shape_text_height_pt is deliberately conservative (see
            # its own docstring note on _chars_per_axis_unit) -- measured
            # against the actual rendered PDF, its raw estimate overshot real
            # content height by roughly 30%. Apply that correction with a
            # modest fixed buffer rather than passing the raw estimate straight
            # through, which left most of the box as dead space.
            fitted_h = int((max(content_h_pt) * 0.80 + 10.0) * _EMU_PER_PT)
            fitted_h = max(int(Inches(2.5)), min(int(c_box_h), fitted_h))
            for box in gov_cards:
                box.height = fitted_h

    # FINAL SLIDE: SUMMARY & Q&A
    headline_parts = [org_name]
    if overall_mat and mat_score:
        mat_seg = f"is at {overall_mat.upper()} ITSM maturity ({'Provisional' if score_provisional else 'Weighted'} {mat_score} / 5.0"
        if bench_score:
            mat_seg += f" vs. {bench_score} illustrative benchmark"
        mat_seg += ")"
        headline_parts.append(mat_seg)
    elif overall_mat:
        headline_parts.append(f"is at {overall_mat.upper()} ITSM maturity")
    if target_score:
        headline_parts.append(f"targeting {target_score} / 5.0")
    if eff_gain and spend:
        headline_parts.append(f"with an estimated, unvalidated {eff_gain} efficiency opportunity across {spend} annual IT Ops spend")
    elif spend:
        headline_parts.append(f"across {spend} annual IT Ops spend")
    summary_headline = " ".join(headline_parts) + "."
    if len(headline_parts) == 1:
        summary_headline = f"Summary of captured Enterprise ITSM Maturity assessment findings for {org_name}."

    summary_bullets: List[str] = [
        f"Vendor-neutral ITSM Maturity Model v2.0 ({total_p_n} Practices; Overall Confidence {conf_info['overall_confidence_pct']:.0f}%; independent, not affiliated with or endorsed by PeopleCert, AXELOS Limited, or ISO)."
        if conf_info.get("has_data")
        else f"Vendor-neutral ITSM Maturity Model v2.0 ({total_p_n} Practices; independent, not affiliated with or endorsed by PeopleCert, AXELOS Limited, or ISO)."
    ]
    if include_weighting_model:
        summary_bullets.append(f"{weights_note} — configurable via ITSM Maturity Consultant Agent & Excel.")
    if position and position["quantified_usd"]:
        summary_bullets.append(
            f"Recommendations quantify {format_savings_usd(position['quantified_usd'])}/yr gross. The {eff_gain or bridge['efficiency_range_label']} estimate is not yet validated."
        )
    if include_domain_eval:
        summary_bullets.append(f"{len(domain_rows)} service management domain area{'s' if len(domain_rows) != 1 else ''} evaluated with captured telemetry.")
    if include_5dim_bar:
        summary_bullets.append(f"5-Dimension diagnostics evaluated {len(dim_assessments)} priority practice cohort{'s' if len(dim_assessments) != 1 else ''}.")
    if include_recs_table:
        summary_bullets.append(f"{len(recs_all)} prioritized modernization recommendation{'s' if len(recs_all) != 1 else ''} ready for phased execution.")

    _add_summary_qa_slide(
        prs,
        summary_headline,
        summary_bullets[:5],
        "ENTERPRISE ITSM MATURITY ASSESSMENT",
        _next_slide_num(),
    )

    _polish_deck_slides(prs)
    _apply_deck_footer(prs, TRADEMARK_NOTICE_FOOTER)
    out_path = paths.output_path(f"{safe_filename_component(org_name)}_ITSM_Maturity_Executive_Deck.pptx")
    prs.save(out_path)
    logger.info("Saved ITSM maturity executive deck: %s", out_path)
    return out_path



# ==============================================================================
# MAIN DISPATCH ENTRY POINT
# ==============================================================================

#: schema_type values with a real deck generator below. Other valid
#: schema_type values (e.g. requirements, proposal_response,
#: test_specification, subprocess) have no deck generator at all --
#: CONFIRMED AS A REAL BUG: create_executive_deck used to silently fall
#: through to a generic branch that generated a FinOps or Process deck
#: for those types instead, mislabeled as the wrong document entirely.
SUPPORTED_DECK_SCHEMA_TYPES = frozenset({
    "finops",
    "itsm_maturity",
    "smm",
    "itsm_assessment",
    "c2m2",
    "c2m2_maturity",
    "c2m2_assessment",
    "cyber_c2m2",
    "nist_csf",
    "nist_csf_2",
    "nist_csf_2_0",
    "csf",
    "csf_2",
    "nist_csf_maturity",
    "nist_csf_assessment",
    "design",
    "enterprise_architecture",
    "ea",
    "togaf",
    "itsm",
    "process",
})


def create_executive_deck(
    process_name: str = "Process",
    schema_type: Optional[str] = None,
) -> Optional[str]:
    """Generates an executive-ready PowerPoint presentation deck (.pptx)
    from the current saved session data (FinOps, ITSM Maturity, Design, Process, Enterprise Architecture, ITSM, etc.).

    Detects schema_type from disk if not explicitly passed.
    Returns the absolute path to the generated .pptx presentation file, or
    None if schema_type (explicit or detected) has no deck generator.
    """
    if schema_type:
        resolved_type = schema_type
    else:
        # Prefer whichever master JSON was most recently written, not a fixed
        # precedence order -- CONFIRMED AS A REAL AMBIGUITY: the old code
        # always favored ITSM Maturity > FinOps > Enterprise Architecture >
        # ITSM > Design regardless of which one the user actually worked on
        # last, so a session that had touched more than one assessment type
        # could silently generate the wrong deck.
        candidates: List[Tuple[str, float]] = []
        itsm_maturity_path = paths.output_path("itsm_maturity_data.json")
        if os.path.isfile(itsm_maturity_path):
            candidates.append(("itsm_maturity", os.path.getmtime(itsm_maturity_path)))
        c2m2_path = paths.output_path("c2m2_data.json")
        if os.path.isfile(c2m2_path):
            candidates.append(("c2m2", os.path.getmtime(c2m2_path)))
        nist_csf_path = paths.output_path("nist_csf_data.json")
        if os.path.isfile(nist_csf_path):
            candidates.append(("nist_csf", os.path.getmtime(nist_csf_path)))
        finops_path = paths.output_path("finops_data.json")
        if os.path.isfile(finops_path):
            candidates.append(("finops", os.path.getmtime(finops_path)))
        ea_mtime: Optional[float] = None
        for ea_filename in ("ea_data.json", "togaf_data.json"):
            ea_path = paths.output_path(ea_filename)
            if os.path.isfile(ea_path):
                m = os.path.getmtime(ea_path)
                ea_mtime = m if ea_mtime is None else max(ea_mtime, m)
        if ea_mtime is not None:
            candidates.append(("enterprise_architecture", ea_mtime))
        itsm_path = paths.output_path("itsm_data.json")
        if os.path.isfile(itsm_path):
            candidates.append(("itsm", os.path.getmtime(itsm_path)))
        design_path = paths.output_path("design_data.json")
        process_path = paths.output_path("process_data.json")
        if os.path.isfile(design_path) and not os.path.isfile(process_path):
            candidates.append(("design", os.path.getmtime(design_path)))

        resolved_type = max(candidates, key=lambda pair: pair[1])[0] if candidates else detect_schema_type_from_disk()

    if resolved_type in ("itsm_maturity", "smm", "itsm_assessment"):
        data = load_master_itsm_maturity_json()
        return generate_itsm_maturity_deck(data, process_name)
    elif resolved_type in ("c2m2", "c2m2_maturity", "c2m2_assessment", "cyber_c2m2"):
        from process_toolkit.c2m2.taxonomy import C2M2_SPEC
        from process_toolkit.cyber_maturity.deck import generate_cyber_deck
        from process_toolkit.schema.c2m2_json import load_master_c2m2_json
        return generate_cyber_deck(C2M2_SPEC, load_master_c2m2_json(), process_name)
    elif resolved_type in ("nist_csf", "nist_csf_2", "nist_csf_2_0", "csf", "csf_2", "nist_csf_maturity", "nist_csf_assessment"):
        from process_toolkit.nist_csf.taxonomy import NIST_CSF_SPEC
        from process_toolkit.cyber_maturity.deck import generate_cyber_deck
        from process_toolkit.schema.nist_csf_json import load_master_nist_csf_json
        return generate_cyber_deck(NIST_CSF_SPEC, load_master_nist_csf_json(), process_name)
    elif resolved_type == "finops":
        data = load_master_finops_json()
        return generate_finops_deck(data, process_name)
    elif resolved_type == "design":
        data = load_master_design_json()
        return generate_design_deck(data, process_name)
    elif resolved_type in ("enterprise_architecture", "ea", "togaf"):
        data = load_master_ea_json()
        return generate_ea_deck(data, process_name)
    elif resolved_type == "itsm":
        data = load_master_itsm_json()
        return generate_itsm_deck(data, process_name)
    elif resolved_type == "process":
        data = load_master_process_json()
        return generate_process_deck(data, process_name)
    else:
        logger.info(
            "No executive deck generator for schema_type '%s' -- skipping (not an error, just nothing to produce).",
            resolved_type,
        )
        return None
