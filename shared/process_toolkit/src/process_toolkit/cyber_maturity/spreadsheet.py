"""Bidirectional Multi-Tab Excel Questionnaire & Executive Scorecard Engine for
Cybersecurity Maturity Assessments (C2M2 v2.1 & NIST CSF 2.0).

Exports and imports a rich Excel workbook (.xlsx) with:
- Cover & Instructions (with framework attribution & non-endorsement disclaimer)
- Executive Scorecard (live Excel weighted formulas + native current-vs-target chart)
- Weighting & Profiles (editable percentage weights normalized to 100%)
- Overview & Scope tab + grouped Domain/Function questionnaire tabs (dropdowns, conditional formatting, formulas)
- 5-Dimension Diagnostics tab (current and target, 0-4 per dimension -> derived framework score)
- Operational Security KPIs & Fragile Heroics / Paper Compliance tab
- Findings, Recommendations, Roadmap and Stakeholder Interviews tabs
- Methodology & Rubric and 5-Dimension Rubric & Model reference tabs, plus Instructions & Guide in a blank template
- Visual Analytics & Results (headline figures, native charts and, once populated, the report's charts)

Values shown on more than one tab carry the exported value in a hidden column, so the import can
tell which copy was edited.
"""

from __future__ import annotations

import copy
import logging
import math
import os
import re
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.properties import PageSetupProperties

from process_toolkit import paths

from process_toolkit.assessment.guards import is_other_organization, merged_value, other_organization_in_workbook, set_other_assessment_aside
from .json_store import load_master_json, load_template, persist_final_json, validate_json
from .areas import find_domain, find_item, former_item
from .parsing import kpi_range_issue, parse_kpi_value
from .practice_evaluation import (
    PERFORMED,
    RESPONSE_OPTIONS,
    captured_responses,
    normalize_response,
    overridden_scores,
    response_issues,
    set_response,
)
from .spec import (
    ASSESSMENT_EFFORT_TIERS,
    CYBER_DIMENSION_DEFINITIONS,
    CYBER_DIMENSION_KEYS,
    CYBER_DIMENSIONS,
    CYBER_OPERATIONAL_KPI_BENCHMARKS,
    CYBER_TARGET_GROUPS,
    DEFAULT_SCORING_METHODOLOGY,
    EVIDENCE_QUALITY_LEVELS,
    CyberFrameworkSpec,
)
from .validation import (
    compute_assessment_confidence,
    correlate_capability_vs_performance,
    evaluate_operational_kpis,
    has_captured_value,
    parse_numeric_kpi,
    resolve_assumptions_and_limitations,
    resolve_benchmark_metadata,
    validate_critical_data,
)
from .workbook_tabs import (
    METHODOLOGY_TAB,
    READ_ONLY_TABS,
    SCORECARD_TAB,
    apply_house_style,
    level_formula,
    score_chart,
    write_analytics_tab,
    write_instructions_tab,
    write_rubric_tab,
)
from .weights import canonical_practice_lookup, compute_weighted_average, resolve_weights

logger = logging.getLogger("ProcessArchitect.CyberMaturitySpreadsheet")


_FINDINGS_TAB = "Findings"
_RECS_TAB = "Recommendations"
_ROADMAP_TAB = "Roadmap"
_INTERVIEWS_TAB = "Stakeholder Interviews"
_EXPORTED = "Exported Value"
_BASIS = "Rating Basis"
_INHERITED = "Inherited (provisional)"
_ROADMAP_PHASES = (
    ("phase_1_quick_wins", "Phase 1 - Quick Wins (0-90 days)"),
    ("phase_2_foundations", "Phase 2 - Foundations (3-6 months)"),
    ("phase_3_scale_and_culture", "Phase 3 - Scale & Culture (6-12 months)"),
)
_DIM_COLUMN_LABELS = {
    "governance": "Policy & Gov", "process": "Process", "people": "Workforce", "automation": "Automation", "metrics": "Verification",
}
# The Assessor and Assessment Date can only be entered on the cover; the rest repeat the Overview tab.
_COVER_FIELDS = {
    "Organization": "document_metadata.organization_name",
    "Assessment Scope": "document_metadata.scope",
    "Assessor": "document_metadata.assessor",
    "Assessment Date": "document_metadata.assessment_date",
}


def _record_tabs(spec: CyberFrameworkSpec) -> Tuple[Tuple[str, str, str, Tuple[Tuple[str, str, int], ...]], ...]:
    """(tab title, data key, ID prefix, ((header, field, width), ...)) for each list of records."""
    group, item = spec.group_label_singular, spec.item_label_singular
    return (
        (_FINDINGS_TAB, "observations_and_findings", "FIND", (
            ("ID", "id", 12), (group, "domain", 32), ("Severity", "severity", 12), ("Title", "title", 40),
            ("Description", "description", 60), ("Business Impact", "business_impact", 40),
        )),
        (_RECS_TAB, "actionable_recommendations", "REC", (
            ("ID", "id", 12), ("Priority", "priority", 10), (group, "domain", 32), (item, spec.item_name_field, 18),
            ("Finding ID", "finding_id", 12), ("Title", "title", 44), ("Effort", "effort", 12), ("Horizon", "horizon", 14),
            ("Benefit Low (USD)", "benefit_low_usd", 16), ("Benefit Expected (USD)", "benefit_expected_usd", 16),
            ("Benefit High (USD)", "benefit_high_usd", 16), ("Owner", "owner", 22), ("Success Measure", "success_measure", 40),
        )),
        (_INTERVIEWS_TAB, "stakeholder_interviews", "SI", (
            ("ID", "id", 12), ("Role", "role", 32), ("Cohort", "cohort", 20), ("Topic", "topic", 28),
            ("Key Insights", "key_insights", 64), ("Self Rating", "self_rating", 16), ("Notes", "notes", 40),
        )),
    )


def get_nested_val(data: Dict[str, Any], dotted_path: str) -> Any:
    cur: Any = data
    for part in dotted_path.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def set_nested_val(data: Dict[str, Any], dotted_path: str, value: Any) -> None:
    parts = dotted_path.split(".")
    cur = data
    for p in parts[:-1]:
        nxt = cur.get(p)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[p] = nxt
        cur = nxt
    cur[parts[-1]] = merged_value(cur.get(parts[-1]), value)


def extract_clean_number(val: Any) -> Optional[float]:
    return parse_numeric_kpi(val)


def build_item_maps(spec: CyberFrameworkSpec) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, str]]:
    id_to_item: Dict[str, Dict[str, Any]] = {}
    id_to_target: Dict[str, str] = {}
    for tab in spec.questionnaire_tabs:
        for item in tab.get("items") or []:
            iid = str(item.get("id") or "").strip()
            if iid:
                id_to_item[iid] = item
                if item.get("target_field"):
                    id_to_target[iid] = str(item["target_field"])
    return id_to_item, id_to_target


def eval_choice_maturity_level(spec: CyberFrameworkSpec, item: Dict[str, Any], answer: str) -> Optional[str]:
    """Maps a dropdown answer string to a canonical maturity level in `spec.maturity_levels`."""
    choices = item.get("choices") or []
    ans = str(answer or "").strip()
    if not ans or ans.lower() in ("n/a", "not applicable", "not assessed", "unknown"):
        return None
    low = ans.lower()
    # Direct level name match (e.g. "MIL2", "Tier 3")
    for lvl in spec.maturity_levels:
        if lvl.lower() == low or low.startswith(lvl.lower() + " "):
            return lvl
    # Choice list match (ordered lowest -> highest matching spec.maturity_levels)
    scored_choices = [c for c in choices if str(c).strip().lower() not in ("n/a", "not applicable")]
    for idx, ch in enumerate(scored_choices):
        if str(ch).strip().lower() == low:
            if idx < len(spec.maturity_levels):
                return spec.maturity_levels[idx]
            return spec.maturity_levels[-1]
    return None


def eval_numeric_maturity_level(spec: CyberFrameworkSpec, item: Dict[str, Any], num: Optional[float]) -> Optional[str]:
    if num is None or not math.isfinite(num):
        return None
    thresholds = item.get("numeric_thresholds")
    if not isinstance(thresholds, (list, tuple)) or len(thresholds) < 3:
        return None
    higher = bool(item.get("higher_is_better", True))
    levels = spec.maturity_levels  # length 4 for C2M2 (MIL0..MIL3) and NIST CSF (Tier 1..Tier 4)
    if higher:
        t1, t2, t3 = float(thresholds[0]), float(thresholds[1]), float(thresholds[2])
        if num >= t3:
            return levels[-1]
        if num >= t2:
            return levels[min(2, len(levels) - 1)]
        if num >= t1:
            return levels[min(1, len(levels) - 1)]
        return levels[0]
    else:
        t3, t2, t1 = float(thresholds[0]), float(thresholds[1]), float(thresholds[2])
        if num <= t3:
            return levels[-1]
        if num <= t2:
            return levels[min(2, len(levels) - 1)]
        if num <= t1:
            return levels[min(1, len(levels) - 1)]
        return levels[0]


