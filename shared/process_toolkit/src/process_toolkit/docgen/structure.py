"""ISO-style Word document structural helpers (tables, page breaks, version
history, table of contents). Ported verbatim from the ADK sample's
process_agents/common/helpers/doc_structure.py -- pure python-docx, no ADK
dependency.
"""

import docx
from docx.shared import Pt, Inches, Emu
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_ALIGN_VERTICAL
from docx.enum.text import WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from datetime import datetime
from typing import Dict, List
import re
import logging

logger = logging.getLogger("ProcessArchitect.DocStructure")

# ------------------------------------------------------------------
# Column width heuristics for apply_iso_table_formatting.
#
# Generated tables mix short categorical/ID-style columns (Id, Status,
# Date, Priority, Severity, Likelihood, Owner, Role, Category, Type,
# Method, Frequency, Target, Metric, Characteristic) with long free-text
# prose columns (Description, Decision, Consequences, Context,
# Rationale, Mitigation, Notes, Instruction, Definition). Splitting a
# table's width EQUALLY across every column -- which is what happens if
# no explicit width is set -- squeezes prose columns in a wide table
# down to well under an inch, forcing long sentences to wrap across many
# short lines and making the table effectively unreadable. These weights
# let prose columns claim several times the width of a short categorical
# column instead.
# ------------------------------------------------------------------
_NARROW_COLUMN_KEYWORDS = {
    "id", "status", "date", "version", "priority", "severity",
    "likelihood", "impact", "type", "category", "owner", "role",
    "author", "method", "frequency", "target", "metric",
    "characteristic", "sub characteristic",
}
_WIDE_COLUMN_KEYWORDS = {
    "description", "decision", "consequences", "context", "rationale",
    "mitigation", "notes", "instruction", "definition", "alternatives",
    "alternatives considered", "responsibilities", "objectives",
    "acceptance criteria", "measure method", "measurement method",
    "applicability", "requirement",
}


def _column_width_weight(header_text: str) -> float:
    key = header_text.strip().lower()
    if key in _NARROW_COLUMN_KEYWORDS:
        return 1.3
    if any(kw in key for kw in _WIDE_COLUMN_KEYWORDS):
        return 2.6
    return 1.5


def _set_repeat_header_row(row) -> None:
    """Marks a table row to repeat as a header on every page it spans."""
    tr = row._tr
    trPr = tr.get_or_add_trPr()
    tblHeader = OxmlElement("w:tblHeader")
    tblHeader.set(qn("w:val"), "true")
    trPr.append(tblHeader)


def _force_fixed_table_layout(table) -> None:
    """
    Forces Word to honor explicit column widths instead of silently
    auto-fitting to content.
    """
    tbl = table._tbl
    tblPr = tbl.tblPr
    for existing in tblPr.findall(qn("w:tblLayout")):
        tblPr.remove(existing)
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tblPr.append(layout)


def _add_header(doc, label):
    """Adds a bold section sub-header with standard spacing."""
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(0)
    p.add_run(label).bold = True
    return p


def _add_bullet(doc, text, indent=False):
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    if indent:
        p.paragraph_format.left_indent = Inches(0.3)
    p.add_run(f"• {text}")


# JSON field keys this renderer generates a heading/label from via
# _label_from_key -- several are acronyms whose every letter must stay
# capitalized ("rto" -> "RTO", not "Rto"). Confirmed as a real bug via a
# live-generated document: key.replace("_", " ").title() -- used
# throughout this module and generation.py to turn a schema field name
# into a human-readable label -- naively title-cases every word, which is
# correct for an ordinary field name but wrong for an acronym (str.title()
# only uppercases each word's FIRST letter). Extend this set as new
# acronym-bearing field names turn up in real generated documents.
_ACRONYM_WORDS = {
    "rto", "rpo", "api", "sla", "kms", "iam", "hld", "lld", "uml", "iso",
    "iec", "ieee", "pci", "dss", "gdpr", "sox", "rest", "http", "https",
    "json", "xml", "url", "id", "cpu", "aws", "gcp", "sql", "ci", "cd",
    "mvp", "roi", "kpi", "sso", "mfa", "cmk", "scp", "vpc", "iac", "waf",
    "cidr", "dns", "tls", "ssl", "jwt",
}


def _label_from_key(key: str) -> str:
    """Turns a snake_case JSON field key into a human-readable label for a
    heading/bold-run prefix, title-casing ordinary words but keeping a
    known acronym fully capitalized (RTO, not Rto) -- see _ACRONYM_WORDS."""
    words = str(key).replace("_", " ").split(" ")
    return " ".join(w.upper() if w.lower() in _ACRONYM_WORDS else w.capitalize() for w in words)


