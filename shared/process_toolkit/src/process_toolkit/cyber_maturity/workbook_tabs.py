"""Reference and results tabs of the C2M2 and NIST CSF 2.0 workbooks, and the FinOps and ITSM workbook
style applied to every tab. The importer skips the tabs named in READ_ONLY_TABS."""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .spec import ASSESSMENT_EFFORT_TIERS, CYBER_DIMENSION_ANCHORS, CYBER_DIMENSION_DEFINITIONS, CYBER_DIMENSIONS, CyberFrameworkSpec

logger = logging.getLogger("ProcessArchitect.CyberMaturityWorkbookTabs")

SCORECARD_TAB = "Executive Scorecard"
METHODOLOGY_TAB = "Methodology & Rubric"
RUBRIC_TAB = "5-Dimension Rubric & Model"
INSTRUCTIONS_TAB = "Instructions & Guide"
ANALYTICS_TAB = "Visual Analytics & Results"
READ_ONLY_TABS = (SCORECARD_TAB, METHODOLOGY_TAB, RUBRIC_TAB, INSTRUCTIONS_TAB, ANALYTICS_TAB)

COVER_TAB = "Cover & Guide"
NAVY, HEADER_BLUE, SLATE, INPUT_YELLOW = "0F172A", "1E3A8A", "1E293B", "FEFDE8"
# (tab color, header color) where a tab does not use the navy and blue defaults
_TAB_COLORS = {
    "Weights & Practices": ("1D4ED8", HEADER_BLUE),
    "5-Dimension Diagnostics": ("0369A1", HEADER_BLUE),
    "Stakeholder Interviews": ("0F766E", "0F766E"),
    METHODOLOGY_TAB: ("334155", HEADER_BLUE),
    RUBRIC_TAB: ("334155", HEADER_BLUE),
    INSTRUCTIONS_TAB: ("475569", HEADER_BLUE),
}
_NAVY = PatternFill("solid", fgColor=NAVY)
_LIGHT = PatternFill("solid", fgColor="F1F5F9")
_SIDE = Side(style="thin", color="CBD5E1")
_BORDER = Border(left=_SIDE, right=_SIDE, top=_SIDE, bottom=_SIDE)
_IMAGE_BOX = (900, 480)  # px
_ROW_PX = 20


def _banner(ws: Any, columns: int, title: str, notice: str, color: str = NAVY) -> None:
    """The title and notice rows at the top of a tab."""
    last = get_column_letter(columns)
    width = sum(ws.column_dimensions[get_column_letter(c)].width for c in range(1, columns + 1))
    for row, text, font, height in (
        (1, title, Font(name="Arial", size=13, bold=True, color="FFFFFF"), 28),
        (2, notice, Font(name="Arial", size=8, italic=True, color="CBD5E1"), 18 if len(notice) < width * 1.1 else 30),
    ):
        for merged in [m for m in ws.merged_cells.ranges if m.min_row == row]:
            ws.unmerge_cells(str(merged))
        ws.merge_cells(f"A{row}:{last}{row}")
        cell = ws.cell(row=row, column=1, value=text)
        cell.font, cell.fill = font, PatternFill("solid", fgColor=color)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.row_dimensions[row].height = height


def _style_cover(ws: Any, spec: CyberFrameworkSpec) -> None:
    _banner(ws, 2, str(ws["A1"].value).upper(), f"{spec.framework_version} | {spec.standard_reference}")
    ws["A1"].font = Font(name="Arial", size=15, bold=True, color="FFFFFF")
    ws.row_dimensions[1].height, ws.row_dimensions[2].height = 36, 20
    row = 4
    while ws.cell(row=row, column=1).value:
        label, value = ws.cell(row=row, column=1), ws.cell(row=row, column=2)
        entry = value.fill.fill_type is not None  # a cell to fill in
        label.font = Font(name="Arial", size=10, bold=True, color=NAVY)
        label.fill = PatternFill("solid", fgColor="E2E8F0")
        value.font = Font(name="Arial", size=10, bold=entry, color=HEADER_BLUE if entry else SLATE)
        if entry:
            value.fill = PatternFill("solid", fgColor=INPUT_YELLOW)
        label.alignment = value.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        ws.row_dimensions[row].height = 28 if len(str(value.value or "")) < 95 else 36
        row += 1
    notice = ws.cell(row=row + 1, column=1, value=spec.trademark_notice_full)
    ws.merge_cells(start_row=row + 1, end_row=row + 1, start_column=1, end_column=2)
    notice.font = Font(name="Arial", size=8, italic=True, color="475569")
    notice.fill = PatternFill("solid", fgColor="F8FAFC")
    notice.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.row_dimensions[row + 1].height = 52