def _excel_choice_formula(spec: CyberFrameworkSpec, choices: List[str], col: str = "F") -> str:
    c = f"{col}{{row}}"
    scored = [ch for ch in choices if str(ch).strip().lower() not in ("n/a", "not applicable")]
    has_na = any(str(ch).strip().lower() in ("n/a", "not applicable") for ch in choices)
    levels = spec.maturity_levels
    expr = '""'
    for idx in range(min(len(scored), len(levels)) - 1, -1, -1):
        ch = str(scored[idx]).replace('"', '""')
        lvl = levels[idx]
        expr = f'IF({c}="{ch}","{lvl}",{expr})'
    if has_na:
        expr = f'IF({c}="N/A","N/A",{expr})'
    return f'=IF({c}="","",{expr})'


def _excel_numeric_formula(spec: CyberFrameworkSpec, item: Dict[str, Any], col: str = "F") -> str:
    thresholds = item.get("numeric_thresholds")
    if not isinstance(thresholds, (list, tuple)) or len(thresholds) < 3:
        return '=""'
    c = f"{col}{{row}}"
    clean = f'IFERROR(VALUE(SUBSTITUTE(SUBSTITUTE(TRIM({c}),"%","")," hrs","")),"")'
    higher = bool(item.get("higher_is_better", True))
    lv = spec.maturity_levels
    if higher:
        t1, t2, t3 = thresholds[0], thresholds[1], thresholds[2]
        return f'=IF(OR({c}="",NOT(ISNUMBER({clean}))),"",IF({clean}>={t3},"{lv[3]}",IF({clean}>={t2},"{lv[2]}",IF({clean}>={t1},"{lv[1]}","{lv[0]}"))))'
    t3, t2, t1 = thresholds[0], thresholds[1], thresholds[2]
    return f'=IF(OR({c}="",NOT(ISNUMBER({clean}))),"",IF({clean}<={t3},"{lv[3]}",IF({clean}<={t2},"{lv[2]}",IF({clean}<={t1},"{lv[1]}","{lv[0]}"))))'


def _apply_conditional_formatting(spec: CyberFrameworkSpec, ws: Any, cell_range: str) -> None:
    lvl_colors = [
        ("FEE2E2", "991B1B"),  # lowest (MIL0 / Tier 1)
        ("FFEDD5", "9A3412"),  # 2nd (MIL1 / Tier 2)
        ("DBEAFE", "1E40AF"),  # 3rd (MIL2 / Tier 3)
        ("DCFCE7", "166534"),  # highest (MIL3 / Tier 4)
    ]
    rules = [(lvl, lvl_colors[min(i, len(lvl_colors) - 1)][0], lvl_colors[min(i, len(lvl_colors) - 1)][1])
             for i, lvl in enumerate(spec.maturity_levels)]
    rules.extend([
        ("Leading", "DCFCE7", "166534"),
        ("On Target", "DBEAFE", "1E40AF"),
        ("Below Target", "FFEDD5", "9A3412"),
        ("Critical Gap", "FEE2E2", "991B1B"),
        ("N/A", "F1F5F9", "64748B"),
    ])
    for label, bg, fg in rules:
        ws.conditional_formatting.add(
            cell_range,
            CellIsRule(
                operator="equal",
                formula=[f'"{label}"'],
                fill=PatternFill(start_color=bg, end_color=bg, fill_type="solid"),
                font=Font(name="Arial", size=9, bold=True, color=fg),
            ),
        )


def _style_header(cell: Any, bg_hex: str) -> None:
    cell.fill = PatternFill(start_color=bg_hex.lstrip("#"), end_color=bg_hex.lstrip("#"), fill_type="solid")
    cell.font = Font(name="Arial", size=10, bold=True, color="FFFFFF")
    cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)


def _thin_border() -> Border:
    s = Side(style="thin", color="CBD5E1")
    return Border(left=s, right=s, top=s, bottom=s)


def _captured_kpi(spec: CyberFrameworkSpec, data: Dict[str, Any], field: str) -> Any:
    value = (data.get("operational_kpis") or {}).get(field)
    if not has_captured_value(value):
        d_key, _ = spec.kpi_domain_map.get(field, ("", ""))
        value = get_nested_val(data, f"{spec.domains_key}.{d_key}.{field}") if d_key else None
    return value if has_captured_value(value) else ""


_SUGGESTED = {"Severity": "Critical,High,Medium,Low", "Priority": "P1,P2,P3", "Effort": "Low,Medium,High"}


def _limit_numbers(ws: Any, ranges: List[str], low: float, high: float, expected: str) -> None:
    """Has Excel refuse a number outside the range, instead of the import reporting it later."""
    rule = DataValidation(type="decimal", operator="between", formula1=f"{low:g}", formula2=f"{high:g}", allow_blank=True, showErrorMessage=True)
    rule.errorTitle, rule.error = "Out of range", f"Enter {expected}, or leave the cell empty."
    ws.add_data_validation(rule)
    for cells in ranges:
        rule.add(cells)


def _write_record_tab(wb: Any, spec: CyberFrameworkSpec, title: str, headers: List[Tuple[str, int]], rows: List[Any]) -> Any:
    """A tab of records with empty input rows below them for additions."""
    ws = wb.create_sheet(title)
    ws.sheet_properties.tabColor = spec.accent_color_hex.lstrip("#")
    ws["A1"] = f"{spec.short_name} {title}"
    ws["A1"].font = Font(name="Arial", size=12, bold=True, color=spec.primary_color_hex.lstrip("#"))
    ws["A2"] = "Edit any yellow cell or add rows at the bottom. Leave the ID empty on a new row; an emptied cell keeps the saved value."
    ws["A2"].font = Font(name="Arial", size=8, italic=True, color="64748B")
    for ci, (header, width) in enumerate(headers, start=1):
        _style_header(ws.cell(row=3, column=ci, value=header), spec.primary_color_hex)
        ws.column_dimensions[get_column_letter(ci)].width = width
    for rn, values in enumerate([*rows, *([None] * len(headers) for _ in range(10))], start=4):
        for ci, val in enumerate(values, start=1):
            c = ws.cell(row=rn, column=ci, value=_cell_value(val))
            c.font = Font(name="Arial", size=9)
            c.border = _thin_border()
            c.alignment = Alignment(vertical="top", wrap_text=True)
            c.fill = PatternFill(start_color="FEFDE8", end_color="FEFDE8", fill_type="solid")
    ws.freeze_panes = "A4"
    return ws