def _item_text(item, *content_keys: str) -> str:
    """
    Returns a displayable string for one entry of a list field the source
    JSON might represent as a plain string (the shape several renderers
    here were written against, matching the ADK original's own
    process_schema.json template for fields like constraints/
    governance_requirements/process_triggers) OR as an
    {"id": ..., "<content_key>": ...} traceability-style object -- the
    shape this port's own agents fall back to improvising when a field's
    template hint doesn't pin one down precisely, confirmed directly
    against real generated output (e.g. constraints as
    {"id": "CON-001", "description": "..."}).

    Passing a bare dict straight to doc.add_paragraph()/_add_bullet()
    doesn't raise -- python-docx silently iterates a dict's KEYS as if it
    were a string of characters, producing garbage like "iddescription".
    This is the fix: try each of `content_keys`, in priority order, for
    the dict's actual content; fall back to every non-"id" value joined
    together if none match, so content is never silently dropped even
    when the content key doesn't match any of the ones a caller guessed.
    """
    if isinstance(item, dict):
        for key in content_keys:
            value = item.get(key)
            if value:
                return str(value)
        remaining = [str(v) for k, v in item.items() if k != "id" and v not in (None, "", [], {})]
        if remaining:
            return "; ".join(remaining)
        return ""
    return str(item)


def _set_cell_bullets(cell, value, empty_text: str = "—") -> None:
    """
    Fills a table cell with bulleted content. A list value becomes one
    "• " line per item; a plain string value becomes a single "• " line.
    An empty/missing value renders as a plain em dash with NO bullet.
    """
    cell.text = ""  # clears the single empty default paragraph
    first_paragraph = cell.paragraphs[0]

    if isinstance(value, list):
        raw_items = [
            (
                item.get("detail")
                or item.get("step")
                or item.get("description")
                or item.get("title")
                or item.get("action")
                or ""
                if isinstance(item, dict)
                else item
            )
            for item in value
            if item is not None
        ]
    elif value not in (None, ""):
        raw_items = [value]
    else:
        raw_items = []
    items = [str(item).strip() for item in raw_items if str(item).strip()]

    if not items:
        first_paragraph.add_run(empty_text)
        return

    first_paragraph.add_run(f"• {items[0]}")
    for extra in items[1:]:
        p = cell.add_paragraph()
        p.add_run(f"• {extra}")


_LEADING_NUMBER_PREFIX_RE = re.compile(r"^\s*(\d+)(?:\.\d+)*")


def _leading_number(heading: str, default: int = 1) -> int:
    """Pulls the leading top-level number off a heading string (e.g. "4.0
    System Context" -> 4), so a section's X.Y subsection headings can be
    derived from whatever number the caller actually used for the
    section's own Heading 1."""
    match = _LEADING_NUMBER_PREFIX_RE.match(str(heading or ""))
    return int(match.group(1)) if match else default


def apply_iso_table_formatting(table: docx.table.Table, document: docx.Document) -> None:
    """
    Apply a consistent ISO-style formatting to a table:
    - Calibri body style via Normal
    - Light grey header shading
    - Thin borders (via Table Grid style)
    - Content-aware column widths (prose columns wider than short
      categorical/ID columns) instead of an even split, forced via fixed
      table layout so Word doesn't silently re-flow them back to equal
      widths
    - Top-aligned cell text, and a smaller font for wide (6+ column)
      tables so long rows don't wrap into an unreadable wall of narrow
      lines
    - Repeated header row on tables that span a page break
    """
    try:
        # Ensure table style is grid-based
        table.style = "Table Grid"
        table.autofit = False

        n_cols = len(table.columns)
        headers = [c.text for c in table.rows[0].cells] if table.rows else []

        # Header row shading (10% grey) + repeat-on-page-break
        if table.rows:
            hdr_cells = table.rows[0].cells
            for cell in hdr_cells:
                tc = cell._tc
                tcPr = tc.get_or_add_tcPr()
                shd = OxmlElement("w:shd")
                shd.set(qn("w:val"), "clear")
                shd.set(qn("w:color"), "auto")
                shd.set(qn("w:fill"), "D9D9D9")  # light grey
                tcPr.append(shd)
                run = cell.paragraphs[0].runs[0] if cell.paragraphs[0].runs else None
                if run is not None:
                    run.font.bold = True
            _set_repeat_header_row(table.rows[0])

        # Content-aware column widths, sized to the page's actual usable
        # width rather than a hardcoded assumption.
        try:
            section = document.sections[0]
            usable_width = section.page_width - section.left_margin - section.right_margin
        except Exception:
            usable_width = Inches(6.5)

        if n_cols:
            weights = [_column_width_weight(h) for h in headers] if headers else [1.0] * n_cols
            total_weight = sum(weights) or float(n_cols)
            col_widths = [
                Emu(int(usable_width * ((weights[i] if i < len(weights) else 1.0) / total_weight)))
                for i in range(n_cols)
            ]

            for i, col in enumerate(table.columns):
                col.width = col_widths[i]
            for row in table.rows:
                for i, cell in enumerate(row.cells):
                    if i < len(col_widths):
                        cell.width = col_widths[i]

        _force_fixed_table_layout(table)

        # Wide tables get a smaller font so long prose columns wrap onto
        # fewer lines instead of an unreadably narrow column of text.
        font_size = Pt(9) if n_cols >= 6 else Pt(10)

        # Cache the Normal style once
        normal_style = document.styles["Normal"]

        for row in table.rows:
            for cell in row.cells:
                cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
                for p in cell.paragraphs:
                    if p.style is None or p.style.name == "Normal":
                        p.style = normal_style
                    for run in p.runs:
                        run.font.size = font_size

    except Exception:
        logger.exception("Section rendering failed; section was skipped.")


