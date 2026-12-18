#!/usr/bin/env python3
"""Generate Policy Matching Pool, L3 Forensics & Opt-In L4 Threshold Workbook (.xlsx) for policy-skill."""
from __future__ import annotations

import math
import pathlib
import unicodedata
from typing import Any, Mapping, Sequence

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from policy_match_model import build_policy_match_model
from policy_forensics import build_policy_forensics


_NAVY_FILL = PatternFill("solid", fgColor="FF0B3768")
_WHITE_FILL = PatternFill("solid", fgColor="FFFFFFFF")
_ZEBRA_FILL = PatternFill("solid", fgColor="FFF8FBFF")
_AMBER_FILL = PatternFill("solid", fgColor="FFFEF3C7")
_GOOD_FILL = PatternFill("solid", fgColor="FFDCFCE7")

_HEADER_FONT = Font(name="PingFang SC", size=10, bold=True, color="FFFFFFFF")
_TITLE_FONT = Font(name="PingFang SC", size=13, bold=True, color="FF0B3768")
_SEC_FONT = Font(name="PingFang SC", size=11, bold=True, color="FF0B3768")
_BODY_FONT = Font(name="PingFang SC", size=10, color="FF1E293B")
_BOLD_FONT = Font(name="PingFang SC", size=10, bold=True, color="FF0F172A")
_MUTED_FONT = Font(name="PingFang SC", size=9, color="FF64748B")
_WARN_FONT = Font(name="PingFang SC", size=10, bold=True, color="FF92400E")

_THIN = Side(style="thin", color="FFCBD5E1")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _vw(text: str) -> float:
    return sum(2.05 if unicodedata.east_asian_width(ch) in ("W", "F") else 1.0 for ch in text)


def _lines(text: str, width: float) -> int:
    if not text:
        return 1
    usable = max(8.0, width - 2.5)
    return max(1, sum(max(1, math.ceil((_vw(ln) * 1.08) / usable)) for ln in str(text).split("\n")))


def _banner(ws, max_col: int, title: str, subtitle: str) -> int:
    ws.views.sheetView[0].showGridLines = True
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    ws.cell(1, 1, title).font = _TITLE_FONT
    ws.cell(2, 1, subtitle).font = _MUTED_FONT
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 24
    return 4


def _table(
    ws,
    start_row: int,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths: Sequence[float],
    *,
    wrap_cols: set[int] | None = None,
    center_cols: set[int] | None = None,
    empty_msg: str = "当前未返回对应政策/项目记录。",
) -> int:
    wrap_cols = wrap_cols or set()
    center_cols = center_cols or set()
    ws.row_dimensions[start_row].height = 26
    for idx, (h, w) in enumerate(zip(headers, widths), start=1):
        ws.column_dimensions[get_column_letter(idx)].width = w
        c = ws.cell(start_row, idx, h)
        c.fill = _NAVY_FILL
        c.font = _HEADER_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = _BORDER
    if not rows:
        ws.merge_cells(start_row=start_row + 1, start_column=1, end_row=start_row + 1, end_column=len(headers))
        c = ws.cell(start_row + 1, 1, empty_msg)
        c.fill = _ZEBRA_FILL
        c.font = _MUTED_FONT
        for idx in range(1, len(headers) + 1):
            ws.cell(start_row + 1, idx).border = _BORDER
        ws.row_dimensions[start_row + 1].height = 24
        return start_row + 3
    cur = start_row + 1
    for r_i, row in enumerate(rows):
        zebra = r_i % 2 == 1
        max_ln = 1
        for c_i, val in enumerate(row, start=1):
            cell = ws.cell(cur, c_i, val if val not in (None, "") else "-")
            txt = str(cell.value)
            if "即将截止" in txt and c_i in (1, 2, 4, 5):
                cell.fill = _AMBER_FILL
            elif "申报开放中" in txt and c_i in (1, 2, 4, 5):
                cell.fill = _GOOD_FILL
            else:
                cell.fill = _ZEBRA_FILL if zebra else _WHITE_FILL
            cell.font = _BOLD_FONT if c_i == 1 else _BODY_FONT
            horiz = "center" if c_i in center_cols else ("right" if isinstance(val, (int, float)) else "left")
            cell.alignment = Alignment(horizontal=horiz, vertical="top" if c_i in wrap_cols else "center", wrap_text=(c_i in wrap_cols))
            cell.border = _BORDER
            if c_i in wrap_cols:
                max_ln = max(max_ln, _lines(txt, widths[c_i - 1]))
        ws.row_dimensions[cur].height = max(22, min(115, max_ln * 15 + 8))
        cur += 1
    return cur + 1