def apply_house_style(wb: Any, spec: CyberFrameworkSpec) -> None:
    """Gives every tab the FinOps and ITSM look. Tab names and cell positions stay as they are,
    because the importer finds its data by them."""
    questionnaires = {str(tab["title"])[:31]: str(tab.get("tab_color") or NAVY).lstrip("#") for tab in spec.questionnaire_tabs}
    for ws in wb.worksheets:
        questionnaire = questionnaires.get(ws.title)
        tab_color, header_color = (questionnaire, SLATE) if questionnaire else _TAB_COLORS.get(ws.title, (NAVY, HEADER_BLUE))
        ws.sheet_properties.tabColor = tab_color
        if ws.title == COVER_TAB:
            _style_cover(ws, spec)
        if ws.title in (COVER_TAB, RUBRIC_TAB, INSTRUCTIONS_TAB, ANALYTICS_TAB):
            continue  # the last three are written in this style
        header_row = 4 if ws.title == SCORECARD_TAB else 3
        headers = [c for c in ws[header_row] if c.value is not None]
        shown = [c for c in headers if not ws.column_dimensions[c.column_letter].hidden]
        for c in headers:
            c.font = Font(name="Arial", size=10 if questionnaire else 9, bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor=header_color)
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            c.border = _BORDER
        ws.row_dimensions[header_row].height = 28
        for row in ws.iter_rows(min_row=header_row + 1, max_col=headers[-1].column):
            for c in row:
                if isinstance(c.value, (int, float)) or str(c.value or "").startswith("="):
                    c.alignment = Alignment(horizontal="center", vertical=c.alignment.vertical or "center", wrap_text=c.alignment.wrap_text)
        _banner(ws, max(c.column for c in shown), str(ws["A1"].value).upper(), str(ws["A2"].value or spec.trademark_notice_short), questionnaire or NAVY)
        # The banner spans every column, so only rows are frozen.
        ws.freeze_panes = f"A{header_row + 1}"


def _new_tab(wb: Any, spec: CyberFrameworkSpec, title: str, heading: str, columns: int) -> Any:
    ws = wb.create_sheet(title)
    _banner(ws, columns, heading, spec.trademark_notice_short)
    return ws


def _table(ws: Any, spec: CyberFrameworkSpec, row: int, headers: Sequence[str], rows: Sequence[Sequence[Any]], height: Optional[int] = None) -> int:
    """Writes a bordered table and returns the next free row."""
    for ci, header in enumerate(headers, start=1):
        c = ws.cell(row=row, column=ci, value=header)
        c.font = Font(name="Arial", size=9, bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=HEADER_BLUE)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = _BORDER
    for rn, values in enumerate(rows, start=row + 1):
        if height:
            ws.row_dimensions[rn].height = height
        for ci, value in enumerate(values, start=1):
            c = ws.cell(row=rn, column=ci, value=value)
            c.font = Font(name="Arial", size=9, bold=ci == 1)
            c.alignment = Alignment(vertical="center", wrap_text=True)
            c.border = _BORDER
    return row + len(rows) + 1


def _section(ws: Any, row: int, text: str) -> int:
    ws.cell(row=row, column=1, value=text).font = Font(name="Arial", size=11, bold=True, color="0F172A")
    return row + 1


def write_rubric_tab(wb: Any, spec: CyberFrameworkSpec) -> None:
    """What each 0-4 dimension score means, the evidence behind each level, and the list of rated items."""
    ws = _new_tab(wb, spec, RUBRIC_TAB, f"5-DIMENSION RUBRIC, EVIDENCE ANCHORS & {len(spec.practices)} {spec.item_label_plural.upper()}", 7)
    for ci, width in enumerate((30, 44, 38, 34, 34, 34, 34), start=1):
        ws.column_dimensions[get_column_letter(ci)].width = width
    row = _section(ws, 4, "What each dimension score means (0-4)")
    row = _table(ws, spec, row, ("Dimension", "Purpose", "0 - Absent", "1 - Initial", "2 - Defined", "3 - Managed", "4 - Optimizing"),
                 [(name, CYBER_DIMENSION_DEFINITIONS[key], *CYBER_DIMENSION_ANCHORS[key]) for key, name in CYBER_DIMENSIONS], 52)
    row = _section(ws, row + 1, f"Evidence to look for at each level ({spec.scale_label})")
    levels = []
    for level in spec.maturity_levels:
        seen = spec.observable_evidence.get(level) or {}
        levels.append((level, seen.get("summary", ""), *(list(seen.get("observable_criteria") or ()) + [""] * 5)[:5]))
    row = _table(ws, spec, row, ("Level", "Summary", *(f"Evidence {n}" for n in range(1, 6))), levels, 52)
    row = _section(ws, row + 1, f"{spec.item_label_plural} rated in this model")
    _table(ws, spec, row, ("ID", spec.item_label_singular, spec.group_label_singular, "Default Weight (%)", "Illustrative Benchmark"),
           [(p.id, p.name, spec.domain_display_names.get(p.domain_key, p.domain_key), p.default_weight, p.industry_benchmark) for p in spec.practices])