# Approximate Calibri glyph widths in em, used to estimate wrapping. Rounded up a
# little (_TEXT_WIDTH_SAFETY) so a substitute font does not break words either.
_TEXT_WIDTH_SAFETY = 1.12
_CELL_PADDING_IN = 0.16


def _text_width_in(text: str, font_pt: float, bold: bool = False) -> float:
    em = 0.0
    for ch in text:
        if ch in "ijl.,:;'|!()[] ":
            em += 0.28
        elif ch in "mwMW%@—→":
            em += 0.86
        elif ch.isupper() or ch in "&+=<>≥≤$#":
            em += 0.60
        else:
            em += 0.51
    return em * font_pt / 72.0 * _TEXT_WIDTH_SAFETY * (1.06 if bold else 1.0)


def _set_table_cell_margins(table, top: int = 40, bottom: int = 40) -> None:
    """Adds a little vertical padding (twips) so rows of text do not touch the borders."""
    tblPr = table._tbl.tblPr
    for existing in tblPr.findall(qn("w:tblCellMar")):
        tblPr.remove(existing)
    mar = OxmlElement("w:tblCellMar")
    for side, width in (("top", top), ("left", 108), ("bottom", bottom), ("right", 108)):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), str(width))
        el.set(qn("w:type"), "dxa")
        mar.append(el)
    # Schema order: tblCellMar comes after tblLayout and before tblLook.
    look = tblPr.find(qn("w:tblLook"))
    if look is not None:
        layout = tblPr.find(qn("w:tblLayout"))
        if layout is not None:
            look.addprevious(layout)
        look.addprevious(mar)
    else:
        tblPr.append(mar)


def fit_table_columns(table: docx.table.Table, document: docx.Document) -> None:
    """Sizes a formatted table's columns from the text they actually hold.

    apply_iso_table_formatting() weights columns by header name alone, so a wide
    table can leave a column narrower than its longest word, which Word then
    splits mid-word. Here every column first gets room for its longest word, and
    the rest of the page width goes wherever it shortens the table most. If the
    longest words cannot all fit, the font is reduced (never below 7.5pt).

    Call after apply_iso_table_formatting(). Short rows are also kept whole
    across page breaks.
    """
    try:
        n_cols = len(table.columns)
        grid = [[cell.text for cell in row.cells] for row in table.rows]
        if not n_cols or not grid or any(len(r) != n_cols for r in grid):
            return
        section = document.sections[-1]
        usable = (section.page_width - section.left_margin - section.right_margin) / 914400.0

        font_pt = 9.0 if n_cols >= 5 else 10.0
        while True:
            mins = []
            for c in range(n_cols):
                widest = 0.0
                for r, row in enumerate(grid):
                    # Lines can wrap at a space or after a hyphen between letters, but not
                    # inside an ID (REC-001), after a slash, or at a non-breaking space.
                    for word in re.split(r"[ \t\n]+|(?<=[A-Za-z]-)(?=[A-Za-z])", row[c]):
                        widest = max(widest, _text_width_in(word, font_pt, bold=r == 0))
                mins.append(min(widest, usable / 2.0) + _CELL_PADDING_IN)
            if sum(mins) <= usable or font_pt <= 7.5:
                break
            font_pt -= 0.5
        if sum(mins) > usable:
            mins = [m * usable / sum(mins) for m in mins]

        # Per cell: the one-line width of each paragraph.
        lines = [
            [[_text_width_in(par, font_pt, bold=r == 0) for par in cell.split("\n")] for cell in row]
            for r, row in enumerate(grid)
        ]
        natural = [
            max(max(par for par in lines[r][c]) for r in range(len(grid))) + _CELL_PADDING_IN
            for c in range(n_cols)
        ]

        def height(row_cells, widths) -> float:
            per_cell = [
                sum(max(1.0, par / max(0.1, widths[c] - _CELL_PADDING_IN)) for par in row_cells[c])
                for c in range(n_cols)
            ]
            # The tallest cell sets the row height; the small second term breaks ties.
            return max(per_cell) + 0.02 * sum(per_cell)

        widths = list(mins)
        spare = usable - sum(widths)
        step = 0.05
        while spare >= step:
            base = sum(height(row, widths) for row in lines)
            best, best_gain = None, 1e-9
            for c in range(n_cols):
                if widths[c] >= natural[c]:
                    continue
                trial = widths[:c] + [widths[c] + step] + widths[c + 1:]
                gain = base - sum(height(row, trial) for row in lines)
                if gain > best_gain:
                    best, best_gain = c, gain
            if best is None:
                break
            widths[best] += step
            spare -= step
        if spare > 0:  # everything fits on one line: keep the table full width
            total = sum(widths)
            widths = [w + spare * w / total for w in widths]

        emus = [Emu(int(w * 914400)) for w in widths]
        for c, col in enumerate(table.columns):
            col.width = emus[c]
        for r, row in enumerate(table.rows):
            for c, cell in enumerate(row.cells):
                cell.width = emus[c]
                for par in cell.paragraphs:
                    par.paragraph_format.space_after = Pt(0)
                    par.paragraph_format.line_spacing = 1.0
                    for run in par.runs:
                        run.font.size = Pt(font_pt)
            if height(lines[r], widths) <= 25:
                trPr = row._tr.get_or_add_trPr()
                if trPr.find(qn("w:cantSplit")) is None:
                    trPr.insert(0, OxmlElement("w:cantSplit"))
        _set_table_cell_margins(table)
    except Exception:
        logger.exception("Column fitting failed; keeping the standard column widths.")


