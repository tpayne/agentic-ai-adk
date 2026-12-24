"""Bidirectional Multi-Tab Excel Questionnaire & Executive Scorecard Engine for
Cybersecurity Maturity Assessments (C2M2 v2.1 & NIST CSF 2.0).

Exports and imports a rich Excel workbook (.xlsx) with:
- Cover & Instructions (with framework attribution & non-endorsement disclaimer)
- Executive Scorecard (live Excel weighted formulas + native BarChart)
- Weighting & Profiles (editable percentage weights normalized to 100%)
- Overview & Scope tab + grouped Domain/Function questionnaire tabs (dropdowns, conditional formatting, formulas)
- 5-Dimension Diagnostics tab (0-4 per dimension -> derived framework score)
- Operational Security KPIs & Fragile Heroics / Paper Compliance tab
- Findings, Recommendations & Roadmap tab
- Observable Evidence & Methodology Reference tab
"""

from __future__ import annotations

import copy
import logging
import math
import os
import re
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from process_toolkit import paths

from .json_store import load_master_json, load_template, persist_final_json, validate_json
from .simulation import parse_incident_count, parse_money_to_usd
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
from .weights import canonical_practice_lookup, compute_weighted_average, resolve_weights

logger = logging.getLogger("ProcessArchitect.CyberMaturitySpreadsheet")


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
    cur[parts[-1]] = value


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
    input_fill = PatternFill(start_color="FFFBEB", end_color="FFFBEB", fill_type="solid")

    # 1. Cover & Instructions
    ws_cov = wb.active
    ws_cov.title = "Cover & Guide"
    ws_cov.sheet_properties.tabColor = hdr_bg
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

    # 2. Executive Scorecard
    ws_sc = wb.create_sheet("Executive Scorecard")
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
    for idx, d in enumerate(spec.domains):
        row_n = first_dom_row + idx
        dp = dom_profile_map.get(d.key) or {}
        w_pct = float((weights.get("domain_weights") or {}).get(d.key, 0.0))
        cur_sc = dp.get("current_score") if not blank_template and dp.get("assessed") else None
        tgt_sc = dp.get("target_score") if not blank_template and dp.get("assessed") else None
        bmk_sc = dp.get("benchmark_score")
        if bmk_sc is None:
            ps = [p.industry_benchmark for p in spec.practices if p.domain_key == d.key]
            bmk_sc = round(sum(ps) / len(ps), 2) if ps else None

        vals = [
            d.code,
            d.display_name,
            round(w_pct, 2),
            cur_sc,
            dp.get("current_maturity") if cur_sc is not None else "",
            tgt_sc,
            bmk_sc,
            f'=IF(AND(ISNUMBER(D{row_n}),ISNUMBER(F{row_n})),ROUND(F{row_n}-D{row_n},2),"")',
            f'=IF(ISNUMBER(D{row_n}),ROUND(D{row_n}*(C{row_n}/100),3),"")',
        ]
        for ci, val in enumerate(vals, start=1):
            cell = ws_sc.cell(row=row_n, column=ci, value=val)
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
    ws_sc.cell(row=tot_row, column=5, value=profile.get("overall_current_maturity") if not blank_template else "").font = Font(name="Arial", size=10, bold=True)
    ws_sc.cell(row=tot_row, column=9, value=f"=ROUND(SUM(I{first_dom_row}:I{last_dom_row}),2)").font = Font(name="Arial", size=10, bold=True)
    for ci in range(1, 10):
        ws_sc.cell(row=tot_row, column=ci).border = border
        ws_sc.cell(row=tot_row, column=ci).fill = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")

    _apply_conditional_formatting(spec, ws_sc, f"E{first_dom_row}:E{tot_row}")
    for ci, w in enumerate((14, 40, 12, 16, 14, 14, 18, 14, 18), start=1):
        ws_sc.column_dimensions[get_column_letter(ci)].width = w

    # Native Excel BarChart on Executive Scorecard
    try:
        chart = BarChart()
        chart.type = "bar"
        chart.style = 10
        chart.title = f"{spec.short_name} {spec.group_label_singular} Maturity vs. Target"
        chart.y_axis.title = spec.group_label_singular
        chart.x_axis.title = f"Score ({spec.scale_range_hint})"
        data_ref = Reference(ws_sc, min_col=4, max_col=4, min_row=4, max_row=last_dom_row)
        cats_ref = Reference(ws_sc, min_col=2, min_row=first_dom_row, max_row=last_dom_row)
        chart.add_data(data_ref, titles_from_data=True)
        chart.set_categories(cats_ref)
        chart.width = 18
        chart.height = 10
        ws_sc.add_chart(chart, f"A{tot_row + 2}")
    except Exception:
        pass

    # 3. Weights & Practices Tab
    ws_wt = wb.create_sheet("Weights & Practices")
    ws_wt.sheet_properties.tabColor = spec.secondary_color_hex.lstrip("#")
    ws_wt["A1"] = f"{spec.short_name} {spec.item_label_plural} & Configurable Percentage Weights"
    ws_wt["A1"].font = Font(name="Arial", size=13, bold=True, color=hdr_bg)
    wt_headers = ["ID", spec.group_label_singular, spec.item_label_singular, "Weight (%)", "Current Score", "Target Score", "Ref. Benchmark", "Evidence Quality", "Notes / Evidence"]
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
            p.industry_benchmark,
            pr.get("evidence_quality") if assessed else "",
            pr.get("notes") or pr.get("evidence") or ("" if blank_template else ""),
        ]
        for ci, val in enumerate(row_vals, start=1):
            c = ws_wt.cell(row=rn, column=ci, value=val)
            c.font = Font(name="Arial", size=9)
            c.border = border
            if ci in (4, 5, 6, 8, 9):
                c.fill = input_fill
            elif idx % 2 == 1:
                c.fill = zebra
    for ci, w in enumerate((10, 32, 38, 12, 14, 14, 14, 24, 36), start=1):
        ws_wt.column_dimensions[get_column_letter(ci)].width = w

    # 4. Questionnaire Tabs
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
                "" if blank_template else item.get("default_evidence_quality", ""),
                "",
            ]
            for ci, val in enumerate(row_vals, start=1):
                c = ws.cell(row=rn, column=ci, value=val)
                c.font = Font(name="Arial", size=9)
                c.border = border
                c.alignment = Alignment(vertical="top", wrap_text=True)
                if ci in (6, 8, 9):
                    c.fill = input_fill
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
    ]
    for ci, h in enumerate(dim_headers, start=1):
        _style_header(ws_dim.cell(row=3, column=ci, value=h), "4F46E5")

    dim_rows = [] if blank_template else [r for r in (source_data.get("dimension_assessments") or []) if isinstance(r, dict)]
    span = spec.score_max - spec.score_min
    if not dim_rows:
        # Provide starter rows for top practices in blank template
        for p in spec.practices[:10]:
            dim_rows.append({spec.item_name_field: p.name, "target_group": "Enterprise-Wide"})

    for idx, rec in enumerate(dim_rows):
        rn = 4 + idx
        c_dict = rec.get("current_dimensions") if isinstance(rec.get("current_dimensions"), dict) else {}
        vals = [
            rec.get(spec.item_name_field) or rec.get("practice") or rec.get("category") or "",
            rec.get("target_group") or "Enterprise-Wide",
            rec.get("governance_current", c_dict.get("governance")),
            rec.get("process_current", c_dict.get("process")),
            rec.get("people_current", c_dict.get("people")),
            rec.get("automation_current", c_dict.get("automation")),
            rec.get("metrics_current", c_dict.get("metrics")),
            f'=IF(COUNT(C{rn}:G{rn})>0,SUM(C{rn}:G{rn}),"")',
            f'=IF(ISNUMBER(H{rn}),ROUND({spec.score_min}+(H{rn}/20)*{span},2),"")',
            rec.get("target_score") if isinstance(rec.get("target_score"), (int, float)) else "",
            rec.get("notes") or rec.get("comments") or "",
        ]
        for ci, val in enumerate(vals, start=1):
            c = ws_dim.cell(row=rn, column=ci, value=val)
            c.font = Font(name="Arial", size=9)
            c.border = border
            if ci in (3, 4, 5, 6, 7, 10, 11):
                c.fill = input_fill
    for ci, w in enumerate((38, 22, 14, 14, 14, 14, 14, 15, 16, 15, 30), start=1):
        ws_dim.column_dimensions[get_column_letter(ci)].width = w

    # 6. Operational KPIs & Findings/Recommendations Tab
    ws_kpi = wb.create_sheet("Security KPIs & Risks")
    ws_kpi.sheet_properties.tabColor = "D97706"
    ws_kpi["A1"] = "Separated Cybersecurity Operational KPIs & Capability Correlation"
    ws_kpi["A1"].font = Font(name="Arial", size=12, bold=True, color=hdr_bg)
    kpi_headers = ["KPI ID", "Security Metric", "Observed Value", "Benchmark (Illustrative)", "KPI Status", "Capability Score", "Correlation Classification"]
    for ci, h in enumerate(kpi_headers, start=1):
        _style_header(ws_kpi.cell(row=3, column=ci, value=h), "D97706")

    corr_rows = [] if blank_template else correlate_capability_vs_performance(spec, source_data, profile)
    if corr_rows:
        for idx, cr in enumerate(corr_rows):
            rn = 4 + idx
            for ci, val in enumerate((
                cr["kpi_id"], cr["kpi_label"], cr["kpi_value"],
                spec.operational_kpis().get(next((k for k, v in spec.operational_kpis().items() if v["kpi_id"] == cr["kpi_id"]), ""), {}).get("benchmark_value", ""),
                cr["kpi_status"], cr["capability_score"], cr["classification"],
            ), start=1):
                c = ws_kpi.cell(row=rn, column=ci, value=val)
                c.font = Font(name="Arial", size=9)
                c.border = border
        _apply_conditional_formatting(spec, ws_kpi, f"E4:E{3 + len(corr_rows)}")
    else:
        for idx, (k, meta) in enumerate(spec.operational_kpis().items()):
            rn = 4 + idx
            for ci, val in enumerate((meta["kpi_id"], meta["label"], "", meta["benchmark_value"], "", "", ""), start=1):
                c = ws_kpi.cell(row=rn, column=ci, value=val)
                c.font = Font(name="Arial", size=9)
                c.border = border
                if ci == 3:
                    c.fill = input_fill
    for ci, w in enumerate((12, 42, 18, 22, 16, 16, 30), start=1):
        ws_kpi.column_dimensions[get_column_letter(ci)].width = w

    # 7. Methodology & Rubric Reference Tab
    ws_ref = wb.create_sheet("Methodology & Rubric")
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
            c = ws_ref.cell(row=rn, column=ci, value=val)
            c.font = Font(name="Arial", size=9)
            c.border = border
            c.alignment = Alignment(wrap_text=True, vertical="top")
        ws_ref.row_dimensions[rn].height = 48

    row_m = 4 + len(spec.maturity_levels) + 2
    ws_ref.cell(row=row_m, column=1, value="5-Dimension Definitions").font = Font(name="Arial", size=10, bold=True, color=hdr_bg)
    for idx, (dk, dlabel) in enumerate(CYBER_DIMENSIONS):
        rn = row_m + 1 + idx
        ws_ref.cell(row=rn, column=1, value=dlabel).font = Font(name="Arial", size=9, bold=True)
        ws_ref.cell(row=rn, column=2, value="0-4")
        ws_ref.cell(row=rn, column=3, value=CYBER_DIMENSION_DEFINITIONS[dk])
    for ci, w in enumerate((18, 12, 42, 68), start=1):
        ws_ref.column_dimensions[get_column_letter(ci)].width = w

    wb.save(resolved_out)
    return {
        "status": "SUCCESS",
        "file_path": os.path.abspath(resolved_out),
        "sheet_names": wb.sheetnames,
        "blank_template": blank_template,
        "framework": spec.display_name,
    }


