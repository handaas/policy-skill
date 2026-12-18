#!/usr/bin/env python3
"""Deep L3 + L4 forensics for policy-skill.

L3 (0 extra MCP calls):
  - Declaration urgency countdown tiers (open window / closing soon / upcoming / expired archive)
  - Government level split (国家级 / 省级 / 市级 / 区县园区级)
  - Grant / incentive theme clustering

L4 (optional cross-MCP probe via policy_cross_probe.py):
  - Qualification + Patent threshold alignment (高新 / 专精特新 / 发明专利储备)
    strictly factual, zero subsidy approval promises.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from typing import Any, Dict, List, Mapping, Optional, Sequence

from policy_hygiene import format_region_text, normalize_level_label


_THEME_RULES: Sequence[tuple[str, Sequence[str]]] = (
    ("专精特新与梯度培育", ("专精特新", "小巨人", "单项冠军", "瞪羚", "独角兽", "优质中小企业")),
    ("高企认定与研发补助", ("高新技术", "高企", "研发费用", "加计扣除", "重点实验室", "工程技术研究中心", "技术创新")),
    ("资金奖补与金融贴息", ("补贴", "资助", "奖补", "贴息", "奖励", "资金", "专项资金", "贷款")),
    ("数字化转型与技改", ("数字化", "智能化", "工业互联网", "技术改造", "技改", "首台套", "智能制造")),
    ("知识产权与成果转化", ("专利", "知识产权", "成果转化", "标准制定", "产学研")),
    ("人才引进与培育", ("人才", "博士后", "领军", "高层次", "团队")),
    ("绿色低碳与节能环保", ("绿色", "低碳", "双碳", "节能", "环保", "新能源")),
    ("上市培育与资本支持", ("上市", "IPO", "北交所", "科创板", "股改", "股权融资")),
)


def _s(v: Any, default: str = "-") -> str:
    if v in (None, "", [], {}):
        return default
    t = " ".join(str(v).split())
    return t or default


def _infer_gov_level(agency: str, region: str, title: str) -> str:
    blob = f"{agency} {region} {title}"
    if any(k in blob for k in ("国家", "国务院", "部", "委", "中央", "全国", "工信部", "科技部", "财政部", "发改委")):
        if not any(p in agency for p in ("省", "市", "区", "县", "高新区", "经开区")):
            return "国家级"
    if any(k in blob for k in ("高新区", "经开区", "开发区", "示范区", "工业园", "产业园", "软件园", "园区", "自贸区")):
        return "园区/区县级"
    if any(k in blob for k in ("省", "自治区", "直辖市")) and not any(k in agency for k in ("市", "区", "县")):
        return "省级"
    if any(k in blob for k in ("市", "州", "盟")) and not any(k in agency for k in ("区", "县")):
        return "市级"
    if any(k in blob for k in ("区", "县")):
        return "园区/区县级"
    return "其他/待核层级"


def _extract_themes(text: str) -> List[str]:
    hits = [theme for theme, kws in _THEME_RULES if any(kw in text for kw in kws)]
    return hits or ["通用产业政策"]


def _build_dry_run_threshold_probe(enterprise: str) -> Dict[str, Any]:
    return {
        "enterprise": enterprise,
        "probed": True,
        "hitech_certs": [
            {"cert_no": "GR202444001234（样例）", "issue_date": "2024-12-01", "expire_date": "2027-12-01", "authority": "广东省高新技术企业认定管理工作领导小组"}
        ],
        "honors": [
            {"name": "省级专精特新中小企业（样例）", "level": "省级", "authority": "广东省工业和信息化厅", "valid_until": "2027-06-30"},
            {"name": "科技型中小企业（样例）", "level": "国家级", "authority": "科技部火炬中心", "valid_until": "2026-12-31"},
        ],
        "patent_stats": {"total": 42, "invention_lic": 11, "invention_app": 16, "utility": 12, "design": 3},
        "errors": [],
    }


def _evaluate_threshold_alignment(
    probe: Mapping[str, Any],
    keyword: str,
    policy_titles: Sequence[str],
) -> List[Dict[str, str]]:
    hitech = list(probe.get("hitech_certs") or [])
    honors = list(probe.get("honors") or [])
    pat = probe.get("patent_stats") or {}
    uniq_honors = list(
        dict.fromkeys(
            str(h.get("name") or "").strip()
            for h in honors
            if str(h.get("name") or "").strip() not in ("", "-")
        )
    )
    honor_names = "、".join(uniq_honors)
    blob = f"{keyword} " + " ".join(policy_titles)

    rows: List[Dict[str, str]] = []
    # 1. 高企资质（同时核查高企证书库与荣誉资质最新备案批次）
    honor_hitech = [h for h in honors if "高新技术企业" in str(h.get("name") or "")]
    latest_honor_ht = honor_hitech[0] if honor_hitech else None
    if latest_honor_ht and str(latest_honor_ht.get("validity_status") or "").startswith("在期有效"):
        ht_fact = (
            f"检出最新有效高企备案（有效期 {latest_honor_ht.get('begin_date', '-')} 至 {latest_honor_ht.get('end_date', '-')}，{latest_honor_ht.get('level', '国家级')}）；"
            f"历史高企证书库记录 {len(hitech)} 条"
        )
        ht_hint = "最新批次高企资质在期有效，满足高企前置门槛（申报前仍需核对当期官方公示证书编号）"
    elif hitech:
        ht_status = hitech[0].get("status", "-")
        ht_fact = f"检出 {len(hitech)} 条高企证书记录（最新编号 {hitech[0].get('cert_no', '-')}，有效期至 {hitech[0].get('expire_date', '-')}，状态：{ht_status}）"
        ht_hint = "具备高企存量事实线索（具体复审/有效状态需对照当期申报指南复核）"
    else:
        ht_fact = "未检出公开高新技术企业证书记录"
        ht_hint = "若目标政策要求高企前置资质，需补齐证书核验或优先评估高企认定通道"
    rows.append({"threshold": "高新技术企业前置门槛", "enterprise_fact": ht_fact, "alignment_note": ht_hint})

    # 2. 专精特新 / 荣誉资质
    honor_total = probe.get("honor_total") or len(honors)
    has_zjtx = any(k in honor_names for k in ("专精特新", "小巨人", "单项冠军"))
    if has_zjtx:
        hn_fact = f"检出荣誉资质共 {honor_total} 项（近期代表含：{honor_names[:60]}）"
        hn_hint = "存在专精特新/梯度培育资质线索，申报升级类专项时须核验梯度年限与复核有效期"
    elif honors:
        hn_fact = f"检出荣誉资质共 {honor_total} 项（近期代表含：{honor_names[:60]}），未见“专精特新/小巨人”字样"
        hn_hint = "具备高能级平台/中心类荣誉储备；若申报专精特新专项需另行核验中小企业梯度条件"
    else:
        hn_fact = "未检出公开荣誉资质记录"
        hn_hint = "若指南设置省级/国家级资质门槛，须由企业自查线下证书并按指南复核"
    rows.append({"threshold": "专精特新/荣誉资质门槛", "enterprise_fact": hn_fact, "alignment_note": hn_hint})

    # 3. 发明专利/IP 储备
    pt_tot = pat.get("total")
    inv_lic = pat.get("invention_lic")
    inv_app = pat.get("invention_app")
    if pt_tot is not None or inv_lic is not None:
        pt_fact = f"专利总数 {pt_tot if pt_tot is not None else '-'} 件（发明授权 {inv_lic if inv_lic is not None else '-'} 件 / 发明申请 {inv_app if inv_app is not None else '-'} 件）"
        if isinstance(inv_lic, int) and inv_lic >= 2:
            pt_hint = "公开记录存在多件发明授权，常规 I 类知识产权门槛具备核验基础（仍需核验有效性与主营业务相关性）"
        elif isinstance(pt_tot, int) and pt_tot > 0:
            pt_hint = "具备一定专利存量，涉及“I 类发明专利 >=2 件”类硬指标时需重点核验授权状态"
        else:
            pt_hint = "公开专利记录偏少，高企/专精特新等 IP 硬门槛需重点核实"
    else:
        pt_fact = "未获取到企业专利统计"
        pt_hint = "无法核对知识产权数量门槛，请人工补充专利权属与有效状态证明"
    rows.append({"threshold": "发明专利与知识产权门槛", "enterprise_fact": pt_fact, "alignment_note": pt_hint})

    if "专精特新" in blob or "高企" in blob or "研发" in blob:
        rows.append({
            "threshold": "研发投入占比和申报资格限制",
            "enterprise_fact": "公开接口不覆盖审计财报（研发费用占比/营收增速）与税务环保无违法证明",
            "alignment_note": "必须由财务与法务按当期申报指南逐项补充审计报告与信用核验，严禁承诺获批",
        })
    return rows


def build_policy_forensics(
    report: Mapping[str, Any],
    *,
    probe_result: Optional[Mapping[str, Any]] = None,
    dry_run: bool = False,
    deep_probe_enabled: bool = True,
    extended_enabled: bool = True,
) -> Dict[str, Any]:
    """Compute L3 declaration urgency/gov-level/theme clusters + L4 enterprise threshold matching."""
    subj = report.get("subject") or {}
    core = report.get("core_analysis") or {}
    ds = report.get("data_source") or {}
    keyword = _s(subj.get("keyword") or subj.get("matchKeyword"), "政策关键词")
    enterprise = _s(subj.get("enterprise"), "")

    try:
        as_of = dt.datetime.fromisoformat(str(ds.get("generated_at"))).date() if ds.get("generated_at") else dt.date.today()
    except (TypeError, ValueError):
        as_of = dt.date.today()

    search_rows = [dict(r) for r in (core.get("search_records") or []) if isinstance(r, Mapping)]
    tech_ext_raw = core.get("tech_projects_ext") if extended_enabled else None
    tech_items: List[Dict[str, Any]] = []
    if isinstance(tech_ext_raw, Mapping):
        for k in ("resultList", "projectList", "list", "items", "data"):
            if isinstance(tech_ext_raw.get(k), list):
                tech_items = [dict(x) for x in tech_ext_raw[k] if isinstance(x, Mapping)]
                break

    # 1. Declaration urgency countdown tiers
    urgency_queue: List[Dict[str, Any]] = []
    tier_counter: Counter = Counter()

    def _push_window(src: str, title: str, agency: str, region: str, status: str, days_left: Optional[int], deadline: str) -> None:
        tier_counter[status] += 1
        if status.startswith("即将截止"):
            prio = 0
            action = "高优核验指南并启动申报材料准备"
        elif status == "申报开放中":
            prio = 1
            action = "核对前置资质门槛并排期申报"
        elif status == "即将开放":
            prio = 2
            action = "提前准备审计与知识产权附件"
        elif "归档" in status or "截止" in status:
            prio = 4
            action = "仅作历史政策参照，等待新一轮申报通知"
        else:
            prio = 3
            action = "查阅主管部门原文核实当期申报截止日"
        urgency_queue.append({
            "priority": prio,
            "source": src,
            "title": title,
            "agency": agency,
            "region": region,
            "window_tier": status,
            "deadline": deadline or "-",
            "days_display": f"剩余 {days_left} 天" if (isinstance(days_left, int) and days_left >= 0) else (f"已过 {abs(days_left)} 天" if isinstance(days_left, int) else "-"),
            "action": action,
        })

    for t in tech_items:
        st = _s(t.get("_window_status"), "窗口日期待核")
        dl = _s(t.get("_norm_deadline") or t.get("declaredEndTime"), "-")[:10]
        days = t.get("_days_to_deadline")
        _push_window(
            "科技项目库",
            _s(t.get("name") or t.get("projectName") or t.get("title")),
            _s(t.get("agency") or t.get("department")),
            format_region_text(t.get("region") or t.get("address")),
            st,
            days if isinstance(days, int) else None,
            dl,
        )

    for p in search_rows:
        st = _s(p.get("_window_status"), "")
        days = p.get("_days_to_deadline")
        dl = _s(p.get("_norm_deadline"), "-")
        if not st:
            pub_s = _s(p.get("发布日期") or p.get("pnPublishDate"), "")
            m = re.search(r"(\d{4})-(\d{2})-(\d{2})", pub_s)
            if m:
                try:
                    pd = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                    age = (as_of - pd).days
                    st = "历史归档参考(>1年)" if age > 365 else "窗口日期待核(近期发文)"
                except ValueError:
                    st = "窗口日期待核"
            else:
                st = "窗口日期待核"
        _push_window(
            "政策检索",
            _s(p.get("政策标题") or p.get("标题") or p.get("pnTitle")),
            _s(p.get("发布机构") or p.get("pnAgency")),
            _s(p.get("地区") or p.get("pnRegion")),
            st,
            days if isinstance(days, int) else None,
            dl,
        )

    urgency_queue.sort(key=lambda x: (x["priority"], x["deadline"] == "-", x["deadline"]))

    # 2. Government level split (国家级 / 省级 / 市级 / 园区/区县级)
    gov_counter: Counter = Counter()
    for p in search_rows:
        lvl = _infer_gov_level(
            _s(p.get("发布机构") or p.get("pnAgency"), ""),
            _s(p.get("地区") or p.get("pnRegion"), ""),
            _s(p.get("政策标题") or p.get("pnTitle"), ""),
        )
        gov_counter[lvl] += 1
    for t in tech_items:
        lvl_code = normalize_level_label(t.get("declaredLevel") or t.get("projectLevel"))
        lvl = lvl_code if lvl_code in ("国家级", "省级", "市级", "区县/园区级") else _infer_gov_level(_s(t.get("agency"), ""), format_region_text(t.get("region")), _s(t.get("name"), ""))
        if lvl == "区县/园区级":
            lvl = "园区/区县级"
        gov_counter[lvl] += 1
    gov_total = sum(gov_counter.values())
    gov_level_split = [
        {"level": k, "count": v, "share_pct": round(v / gov_total * 100, 1) if gov_total else 0.0}
        for k, v in gov_counter.most_common()
    ]

    # 3. Grant / incentive theme clustering
    theme_counter: Counter = Counter()
    policy_titles: List[str] = []
    for p in search_rows:
        ttl = _s(p.get("政策标题") or p.get("标题") or p.get("pnTitle"), "")
        if ttl:
            policy_titles.append(ttl)
        for th in _extract_themes(f"{ttl} {p.get('政策类型') or ''}"):
            theme_counter[th] += 1
    for t in tech_items:
        ttl = _s(t.get("name") or t.get("projectName"), "")
        if ttl:
            policy_titles.append(ttl)
        for th in _extract_themes(ttl):
            theme_counter[th] += 1
    theme_clusters = [{"theme": k, "count": v} for k, v in theme_counter.most_common(10)]

    # 4. L4 Cross-MCP Enterprise Threshold Alignment
    if not deep_probe_enabled:
        threshold_probe: Dict[str, Any] = {"enterprise": enterprise, "probed": False, "hitech_certs": [], "honors": [], "patent_stats": {}, "errors": []}
        threshold_alignment: List[Dict[str, str]] = []
    elif probe_result is not None:
        threshold_probe = dict(probe_result)
        threshold_alignment = _evaluate_threshold_alignment(threshold_probe, keyword, policy_titles) if threshold_probe.get("probed") else []
    elif dry_run and enterprise:
        threshold_probe = _build_dry_run_threshold_probe(enterprise)
        threshold_alignment = _evaluate_threshold_alignment(threshold_probe, keyword, policy_titles)
    else:
        threshold_probe = {"enterprise": enterprise, "probed": False, "hitech_certs": [], "honors": [], "patent_stats": {}, "errors": []}
        threshold_alignment = []

    open_cnt = tier_counter.get("申报开放中", 0)
    soon_cnt = tier_counter.get("即将截止(<=14天)", 0)
    exp_cnt = sum(v for k, v in tier_counter.items() if "截止" in k or "归档" in k)

    return {
        "deep_probe_enabled": bool(deep_probe_enabled),
        "extended_enabled": bool(extended_enabled),
        "as_of": as_of.isoformat(),
        "urgency_tiers": [{"tier": k, "count": v} for k, v in tier_counter.most_common()],
        "urgency_queue": urgency_queue[:30],
        "gov_level_split": gov_level_split,
        "theme_clusters": theme_clusters,
        "threshold_probe": threshold_probe,
        "threshold_alignment": threshold_alignment,
        "summary_kpis": {
            "open_windows": open_cnt,
            "closing_soon": soon_cnt,
            "expired_archive": exp_cnt,
            "top_gov_level": gov_level_split[0]["level"] if gov_level_split else "-",
            "top_theme": theme_clusters[0]["theme"] if theme_clusters else "-",
            "hitech_count": len(threshold_probe.get("hitech_certs") or []) if deep_probe_enabled else 0,
            "honor_count": int(threshold_probe.get("honor_total") or len(threshold_probe.get("honors") or [])) if deep_probe_enabled else 0,
            "invention_lic": (threshold_probe.get("patent_stats") or {}).get("invention_lic") if deep_probe_enabled else None,
        },
    }