def add_iso_page_break(doc: docx.Document) -> None:
    """
    Insert a single page break between sections.

    Deliberately just the ONE new paragraph doc.add_page_break() itself
    creates (carrying the actual <w:br type="page"/> run) -- an earlier
    version of this function also inserted a separate, empty "spacer"
    paragraph immediately before it. When the PRECEDING section's own
    content already filled the current page right to its bottom edge,
    that spacer paragraph would itself overflow onto a fresh page
    (ordinary text-wrap, no break needed for that alone), and this
    function's own explicit break then forced ANOTHER page turn right
    after it -- leaving one page with nothing on it but that lone
    spacer. Confirmed directly against a real generated design
    document: 3 of 19 forced breaks landed on exactly this edge case,
    each producing one fully blank page.
    """
    try:
        doc.add_page_break()
    except Exception:
        logger.exception("Section rendering failed; section was skipped.")


def _add_version_history_table(
    doc: docx.Document,
    version: str,
    author: str,
    description: str = "Initial generated process specification",
    date_label: str = "Date",
) -> None:
    """Add a basic version history table derived from JSON or defaults."""
    try:
        doc.add_heading("Document Control", level=1)

        table = doc.add_table(rows=1, cols=4)
        hdr_cells = table.rows[0].cells
        hdr_cells[0].text = "Version"
        hdr_cells[1].text = date_label
        hdr_cells[2].text = "Author"
        hdr_cells[3].text = "Description"

        row_cells = table.add_row().cells
        row_cells[0].text = str(version)
        row_cells[1].text = datetime.now().strftime("%Y-%m-%d")
        row_cells[2].text = str(author)
        row_cells[3].text = str(description)

        apply_iso_table_formatting(table, doc)
        doc.add_paragraph()  # spacer
    except Exception:
        logger.exception("Section rendering failed; section was skipped.")


def _enable_auto_update_fields(doc: docx.Document) -> None:
    """
    Sets settings.xml's w:updateFields to true, so Word recalculates every
    field (the TOC inserted by _add_table_of_contents, in particular) the
    moment the document is opened, instead of showing whatever placeholder
    text the field holds until a manual Update Field.
    """
    try:
        settings = doc.settings.element
        if settings.find(qn("w:updateFields")) is not None:
            return
        update_fields = OxmlElement("w:updateFields")
        update_fields.set(qn("w:val"), "true")
        settings.append(update_fields)
    except Exception:
        logger.exception("Section rendering failed; section was skipped.")


def _add_table_of_contents(doc: docx.Document) -> None:
    """
    Insert a Word Table of Contents field. Word recalculates it on open
    (see _enable_auto_update_fields), rather than requiring the reader to
    know to right-click and Update Field manually.
    """
    try:
        _enable_auto_update_fields(doc)

        paragraph = doc.add_paragraph()

        fld_simple = OxmlElement("w:fldSimple")
        fld_simple.set(
            qn("w:instr"),
            'TOC \\o "1-3" \\h \\z \\u',
        )
        # Directly under w:p: inside a w:r it is invalid, and LibreOffice drops it.
        paragraph._p.append(fld_simple)

        inner_run = OxmlElement("w:r")
        t = OxmlElement("w:t")
        t.text = "Right-click and select 'Update Field' to generate the Table of Contents."
        inner_run.append(t)
        fld_simple.append(inner_run)
    except Exception:
        logger.exception("Section rendering failed; section was skipped.")


def _ensure_toc_styles(doc: docx.Document) -> None:
    """Defines Word's built-in "toc 1".."toc 3" styles (absent from python-docx's
    template): one indented entry per line with a dotted leader to the page number.
    Word reuses them when it refreshes the field."""
    section = doc.sections[0]
    right = section.page_width - section.left_margin - section.right_margin
    existing = {st.name.lower() for st in doc.styles}
    for level, size, indent, before in ((1, 10.5, 0.0, 5), (2, 10, 0.2, 0), (3, 9.5, 0.4, 0)):
        name = f"toc {level}"
        if name in existing:
            continue
        style = doc.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH, builtin=True)
        style.base_style = doc.styles["Normal"]
        style.font.size = Pt(size)
        style.font.bold = level == 1
        fmt = style.paragraph_format
        fmt.left_indent = Inches(indent)
        fmt.space_before = Pt(before)
        fmt.space_after = Pt(1)
        fmt.line_spacing = 1.0
        fmt.tab_stops.add_tab_stop(right, WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)