def import_spreadsheet(
    spec: CyberFrameworkSpec,
    file_path: str,
    *,
    persist: bool = True,
    seed_from_baseline: bool = True,
) -> Dict[str, Any]:
    """Imports a completed C2M2 or NIST CSF 2.0 Excel questionnaire workbook into structured JSON."""
    if not file_path or not os.path.isfile(file_path):
        return {"status": "ERROR", "error": f"Spreadsheet file not found: {file_path}"}

    try:
        wb = openpyxl.load_workbook(file_path, data_only=True)
    except Exception as e:
        return {"status": "ERROR", "error": f"Failed to open workbook '{file_path}': {e}"}

    data = load_master_json(spec) if seed_from_baseline else load_template(spec)
    id_to_item, id_to_target = build_item_maps(spec)
    extracted_count = 0
    q_responses: List[Dict[str, Any]] = []
    validation_errors: List[str] = []
    kpi_id_to_field = {meta["kpi_id"]: k_key for k_key, meta in CYBER_OPERATIONAL_KPI_BENCHMARKS.items()}

    # Parse questionnaire sheets by matching Q-ID column
    for ws in wb.worksheets:
        if ws.title in ("Cover & Guide", "Executive Scorecard", "Methodology & Rubric"):
            continue
        if ws.title == "Weights & Practices":
            existing_items = [r for r in (data.get(spec.items_key) or []) if isinstance(r, dict)]
            existing_by_key: Dict[str, Dict[str, Any]] = {}
            for er in existing_items:
                for ek in (er.get("id"), er.get(spec.item_name_field), er.get("name")):
                    if ek:
                        existing_by_key[str(ek).strip().lower()] = er
            p_assessments: List[Dict[str, Any]] = []
            custom_weights: Dict[str, float] = {}
            for row in ws.iter_rows(min_row=4, values_only=True):
                if not row or not row[0]:
                    continue
                pid = str(row[0]).strip()
                dom = str(row[1] or "").strip()
                pname = str(row[2] or "").strip()
                w_val = row[3] if len(row) > 3 else None
                cur_v = row[4] if len(row) > 4 else None
                tgt_v = row[5] if len(row) > 5 else None
                eq_v = str(row[7] or "").strip() if len(row) > 7 else ""
                notes_v = str(row[8] or "").strip() if len(row) > 8 else ""
                if isinstance(w_val, (int, float)) and not isinstance(w_val, bool) and float(w_val) >= 0:
                    custom_weights[pname] = float(w_val)
                if isinstance(cur_v, (int, float)) and not isinstance(cur_v, bool):
                    cf = float(cur_v)
                    if not (spec.score_min <= cf <= spec.score_max):
                        validation_errors.append(
                            f"Weights & Practices '{pid}' current_score={cf} is outside {spec.scale_range_hint}."
                        )
                        continue
                    prev = existing_by_key.get(pid.lower()) or existing_by_key.get(pname.lower())
                    entry: Dict[str, Any] = copy.deepcopy(prev) if isinstance(prev, dict) else {}
                    entry.update({
                        "id": pid,
                        spec.item_name_field: pname,
                        "name": pname,
                        "domain": entry.get("domain") or dom,
                        "assessed": True,
                        "current_score": round(cf, 2),
                        "current_maturity": spec.score_to_level_fn(cf),
                    })
                    if isinstance(tgt_v, (int, float)) and not isinstance(tgt_v, bool):
                        tf_v = float(tgt_v)
                        if not (spec.score_min <= tf_v <= spec.score_max):
                            validation_errors.append(
                                f"Weights & Practices '{pid}' target_score={tf_v} is outside {spec.scale_range_hint}."
                            )
                        else:
                            entry["target_score"] = round(tf_v, 2)
                    if eq_v:
                        entry["evidence_quality"] = eq_v
                    if notes_v:
                        entry["notes"] = notes_v
                    p_assessments.append(entry)
                    extracted_count += 1
            if p_assessments:
                # Preserve any untouched baseline items not present in the imported rows
                seen_ids = {str(x.get("id") or "").strip().lower() for x in p_assessments if x.get("id")}
                for er in existing_items:
                    eid = str(er.get("id") or "").strip().lower()
                    if eid and eid not in seen_ids:
                        p_assessments.append(er)
                data[spec.items_key] = p_assessments
            if custom_weights:
                from .weights import apply_weight_updates
                apply_weight_updates(spec, data, practice_updates=custom_weights)
            continue

        if ws.title == "5-Dimension Diagnostics":
            existing_dims = [r for r in (data.get("dimension_assessments") or []) if isinstance(r, dict)]
            dim_by_name = {
                str(r.get(spec.item_name_field) or r.get("domain") or "").strip().lower(): r
                for r in existing_dims
            }
            dim_list: List[Dict[str, Any]] = []
            for row in ws.iter_rows(min_row=4, values_only=True):
                if not row or not row[0]:
                    continue
                vals = [row[i] if len(row) > i else None for i in range(2, 7)]
                if not any(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
                    continue
                item_lbl = str(row[0]).strip()
                prev_d = dim_by_name.get(item_lbl.lower())
                rec: Dict[str, Any] = copy.deepcopy(prev_d) if isinstance(prev_d, dict) else {}
                rec[spec.item_name_field] = item_lbl
                rec["target_group"] = str(row[1] or rec.get("target_group") or "Enterprise-Wide").strip()
                for k, v in zip(CYBER_DIMENSION_KEYS, vals):
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        fv = float(v)
                        if not (0.0 <= fv <= 4.0):
                            validation_errors.append(
                                f"5-Dimension Diagnostics '{item_lbl}' {k}={fv} must be between 0 and 4."
                            )
                        else:
                            rec[f"{k}_current"] = fv
                            if isinstance(rec.get("current_dimensions"), dict):
                                rec["current_dimensions"][k] = fv
                if len(row) > 10 and row[10]:
                    rec["notes"] = str(row[10]).strip()
                dim_list.append(rec)
                extracted_count += 1
            if dim_list:
                data["dimension_assessments"] = dim_list
            continue

        if ws.title == "Security KPIs & Risks":
            op_kpis = data.setdefault("operational_kpis", {})
            for row in ws.iter_rows(min_row=4, values_only=True):
                if not row or not row[0]:
                    continue
                kid = str(row[0]).strip()
                if kid in kpi_id_to_field:
                    raw_v = row[2] if len(row) > 2 else None
                    if raw_v is not None and str(raw_v).strip() and not str(raw_v).strip().startswith("<Enter "):
                        k_field = kpi_id_to_field[kid]
                        op_kpis[k_field] = raw_v
                        d_key, _ = spec.kpi_domain_map.get(k_field, ("", ""))
                        if d_key:
                            set_nested_val(data, f"{spec.domains_key}.{d_key}.{k_field}", str(raw_v).strip())
                        extracted_count += 1
            continue

        # Standard questionnaire sheet
        for row in ws.iter_rows(min_row=4, values_only=True):
            if not row or not row[0]:
                continue
            qid = str(row[0]).strip()
            if qid not in id_to_item:
                continue
            raw_ans = row[5] if len(row) > 5 else None
            if raw_ans is None or not str(raw_ans).strip():
                continue
            ans_str = str(raw_ans).strip()
            if ans_str.startswith("<Enter "):
                continue
            item = id_to_item[qid]
            tf = id_to_target.get(qid)
            if tf:
                if tf == "document_metadata.security_platforms" and isinstance(ans_str, str):
                    set_nested_val(data, tf, [s.strip() for s in ans_str.split(",") if s.strip()])
                else:
                    set_nested_val(data, tf, ans_str)
                    leaf = tf.split(".")[-1]
                    if leaf in CYBER_OPERATIONAL_KPI_BENCHMARKS:
                        data.setdefault("operational_kpis", {})[leaf] = ans_str
                extracted_count += 1
            eq = str(row[7] or "").strip() if len(row) > 7 else ""
            notes = str(row[8] or "").strip() if len(row) > 8 else ""
            q_responses.append({
                "id": qid,
                "domain": ws.title,
                "topic": item.get("topic", ""),
                "response": ans_str,
                "evidence_quality": eq,
                "notes": notes,
            })

    if validation_errors:
        return {
            "status": "ERROR",
            "error": "; ".join(validation_errors),
            "validation_errors": validation_errors,
            "extracted_fields_count": extracted_count,
        }

    if q_responses:
        data["questionnaire_responses"] = q_responses

    # Sync typed executive numeric fields
    es = data.setdefault("executive_summary", {})
    if es.get("annual_security_spend_estimate") and not es.get("annual_security_spend_usd"):
        usd = parse_money_to_usd(es["annual_security_spend_estimate"])
        if usd is not None:
            es["annual_security_spend_usd"] = usd
    if es.get("annual_cyber_risk_exposure_estimate") and not es.get("annual_cyber_risk_exposure_usd"):
        usd = parse_money_to_usd(es["annual_cyber_risk_exposure_estimate"])
        if usd is not None:
            es["annual_cyber_risk_exposure_usd"] = usd
    if es.get("annual_security_incidents") and not es.get("annual_security_incidents_count"):
        cnt = parse_incident_count(es["annual_security_incidents"])
        if cnt is not None:
            es["annual_security_incidents_count"] = cnt

    # Recalculate domain maturities and overall score
    from .update import recalculate_maturities_and_score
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
        "data": data,
    }