def build_policy_workbook(payload: Mapping[str, Any], output_path: str | pathlib.Path) -> pathlib.Path:
    """Write Policy Matching Pool, L3 Forensics & Opt-In L4 Threshold Workbook (.xlsx)."""
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    en = ds.get("enabled_modules") or {}
    dry_run = bool(ds.get("dry_run"))
    forensics = core.get("policy_forensics")
    deep_on = bool(
        forensics.get("deep_probe_enabled")
        if isinstance(forensics, Mapping) and "deep_probe_enabled" in forensics
        else en.get("deep_probe_enabled", True)
    )
    ext_on = bool(
        forensics.get("extended_enabled")
        if isinstance(forensics, Mapping) and "extended_enabled" in forensics
        else en.get("extended_enabled", True)
    )
    if not isinstance(forensics, Mapping):
        forensics = build_policy_forensics(
            payload, dry_run=dry_run, deep_probe_enabled=deep_on, extended_enabled=ext_on
        )
    model = core.get("policy_match") or build_policy_match_model(payload, dry_run=dry_run)
    hygiene = ds.get("data_hygiene") or {}
    hygiene_text = str(hygiene.get("summary_text") or "")

    wb = openpyxl.Workbook()

    # Sheet 1: 政策补贴与立项总览
    ws1 = wb.active
    ws1.title = "政策补贴与立项总览"
    sub1 = f"生成时间：{model['generated_at']} | 严禁承诺补贴资格，所有条目均为待核验线索" + (f" | 质检：{hygiene_text}" if hygiene_text else "")
    r = _banner(ws1, 3, f"{model['subject_name']} · 政策匹配与立项申报总览", sub1)
    ws1.merge_cells(start_row=r, start_column=1, end_row=r, end_column=3)
    wcell = ws1.cell(r, 1, "⚠️ 申报口径声明：匹配结果仅按关键词与属地汇总，不代表企业自动符合申报门槛或保证获批补贴。")
    wcell.fill = _AMBER_FILL
    wcell.font = _WARN_FONT
    ws1.row_dimensions[r].height = 24
    r += 2
    ws1.cell(r, 1, "一、核心指标 KPI").font = _SEC_FONT
    kpi_rows = [
        [k["label"], k["value"], k["hint"]]
        for k in model["kpis"]
        if ext_on or "扩展" not in str(k.get("label") or "")
    ]
    fk = forensics.get("summary_kpis") or {}
    kpi_rows.append(["政府层级主力", fk.get("top_gov_level", "-"), "按发文机构与地区归纳的政府层级结构"])
    kpi_rows.append(["主力激励主题", fk.get("top_theme", "-"), "政策/项目资助主题聚类首项"])
    if deep_on:
        kpi_rows.append([
            "资质/专利门槛核验",
            f"高企 {fk.get('hitech_count', 0)} / 荣誉 {fk.get('honor_count', 0)} / 发明授权 {fk.get('invention_lic') if fk.get('invention_lic') is not None else '-'}",
            "企业资质与专利门槛实证对照",
        ])
    r = _table(ws1, r + 1, ["指标名称", "当前值", "口径说明"], kpi_rows, [24, 28, 54], wrap_cols={3})
    ws1.cell(r, 1, "二、获批层级、归口与政府层级/主题分布").font = _SEC_FONT
    sub_rows = (
        [["企业获批层级", row["level"], row["count"]] for row in model["level_dist"]]
        + [["归口部门", row["agency"], row["count"]] for row in model["agency_stat"]]
        + [["年度获批", row["year"], row["count"]] for row in model["year_stat"]]
        + [["政策发文层级", row["level"], f"{row['count']}（约 {row['share_pct']}%）"] for row in (forensics.get("gov_level_split") or [])]
        + [["资助主题聚类", row["theme"], row["count"]] for row in (forensics.get("theme_clusters") or [])]
    )
    _table(ws1, r + 1, ["统计维度", "分类/机构/年份/主题", "数量/占比"], sub_rows, [22, 42, 20], center_cols={1, 3})
    ws1.freeze_panes = "A8"

    # Sheet 2 (Opt-in): 历年获批立项清单 — skipped when --basic-only (ext_on=False)
    if ext_on:
        ws2 = wb.create_sheet("历年获批立项清单")
        r2 = _banner(ws2, 5, f"{model['enterprise']} · 企业获批立项项目明细清单", f"立项公示明细共返回 {len(model['approved_list'])} 条（申报前请同步查重以防重复资助）")
        _table(
            ws2, r2,
            ["立项项目名称", "主管归口部门", "项目级别", "获批年份", "公示/资助金额"],
            [[a["project_name"], a["agency"], a["level"], a["year"], a["amount"]] for a in model["approved_list"]],
            [44, 26, 14, 12, 18],
            wrap_cols={1, 2}, center_cols={3, 4},
            empty_msg="当前企业主体未返回历史获批项目明细清单。",
        )
        ws2.freeze_panes = "A5"

    # Sheet 3: 政策与申报期期池
    ws3 = wb.create_sheet("政策与科技项目池" if ext_on else "政策检索与窗口期排查池")
    r3 = _banner(ws3, 6, f"关键词“{model['keyword']}” · 政策法规与申报期期分层池", "所有匹配项目状态默认标为“待核验”，须以当期官方申报指南为准")
    if ext_on:
        ws3.cell(r3, 1, "一、在报/相关科技项目检索池").font = _SEC_FONT
        r3 = _table(
            ws3, r3 + 1,
            ["项目名称", "归口部门", "适用区域", "资助范围", "申报期期", "窗口与核验状态"],
            [[t["name"], t["agency"], t["region"], t["grant_range"], t["window"], t.get("window_status") or t["match_status"]] for t in model["tech_projects"]],
            [34, 22, 16, 18, 22, 26],
            wrap_cols={1, 6}, empty_msg="当前关键词未命中科技项目目录线索。",
        )
    ws3.cell(r3, 1, "申报紧迫度倒计时队列（窗口分级）").font = _SEC_FONT
    r3 = _table(
        ws3, r3 + 1,
        ["窗口状态分级", "政策/项目名称", "发布/归口部门", "截止日期", "倒计时参考", "跟进建议"],
        [[q["window_tier"], q["title"], q["agency"], q["deadline"], q["days_display"], q["action"]] for q in (forensics.get("urgency_queue") or [])],
        [20, 38, 22, 14, 14, 34],
        wrap_cols={2, 3, 6}, center_cols={1, 4, 5},
    )
    ws3.cell(r3, 1, "政策检索样本明细").font = _SEC_FONT
    _table(
        ws3, r3 + 1,
        ["政策标题", "发布机构", "发布地区", "政策类型", "发布日期", "人工核验结论"],
        [[p["title"], p["agency"], p["region"], p["ptype"], p["pub_date"], p["status_note"]] for p in model["policies"]],
        [42, 24, 20, 14, 14, 28],
        wrap_cols={1, 6}, center_cols={4, 5},
    )
    ws3.freeze_panes = "A5"

    # Sheet 4: 申报口径与核验清单
    ws4 = wb.create_sheet("申报口径与核验清单")
    r4 = _banner(ws4, 3, "政策申报门槛自查与材料核验底稿", "申报前请逐项与主管部门公告核对")
    _table(
        ws4, r4,
        ["核验项目", "核查依据与范围说明", "当前状态"],
        [[c["item"], c["basis"], c["status"]] for c in model["checklist_rows"]] + [
            ["洞察要点：" + str(i.get("feature", "-")), str(i.get("evidence", "-")) + " — " + str(i.get("interpretation", "-")), "参考依据"]
            for i in model["insights"]
        ],
        [26, 66, 26],
        wrap_cols={2, 3},
    )
    ws4.freeze_panes = "A5"

    # Sheet 5 (Opt-in): L4 企业资质与专利门槛对照 — skipped completely when --no-deep-probe
    if deep_on:
        ws5 = wb.create_sheet("企业资质专利门槛核验")
        tp = forensics.get("threshold_probe") or {}
        ent_lbl = tp.get("enterprise") or model["enterprise"]
        r5 = _banner(
            ws5,
            3,
            f"{ent_lbl} · 申报门槛实证对照（高企/专精特新/发明专利）",
            "客观核对公开资质证书与专利存量，仅作前置条件线索对照，严禁承诺申报通过或获批资金。",
        )
        align_rows = [[x["threshold"], x["enterprise_fact"], x["alignment_note"]] for x in (forensics.get("threshold_alignment") or [])]
        empty_l4 = "未指定有效企业主体，当前仅完成关键词政策检索。" if not tp.get("probed") else "已完成资质与专利实证核验，暂无可对照条目。"
        r5 = _table(
            ws5, r5,
            ["政策常见前置门槛", "实证检出企业事实", "对照与复核提示"],
            align_rows,
            [26, 48, 52],
            wrap_cols={2, 3},
            empty_msg=empty_l4,
        )
        honors = list(tp.get("honors") or [])
        if honors:
            ws5.cell(r5, 1, f"实证检出荣誉资质与有效期明细（总计 {int(tp.get('honor_total') or len(honors))} 项）").font = _SEC_FONT
            _table(
                ws5, r5 + 1,
                ["荣誉资质名称", "认定级别 / 机关", "有效期限", "当前有效状态"],
                [
                    [
                        h.get("name"),
                        f"{h.get('level', '-')} / {h.get('authority', '-')}",
                        f"{h.get('begin_date') or '-'} ~ {h.get('end_date') or h.get('valid_until') or '-'}",
                        h.get("validity_status") or "-",
                    ]
                    for h in honors
                ],
                [28, 44, 24, 20],
                wrap_cols={1, 2}, center_cols={3, 4},
            )
        ws5.freeze_panes = "A5"

    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    return out