def _populate_toc_fallback(doc: docx.Document, *, static_entries: bool = False) -> None:
    """Replaces the 'Update Field' placeholder with a real Table of Contents: one
    paragraph per Heading 1 / Heading 2, linked to its heading, with a dotted
    leader and a page number.

    It is still a live Word TOC field, so Word fills in the page numbers on open
    via `w:updateFields`. Other readers show the linked entries, one per line,
    without page numbers until the index is refreshed there: only a program that
    lays out the pages can know them.

    With `static_entries` the list is not wrapped in a TOC field. Each entry keeps its own
    page-reference field, which Word and LibreOffice both fill in, so a PDF made without
    opening Word has page numbers too. Headings added later by hand are not picked up.
    """
    try:
        fld = next(
            (
                el for el in doc.element.body.iter(qn("w:fldSimple"))
                if "TOC" in (el.get(qn("w:instr")) or "").upper()
            ),
            None,
        )
        if fld is None:
            return
        toc_p = fld
        while toc_p is not None and toc_p.tag != qn("w:p"):
            toc_p = toc_p.getparent()
        if toc_p is None:
            return

        # Heading 1 / Heading 2 entries after the TOC paragraph
        entries = []
        seen_toc = False
        for p in doc.paragraphs:
            if p._p is toc_p:
                seen_toc = True
                continue
            style_name = (p.style.name if p.style else "") or ""
            if seen_toc and p.text.strip() and style_name in ("Heading 1", "Heading 2"):
                entries.append((int(style_name[-1]), p))
        if not entries:
            return

        _ensure_toc_styles(doc)
        instr = fld.get(qn("w:instr"))

        def _run(*children):
            r = OxmlElement("w:r")
            for child in children:
                r.append(child)
            return r

        def _fld_char(kind):
            el = OxmlElement("w:fldChar")
            el.set(qn("w:fldCharType"), kind)
            return _run(el)

        def _text(tag, value):
            el = OxmlElement(tag)
            el.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            el.text = value
            return _run(el)

        used_ids = [
            int(el.get(qn("w:id"))) for el in doc.element.body.iter(qn("w:bookmarkStart"))
            if (el.get(qn("w:id")) or "").isdigit()
        ]
        next_id = max(used_ids, default=0) + 1

        for idx, (level, heading) in enumerate(entries):
            anchor = f"_Toc{900000 + idx}"
            start, end = OxmlElement("w:bookmarkStart"), OxmlElement("w:bookmarkEnd")
            start.set(qn("w:id"), str(next_id + idx))
            start.set(qn("w:name"), anchor)
            end.set(qn("w:id"), str(next_id + idx))
            pPr = heading._p.pPr
            if pPr is not None:
                pPr.addnext(start)
            else:
                heading._p.insert(0, start)
            heading._p.append(end)

            entry = Paragraph(OxmlElement("w:p"), heading._parent)
            toc_p.addprevious(entry._p)
            entry.style = doc.styles[f"toc {level}"]
            if idx == 0 and not static_entries:
                for el in (_fld_char("begin"), _text("w:instrText", f" {instr} "), _fld_char("separate")):
                    entry._p.append(el)
            link = OxmlElement("w:hyperlink")
            link.set(qn("w:anchor"), anchor)
            link.set(qn("w:history"), "1")
            for el in (
                _text("w:t", heading.text.strip()),
                _run(OxmlElement("w:tab")),
                _fld_char("begin"),
                _text("w:instrText", f" PAGEREF {anchor} \\h "),
                _fld_char("separate"),
                _text("w:t", " "),
                _fld_char("end"),
            ):
                link.append(el)
            entry._p.append(link)
            if idx == len(entries) - 1 and not static_entries:
                entry._p.append(_fld_char("end"))
        toc_p.getparent().remove(toc_p)
    except Exception:
        logger.exception("TOC fallback population failed; leaving native TOC field intact.")