def write_instructions_tab(wb: Any, spec: CyberFrameworkSpec) -> None:
    ws = _new_tab(wb, spec, INSTRUCTIONS_TAB, f"HOW TO COMPLETE THE {spec.short_name.upper()} WORKBOOK", 3)
    for ci, width in enumerate((14, 40, 110), start=1):
        ws.column_dimensions[get_column_letter(ci)].width = width
    groups, item = spec.group_label_plural.lower(), spec.item_text
    steps: List[Tuple[str, str]] = [
        ("Cover & Guide", "Enter the organization, scope, assessor and assessment date."),
        ("Questionnaire tabs", f"Fill the yellow Response cells for the {groups} in scope. Choose from the list where there is one. Graded Level works itself out."),
        ("Weights & Practices", f"Enter a score ({spec.scale_range_hint}) where you rate a {item} directly, and change any weight. Weights are normalized to 100% across what was assessed."),
        ("5-Dimension Diagnostics", f"Score each area 0-4 on the five dimensions. '{RUBRIC_TAB}' says what each score means."),
    ]
    if spec.sub_practices:
        steps.append((spec.self_evaluation_title, f"Optional. Answer the {len(spec.sub_practices)} individual {spec.sub_practice_label_plural.lower()}. These answers replace the {item}'s own score."))
    steps += [
        ("Security KPIs & Risks", "Enter the observed value of each security metric. KPIs are compared with capability; they do not change the maturity score."),
        ("Findings, Recommendations, Roadmap, Stakeholder Interviews", "Add one row per record. Leave the ID empty on a new row."),
        ("Not applicable or unknown", "Leave the cell empty, or choose N/A where offered. Nothing is guessed, and unanswered areas are left out of the score."),
        ("Import", "Save the workbook and import it. The report and deck are generated from the imported data."),
        ("How long it takes", "  |  ".join(f"{t['tier']} ({t['duration']}): {t['scope_and_confidence']}" for t in ASSESSMENT_EFFORT_TIERS)),
        ("Framework notice", spec.trademark_notice_full),
    ]
    _table(ws, spec, 4, ("Step", "Where", "What to do"), [(n, where, what) for n, (where, what) in enumerate(steps, start=1)], 44)


def score_chart(spec: CyberFrameworkSpec, ws_scorecard: Any, first_row: int, last_row: int, width: float = 20) -> BarChart:
    """Current and target score per domain or function, read live from the scorecard."""
    chart = BarChart()
    chart.type, chart.style = "bar", 10
    chart.title = f"{spec.short_name} {spec.group_label_singular} Maturity: Current vs. Target"
    for column in (4, 6):
        chart.add_data(Reference(ws_scorecard, min_col=column, min_row=first_row - 1, max_row=last_row), titles_from_data=True)
    chart.set_categories(Reference(ws_scorecard, min_col=2, min_row=first_row, max_row=last_row))
    chart.x_axis.scaling.orientation = "maxMin"  # first row at the top, as in the table
    chart.y_axis.scaling.min, chart.y_axis.scaling.max = spec.score_min if spec.score_min < 1 else 0, spec.score_max
    # Without this, Excel hides the axes of charts written by openpyxl 3.1.
    chart.x_axis.delete = chart.y_axis.delete = False
    chart.legend.position = "b"
    chart.width, chart.height = width, max(9, (last_row - first_row + 1) * 1.15)
    return chart


def level_formula(spec: CyberFrameworkSpec, score_ref: str, empty_label: str = '""') -> str:
    """Excel IF formula mapping a numeric score cell to its framework maturity level."""
    level, previous = empty_label, None
    steps = [spec.score_min + n * 0.01 for n in range(int(round((spec.score_max - spec.score_min) * 100)) + 1)]
    for score in steps:
        name = spec.score_to_level_fn(round(score, 2))
        if name != previous:
            level = f'"{name}"' if previous is None else f'IF({score_ref}>={round(score, 2)},"{name}",{level})'
            previous = name
    return f"=IF(ISNUMBER({score_ref}),{level},{empty_label})"