def export_spreadsheet(
    spec: CyberFrameworkSpec,
    data: Optional[Dict[str, Any]] = None,
    output_path: Optional[str] = None,
    blank_template: bool = False,
) -> Dict[str, Any]:
    """Exports a bidirectional multi-tab Excel questionnaire & scorecard workbook (.xlsx)."""
    if blank_template:
        source_data = load_template(spec)
    else:
        source_data = data if isinstance(data, dict) else load_master_json(spec)
        validate_critical_data(spec, source_data, artifact_label=f"{spec.display_name} Excel workbook")

    resolved_out = output_path or paths.output_path(spec.xlsx_filename)
    os.makedirs(os.path.dirname(os.path.abspath(resolved_out)), exist_ok=True)

    wb = openpyxl.Workbook()
    border = _thin_border()
    hdr_bg = spec.primary_color_hex.lstrip("#")
    acc_bg = spec.accent_color_hex.lstrip("#")
    zebra = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    input_fill = PatternFill(start_color="FEFDE8", end_color="FEFDE8", fill_type="solid")

    # 1. Cover & Instructions
    ws_cov = wb.active
    ws_cov.title = "Cover & Guide"
    ws_cov.sheet_properties.tabColor = hdr_bg
    ws_cov.sheet_view.showGridLines = False
    ws_cov.column_dimensions["A"].width = 28
    ws_cov.column_dimensions["B"].width = 88

    ws_cov["A1"] = f"{spec.display_name} — Assessment Workbook"
    ws_cov["A1"].font = Font(name="Arial", size=16, bold=True, color=hdr_bg)
    ws_cov["A2"] = spec.trademark_notice_full
    ws_cov["A2"].font = Font(name="Arial", size=9, italic=True, color="475569")
    ws_cov.merge_cells("A1:B1")
    ws_cov.merge_cells("A2:B2")
    ws_cov["A2"].alignment = Alignment(wrap_text=True)
    ws_cov.row_dimensions[2].height = 42

    meta = source_data.get("document_metadata") or {}
    cover_rows = [
        ("Organization", meta.get("organization_name") or ("<Enter Organization>" if blank_template else "")),
        ("Framework Version", spec.framework_version),
        ("Standard Reference", spec.standard_reference),
        ("Maturity Scale", f"{spec.scale_label} ({' -> '.join(spec.maturity_levels)})"),
        ("Assessment Scope", meta.get("scope") or ""),
        ("Assessor", meta.get("assessor") or ""),
        ("Assessment Date", meta.get("assessment_date") or ""),
        ("Workbook Mode", "Blank Questionnaire Template" if blank_template else "Populated Assessment Workbook"),
        ("How to Complete", "Fill yellow Response cells across the questionnaire tabs and 5-Dimension tab. Save and re-import via import tool to synchronize JSON, Word report, and Executive Deck."),
    ]
    for r_idx, (k, v) in enumerate(cover_rows, start=4):
        c1, c2 = ws_cov.cell(row=r_idx, column=1, value=k), ws_cov.cell(row=r_idx, column=2, value=str(v))
        c1.font = Font(name="Arial", size=10, bold=True, color="0F172A")
        c2.font = Font(name="Arial", size=10, color="1E293B")
        c1.border = c2.border = border
        c2.alignment = Alignment(wrap_text=True)
        if k in _COVER_FIELDS:
            c2.fill = input_fill

    # 2. Executive Scorecard
    ws_sc = wb.create_sheet(SCORECARD_TAB)
    ws_sc.sheet_properties.tabColor = acc_bg
    ws_sc["A1"] = f"{spec.short_name} Executive Maturity Scorecard ({spec.scale_label})"
    ws_sc["A1"].font = Font(name="Arial", size=14, bold=True, color=hdr_bg)
    ws_sc["A2"] = spec.trademark_notice_short
    ws_sc["A2"].font = Font(name="Arial", size=8, italic=True, color="64748B")

    from .charts import resolve_profile
    profile = resolve_profile(spec, source_data) if not blank_template else {"domains": [], "weights": resolve_weights(spec, source_data)}
    weights = profile.get("weights") or resolve_weights(spec, source_data)
    dom_profile_map = {d["key"]: d for d in (profile.get("domains") or [])}

    sc_headers = [
        f"{spec.group_label_singular} Code",
        spec.group_label_singular,
        "Weight (%)",
        f"Current Score ({spec.scale_range_hint})",
        "Current Level",
        "Target Score",
        "Ref. Benchmark (Illustrative)",
        "Gap to Target",
        "Weighted Contribution",
    ]
    for ci, h in enumerate(sc_headers, start=1):
        _style_header(ws_sc.cell(row=4, column=ci, value=h), hdr_bg)

    first_dom_row = 5
    last_wt_row = 3 + len(spec.practices)
    wt_ref = "'Weights & Practices'"
    wt_dom = f"{wt_ref}!$B$4:$B${last_wt_row}"
    wt_w = f"{wt_ref}!$D$4:$D${last_wt_row}"
    wt_cur = f"{wt_ref}!$E$4:$E${last_wt_row}"
    wt_tgt = f"{wt_ref}!$F$4:$F${last_wt_row}"
    for idx, d in enumerate(spec.domains):
        row_n = first_dom_row + idx
        dp = dom_profile_map.get(d.key) or {}
        bmk_sc = dp.get("benchmark_score")
        if bmk_sc is None:
            ps = [p.industry_benchmark for p in spec.practices if p.domain_key == d.key]
            bmk_sc = round(sum(ps) / len(ps), 2) if ps else None

        cur_w_sum = f'SUMIFS({wt_w},{wt_dom},B{row_n},{wt_cur},">=-1")'
        tgt_w_sum = f'SUMIFS({wt_w},{wt_dom},B{row_n},{wt_tgt},">=-1")'
        vals = [
            d.code,
            d.display_name,
            f"=IF({cur_w_sum}>0,ROUND({cur_w_sum},2),ROUND(SUMIF({wt_dom},B{row_n},{wt_w}),2))",
            f'=IF({cur_w_sum}>0,ROUND(SUMPRODUCT(--({wt_dom}=B{row_n}),{wt_w},{wt_cur})/{cur_w_sum},2),"")',
            level_formula(spec, f"D{row_n}"),
            f'=IF({tgt_w_sum}>0,ROUND(SUMPRODUCT(--({wt_dom}=B{row_n}),{wt_w},{wt_tgt})/{tgt_w_sum},2),"")',
            bmk_sc,
            f'=IF(AND(ISNUMBER(D{row_n}),ISNUMBER(F{row_n})),ROUND(F{row_n}-D{row_n},2),"")',
            f'=IF(ISNUMBER(D{row_n}),ROUND(D{row_n}*(C{row_n}/100),3),"")',
        ]
        for ci, val in enumerate(vals, start=1):
            cell = ws_sc.cell(row=row_n, column=ci, value=_cell_value(val))
            cell.font = Font(name="Arial", size=9)
            cell.border = border
            if idx % 2 == 1:
                cell.fill = zebra

    last_dom_row = first_dom_row + len(spec.domains) - 1
    tot_row = last_dom_row + 1
    ws_sc.cell(row=tot_row, column=1, value="TOTAL").font = Font(name="Arial", size=10, bold=True)
    ws_sc.cell(row=tot_row, column=2, value="Weighted Composite").font = Font(name="Arial", size=10, bold=True)
    ws_sc.cell(row=tot_row, column=3, value=f"=SUM(C{first_dom_row}:C{last_dom_row})").font = Font(name="Arial", size=10, bold=True)
    # Use universal non-array SUM/SUMIF formula in col I & col D for Excel compatibility
    ws_sc.cell(
        row=tot_row,
        column=4,
        value=f'=IF(SUMIF(D{first_dom_row}:D{last_dom_row},">=-1",C{first_dom_row}:C{last_dom_row})>0,ROUND(SUM(I{first_dom_row}:I{last_dom_row})/(SUMIF(D{first_dom_row}:D{last_dom_row},">=-1",C{first_dom_row}:C{last_dom_row})/100),2),"")',
    ).font = Font(name="Arial", size=10, bold=True)
    ws_sc.cell(row=tot_row, column=5, value=level_formula(spec, f"D{tot_row}")).font = Font(name="Arial", size=10, bold=True)
    ws_sc.cell(
        row=tot_row,
        column=6,
        value=f'=IF(SUMIF(F{first_dom_row}:F{last_dom_row},">=-1",C{first_dom_row}:C{last_dom_row})>0,ROUND(SUMPRODUCT(C{first_dom_row}:C{last_dom_row},F{first_dom_row}:F{last_dom_row})/SUMIF(F{first_dom_row}:F{last_dom_row},">=-1",C{first_dom_row}:C{last_dom_row}),2),"")',
    ).font = Font(name="Arial", size=10, bold=True)
    ws_sc.cell(
        row=tot_row,
        column=8,
        value=f'=IF(AND(ISNUMBER(D{tot_row}),ISNUMBER(F{tot_row})),ROUND(F{tot_row}-D{tot_row},2),"")',
    ).font = Font(name="Arial", size=10, bold=True)
    ws_sc.cell(row=tot_row, column=9, value=f"=ROUND(SUM(I{first_dom_row}:I{last_dom_row}),2)").font = Font(name="Arial", size=10, bold=True)
    for ci in range(1, 10):
        ws_sc.cell(row=tot_row, column=ci).border = border
        ws_sc.cell(row=tot_row, column=ci).fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")

    _apply_conditional_formatting(spec, ws_sc, f"E{first_dom_row}:E{tot_row}")
    for ci, w in enumerate((14, 40, 12, 16, 14, 14, 18, 14, 18), start=1):
        ws_sc.column_dimensions[get_column_letter(ci)].width = w

    ws_sc.add_chart(score_chart(spec, ws_sc, first_dom_row, last_dom_row), f"A{tot_row + 2}")

    # 3. Weights & Practices Tab
    ws_wt = wb.create_sheet("Weights & Practices")
    ws_wt.sheet_properties.tabColor = spec.secondary_color_hex.lstrip("#")
    ws_wt["A1"] = f"{spec.item_label_plural} & Configurable Percentage Weights"
    ws_wt["A1"].font = Font(name="Arial", size=13, bold=True, color=hdr_bg)
    wt_headers = ["ID", spec.group_label_singular, spec.item_label_singular, "Weight (%)", "Current Score", "Target Score", "Ref. Benchmark", "Evidence Quality", "Notes / Evidence", _BASIS, _EXPORTED]
    for ci, h in enumerate(wt_headers, start=1):
        _style_header(ws_wt.cell(row=3, column=ci, value=h), hdr_bg)

    pw_map = weights.get("practice_weights") or {}
    item_by_id: Dict[str, Dict[str, Any]] = {}
    for d in profile.get("domains") or []:
        for p in d.get("practices") or []:
            item_by_id[str(p["id"])] = p

    for idx, p in enumerate(spec.practices):
        rn = 4 + idx
        pr = item_by_id.get(p.id) or {}
        assessed = (not blank_template) and bool(pr.get("assessed"))
        row_vals = [
            p.id,
            spec.domain_display_names.get(p.domain_key, p.domain_key),
            p.name,
            round(float(pw_map.get(p.name, p.default_weight)), 2),
            pr.get("current_score") if assessed else None,
            pr.get("target_score") if assessed else None,
            pr.get("benchmark_score", p.industry_benchmark),
            pr.get("evidence_quality") if assessed else "",
            pr.get("notes") or pr.get("evidence") or "",
            (_INHERITED if pr.get("rating_inherited") else "Assessed") if assessed else "",
            pr.get("current_score") if assessed else None,
        ]
        for ci, val in enumerate(row_vals, start=1):
            c = ws_wt.cell(row=rn, column=ci, value=_cell_value(val))
            c.font = Font(name="Arial", size=9)
            c.border = border
            if ci in (4, 5, 6, 8, 9):
                c.fill = input_fill
            elif idx % 2 == 1:
                c.fill = zebra
    for ci, w in enumerate((18, 46, 76, 12, 14, 14, 14, 24, 36, 20, 12), start=1):
        ws_wt.column_dimensions[get_column_letter(ci)].width = w
    ws_wt.column_dimensions["K"].hidden = True

    last_item_row = 3 + len(spec.practices)
    _limit_numbers(ws_wt, [f"D4:D{last_item_row}"], 0, 100, "a weight from 0 to 100")
    _limit_numbers(ws_wt, [f"E4:F{last_item_row}"], spec.score_min, spec.score_max, f"a score from {spec.scale_range_hint}")

    # 4. Questionnaire Tabs
    saved_answers = {
        str(q.get("id")): q for q in (source_data.get("questionnaire_responses") or []) if isinstance(q, dict) and not blank_template
    }
    for tab in spec.questionnaire_tabs:
        title = str(tab["title"])[:31]
        ws = wb.create_sheet(title)
        ws.sheet_properties.tabColor = str(tab.get("tab_color") or hdr_bg).lstrip("#")
        ws["A1"] = tab.get("banner") or title
        ws["A1"].font = Font(name="Arial", size=12, bold=True, color=hdr_bg)
        ws.merge_cells("A1:I1")

        q_headers = ["Q-ID", "Topic", "Question", "Metric / Input Type", "Guidance", "Response", "Graded Level", "Evidence Quality", "Evidence / Notes"]
        for ci, h in enumerate(q_headers, start=1):
            _style_header(ws.cell(row=3, column=ci, value=h), hdr_bg)

        ev_dv = DataValidation(type="list", formula1='"' + ",".join(EVIDENCE_QUALITY_LEVELS) + '"', allow_blank=True)
        ws.add_data_validation(ev_dv)

        items = tab.get("items") or []
        for idx, item in enumerate(items):
            rn = 4 + idx
            tf = item.get("target_field") or ""
            existing_val = "" if blank_template else get_nested_val(source_data, tf)
            if isinstance(existing_val, list):
                existing_val = ", ".join(str(x) for x in existing_val)
            elif existing_val is None:
                existing_val = ""

            choices = item.get("choices") or []
            if choices:
                formula = _excel_choice_formula(spec, list(choices), col="F").format(row=rn)
                choice_str = ",".join(str(c) for c in choices)
                if len(choice_str) < 250:
                    dv = DataValidation(type="list", formula1=f'"{choice_str}"', allow_blank=True)
                    ws.add_data_validation(dv)
                    dv.add(f"F{rn}")
            elif item.get("numeric_thresholds"):
                formula = _excel_numeric_formula(spec, item, col="F").format(row=rn)
            else:
                formula = '="N/A"'

            row_vals = [
                item.get("id", ""),
                item.get("topic", ""),
                item.get("question", ""),
                item.get("metric_type", "Text"),
                item.get("guidance", ""),
                existing_val,
                formula,
                # Only what was recorded: a default here would be read back as captured evidence.
                (saved_answers.get(str(item.get("id"))) or {}).get("evidence_quality", ""),
                (saved_answers.get(str(item.get("id"))) or {}).get("notes", ""),
            ]
            for ci, val in enumerate(row_vals, start=1):
                c = ws.cell(row=rn, column=ci, value=_cell_value(val))
                c.font = Font(name="Arial", size=9)
                c.border = border
                c.alignment = Alignment(vertical="top", wrap_text=True)
                if ci in (6, 8, 9):
                    c.fill = input_fill
                    if ci == 6:
                        c.font = Font(name="Arial", size=9, bold=True, color="1E3A8A")
                elif idx % 2 == 1:
                    c.fill = zebra
            ev_dv.add(f"H{rn}")
            ws.row_dimensions[rn].height = 36

        if items:
            _apply_conditional_formatting(spec, ws, f"G4:G{3 + len(items)}")
        for ci, w in enumerate((10, 26, 46, 18, 30, 26, 14, 24, 28), start=1):
            ws.column_dimensions[get_column_letter(ci)].width = w

    # 5. 5-Dimension Diagnostics Tab
    ws_dim = wb.create_sheet("5-Dimension Diagnostics")
    ws_dim.sheet_properties.tabColor = "4F46E5"
    ws_dim["A1"] = f"{spec.short_name} 5-Dimension Diagnostics (0-4 each, 0-20 total -> {spec.scale_label})"
    ws_dim["A1"].font = Font(name="Arial", size=12, bold=True, color=hdr_bg)
    dim_headers = [
        spec.item_label_singular,
        "Target Group",
        "Policy & Gov (0-4)",
        "Process (0-4)",
        "Workforce (0-4)",
        "Automation (0-4)",
        "Verification (0-4)",
        "Current Total (/20)",
        f"Derived Score ({spec.scale_range_hint})",
        "Target Total (/20)",
        "Notes",
        *(f"Target {_DIM_COLUMN_LABELS[k]} (0-4)" for k in CYBER_DIMENSION_KEYS),
    ]
    for ci, h in enumerate(dim_headers, start=1):
        _style_header(ws_dim.cell(row=3, column=ci, value=h), "4F46E5")

    dim_rows = [] if blank_template else [r for r in (source_data.get("dimension_assessments") or []) if isinstance(r, dict)]
    span = spec.score_max - spec.score_min
    if not dim_rows:
        for p in spec.practices:
            dim_rows.append({spec.item_name_field: p.name, "target_group": "Enterprise-Wide"})

    for idx, rec in enumerate(dim_rows):
        rn = 4 + idx
        c_dict = rec.get("current_dimensions") if isinstance(rec.get("current_dimensions"), dict) else {}
        t_dict = rec.get("target_dimensions") if isinstance(rec.get("target_dimensions"), dict) else {}
        vals = [
            rec.get(spec.item_name_field) or rec.get("practice") or rec.get("category")
            or rec.get("domain") or rec.get("function") or rec.get("domain_key") or "",
            rec.get("target_group") or "Enterprise-Wide",
            rec.get("governance_current", c_dict.get("governance")),
            rec.get("process_current", c_dict.get("process")),
            rec.get("people_current", c_dict.get("people")),
            rec.get("automation_current", c_dict.get("automation")),
            rec.get("metrics_current", c_dict.get("metrics")),
            f'=IF(COUNT(C{rn}:G{rn})>0,SUM(C{rn}:G{rn}),"")',
            f'=IF(ISNUMBER(H{rn}),ROUND({spec.score_min}+(H{rn}/(4*COUNT(C{rn}:G{rn})))*{span},2),"")',
            f'=IF(COUNT(L{rn}:P{rn})>0,SUM(L{rn}:P{rn}),"")',
            rec.get("notes") or rec.get("comments") or "",
            *(rec.get(f"{k}_target", t_dict.get(k)) for k in CYBER_DIMENSION_KEYS),
        ]
        for ci, val in enumerate(vals, start=1):
            c = ws_dim.cell(row=rn, column=ci, value=_cell_value(val))
            c.font = Font(name="Arial", size=9)
            c.border = border
            if ci in (3, 4, 5, 6, 7) or ci >= 11:
                c.fill = input_fill
    for ci, w in enumerate((38, 22, 14, 14, 14, 14, 14, 15, 16, 15, 30, 14, 14, 14, 14, 14), start=1):
        ws_dim.column_dimensions[get_column_letter(ci)].width = w
    last_dim_row = 3 + len(dim_rows)
    _limit_numbers(ws_dim, [f"C4:G{last_dim_row}", f"L4:P{last_dim_row}"], 0, 4, "a score from 0 to 4")

    if spec.sub_practices:
        _write_practice_tab(wb, spec, {} if blank_template else captured_responses(spec, source_data))

    # 6. Operational KPIs & Findings/Recommendations Tab
    ws_kpi = wb.create_sheet("Security KPIs & Risks")
    ws_kpi.sheet_properties.tabColor = "D97706"
    ws_kpi["A1"] = "Separated Cybersecurity Operational KPIs & Capability Correlation"
    ws_kpi["A1"].font = Font(name="Arial", size=12, bold=True, color=hdr_bg)
    kpi_headers = ["KPI ID", "Security Metric", "Observed Value", "Benchmark (Illustrative)", "KPI Status", "Capability Score", "Correlation Classification", _EXPORTED]
    for ci, h in enumerate(kpi_headers, start=1):
        _style_header(ws_kpi.cell(row=3, column=ci, value=h), "D97706")

    corr_by_id = {} if blank_template else {c["kpi_id"]: c for c in correlate_capability_vs_performance(spec, source_data, profile)}
    kpis = spec.operational_kpis()
    for idx, (k_field, meta) in enumerate(kpis.items()):
        rn = 4 + idx
        cr = corr_by_id.get(meta["kpi_id"]) or {}
        observed = "" if blank_template else _captured_kpi(spec, source_data, k_field)
        for ci, val in enumerate((
            meta["kpi_id"], meta["label"], observed, meta["benchmark_value"],
            cr.get("kpi_status", ""), cr.get("capability_score"), cr.get("classification", ""), observed,
        ), start=1):
            c = ws_kpi.cell(row=rn, column=ci, value=_cell_value(val))
            c.font = Font(name="Arial", size=9)
            c.border = border
            if ci == 3:
                c.fill = input_fill
    _apply_conditional_formatting(spec, ws_kpi, f"E4:E{3 + len(kpis)}")
    ws_kpi.column_dimensions["H"].hidden = True
    for ci, w in enumerate((12, 52, 18, 22, 16, 16, 34), start=1):
        ws_kpi.column_dimensions[get_column_letter(ci)].width = w

    # 7. Findings, Recommendations, Roadmap & Stakeholder Interviews
    for title, key, _, columns in _record_tabs(spec):
        records = [] if blank_template else [r for r in (source_data.get(key) or []) if isinstance(r, dict)]
        rows = []
        for pos, rec in enumerate(records, start=1):
            values = [rec.get(field) for _, field, _ in columns]
            values[0] = rec.get("id") or f"#{pos}"
            if key == "stakeholder_interviews" and not values[1]:
                values[1] = rec.get("stakeholder_role")
            rows.append([", ".join(map(str, v)) if isinstance(v, list) else v for v in values])
        ws_rec = _write_record_tab(wb, spec, title, [(h, w) for h, _, w in columns], rows)
        for ci, (header, _, _) in enumerate(columns, start=1):
            if header in _SUGGESTED:
                # A suggestion only: other wording is accepted, as it is everywhere else.
                choices = DataValidation(type="list", formula1=f'"{_SUGGESTED[header]}"', allow_blank=True)
                ws_rec.add_data_validation(choices)
                choices.add(f"{get_column_letter(ci)}4:{get_column_letter(ci)}{ws_rec.max_row}")
        if title == _RECS_TAB:
            roadmap = {} if blank_template or not isinstance(source_data.get("roadmap"), dict) else source_data["roadmap"]
            lines = [
                (label, str(ln)) for phase, label in _ROADMAP_PHASES
                for ln in (roadmap.get(phase) if isinstance(roadmap.get(phase), list) else []) if has_captured_value(ln)
            ]
            ws_rm = _write_record_tab(wb, spec, _ROADMAP_TAB, [("Phase", 38), ("Action (start with its REC-xx ID)", 100)], lines)
            dv = DataValidation(type="list", formula1='"' + ",".join(label for _, label in _ROADMAP_PHASES) + '"', allow_blank=True)
            ws_rm.add_data_validation(dv)
            dv.add(f"A4:A{ws_rm.max_row}")

    # 8. Methodology & Rubric Reference Tab
    ws_ref = wb.create_sheet(METHODOLOGY_TAB)
    ws_ref.sheet_properties.tabColor = "334155"
    ws_ref["A1"] = f"{spec.display_name} — Observable Maturity Criteria & Scoring Methodology"
    ws_ref["A1"].font = Font(name="Arial", size=12, bold=True, color=hdr_bg)
    for ci, h in enumerate(("Level", "Score", "Summary", "Observable Criteria"), start=1):
        _style_header(ws_ref.cell(row=3, column=ci, value=h), "334155")
    for idx, lvl in enumerate(spec.maturity_levels):
        rn = 4 + idx
        obs = spec.observable_evidence.get(lvl) or {}
        crit = " | ".join(obs.get("observable_criteria") or ())
        for ci, val in enumerate((lvl, obs.get("score", spec.maturity_score_map.get(lvl)), obs.get("summary", ""), crit), start=1):
            c = ws_ref.cell(row=rn, column=ci, value=_cell_value(val))
            c.font = Font(name="Arial", size=9)
            c.border = border
            c.alignment = Alignment(wrap_text=True, vertical="top")
        ws_ref.row_dimensions[rn].height = 48

    row_m = 4 + len(spec.maturity_levels) + 2
    ws_ref.cell(row=row_m, column=1, value="5-Dimension Definitions").font = Font(name="Arial", size=10, bold=True, color=hdr_bg)
    for idx, (dk, dlabel) in enumerate(CYBER_DIMENSIONS):
        rn = row_m + 1 + idx
        ws_ref.cell(row=rn, column=1, value=dlabel).font = Font(name="Arial", size=9, bold=True)
        ws_ref.cell(row=rn, column=2, value="0-4").font = Font(name="Arial", size=9)
        ws_ref.cell(row=rn, column=3, value=CYBER_DIMENSION_DEFINITIONS[dk]).font = Font(name="Arial", size=9)
    for ci, w in enumerate((30, 12, 46, 100), start=1):
        ws_ref.column_dimensions[get_column_letter(ci)].width = w

    # 9. Reference and results tabs, in the FinOps and ITSM workbooks' order
    write_rubric_tab(wb, spec)
    if blank_template:
        write_instructions_tab(wb, spec)
    write_analytics_tab(
        wb, spec, source_data, blank_template=blank_template,
        scorecard_rows=(first_dom_row, last_dom_row, tot_row), dimension_rows=(4, last_dim_row),
    )

    apply_house_style(wb, spec)
    for ws in wb.worksheets:  # print each tab one page wide
        ws.page_setup.orientation, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 1, 0
        ws.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)
    wb.save(resolved_out)
    return {
        "status": "SUCCESS",
        "file_path": os.path.abspath(resolved_out),
        "sheet_names": wb.sheetnames,
        "blank_template": blank_template,
        "framework": spec.display_name,
    }