def _apply_smart_subsection_pagination(
    doc: docx.Document,
    *,
    page_budget_in: float = 8.4,
    large_subsection_in: float = 4.5,
    compact: bool = False,
) -> List[str]:
    """Applies content-aware pagination to Heading 2 (`X.X`) and Heading 3 (`X.Y.Z`)
    subsections while preventing orphaned headings and blank pages.

    Rules:
    - Always sets `keep_with_next = True` on headings and short section sub-labels
      (`Current Situation`, `Recommendation`, `Action Items`, `Benefits`).
    - Compact consecutive `X.X` subsections that fit comfortably on the remaining
      space of the current page stay together on that page.
    - Any `X.X` subsection that would spill onto the next page (`used + sub_h > page_budget_in`)
      or is itself a large multi-block/table/chart section (`sub_h >= large_subsection_in`)
      starts cleanly on a new page (`page_break_before = True`), provided the current page
      already has meaningful content above it (`used >= 0.90"` so no blank pages occur).
    - Similarly, `Heading 3` capability blocks avoid splitting awkwardly near page bottoms.
    - With `compact`, no subsection is moved to a new page: text runs on from one to the
      next, and `keep_with_next` alone stops a heading being stranded at a page bottom.
      For documents with many half-page subsections, which otherwise leave half of every
      page blank.

    Returns the list of heading texts that received `page_break_before = True`.
    """
    import math

    p_map = {p._p: p for p in doc.paragraphs}
    t_map = {t._tbl: t for t in doc.tables}
    w_p_tag = qn("w:p")
    w_tbl_tag = qn("w:tbl")
    w_br_tag = qn("w:br")
    w_type_attr = qn("w:type")
    wp_extent_tag = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}extent"

    sub_labels = {"Current Situation", "Recommendation", "Action Items", "Benefits"}

    def _has_explicit_page_break(p_el) -> bool:
        for br in p_el.iter(w_br_tag):
            if br.get(w_type_attr) == "page":
                return True
        p_obj = p_map.get(p_el)
        return bool(p_obj and p_obj.paragraph_format.page_break_before)

    def _estimate_block_in(el) -> float:
        if el.tag == w_p_tag:
            p_obj = p_map.get(el)
            if p_obj is None:
                return 0.14
            # Check embedded pictures first (exact EMU height)
            img_h = 0.0
            for ext in el.iter(wp_extent_tag):
                cy = ext.get("cy")
                if cy and cy.isdigit():
                    img_h += int(cy) / 914400.0
            if img_h > 0:
                return img_h + 0.24
            txt = p_obj.text.strip()
            if not txt:
                return 0.12
            st = (p_obj.style.name if p_obj.style else "") or ""
            if st == "Heading 1":
                return 0.48
            if st == "Heading 2":
                return 0.36
            if st == "Heading 3":
                return 0.30
            lines = max(1, math.ceil(len(txt) / 86.0))
            return lines * 0.18 + 0.08
        if el.tag == w_tbl_tag:
            tbl = t_map.get(el)
            if tbl is None:
                return 0.5
            total_h = 0.22
            for row in tbl.rows:
                ncols = max(1, len(row.cells))
                chars_per_col = max(12.0, 82.0 / ncols)
                max_lines = 1
                for c in row.cells:
                    c_txt = c.text.strip()
                    if c_txt:
                        c_lines = sum(max(1, math.ceil(len(ln) / chars_per_col)) for ln in c_txt.splitlines())
                        if c_lines > max_lines:
                            max_lines = c_lines
                total_h += max_lines * 0.165 + 0.12
            return total_h
        return 0.0

    # Collect body blocks in exact document order
    blocks = [el for el in doc.element.body if el.tag in (w_p_tag, w_tbl_tag)]
    heights = [_estimate_block_in(el) for el in blocks]

    # Pass 1: keep headings & capability sub-labels attached to the content below them
    for el in blocks:
        if el.tag != w_p_tag:
            continue
        p_obj = p_map.get(el)
        if p_obj is None:
            continue
        st = (p_obj.style.name if p_obj.style else "") or ""
        if st in ("Heading 1", "Heading 2", "Heading 3") or p_obj.text.strip() in sub_labels:
            p_obj.paragraph_format.keep_with_next = True

    def _span_height(start_idx: int, stop_styles: tuple[str, ...]) -> float:
        total = heights[start_idx]
        for j in range(start_idx + 1, len(blocks)):
            b_el = blocks[j]
            if b_el.tag == w_p_tag:
                if _has_explicit_page_break(b_el):
                    break
                p_j = p_map.get(b_el)
                st_j = (p_j.style.name if (p_j and p_j.style) else "") or ""
                if st_j in stop_styles:
                    break
            total += heights[j]
        return total

    if compact:
        # A table's lead-in and header row stay with its first row.
        for tbl_el, tbl in t_map.items():
            lead_in = p_map.get(tbl_el.getprevious())
            if lead_in is not None and lead_in.text.strip() and not lead_in.text.startswith("Figure "):
                lead_in.paragraph_format.keep_with_next = True
            # Short tables stay whole; long ones only keep the header with the first row.
            held = len(tbl.rows) - 1 if len(tbl.rows) <= 9 and _estimate_block_in(tbl_el) <= 3.0 else 1
            for row in tbl.rows[:held] if len(tbl.rows) > 1 else []:
                for cell in row.cells:
                    for par in cell.paragraphs:
                        par.paragraph_format.keep_with_next = True
        return []

    # Pass 2: walk document tracking estimated vertical usage on the current page
    used_in = 0.0
    broken_headings: List[str] = []
    for idx, el in enumerate(blocks):
        h_in = heights[idx]
        if el.tag == w_p_tag:
            if _has_explicit_page_break(el):
                used_in = 0.0
                if not p_map.get(el) or not p_map[el].text.strip():
                    continue
            p_obj = p_map.get(el)
            st = (p_obj.style.name if (p_obj and p_obj.style) else "") or ""

            if st == "Heading 1":
                used_in = h_in
                continue

            if st == "Heading 2" and p_obj is not None:
                sub_h = _span_height(idx, ("Heading 1", "Heading 2"))
                # Only break if meaningful content (>1.45", i.e. more than just a
                # Heading 1 + brief intro paragraph) already sits on this page.
                if used_in >= 1.45 and (used_in + sub_h > page_budget_in or sub_h >= large_subsection_in):
                    p_obj.paragraph_format.page_break_before = True
                    broken_headings.append(p_obj.text.strip())
                    used_in = h_in
                    continue

            elif st == "Heading 3" and p_obj is not None:
                cap_h = _span_height(idx, ("Heading 1", "Heading 2", "Heading 3"))
                if used_in >= 1.20 and (used_in + cap_h > page_budget_in):
                    p_obj.paragraph_format.page_break_before = True
                    broken_headings.append(p_obj.text.strip())
                    used_in = h_in
                    continue

        # Advance vertical cursor, wrapping naturally when a block flows onto a new page
        if used_in > 0.0 and used_in + h_in > page_budget_in:
            used_in = h_in if h_in <= page_budget_in else (h_in % page_budget_in)
        else:
            used_in += h_in

    return broken_headings


