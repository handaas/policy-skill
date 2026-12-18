#!/usr/bin/env python3
"""Domain data model for policy-skill deliverables (4-Sheet Subsidy Pool Workbook & Matching Board HTML)."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Mapping

from policy_hygiene import format_grant_yuan, format_region_text, normalize_level_label, normalize_progress_label


def _num(val: Any) -> int:
    if val is None or isinstance(val, bool):
        return 0
    text = str(val).replace(",", "").strip()
    m = re.search(r"-?\d+", text)
    if not m:
        return 0
    try:
        return int(m.group(0))
    except ValueError:
        return 0


def _text(val: Any, default: str = "-") -> str:
    if val is None:
        return default
    t = " ".join(str(val).split())
    return t if t else default


def _parse_approved_list(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return []
    items = []
    for k in ("resultList", "projectList", "list", "items", "data"):
        if isinstance(raw.get(k), list):
            items = raw[k]
            break
    out: List[Dict[str, Any]] = []
    _LEVEL_MAP = {"1": "国家级", "2": "省级", "3": "市级", "4": "区县/园区级"}
    for item in items:
        if not isinstance(item, Mapping):
            continue
        raw_lvl = _text(item.get("projectLevel") or item.get("level"))
        lvl_cn = _LEVEL_MAP.get(raw_lvl, raw_lvl)
        out.append({
            "project_name": _text(item.get("projectName") or item.get("title") or item.get("name")),
            "agency": _text(item.get("projectAgency") or item.get("agency") or item.get("department") or item.get("pubAgency")),
            "level": lvl_cn,
            "year": _text(item.get("ppeReleasedYear") or item.get("year") or item.get("approvedYear") or item.get("pubDate")),
            "amount": _text(item.get("grantAmount") or item.get("amount") or item.get("subsidyAmount") or "未公示金额"),
        })
    return out


def _parse_tech_projects(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, Mapping):
        return []
    items = []
    for k in ("resultList", "projectList", "list", "items", "data"):
        if isinstance(raw.get(k), list):
            items = raw[k]
            break
    out: List[Dict[str, Any]] = []
    for item in items:
        if not isinstance(item, Mapping):
            continue
        start_t = _text(item.get("declaredStartTime") or item.get("declaredBeginTime"))[:10]
        end_t = _text(item.get("_norm_deadline") or item.get("declaredEndTime"))[:10]
        grant_max = item.get("maxGrantMount")
        grant_min = item.get("minGrantMount")
        if grant_min not in (None, "", 0, "0") and grant_max not in (None, "", 0, "0"):
            grant_str = f"{format_grant_yuan(grant_min).replace('最高 ', '')} ~ {format_grant_yuan(grant_max).replace('最高 ', '')}"
        else:
            grant_str = format_grant_yuan(grant_max)
        prog_cn = normalize_progress_label(item.get("projectProgress") or item.get("status")) or "-"
        lvl_cn = normalize_level_label(item.get("declaredLevel") or item.get("projectLevel"))
        out.append({
            "name": _text(item.get("name") or item.get("projectName") or item.get("title")),
            "region": format_region_text(item.get("region") or item.get("address")),
            "agency": _text(item.get("agency") or item.get("department")),
            "level": lvl_cn,
            "progress": prog_cn,
            "window_status": _text(item.get("_window_status"), prog_cn),
            "grant_range": grant_str,
            "window": f"{start_t} ~ {end_t}" if (start_t != "-" or end_t != "-") else "-",
            "match_status": "待核验/需按主管部门当期申报指南复核",
        })
    return out


def build_policy_match_model(payload: Mapping[str, Any], *, dry_run: bool = False) -> Dict[str, Any]:
    """Build normalized Policy Matching Pool, Approved Projects & Declaration Verification model."""
    subject = dict(payload.get("subject") or {})
    core = dict(payload.get("core_analysis") or {})
    ds = dict(payload.get("data_source") or {})

    keyword = _text(subject.get("keyword") or subject.get("matchKeyword"), "政策关键词")
    enterprise = _text(subject.get("enterprise"), "未指定企业")
    approved_stats = dict(core.get("approved_stats") or {}) if isinstance(core.get("approved_stats"), Mapping) else {}
    level_dist = [dict(r) for r in (core.get("level_dist") or []) if isinstance(r, Mapping)]
    agency_stat = [dict(r) for r in (core.get("agency_stat") or []) if isinstance(r, Mapping)]
    year_stat = [dict(r) for r in (core.get("year_project_stat") or []) if isinstance(r, Mapping)]
    type_dist = [dict(r) for r in (core.get("type_dist") or []) if isinstance(r, Mapping)]
    keyword_freq = [dict(r) for r in (core.get("keyword_freq") or []) if isinstance(r, Mapping)]
    monthly_trend = [dict(r) for r in (core.get("monthly_trend") or []) if isinstance(r, Mapping)]
    policies = [dict(r) for r in (core.get("search_records") or []) if isinstance(r, Mapping)]

    en = ds.get("enabled_modules") or {}
    ext_on = bool(en.get("extended_enabled", True))
    approved_ext = _parse_approved_list(core.get("approved_projects_ext")) if ext_on else []
    tech_ext = _parse_tech_projects(core.get("tech_projects_ext")) if ext_on else []
    metrics = [dict(m) for m in (payload.get("metrics") or []) if isinstance(m, Mapping)]
    insights = [dict(i) for i in (payload.get("insights") or []) if isinstance(i, Mapping)]

    policy_rows = []
    for p in policies:
        title = _text(p.get("政策标题") or p.get("标题"))
        ptype = _text(p.get("政策类型"))
        rel = _text(p.get("相关性"), "仅关键词命中")
        dup = _text(p.get("重复标记"), "去重样本")
        policy_rows.append({
            "title": title,
            "agency": _text(p.get("发布机构")),
            "region": _text(p.get("地区")),
            "ptype": ptype,
            "pub_date": _text(p.get("发布日期")),
            "relevance": rel,
            "dup_flag": dup,
            "status_note": "待核验/需按主管部门当期申报指南复核",
        })

    # Checklist table derived from retrieved policy types & agencies (zero ungrounded guarantee)
    checklist_rows = [
        {"item": "申报资格合规核验", "basis": "对照申报指南主体资质（高企/专精特新/规模/行业代码）", "status": "待核验（禁止默认符合条件）"},
        {"item": "地域与归口部门核对", "basis": f"匹配目标：{enterprise}；优先关注属地工信/科技/发改通知", "status": "待核验"},
        {"item": "申报窗口期与重复资助查重", "basis": "核查历史已获批项目清单与新申报指南排他条款", "status": "待核验"},
        {"item": "机械词频边界说明", "basis": "关键词正文计数仅反映字面共现，不等同资金确定性或主题", "status": "口径说明"},
    ]

    disclosures: List[str] = [
        "【严禁兜底或承诺补贴】所有匹配政策与科技项目清单均标注“待核验/需按主管部门当期申报指南复核”，严禁声称必然通过审核或确定可获得财政资金。",
        "高频词统计为固定词表机械计数（同义词未合并），政策检索命中总数若达 10000 常为公开检索截断上限。",
    ]
    if dry_run or ds.get("dry_run"):
        disclosures.append("当前为 dry-run 样例模式，明细条与获批清单扩展接口需通过非 dry-run 实测取得。")

    total_approved = sum(_num(r.get("项目数")) for r in level_dist)
    kpis = [
        {"label": "检索政策关键词", "value": keyword, "hint": f"关联核验主体：{enterprise}"},
        {"label": "获批项目累计(全量统计)", "value": str(total_approved) if total_approved else "-", "hint": f"国家 {_text(approved_stats.get('国家级项目数'))} / 省 {_text(approved_stats.get('省级项目数'))}"},
        {"label": "纳入政策样本", "value": f"{len(policy_rows)} 条", "hint": f"含申报指南 {sum(1 for r in policy_rows if r['ptype']=='申报指南')} 条"},
    ]
    if ext_on:
        kpis.append({"label": "科技项目 / 获批立项明细", "value": f"{len(tech_ext)} / {len(approved_ext)}", "hint": "科技项目申报池与企业获批明细全量条数"})

    return {
        "keyword": keyword,
        "enterprise": enterprise,
        "subject_name": f"{keyword}" if enterprise == "未指定企业" else f"{enterprise} · {keyword}",
        "generated_at": _text(ds.get("generated_at")),
        "dry_run": bool(dry_run or ds.get("dry_run")),
        "kpis": kpis,
        "approved_stats": [{"label": str(k), "value": _text(v)} for k, v in approved_stats.items()],
        "level_dist": [{"level": _text(r.get("层级")), "count": _num(r.get("项目数"))} for r in level_dist],
        "agency_stat": [{"agency": _text(r.get("主管机构")), "count": _num(r.get("项目数量"))} for r in agency_stat],
        "year_stat": sorted([{"year": _text(r.get("年份")), "count": _num(r.get("获批项目数"))} for r in year_stat], key=lambda x: x["year"]),
        "type_dist": [{"ptype": _text(r.get("政策类型")), "count": _num(r.get("数量"))} for r in type_dist],
        "keyword_freq": [{"term": _text(r.get("主题词")), "count": _num(r.get("出现次数"))} for r in keyword_freq],
        "monthly_trend": sorted([{"month": _text(r.get("月份")), "count": _num(r.get("政策数量"))} for r in monthly_trend], key=lambda x: x["month"]),
        "policies": policy_rows,
        "approved_list": approved_ext,
        "tech_projects": tech_ext,
        "checklist_rows": checklist_rows,
        "metrics": metrics,
        "insights": insights,
        "disclosures": disclosures,
    }