def _cell_value(value: Any) -> Any:
    """Lists and nested values as text, because a cell cannot hold them."""
    if isinstance(value, dict):
        return "; ".join(f"{k}: {_cell_value(v)}" for k, v in value.items() if v not in (None, ""))
    if isinstance(value, (list, tuple)):
        return "; ".join(str(_cell_value(v)) for v in value if v not in (None, ""))
    return value


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _row_values(cells: Any) -> List[Any]:
    """Cell values, with a percent-formatted 0.95 read as the 95 it shows on screen."""
    return [
        round(c.value * 100.0, 6) if _is_number(c.value) and "%" in str(c.number_format or "") else c.value
        for c in cells
    ]


def _text(value: Any) -> str:
    if hasattr(value, "strftime"):  # a date typed into Excel
        return value.strftime("%Y-%m-%d")
    text = str(value if value is not None else "").strip()
    return "" if text.startswith("<Enter ") else text


def _write_practice_tab(wb: Any, spec: CyberFrameworkSpec, saved: Dict[str, Dict[str, Any]]) -> None:
    """One row per practice with a response list. The level follows from the responses on import."""
    ws = wb.create_sheet(spec.self_evaluation_title)
    many = spec.sub_practice_label_plural.lower()
    ws.sheet_properties.tabColor = "0F766E"
    ws["A1"] = f"{spec.short_name} {spec.self_evaluation_title} (optional, {len(spec.sub_practices)} {many})"
    ws["A1"].font = Font(name="Arial", size=12, bold=True, color="0F766E")
    ws["A2"] = (
        "Largely or Fully Implemented counts as performed. "
        + ("A level needs every practice up to it. " if spec.cumulative_levels else f"A {spec.item_text} is rated once all its {many} are answered: the average of Not = 1, Partially = 2, Largely = 3, Fully = 4. ")
        + f"These responses replace the {spec.item_text}'s own score. {spec.sub_practice_label_plural} are short summaries of the framework's text."
    )
    ws["A2"].font = Font(name="Arial", size=9, italic=True)
    for ci, (h, w) in enumerate((("ID", 20), (spec.item_label_singular, 48), ("Level", 9) if spec.cumulative_levels else (spec.group_label_singular, 12), (f"{spec.sub_practice_label} (summary)", 82), ("Response", 24), ("Performed?", 13), ("Evidence / Notes", 44), (_EXPORTED, 14)), start=1):
        _style_header(ws.cell(row=3, column=ci, value=h), "0F766E")
        ws.column_dimensions[get_column_letter(ci)].width = w
    ws.column_dimensions["H"].hidden = True
    options = DataValidation(type="list", formula1='"' + ",".join(RESPONSE_OPTIONS) + '"', allow_blank=True)
    ws.add_data_validation(options)
    performed = ",".join(f'E{{r}}="{o}"' for o in PERFORMED)
    for rn, p in enumerate(spec.sub_practices, start=4):
        row = saved.get(p.id) or {}
        values = (
            p.id, spec.practice_by_id[p.item_id].name,
            spec.maturity_levels[p.level] if spec.cumulative_levels else spec.domain_display_names[spec.practice_by_id[p.item_id].domain_key], p.summary, row.get("response"),
            f'=IF(E{rn}="","",IF(OR({performed.format(r=rn)}),"Yes","No"))', row.get("notes"), row.get("response"),
        )
        for ci, value in enumerate(values, start=1):
            c = ws.cell(row=rn, column=ci, value=value)
            c.font = Font(name="Arial", size=9)
            c.alignment = Alignment(vertical="top", wrap_text=ci in (2, 4, 7))
            if ci in (5, 7):
                c.fill = PatternFill("solid", fgColor="FEFDE8")
        options.add(f"E{rn}")
    ws.freeze_panes = "A4"
    ws.auto_filter.ref = f"A3:G{3 + len(spec.sub_practices)}"