# ------------------------------------------------------------------
# Shared document finalization & quality gate (used by ALL doc types)
# ------------------------------------------------------------------

_LEADING_NUMBER_RE = re.compile(r"^\d+(?:\.\d+)*\s+")
_APPENDIX_PREFIX_RE = re.compile(r"^Appendix\s+[A-Za-z]:\s*", re.IGNORECASE)
_SUBSECTION_NUMBER_RE = re.compile(r"^(?:\d+|[A-Za-z])\.(\d+)\s+(.*)$")
_SUBSUBSECTION_NUMBER_RE = re.compile(r"^(?:\d+|[A-Za-z])\.\d+\.(\d+)\s+(.*)$")
_FIGURE_CAPTION_RE = re.compile(r"^\s*Figure\s+\d+\s*:\s*(.*)$")


def _set_paragraph_text(paragraph, new_text: str) -> None:
    """Replaces a paragraph's visible text while keeping its existing run formatting."""
    if not paragraph.runs:
        paragraph.add_run(new_text)
        return
    paragraph.runs[0].text = new_text
    for extra_run in paragraph.runs[1:]:
        extra_run.text = ""


def _renumber_document_headings(doc: docx.Document, *, number_all_h2: bool = True) -> None:
    """Re-derives every top-level section number, appendix letter, Heading 2 subsection,
    and numbered Heading 3 from the final set of rendered headings in document order.

    Prevents gaps, duplicate section/subsection numbers, or unnumbered siblings when
    optional sections are omitted from the source JSON. Subsections inside an Appendix
    are numbered `A.1`, `A.2`, ... instead of colliding with the last numeric section.
    """
    section_no = 0
    subsection_no = 0
    subsubsection_no = 0
    appendix_idx = 0
    active_prefix = ""  # "1", "2", ..., or "A", "B", ...

    for paragraph in doc.paragraphs:
        if paragraph.style is None:
            continue

        if paragraph.style.name == "Heading 3":
            if number_all_h2 and active_prefix and subsection_no:
                m3 = _SUBSUBSECTION_NUMBER_RE.match(paragraph.text)
                if m3:
                    subsubsection_no += 1
                    rest = m3.group(2).strip()
                    _set_paragraph_text(paragraph, f"{active_prefix}.{subsection_no}.{subsubsection_no} {rest}")
            continue

        if paragraph.style.name == "Heading 2":
            match = _SUBSECTION_NUMBER_RE.match(paragraph.text)
            if number_all_h2 and active_prefix:
                subsection_no += 1
                subsubsection_no = 0
                rest = match.group(2).strip() if match else paragraph.text.strip()
                _set_paragraph_text(paragraph, f"{active_prefix}.{subsection_no} {rest}")
            elif match and active_prefix:
                subsection_idx, rest = match.groups()
                subsection_no = int(subsection_idx)
                subsubsection_no = 0
                _set_paragraph_text(paragraph, f"{active_prefix}.{subsection_idx} {rest}")
            continue

        if paragraph.style.name != "Heading 1":
            continue
        text = paragraph.text

        if _APPENDIX_PREFIX_RE.match(text):
            rest = _APPENDIX_PREFIX_RE.sub("", text).strip()
            letter = chr(ord("A") + appendix_idx)
            appendix_idx += 1
            active_prefix = letter
            subsection_no = 0
            subsubsection_no = 0
            _set_paragraph_text(paragraph, f"Appendix {letter}: {rest}")
        elif _LEADING_NUMBER_RE.match(text):
            rest = _LEADING_NUMBER_RE.sub("", text).strip()
            section_no += 1
            active_prefix = str(section_no)
            subsection_no = 0
            subsubsection_no = 0
            _set_paragraph_text(paragraph, f"{section_no}.0 {rest}")
        else:
            # Unnumbered front-matter heading (Document Control, Table of Contents, Attribution)
            active_prefix = ""
            subsection_no = 0
            subsubsection_no = 0


def _renumber_document_figures(doc: docx.Document) -> None:
    """Re-numbers all `Figure N: ...` captions strictly sequentially (`Figure 1:` .. `Figure N:`)
    across any Word document so optional sections never cause duplicate or skipped figure numbers."""
    fig_no = 0
    for paragraph in doc.paragraphs:
        m = _FIGURE_CAPTION_RE.match(paragraph.text)
        if m:
            fig_no += 1
            body = m.group(1).strip()
            _set_paragraph_text(paragraph, f"Figure {fig_no}: {body}")