def write_analytics_tab(wb: Any, spec: CyberFrameworkSpec, data: Dict[str, Any], *, blank_template: bool,
                        scorecard_rows: Tuple[int, int, int], dimension_rows: Tuple[int, int]) -> None:
    """Headline figures and native charts that follow the scorecard, then the report's charts as pictures."""
    ws = _new_tab(wb, spec, ANALYTICS_TAB, f"{spec.short_name.upper()} RESULTS & VISUAL ANALYTICS", 12)
    for ci in range(1, 13):
        ws.column_dimensions[get_column_letter(ci)].width = 13
    first, last, total = scorecard_rows
    sheet = f"'{SCORECARD_TAB}'!"
    cards = (
        ("OVERALL LEVEL", level_formula(spec, f"{sheet}D{total}", '"Not assessed"')),
        (f"WEIGHTED SCORE ({spec.scale_range_hint})", f'=IF(ISNUMBER({sheet}D{total}),TEXT({sheet}D{total},"0.00"),"Not assessed")'),
        (f"{spec.group_label_plural.upper()} ASSESSED", f'=COUNT({sheet}D{first}:D{last})&" of {last - first + 1}"'),
        ("WEIGHT TOTAL", f'=TEXT({sheet}C{total},"0.0")&"%"'),
    )
    for n, (label, formula) in enumerate(cards):
        left, right = get_column_letter(1 + n * 3), get_column_letter(3 + n * 3)
        for row, value, font in ((4, label, Font(name="Arial", size=9, bold=True, color="475569")), (5, formula, Font(name="Arial", size=14, bold=True, color=HEADER_BLUE))):
            ws.merge_cells(f"{left}{row}:{right}{row}")
            ws[f"{left}{row}"] = value
            ws[f"{left}{row}"].font = font
            ws[f"{left}{row}"].alignment = Alignment(horizontal="center", vertical="center")
            for ci in range(1 + n * 3, 4 + n * 3):
                ws.cell(row=row, column=ci).fill, ws.cell(row=row, column=ci).border = _LIGHT, _BORDER
    ws.row_dimensions[4].height, ws.row_dimensions[5].height = 20, 28

    row = 7
    charts = [score_chart(spec, wb[SCORECARD_TAB], first, last, 24)]
    dim_first, dim_last = dimension_rows
    if dim_last - dim_first < 24:  # more columns than this cannot be read
        dims = BarChart()
        dims.type, dims.style, dims.title = "col", 10, "5-Dimension Scores: Current vs. Target (0-20)"
        for column in (8, 10):
            dims.add_data(Reference(wb["5-Dimension Diagnostics"], min_col=column, min_row=3, max_row=dim_last), titles_from_data=True)
        dims.set_categories(Reference(wb["5-Dimension Diagnostics"], min_col=1, min_row=dim_first, max_row=dim_last))
        dims.y_axis.scaling.min, dims.y_axis.scaling.max = 0, 20
        dims.x_axis.delete = dims.y_axis.delete = False
        dims.legend.position = "b"
        dims.width, dims.height = 24, 11
        charts.append(dims)
    for chart in charts:
        ws.add_chart(chart, f"A{row}")
        row += int(chart.height * 37.8 / _ROW_PX) + 3
    if blank_template:
        return

    from openpyxl.drawing.image import Image

    from .charts import generate_chart_bundle

    try:
        bundle = generate_chart_bundle(spec, data)
    except Exception as e:  # the workbook is still complete without the pictures
        logger.warning("Workbook charts were not embedded: %s", e)
        return
    pages = bundle.get("dashboard_wide") or []
    pictures = [("Maturity Overview vs. Illustrative Benchmark", bundle.get("executive_overview"))]
    pictures += [(f"Maturity Dashboard ({n} of {len(pages)})" if len(pages) > 1 else "Maturity Dashboard", page) for n, page in enumerate(pages, start=1)]
    pictures += [
        (f"{spec.item_label_singular} Maturity Heatmap", bundle.get("practice_heatmap")),
        ("Scoring & Weighting Model", bundle.get("weighting_model")),
        ("Value by Recommendation (Gross, Unvalidated)", bundle.get("benefits_by_recommendation")),
        ("5-Dimension Radar", bundle.get("dimension_radar")),
        ("Risk Reduction vs. Implementation Effort", bundle.get("roi_matrix")),
    ]
    ws.cell(row=row, column=1, value="The pictures below were drawn when this workbook was exported. They do not change with edits.").font = Font(name="Arial", size=9, italic=True, color="64748B")
    row += 2
    for title, path in pictures:
        if not path or not os.path.isfile(path):
            continue
        _section(ws, row, title)
        image = Image(path)
        scale = min(_IMAGE_BOX[0] / image.width, _IMAGE_BOX[1] / image.height)
        image.width, image.height = int(image.width * scale), int(image.height * scale)
        ws.add_image(image, f"A{row + 1}")
        row += image.height // _ROW_PX + 4