class _WorkbookImport:
    """Applies the tabs of one completed workbook to `data`. `seed` is what was saved before."""

    def __init__(self, spec: CyberFrameworkSpec, data: Dict[str, Any], seed: Dict[str, Any]):
        self.spec, self.data, self.seed = spec, data, seed
        self.extracted = 0
        self.errors: List[str] = []
        self.warnings: List[str] = []
        self.changed_fields: List[str] = []
        self.answers: List[Dict[str, Any]] = []
        self.cover: Dict[str, str] = {}
        self.questionnaire_kpis: Dict[str, Any] = {}
        self.kpi_tab: Dict[str, Tuple[Any, Any]] = {}
        self.changed_dimension_items: List[str] = []
        self.rescored: set = set()
        self.id_to_item, self.id_to_target = build_item_maps(spec)

    def _score(self, value: Any, where: str, lo: float, hi: float, hint: str) -> Optional[float]:
        if not _is_number(value):
            if _text(value):
                self.errors.append(f"{where}={value!r} is not a number from {hint}.")
            return None
        if not lo <= float(value) <= hi:
            self.errors.append(f"{where}={float(value):g} is outside {hint}.")
            return None
        return round(float(value), 2)

    def _set(self, path: str, value: Any) -> None:
        before = get_nested_val(self.seed, path)
        shown = ", ".join(map(str, before)) if isinstance(before, list) else _text(before)
        if shown != (", ".join(value) if isinstance(value, list) else _text(value)):
            self.changed_fields.append(path)
        set_nested_val(self.data, path, value)

    def read_cover(self, rows: List[List[Any]]) -> None:
        self.cover = {
            _COVER_FIELDS[str(r[0]).strip()]: _text(r[1])
            for r in rows if len(r) > 1 and str(r[0] or "").strip() in _COVER_FIELDS and _text(r[1])
        }

    def read_items(self, rows: List[List[Any]], headers: Dict[str, int]) -> None:
        spec = self.spec
        items = [r for r in (self.data.get(spec.items_key) or []) if isinstance(r, dict)]
        by_id = {}
        for r in items:
            found = find_item(spec, r.get("id")) or find_item(spec, r.get(spec.item_name_field) or r.get("name"))
            if found:
                by_id[found.id] = r
        saved_weights = resolve_weights(spec, self.data)["practice_weights"]
        new_weights: Dict[str, float] = {}
        for row in rows:
            row = row + [None] * (11 - len(row))
            renamed = former_item(spec, row[2])  # a workbook exported before the item list changed
            p = renamed or find_item(spec, row[0])
            if p is None:
                continue
            where = f"Weights & Practices '{p.id}'"
            weight, current, target, quality, notes = row[3], row[4], row[5], _text(row[7]), _text(row[8])
            if not renamed and _is_number(weight) and weight >= 0 and abs(float(weight) - saved_weights.get(p.name, 0.0)) > 0.011:
                new_weights[p.name] = float(weight)
            cur = self._score(current, f"{where} current_score", spec.score_min, spec.score_max, spec.scale_range_hint)
            tgt = self._score(target, f"{where} target_score", spec.score_min, spec.score_max, spec.scale_range_hint)
            if cur is None:
                continue
            exported = row[headers[_EXPORTED]] if _EXPORTED in headers else None
            inherited = _BASIS in headers and _text(row[headers[_BASIS]]) == _INHERITED
            if inherited and _is_number(exported) and abs(cur - exported) < 0.005 and not quality and not notes:
                # Still only the domain's rating, not an assessment of this item.
                domain = self.data.setdefault(spec.domains_key, {}).setdefault(p.domain_data_key, {})
                if not has_captured_value(domain.get("maturity")):
                    domain["maturity"] = spec.score_to_level_fn(cur)
                continue
            previous = by_id.get(p.id)
            entry = previous if previous is not None else {}
            shown = exported if _is_number(exported) else self._saved_score(p.id)
            entry.update({"id": p.id, spec.item_name_field: p.name, "name": p.name, "assessed": True})
            entry.setdefault("domain", spec.domain_display_names.get(p.domain_key, p.domain_key))
            entry["current_score"], entry["current_maturity"] = cur, spec.score_to_level_fn(cur)
            if shown is None or abs(cur - float(shown)) >= 0.005:
                self.rescored.add(p.id)
                if isinstance(entry.get("current_dimensions"), dict) or shown is not None:
                    entry["score_source"] = "explicit"
            if tgt is not None:
                entry["target_score"] = tgt
                entry["target_maturity"] = spec.score_to_level_fn(tgt)
            if quality:
                entry["evidence_quality"] = quality
            if notes:
                entry["notes"] = notes
            if previous is None:
                items.append(entry)
            self.extracted += 1
        self.data[spec.items_key] = items
        if new_weights:
            from .weights import apply_weight_updates
            apply_weight_updates(spec, self.data, practice_updates=new_weights)

    def _saved_score(self, item_id: str) -> Optional[float]:
        from .charts import resolve_profile
        for d in resolve_profile(self.spec, self.seed)["domains"]:
            for p in d["practices"]:
                if p["id"] == item_id:
                    return p["current_score"]
        return None

    def read_dimensions(self, rows: List[List[Any]], headers: Dict[str, int]) -> None:
        from .update import find_dimension_row, set_dimension

        spec = self.spec
        dims = [r for r in (self.data.get("dimension_assessments") or []) if isinstance(r, dict)]
        columns = [("current", k, 2 + i) for i, k in enumerate(CYBER_DIMENSION_KEYS)]
        for k in CYBER_DIMENSION_KEYS:
            col = headers.get(f"Target {_DIM_COLUMN_LABELS[k]} (0-4)")
            if col is not None:
                columns.append(("target", k, col))
        for row in rows:
            label = _text(row[0] if row else None)
            if not label:
                continue
            scores = {
                (when, k): self._score(row[col], f"5-Dimension Diagnostics '{label}' {when} {k}", 0.0, 4.0, "0 to 4")
                for when, k, col in columns if col < len(row)
            }
            scores = {key: v for key, v in scores.items() if v is not None}
            if not scores:
                continue
            item = find_item(spec, label)
            d_key = None if item else find_domain(spec, label)
            if item is None and d_key is None:
                self.errors.append(f"5-Dimension Diagnostics '{label}' is not a known {spec.item_text} or {spec.group_label_singular.lower()}.")
                continue
            group = _text(row[1] if len(row) > 1 else None) or "Enterprise-Wide"
            rec = find_dimension_row(spec, dims, item.id if item else d_key, group)
            if rec is None:
                rec = {spec.item_name_field: item.name} if item else {"domain": spec.domain_display_names[d_key], "domain_key": d_key}
                rec["target_group"] = group
                dims.append(rec)
            before = {(w, k): rec.get(f"{k}_{w}", (rec.get(f"{w}_dimensions") or {}).get(k)) for w, k in scores}
            for (when, k), v in scores.items():
                set_dimension(rec, when, k, v)
            if len(row) > 10 and _text(row[10]):
                rec["notes"] = _text(row[10])
            if item and before != scores:
                self.changed_dimension_items.append(item.id)
            self.extracted += 1
        self.data["dimension_assessments"] = dims

    def read_kpis(self, rows: List[List[Any]], headers: Dict[str, int]) -> None:
        by_id = {meta["kpi_id"]: k for k, meta in CYBER_OPERATIONAL_KPI_BENCHMARKS.items()}
        col = headers.get(_EXPORTED)
        for row in rows:
            field = by_id.get(_text(row[0] if row else None))
            if field and len(row) > 2 and _text(row[2]):
                exported = row[col] if col is not None and col < len(row) else _captured_kpi(self.spec, self.seed, field)
                self.kpi_tab[field] = (row[2], exported)

    def read_records(self, title: str, rows: List[List[Any]], headers: Dict[str, int]) -> None:
        from .update import upsert_record

        _, key, prefix, columns = next(t for t in _record_tabs(self.spec) if t[0] == title)
        records = self.data.get(key) if isinstance(self.data.get(key), list) else []
        saved = list(records)
        for row in rows:
            rec: Dict[str, Any] = {}
            for header, field, _ in columns:
                col = headers.get(header)
                value = row[col] if col is not None and col < len(row) else None
                if _text(value):
                    rec[field] = value if _is_number(value) else _text(value)
            ref = str(rec.pop("id", ""))
            if not rec:
                continue
            position = re.fullmatch(r"#(\d+)", ref)
            if position and int(position.group(1)) <= len(saved) and isinstance(saved[int(position.group(1)) - 1], dict):
                target = saved[int(position.group(1)) - 1]
            else:
                target = next((r for r in records if isinstance(r, dict) and ref and str(r.get("id") or "") == ref), None)
            if target is None:
                upsert_record(records, {"id": "" if position else ref, **rec}, prefix)
            else:
                # Unedited list cells ("FIND-01, FIND-02") keep their list.
                target.update({
                    k: v for k, v in rec.items()
                    if not (isinstance(target.get(k), list) and ", ".join(map(str, target[k])) == v)
                    and not (k == "role" and target.get("stakeholder_role") == v)
                })
            self.extracted += 1
        self.data[key] = records

    def read_practices(self, rows: List[List[Any]]) -> None:
        saved = captured_responses(self.spec, self.seed)
        for row in rows:
            practice_id, response, notes, exported = (_text(v) for v in ((row + [None] * 8)[i] for i in (0, 4, 6, 7)))
            if not practice_id:
                continue
            if not (response or notes):
                if exported and practice_id in saved:
                    set_response(self.spec, self.data, practice_id, "")
                    self.extracted += 1
                continue
            issues = response_issues(self.spec, {self.spec.responses_key: [{"id": practice_id, "response": response}]})
            if issues:
                self.errors.extend(issues)
                continue
            if not response:
                if exported and practice_id in saved:
                    set_response(self.spec, self.data, practice_id, "")
                    self.extracted += 1
                self.warnings.append(f"{practice_id} has notes but no response, so it was not recorded.")
                continue
            self.extracted += 1
            before = saved.get(practice_id) or {}
            if (before.get("response"), str(before.get("notes") or "")) != (normalize_response(response), notes):
                set_response(self.spec, self.data, practice_id, response, notes)

    def read_roadmap(self, rows: List[List[Any]]) -> None:
        by_label = {label: phase for phase, label in _ROADMAP_PHASES}
        phases: Dict[str, List[str]] = {}
        for row in rows:
            label, action = (_text(v) for v in (row + [None, None])[:2])
            if not action:
                continue
            m = re.search(r"\b([123])\b", label)
            phase = by_label.get(label) or (_ROADMAP_PHASES[int(m.group(1)) - 1][0] if m else None)
            if phase is None:
                self.errors.append(f"Roadmap action '{action[:60]}' needs a phase (1, 2 or 3).")
                continue
            phases.setdefault(phase, []).append(action)
            self.extracted += 1
        if phases:
            roadmap = self.data["roadmap"] = {**(self.data.get("roadmap") or {})}
            for phase, _ in _ROADMAP_PHASES:  # an action moved to another phase must leave the first one
                roadmap[phase] = phases.get(phase, [])

    def read_questionnaire(self, title: str, rows: List[List[Any]]) -> None:
        for row in rows:
            qid = _text(row[0] if row else None)
            item = self.id_to_item.get(qid)
            answer = row[5] if len(row) > 5 else None
            if item is None or not _text(answer):
                continue
            path = self.id_to_target.get(qid) or ""
            leaf = path.split(".")[-1]
            if leaf in CYBER_OPERATIONAL_KPI_BENCHMARKS:
                self.questionnaire_kpis[leaf] = answer
            elif path == "document_metadata.security_platforms":
                self._set(path, [s.strip() for s in _text(answer).split(",") if s.strip()])
            elif path:
                self._set(path, _text(answer))
            self.extracted += 1
            self.answers.append({
                "id": qid,
                "domain": title,
                "topic": item.get("topic", ""),
                "response": _text(answer),
                "evidence_quality": _text(row[7]) if len(row) > 7 else "",
                "notes": _text(row[8]) if len(row) > 8 else "",
            })

    def _rate_from_answers(self) -> None:
        """Rates an item from the question asked about it, unless the workbook or saved file already scores it.

        A changed answer replaces an older score, but never one typed into this workbook.
        """
        spec = self.spec
        earlier = {str(q.get("id")): _text(q.get("response")) for q in (self.data.get("questionnaire_responses") or []) if isinstance(q, dict)}
        rows = self.data.setdefault(spec.items_key, [])
        by_id = {p.id: r for r in rows if isinstance(r, dict) for p in [find_item(spec, r.get("id") or r.get(spec.item_name_field))] if p}
        for answer in self.answers:
            question = self.id_to_item[answer["id"]]
            p = spec.practice_by_id.get(question.get("item_id") or "")
            if p is None or p.id in self.rescored:
                continue
            row = by_id.get(p.id)
            scored = row is not None and any(row.get(k) is not None for k in ("current_score", "current_dimensions"))
            if scored and earlier.get(answer["id"], answer["response"]) == answer["response"]:
                continue
            entry = row if row is not None else {}
            level = eval_choice_maturity_level(spec, question, answer["response"])
            if level is None:
                if answer["response"].strip().lower() not in ("n/a", "not applicable") or scored:
                    continue
                entry.update({"assessed": False, "current_score": None})
            else:
                entry.update({"assessed": True, "current_score": spec.maturity_score_map[level], "current_maturity": level, "score_source": "explicit"})
                for source, target in (("evidence_quality", "evidence_quality"), ("notes", "notes")):
                    if answer[source]:
                        entry[target] = answer[source]
            entry.update({"id": p.id, spec.item_name_field: p.name, "name": p.name})
            entry.setdefault("domain", spec.domain_display_names.get(p.domain_key, p.domain_key))
            if row is None:
                rows.append(entry)

    def finish(self) -> None:
        """Settles values that appear on more than one tab, once every tab has been read."""
        from .update import set_kpi_value, sync_item_dimensions

        for path, value in self.cover.items():
            on_overview = any(self.id_to_target.get(a["id"]) == path for a in self.answers)
            edited_here = value != _text(get_nested_val(self.seed, path))
            if not on_overview or (edited_here and path not in self.changed_fields):
                self._set(path, value)
                self.extracted += 1

        for field in dict.fromkeys([*self.questionnaire_kpis, *self.kpi_tab]):
            asked = self.questionnaire_kpis.get(field)
            listed, exported = self.kpi_tab.get(field, (None, None))
            asked_n, listed_n, exported_n = (parse_kpi_value(field, v) for v in (asked, listed, exported))
            value = listed if listed is not None else asked
            if asked is not None and listed is not None and asked_n != listed_n:
                if listed_n == exported_n:
                    value = asked  # only the questionnaire tab was edited
                elif asked_n != exported_n:
                    self.warnings.append(
                        f"{field} was changed to {_text(asked)} on its questionnaire tab and to {_text(listed)} on 'Security KPIs & Risks'; used {_text(listed)}."
                    )
            issue = kpi_range_issue(field, value)
            if issue:
                self.errors.append(f"{issue}.")
                continue
            set_kpi_value(self.spec, self.data, field, value)
            if field in self.kpi_tab:
                self.extracted += 1

        for item_id in dict.fromkeys(self.changed_dimension_items):
            if item_id not in self.rescored:  # a score typed over in the same workbook is the later word
                sync_item_dimensions(self.spec, self.data, item_id)

        if self.answers:
            self._rate_from_answers()
            answered = {a["id"] for a in self.answers}
            earlier = [q for q in (self.data.get("questionnaire_responses") or []) if isinstance(q, dict) and str(q.get("id")) not in answered]
            self.data["questionnaire_responses"] = [*earlier, *self.answers]