def finalize_standard_document(
    doc: docx.Document,
    *,
    number_all_h2: bool = True,
    smart_pagination: bool = True,
    compact_pagination: bool = False,
    static_toc_entries: bool = False,
) -> None:
    """Single shared post-processing pipeline applied before saving ANY generated `.docx`:
    1. Sequential Heading 1 / Heading 2 / Heading 3 & Appendix renumbering.
    2. Sequential `Figure 1..N:` caption renumbering.
    3. Content-aware smart pagination (keeps compact sibling `X.X` sections together;
       page-breaks large/spilling `X.X` & `X.Y.Z` subsections; prevents orphaned headings).
    4. Live TOC fallback population (replaces raw 'Update Field' placeholder with the real
       renumbered outline while keeping Word's `w:updateFields` auto-refresh intact).
    """
    _renumber_document_headings(doc, number_all_h2=number_all_h2)
    _renumber_document_figures(doc)
    if smart_pagination:
        _apply_smart_subsection_pagination(doc, compact=compact_pagination)
    _populate_toc_fallback(doc, static_entries=static_toc_entries)


def lint_standard_docx(
    docx_path: str,
    *,
    require_numbered_h2: bool = True,
) -> List[str]:
    """Universal post-generation quality gate for ANY standard `.docx` produced by process_toolkit.

    Checks:
    1. Strictly sequential `Figure 1..N:` numbering (no duplicates or gaps).
    2. No raw `'Right-click and select Update Field'` TOC placeholder remaining.
    3. Strictly sequential `Heading 1` (`1.0..N.0`), `Heading 2` (`X.1..X.k`), and numbered
       `Heading 3` (`X.Y.1..X.Y.m`) hierarchy with zero duplicates.
    """
    doc = docx.Document(docx_path)
    issues: List[str] = []

    # 1. Sequential Figure numbering
    fig_nums: List[int] = []
    for p in doc.paragraphs:
        m = re.match(r"^\s*Figure\s+(\d+)\s*:", p.text.strip())
        if m:
            fig_nums.append(int(m.group(1)))
    if fig_nums:
        expected = list(range(1, len(fig_nums) + 1))
        if fig_nums != expected:
            issues.append(f"Non-sequential or duplicate Figure numbers: found {fig_nums}, expected {expected}")

    # 2. Populated TOC fallback
    if "Right-click and select 'Update Field'" in doc.element.body.xml:
        issues.append("Unpopulated Table of Contents placeholder ('Right-click and select Update Field') found.")

    # 3. Sequential Heading 1 / Heading 2 / Heading 3 hierarchy (including Appendix A/B...)
    expected_h1 = 0
    expected_app = 0
    active_prefix = ""
    expected_h2 = 0
    expected_h3 = 0
    seen_heading_nums: Dict[str, str] = {}
    for p in doc.paragraphs:
        st = (p.style.name if p.style else "") or ""
        txt = p.text.strip()
        if not txt or st not in ("Heading 1", "Heading 2", "Heading 3"):
            continue
        if st == "Heading 1":
            m1 = re.match(r"^(\d+)\.0\s+", txt)
            m_app = re.match(r"^Appendix\s+([A-Za-z]):\s*", txt, re.IGNORECASE)
            if m1:
                expected_h1 += 1
                active_prefix = str(expected_h1)
                expected_h2 = 0
                expected_h3 = 0
                num_str = f"{m1.group(1)}.0"
                if int(m1.group(1)) != expected_h1:
                    issues.append(f"Out-of-sync Heading 1 '{txt}' (expected {expected_h1}.0).")
                if num_str in seen_heading_nums:
                    issues.append(f"Duplicate heading number {num_str}: '{seen_heading_nums[num_str]}' and '{txt}'.")
                seen_heading_nums[num_str] = txt
            elif m_app:
                exp_letter = chr(ord("A") + expected_app)
                expected_app += 1
                active_prefix = exp_letter
                expected_h2 = 0
                expected_h3 = 0
                if m_app.group(1).upper() != exp_letter:
                    issues.append(f"Out-of-sync Appendix heading '{txt}' (expected Appendix {exp_letter}:).")
            else:
                active_prefix = ""
                expected_h2 = 0
                expected_h3 = 0
        elif st == "Heading 2" and active_prefix:
            expected_h2 += 1
            expected_h3 = 0
            m2 = re.match(r"^(\d+|[A-Za-z])\.(\d+)\s+", txt)
            exp_prefix = f"{active_prefix}.{expected_h2}"
            if m2:
                found_prefix = f"{m2.group(1)}.{m2.group(2)}"
                if found_prefix != exp_prefix:
                    issues.append(f"Out-of-sync Heading 2 '{txt}' (expected {exp_prefix}).")
                if found_prefix in seen_heading_nums:
                    issues.append(f"Duplicate heading number {found_prefix}: '{seen_heading_nums[found_prefix]}' and '{txt}'.")
                seen_heading_nums[found_prefix] = txt
            elif require_numbered_h2:
                issues.append(f"Unnumbered Heading 2 '{txt}' (expected {exp_prefix}).")
        elif st == "Heading 3" and active_prefix and expected_h2 > 0:
            m3 = re.match(r"^(\d+|[A-Za-z])\.(\d+)\.(\d+)\s+", txt)
            if m3:
                expected_h3 += 1
                exp_prefix = f"{active_prefix}.{expected_h2}.{expected_h3}"
                if f"{m3.group(1)}.{m3.group(2)}.{m3.group(3)}" != exp_prefix:
                    issues.append(f"Out-of-sync Heading 3 '{txt}' (expected {exp_prefix}).")

    return issues