def _merge_workbooks(spec: CyberFrameworkSpec, folder: str, *, persist: bool, seed_from_baseline: bool, other_organization: str = "") -> Dict[str, Any]:
    """Merges the folder's completed workbooks and CSV telemetry, exactly as the folder import does before a model reads the other files."""
    from .etl import etl_merge_extractions
    from .json_store import load_master_json

    base = load_master_json(spec) if seed_from_baseline else None
    set_aside = None
    saved_org = ((base or {}).get("document_metadata") or {}).get("organization_name")
    if other_organization and saved_org:
        set_aside = set_other_assessment_aside(spec.schema_type, saved_org, other_organization, "import") if persist else None
        base = None
    merged = etl_merge_extractions(spec, [], source_directory=folder, base_data=base, persist=persist)
    kept = ("status", "data", "persisted", "persist_message", "error", "validation_issues", "discrepancies", "conflicts_detected")
    return {**{k: merged[k] for k in kept if k in merged}, **({"previous_assessment_kept": set_aside} if set_aside else {})}


def _import_from_folder(spec: CyberFrameworkSpec, folder: str, *, persist: bool, seed_from_baseline: bool) -> Dict[str, Any]:
    names = sorted(f for f in os.listdir(folder) if not f.startswith((".", "~$")) and os.path.isfile(os.path.join(folder, f)))
    completed: List[str] = []
    problems: List[str] = []
    saved_org = (load_master_json(spec).get("document_metadata") or {}).get("organization_name") if seed_from_baseline else None
    other_org = ""
    for name in names:
        if not name.lower().endswith(".xlsx"):
            continue
        trial = import_spreadsheet(spec, os.path.join(folder, name), persist=False, seed_from_baseline=False)
        if trial["status"] == "SUCCESS" and trial["extracted_fields_count"]:
            completed.append(name)
            named = ((trial.get("data") or {}).get("document_metadata") or {}).get("organization_name")
            if saved_org and is_other_organization(saved_org, named):
                other_org = other_org or str(named)
        elif trial["status"] != "SUCCESS":
            problems.append(f"{name}: {trial['error']}")
    if not completed:
        return {"status": "NO_WORKBOOK", "message": f"Found no completed {spec.short_name} workbook. Nothing was saved.", "other_files": names, "problems": problems}

    if len(completed) > 1:
        result = _merge_workbooks(spec, folder, persist=persist, seed_from_baseline=seed_from_baseline, other_organization=other_org)
    else:
        result = import_spreadsheet(spec, os.path.join(folder, completed[0]), persist=persist, seed_from_baseline=seed_from_baseline)
    data = result.pop("data", None) or {}
    summary = data.get("executive_summary") or {}
    if persist and not result.get("persisted"):
        result.update(status="ERROR", error=result.get("persist_message") or result.get("error"))
    elif persist and not seed_from_baseline and result.get("status") == "SUCCESS":
        from .source_facts import remember_workbook_ratings

        remember_workbook_ratings(spec, data)
    return {
        **result,
        "organization_name": (data.get("document_metadata") or {}).get("organization_name"),
        "maturity_score": summary.get("maturity_score"),
        "overall_maturity": summary.get("overall_maturity"),
        "rated_items": sum(1 for r in data.get(spec.items_key) or [] if isinstance(r, dict) and r.get("current_score") is not None),
        "workbooks": completed,
        "other_files": [n for n in names if n not in completed],
    }


def import_spreadsheet(
    spec: CyberFrameworkSpec,
    file_path: str,
    *,
    persist: bool = True,
    seed_from_baseline: bool = True,
) -> Dict[str, Any]:
    """Imports a completed C2M2 or NIST CSF 2.0 Excel questionnaire workbook into structured JSON.

    `file_path` may also be a folder holding one completed workbook; the result then summarizes the
    import and lists the folder's other files instead of returning all the data.
    """
    if file_path and os.path.isdir(file_path):
        return _import_from_folder(spec, file_path, persist=persist, seed_from_baseline=seed_from_baseline)
    if not file_path or not os.path.isfile(file_path):
        return {"status": "ERROR", "error": f"Spreadsheet file not found: {file_path}"}

    try:
        wb = openpyxl.load_workbook(file_path, data_only=True)
    except Exception as e:
        return {"status": "ERROR", "error": f"Failed to open workbook '{file_path}': {e}"}

    data = load_master_json(spec) if seed_from_baseline else load_template(spec)
    set_aside: Optional[Dict[str, Any]] = None
    if seed_from_baseline:
        saved_org = (data.get("document_metadata") or {}).get("organization_name")
        other = other_organization_in_workbook(wb, saved_org)
        if other:
            set_aside = set_other_assessment_aside(spec.schema_type, saved_org, other, "import") if persist else None
            data = load_template(spec)
    seed = copy.deepcopy(data)
    imp = _WorkbookImport(spec, data, seed)
    for ws in wb.worksheets:
        rows = [_row_values(r) for r in ws.iter_rows(min_row=4)]
        headers = {str(c.value).strip(): i for i, c in enumerate(ws[3]) if c.value is not None} if ws.max_row >= 3 else {}
        if ws.title == "Cover & Guide":
            imp.read_cover(rows)
        elif ws.title == "Weights & Practices":
            imp.read_items(rows, headers)
        elif ws.title == "5-Dimension Diagnostics":
            imp.read_dimensions(rows, headers)
        elif ws.title == "Security KPIs & Risks":
            imp.read_kpis(rows, headers)
        elif ws.title == spec.self_evaluation_title:
            imp.read_practices(rows)
        elif ws.title == _ROADMAP_TAB:
            imp.read_roadmap(rows)
        elif ws.title in (_FINDINGS_TAB, _RECS_TAB, _INTERVIEWS_TAB):
            imp.read_records(ws.title, rows, headers)
        elif ws.title not in READ_ONLY_TABS:
            imp.read_questionnaire(ws.title, rows)
    imp.finish()
    extracted_count, validation_errors = imp.extracted, imp.errors

    if validation_errors:
        return {
            "status": "ERROR",
            "error": "; ".join(validation_errors),
            "validation_errors": validation_errors,
            "extracted_fields_count": extracted_count,
        }

    # Recalculate domain maturities and overall score
    from .update import recalculate_maturities_and_score, sync_typed_executive_fields
    sync_typed_executive_fields(data, imp.changed_fields)
    typed = {
        item.id: float(r["current_score"]) for r in (data.get(spec.items_key) or []) if isinstance(r, dict) and r.get("current_score") is not None
        for item in [find_item(spec, r.get("id") or r.get(spec.item_name_field))] if item and item.id in imp.rescored
    }
    imp.warnings.extend(overridden_scores(spec, data, typed))
    recalculate_maturities_and_score(spec, data)

    persist_msg = ""
    if persist:
        val = validate_json(spec, data)
        if val["valid"]:
            persist_msg = persist_final_json(spec, data)
        else:
            persist_msg = "NOT_PERSISTED: " + "; ".join(val["issues"])

    return {
        "status": "SUCCESS",
        "file_path": os.path.abspath(file_path),
        "extracted_fields_count": extracted_count,
        "persisted": persist and persist_msg.startswith("SUCCESS"),
        "persist_message": persist_msg,
        "warnings": imp.warnings,
        **({"previous_assessment_kept": set_aside} if set_aside else {}),
        "data": data,
    }
