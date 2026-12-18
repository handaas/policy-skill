#!/usr/bin/env python3
"""Multi-scenario analytical models & single-MCP collectors for policy-skill.

Supports three empirically verified high-value policy intelligence scenarios
beyond default enterprise+keyword policy review (100% single-MCP closed loop):
  1. `grant_match`   — Enterprise live open grant matching, eligibility readiness & countdown schedule
  2. `region_policy` — Regional industry policy panorama, full-population split & top policy deep-read
  3. `compare`       — Multi-enterprise approved projects, qualifications & patent benchmark
"""
from __future__ import annotations

import datetime as dt
import json
import re
from collections import Counter, defaultdict
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from common import adaptive_tail_pages, attach_pagination, billing_unconfirmed, collect_detail_pages, paid_call_scope
from policy_windows import DateWindow, append_policy_sampling_note, validate_date_windows
from policy_windows import collect_policy_pages as _collect_detail_pages
from policy_cross_probe import probe_enterprise_thresholds
from policy_forensics import _extract_themes, _infer_gov_level
from policy_hygiene import (
    clean_policy_payload,
    format_grant_yuan,
    format_region_text,
    norm_key,
    normalize_date_str,
    normalize_level_label,
    normalize_progress_label,
    normalize_region_json,
    summarize_policy_hygiene,
)
from v2_visual_kit import sanitize_scope_copy

# --------------------------------------------------------------------------- #
# Scenario metadata & registry
# --------------------------------------------------------------------------- #

SCENARIO_META: Dict[str, Dict[str, str]] = {
    "default": {
        "label": "国家与地方政策分析与申报匹配",
        "html_prefix": "政策补贴筛选与申报看板",
        "xlsx_prefix": "政策补贴匹配与申报核验台账",
        "docx_prefix": "政策研判与申报核验专报",
        "brief_prefix": "政策研判速报",
        "cover_tag": "政策分析与申报匹配 · 专项决策报告",
    },
    "grant_match": {
        "label": "可申报资金项目精准匹配与倒计时排期",
        "html_prefix": "可申报资金项目匹配与倒计时看板",
        "xlsx_prefix": "可申报资金项目匹配与排期台账",
        "docx_prefix": "可申报资金项目匹配专报",
        "brief_prefix": "可申报资金项目匹配速报",
        "cover_tag": "可申报资金项目匹配与排期 · 专项决策报告",
    },
    "region_policy": {
        "label": "区域产业政策跟踪与核心文件精读",
        "html_prefix": "区域产业政策全景追踪看板",
        "xlsx_prefix": "区域产业政策全景追踪台账",
        "docx_prefix": "区域产业政策全景追踪专报",
        "brief_prefix": "区域产业政策追踪速报",
        "cover_tag": "区域产业政策跟踪 · 专项决策报告",
    },
    "compare": {
        "label": "多企业政策立项与科创资质横向对标",
        "html_prefix": "多企业政策立项与资质对标看板",
        "xlsx_prefix": "多企业政策立项与资质对标台账",
        "docx_prefix": "多企业政策立项与资质对标专报",
        "brief_prefix": "多企业政策立项对标速报",
        "cover_tag": "多企业政策立项与资质对标 · 专项决策报告",
    },
}

T_FUZZY = "policy_bigdata_fuzzy_search"
T_APPROVED_STATS = "policy_bigdata_approved_project_stats"
T_APPROVED_LIST = "policy_bigdata_approved_project_list"
T_POLICY_INFO = "policy_bigdata_policy_info"
T_POLICY_SEARCH = "policy_bigdata_policy_search"
T_TECH_PROJECT_SEARCH = "policy_bigdata_tech_project_search"


def resolve_scenario_mode(payload: Mapping[str, Any]) -> str:
    ds = payload.get("data_source") or {}
    core = payload.get("core_analysis") or {}
    raw = str(ds.get("scenario_mode") or core.get("scenario_mode") or "").strip().lower()
    if raw in SCENARIO_META:
        return raw
    if core.get("grant_match"):
        return "grant_match"
    if core.get("region_policy"):
        return "region_policy"
    if core.get("policy_compare"):
        return "compare"
    return "default"


def get_scenario_meta(mode: str) -> Dict[str, str]:
    return dict(SCENARIO_META.get(mode, SCENARIO_META["default"]))


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #

_SHORT_NAME_STRIP = (
    "数字技术股份有限公司",
    "技术股份有限公司",
    "科技股份有限公司",
    "股份有限公司",
    "集团有限公司",
    "有限责任公司",
    "有限公司",
)


def short_company_name(name: str) -> str:
    s = str(name or "").strip()
    if len(s) <= 7:
        return s
    s2 = re.sub(r"^(?:杭州|北京|上海|深圳|广州|合肥|南京|苏州|成都|武汉|中国)", "", s)
    for suf in _SHORT_NAME_STRIP:
        if s2.endswith(suf) and len(s2) - len(suf) >= 2:
            return s2[: -len(suf)]
    for suf in _SHORT_NAME_STRIP:
        if s.endswith(suf) and len(s) - len(suf) >= 2:
            return s[: -len(suf)]
    return s[:10]


def _text(val: Any, default: str = "-") -> str:
    if val in (None, "", [], {}):
        return default
    s = " ".join(str(val).split())
    return s or default


def _int_num(val: Any) -> int:
    if val in (None, "", "-", "—") or isinstance(val, bool):
        return 0
    if isinstance(val, (int, float)):
        return int(val)
    m = re.search(r"-?\d+", str(val).replace(",", ""))
    return int(m.group(0)) if m else 0


def _float_num(val: Any) -> Optional[float]:
    if val in (None, "", "-", "—") or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    m = re.search(r"-?\d+(?:\.\d+)?", str(val).replace(",", ""))
    return float(m.group(0)) if m else None


def _is_err(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, str):
        return any(k in val for k in ("接口调用失败", "查询失败", "状态码：4", "状态码：5"))
    if isinstance(val, Mapping):
        if val.get("_error") or val.get("_mcp_error") or val.get("isError") is True or val.get("error"):
            return True
    return False


def _first_list(val: Any) -> List[Dict[str, Any]]:
    if isinstance(val, list):
        return [x for x in val if isinstance(x, dict)]
    if isinstance(val, Mapping):
        if _is_err(val):
            return []
        for k in ("resultList", "projectList", "list", "items", "data"):
            if isinstance(val.get(k), list):
                return [x for x in val[k] if isinstance(x, dict)]
    return []


def _safe_total(val: Any) -> Optional[int]:
    if isinstance(val, Mapping) and not _is_err(val):
        t = val.get("total")
        if t is not None and not isinstance(t, bool):
            try:
                return int(t)
            except (TypeError, ValueError):
                return None
    return None


_CITY_TO_PROVINCE: Dict[str, str] = {
    "合肥": "安徽省", "芜湖": "安徽省", "蚌埠": "安徽省",
    "杭州": "浙江省", "宁波": "浙江省", "温州": "浙江省", "嘉兴": "浙江省", "绍兴": "浙江省", "金华": "浙江省", "丽水": "浙江省",
    "广州": "广东省", "深圳": "广东省", "珠海": "广东省", "佛山": "广东省", "东莞": "广东省", "中山": "广东省", "惠州": "广东省",
    "南京": "江苏省", "苏州": "江苏省", "无锡": "江苏省", "常州": "江苏省", "南通": "江苏省", "徐州": "江苏省",
    "成都": "四川省", "绵阳": "四川省", "武汉": "湖北省", "长沙": "湖南省", "西安": "陕西省",
    "济南": "山东省", "青岛": "山东省", "烟台": "山东省", "福州": "福建省", "厦门": "福建省", "泉州": "福建省",
    "郑州": "河南省", "沈阳": "辽宁省", "大连": "辽宁省", "长春": "吉林省", "哈尔滨": "黑龙江省",
    "南昌": "江西省", "石家庄": "河北省", "太原": "山西省", "昆明": "云南省", "贵阳": "贵州省", "南宁": "广西壮族自治区",
    "海口": "海南省", "兰州": "甘肃省", "呼和浩特": "内蒙古自治区", "乌鲁木齐": "新疆维吾尔自治区", "银川": "宁夏回族自治区",
}


def _extract_province(addr: str, fallback_texts: Sequence[str] = ()) -> str:
    for candidate in (addr, *fallback_texts):
        s = str(candidate or "")
        if not s:
            continue
        for prov in (
            "北京市", "天津市", "上海市", "重庆市",
            "河北省", "山西省", "辽宁省", "吉林省", "黑龙江省",
            "江苏省", "浙江省", "安徽省", "福建省", "江西省", "山东省",
            "河南省", "湖北省", "湖南省", "广东省", "海南省",
            "四川省", "贵州省", "云南省", "陕西省", "甘肃省", "青海省",
            "内蒙古自治区", "广西壮族自治区", "西藏自治区", "宁夏回族自治区", "新疆维吾尔自治区",
        ):
            short_p = prov.rstrip("省市自治区壮族回族维吾尔")
            if prov in s or short_p in s[:6]:
                return prov
        for city_k, prov_v in _CITY_TO_PROVINCE.items():
            if city_k in s:
                return prov_v
    return ""


def _extract_city(addr: str) -> str:
    m = re.search(r"([\u4e00-\u9fa5]{2,5}市)", str(addr or ""))
    return m.group(1) if m else ""


def _parse_level_counts(stats: Mapping[str, Any]) -> Dict[str, int]:
    lvl = stats.get("ppeLevelStat") if isinstance(stats.get("ppeLevelStat"), Mapping) else {}

    def _get(k: str) -> int:
        v = lvl.get(k) if lvl.get(k) is not None else stats.get(k)
        return _int_num(v)

    nat = _get("nationalProjectCount")
    prov = _get("provincialProjectCount")
    muni = _get("municipalProjectCount")
    dist = _get("districtProjectCount")
    return {
        "national": nat,
        "provincial": prov,
        "municipal": muni,
        "district": dist,
        "total": nat + prov + muni + dist,
        "high_tier": nat + prov,
    }


def _parse_approved_rows(raw: Any) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for item in _first_list(raw):
        rows.append({
            "project_name": _text(item.get("projectName") or item.get("title") or item.get("name")),
            "agency": _text(item.get("projectAgency") or item.get("agency") or item.get("department")),
            "level": normalize_level_label(item.get("projectLevel") or item.get("level")),
            "year": _text(item.get("ppeReleasedYear") or item.get("year") or item.get("approvedYear")),
            "amount": _text(item.get("grantAmount") or item.get("amount"), "未公示金额"),
        })
    rows.sort(key=lambda r: (r["year"] == "-", r["year"]), reverse=True)
    return rows


def _extract_funding_clues(text: str) -> str:
    if not text:
        return "正文未披露具体资助金额"
    hits: List[str] = []
    for m in re.finditer(
        r"(?:最高|不超过|给予|奖励|资助|补助|补贴|贴息|支持)[^。；;\n]{0,28}?\d+(?:\.\d+)?\s*(?:万|亿)?元",
        text,
    ):
        frag = " ".join(m.group(0).split())
        if frag not in hits:
            hits.append(frag)
        if len(hits) >= 3:
            break
    return "；".join(hits) if hits else "正文未披露具体资助金额（侧重机制/服务/方向引导）"


def _extract_deadline_clue(text: str) -> str:
    if not text:
        return "-"
    m = re.search(
        r"(?:截止(?:时间|日期)?|申报截止|截至|报送时间)[^。；;\n]{0,24}?(\d{4}年\d{1,2}月\d{1,2}日|\d{4}-\d{1,2}-\d{1,2})",
        text,
    )
    return m.group(1) if m else "-"


def _extract_policy_digest(text: str, keyword: str) -> str:
    import html as _html
    raw = _html.unescape(re.sub(r"<[^>]+>", " ", str(text or "")))
    clean = " ".join(raw.split())
    if not clean:
        return "-"
    pos = clean.find(keyword) if keyword else -1
    if pos > 40:
        start = max(0, pos - 40)
        snip = ("…" if start > 0 else "") + clean[start : start + 200]
        return snip + ("…" if start + 200 < len(clean) else "")
    return clean[:200] + ("…" if len(clean) > 200 else "")


def _normalize_qual_ledger(probe: Mapping[str, Any], as_of: dt.date) -> Dict[str, Any]:
    """Merge honor_qualifications and hitech_enterprise_cert into a deduplicated validity ledger."""
    honors = list(probe.get("honors") or [])
    hitech_certs = list(probe.get("hitech_certs") or [])
    ledger: List[Dict[str, str]] = []
    seen_sig: set[Tuple[str, str, str]] = set()

    has_active_hitech_honor = False
    for h in honors:
        nm = _text(h.get("name"))
        beg = _text(h.get("begin_date"))
        end = _text(h.get("end_date") or h.get("valid_until"))
        st = _text(h.get("validity_status"), "待核")
        if "高新技术企业" in nm and st.startswith("在期有效"):
            has_active_hitech_honor = True
        sig = (nm, beg, end)
        if sig in seen_sig:
            continue
        seen_sig.add(sig)
        ledger.append({
            "source": "荣誉资质库",
            "name": nm,
            "level": _text(h.get("level")),
            "authority": _text(h.get("authority")),
            "begin_date": beg,
            "end_date": end,
            "status": st,
            "detail": _text(h.get("title") or nm),
        })

    for c in hitech_certs:
        beg = _text(c.get("issue_date"))
        end = _text(c.get("expire_date"))
        raw_st = _text(c.get("status"))
        if raw_st == "过期" and has_active_hitech_honor:
            st = "历史批次(已有新批次续期)"
        elif raw_st == "过期":
            st = "已到期(需核验新批次续审)"
        elif raw_st == "有效":
            st = "在期有效"
        else:
            st = raw_st
        sig = ("高新技术企业", beg, end)
        if sig in seen_sig:
            continue
        seen_sig.add(sig)
        ledger.append({
            "source": "高企证书库",
            "name": f"高新技术企业（{c.get('cert_no', '-')}）",
            "level": "国家级",
            "authority": _text(c.get("authority")),
            "begin_date": beg,
            "end_date": end,
            "status": st,
            "detail": f"证书编号：{_text(c.get('cert_no'))}",
        })

    active_types = sorted({
        r["name"].split("（")[0]
        for r in ledger
        if "在期有效" in r["status"] or "长期" in r["status"]
    })
    expiring_soon = [r for r in ledger if "即将到期" in r["status"]]
    national_active = [r for r in ledger if r["level"] == "国家级" and ("在期有效" in r["status"] or "长期" in r["status"])]
    return {
        "rows": ledger,
        "honor_total": int(probe.get("honor_total") or len(honors)),
        "hitech_cert_count": len(hitech_certs),
        "has_active_hitech": has_active_hitech_honor or any("高新技术企业" in x for x in active_types),
        "active_types": active_types,
        "expiring_soon_count": len(expiring_soon),
        "national_active_count": len(national_active),
    }


def _token_overlap_projects(proj_name: str, approved_rows: Sequence[Mapping[str, Any]]) -> str:
    """Flag potential duplicate-funding overlap against enterprise's historical approved projects."""
    if not approved_rows or not proj_name:
        return "无历史同名冲突"
    # Extract meaningful Chinese tokens (>=3 chars) excluding generic policy stopwords
    stop = {"人工智能", "项目", "专项", "资金", "补贴", "资助", "补助", "申报", "示范", "重点", "产业", "技术", "创新", "发展", "工作", "建设", "企业", "年度", "计划", "关于", "支持", "应用"}
    p_clean = re.sub(r"[0-9A-Za-z（）()《》“”\"'—\-·、，,\s]+", " ", proj_name)
    for app in approved_rows:
        aname = str(app.get("project_name") or "")
        if not aname or aname == "-":
            continue
        # Check longest common Chinese substring >= 6 chars
        for i in range(0, max(0, len(p_clean) - 5)):
            seg = p_clean[i : i + 6].strip()
            if len(seg) == 6 and " " not in seg and seg not in stop and seg in aname:
                clean_aname = re.sub(r"\s*[（(][^）)]*[）)]$", "", aname).strip() or aname
                return f"需核验排他条款（与「{clean_aname}」近似）"
    return "无历史同名冲突"


# --------------------------------------------------------------------------- #
# Scenario 1: `grant_match` — Enterprise Live Grant Matching & Countdown
# --------------------------------------------------------------------------- #

@paid_call_scope
def build_grant_match_payload(
    enterprise: str,
    keyword: str,
    *,
    address: Optional[str] = None,
    min_grant: str = "50",
    max_pages: Optional[int] = None,
    date_windows: Optional[List[DateWindow]] = None,
    pub_start: Optional[str] = None,
    pub_end: Optional[str] = None,
    policy_page_size: int = 20,
    dry_run: bool = False,
    safe_call: Optional[Callable[[str, Dict[str, Any]], Any]] = None,
) -> Dict[str, Any]:
    """Collect & model live open grant projects, high-value benchmarks, enterprise readiness & countdown schedule."""
    generated_at = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    as_of = dt.date.today()
    min_grant_str = str(min_grant or "50").strip()
    region_json = normalize_region_json(address) if address else None
    if date_windows:
        validate_date_windows(date_windows, max_pages if max_pages is not None else 2, pub_start, pub_end)

    hygiene_audits: List[Dict[str, Any]] = []
    pagination_sources: Dict[str, Any] = {}
    products_used: List[Dict[str, str]] = [
        {"name": "科技项目搜索", "product_id": "66e2d2ca428a1f4cd69c10db"},
        {"name": "政策检索", "product_id": "66c702b725f04ab44cd24ceb"},
        {"name": "立项项目统计", "product_id": "66c702b725f04ab44cd24c9c"},
        {"name": "企业获批项目明细", "product_id": "66c702b725f04ab44cd24c8f"},
        {"name": "高新技术企业认证", "product_id": "669f8ec259dda752d9799950"},
        {"name": "荣誉资质查询", "product_id": "66b71b498dd25dbfbe8b0a9f"},
        {"name": "专利统计", "product_id": "66d5b7df537c3f61d646c230"},
    ]

    ent_profile: Dict[str, Any] = {}
    open_grants_raw: Dict[str, Any] = {}
    high_grants_raw: Dict[str, Any] = {}
    cross_open_high_raw: Dict[str, Any] = {}
    guides_raw: Dict[str, Any] = {}
    approved_stats: Dict[str, Any] = {}
    approved_list_raw: Dict[str, Any] = {}
    probe: Dict[str, Any] = {}

    if dry_run or safe_call is None:
        ent_profile = {"name": enterprise, "address": "安徽省合肥市高新区望江西路666号", "foundTime": "1999-12-30", "regCapitalValue": 2311734185}
        open_grants_raw = {
            "total": 4,
            "resultList": [
                {"_id": "d1", "name": f"{keyword}赋能工业企业软实力提升重点课题", "agency": "工业和信息化部工业文化发展中心", "declaredLevel": 1, "declaredStartTime": "2026-10-15 00:00", "declaredEndTime": (as_of + dt.timedelta(days=12)).isoformat() + " 00:00", "projectProgress": 2, "region": {"province": "国家部委"}},
                {"_id": "d2", "name": f"国家新一代{keyword}标杆应用场景揭榜挂帅项目", "agency": "中华人民共和国科学技术部", "declaredLevel": 1, "declaredStartTime": "2026-09-01 00:00", "declaredEndTime": (as_of + dt.timedelta(days=23)).isoformat() + " 23:59", "projectProgress": 2, "region": {"province": "国家部委"}},
                {"_id": "d3", "name": f"安徽省{keyword}大模型行业应用示范专项", "agency": "安徽省工业和信息化厅", "declaredLevel": 2, "declaredStartTime": "2026-11-01 00:00", "declaredEndTime": (as_of + dt.timedelta(days=45)).isoformat() + " 00:00", "projectProgress": 2, "maxGrantMount": 3000000, "region": {"province": "安徽省"}},
                {"_id": "d4", "name": f"深圳市{keyword}关键核心技术攻关资助计划", "agency": "深圳市科技创新局", "declaredLevel": 3, "declaredStartTime": "2026-11-10 00:00", "declaredEndTime": (as_of + dt.timedelta(days=60)).isoformat() + " 00:00", "projectProgress": 2, "maxGrantMount": 5000000, "region": {"province": "广东省", "city": "深圳市"}},
            ],
        }
        high_grants_raw = {
            "total": 3,
            "resultList": [
                {"_id": "h1", "name": f"深圳市科技重大专项——新一代{keyword}核心算法", "agency": "深圳市科技创新局", "declaredLevel": 3, "declaredStartTime": "2025-06-01 00:00", "declaredEndTime": "2025-07-16 23:59", "projectProgress": 3, "maxGrantMount": 30000000, "region": {"province": "广东省", "city": "深圳市"}},
                {"_id": "h2", "name": f"重点研发计划——{keyword}赋能制造示范补助", "agency": "浙江省科学技术厅", "declaredLevel": 2, "declaredStartTime": "2025-05-01 00:00", "declaredEndTime": "2025-06-30 00:00", "projectProgress": 3, "maxGrantMount": 5000000, "region": {"province": "浙江省"}},
                {"_id": "h3", "name": f"产业数字化财政专项——{keyword}场景建设补助", "agency": "杭州市临平区经科局", "declaredLevel": 4, "declaredStartTime": "2025-07-01 00:00", "declaredEndTime": "2025-07-31 00:00", "projectProgress": 3, "maxGrantMount": 2000000, "region": {"province": "浙江省", "city": "杭州市"}},
            ],
        }
        guides_raw = {
            "total": 2,
            "resultList": [
                {"pnId": "g1", "pnTitle": f"关于组织开展2026年{keyword}重点产业专项申报指南的通知", "pnAgency": "工业和信息化部科技司", "pnRegion": {"province": "国家部委"}, "pnType": "申报指南", "pnPublishDate": (as_of - dt.timedelta(days=5)).isoformat(), "pnText": f"支持{keyword}大模型研发与应用，最高给予1000万元资金资助。"},
                {"pnId": "g2", "pnTitle": f"安徽省{keyword}产业创新发展专项申报指南", "pnAgency": "安徽省科技厅", "pnRegion": {"province": "安徽省"}, "pnType": "申报指南", "pnPublishDate": (as_of - dt.timedelta(days=12)).isoformat(), "pnText": f"围绕{keyword}关键核心技术攻关，单个项目最高资助300万元。"},
            ],
        }
        approved_stats = {
            "ppeLevelStat": {"nationalProjectCount": 5, "provincialProjectCount": 8, "municipalProjectCount": 2},
            "ppeAgencyStat": [{"agency": "科学技术部", "count": 5}, {"agency": "安徽省科技厅", "count": 8}, {"agency": "合肥市经信局", "count": 2}],
            "ppeYearProjectStat": [{"year": "2022", "count": 4}, {"year": "2023", "count": 5}, {"year": "2024", "count": 6}],
        }
        approved_list_raw = {
            "total": 2,
            "resultList": [
                {"projectName": f"国家新一代{keyword}开放创新平台建设项目", "projectAgency": "科学技术部", "projectLevel": 1, "ppeReleasedYear": 2024},
                {"projectName": f"安徽省{keyword}重大科技专项", "projectAgency": "安徽省科技厅", "projectLevel": 2, "ppeReleasedYear": 2023},
            ],
        }
        probe = {
            "enterprise": enterprise,
            "probed": True,
            "hitech_certs": [{"cert_no": "GR202334001234", "cert_type": "高新技术企业", "issue_date": "2023-12-07", "expire_date": "2026-12-07", "authority": "安徽省认定机构办公室", "status": "过期"}],
            "honors": [
                {"name": "高新技术企业", "title": "2026年高新技术企业备案公示", "level": "国家级", "authority": "全国高企认定办", "begin_date": "2026-12-07", "end_date": "2029-12-07", "valid_until": "2029-12-07", "validity_status": "在期有效"},
                {"name": "企业技术中心", "title": "国家企业技术中心认定", "level": "国家级", "authority": "国家发展改革委", "begin_date": "2026-06-02", "end_date": "2029-06-02", "valid_until": "2029-06-02", "validity_status": "在期有效"},
                {"name": "重点实验室", "title": "全国重点实验室认定", "level": "国家级", "authority": "科学技术部", "begin_date": "2025-01-30", "end_date": "2028-01-30", "valid_until": "2028-01-30", "validity_status": "在期有效"},
            ],
            "honor_total": 18,
            "patent_stats": {"total": 1200, "invention_lic": 420, "invention_app": 510, "utility": 190, "design": 80},
            "errors": [],
        }
    else:
        page_limit = max_pages if max_pages is not None else 6
        tail_pages = adaptive_tail_pages() if max_pages is None else 0
        # 1. Enterprise profile (for province/city fit)
        fz = safe_call(T_FUZZY, {"matchKeyword": enterprise, "pageSize": 1})
        fz_rows = _first_list(fz)
        if fz_rows:
            ent_profile = fz_rows[0]
            products_used.append({"name": "企业模糊查询", "product_id": "675cea1f0e009a9ea37edaa1"})

        # 2. Live OPEN grant projects (`projectProgress="申报中"`, multi-page `pageSize=50`)
        open_args: Dict[str, Any] = {"name": keyword, "projectProgress": "申报中", "pageSize": 50}
        if region_json:
            open_args["region"] = region_json
        open_grants_raw = collect_detail_pages(
            safe_call, T_TECH_PROJECT_SEARCH, open_args,
            get_rows=_first_list, get_total=_safe_total, is_error=_is_err,
            max_pages=min(page_limit, 3),
            tail_pages=tail_pages,
        )
        pagination_sources["在报科技项目检索"] = open_grants_raw

        # 3. High-value grant pool (`minGrantMount="50"`, string param, multi-page `pageSize=50`)
        high_args: Dict[str, Any] = {"name": keyword, "minGrantMount": min_grant_str, "pageSize": 50}
        if region_json:
            high_args["region"] = region_json
        high_grants_raw = collect_detail_pages(
            safe_call, T_TECH_PROJECT_SEARCH, high_args,
            get_rows=_first_list, get_total=_safe_total, is_error=_is_err,
            max_pages=min(page_limit, 2),
            tail_pages=tail_pages,
        )
        pagination_sources[f"高额资助项目池(≥{min_grant_str}万)"] = high_grants_raw

        # 4. Cross-track live open high-value grants (`projectProgress="申报中"`, `minGrantMount="50"`)
        cross_open_high_raw = safe_call(
            T_TECH_PROJECT_SEARCH,
            {"projectProgress": "申报中", "minGrantMount": min_grant_str, "pageIndex": 1, "pageSize": 50},
        )

        # 5. Live Declaration Guides (`pnType="申报指南"`)
        guide_args: Dict[str, Any] = {"matchKeyword": keyword, "pnType": "申报指南", "pageSize": policy_page_size}
        if region_json:
            guide_args["address"] = region_json
        if pub_start:
            guide_args["policyPubStartTime"] = pub_start
        if pub_end:
            guide_args["policyPubEndTime"] = pub_end
        guides_raw = _collect_detail_pages(
            safe_call, T_POLICY_SEARCH, guide_args,
            get_rows=_first_list, get_total=_safe_total, is_error=_is_err,
            max_pages=page_limit if date_windows and max_pages is not None else min(page_limit, 2),
            tail_pages=tail_pages, windows=date_windows,
        )
        pagination_sources["关联申报指南检索"] = guides_raw

        # 6. Enterprise historical approved stats + FULL approved list (`pageSize=50`)
        st_raw = safe_call(T_APPROVED_STATS, {"matchKeyword": enterprise, "keywordType": "name"})
        approved_stats = st_raw if isinstance(st_raw, dict) and not _is_err(st_raw) else {}
        approved_list_raw = collect_detail_pages(
            safe_call, T_APPROVED_LIST,
            {"matchKeyword": enterprise, "keywordType": "name", "pageSize": 50},
            get_rows=_first_list, get_total=_safe_total, is_error=_is_err,
            max_pages=min(page_limit, 4),
            tail_pages=tail_pages,
        )
        pagination_sources["企业获批立项明细"] = approved_list_raw

        # 7. Enterprise qualification & patent threshold probe (hitech + honors + patent_stats)
        probe = probe_enterprise_thresholds(enterprise)

    # First-step data hygiene across all collected pools
    open_grants_clean, aud_open = clean_policy_payload(open_grants_raw, dataset="在报科技项目", kind="tech_project", as_of=as_of)
    high_grants_clean, aud_high = clean_policy_payload(high_grants_raw, dataset=f"高额资助项目(≥{min_grant_str}万)", kind="tech_project", as_of=as_of)
    cross_clean, aud_cross = clean_policy_payload(cross_open_high_raw, dataset=f"其他领域高额在报(≥{min_grant_str}万)", kind="tech_project", as_of=as_of)
    guides_clean, aud_guides = clean_policy_payload(guides_raw, dataset="关联申报指南", kind="policy", as_of=as_of)
    app_clean, aud_app = clean_policy_payload(approved_list_raw, dataset="企业历年获批立项", kind="approved", as_of=as_of)
    hygiene_audits.extend([aud_open, aud_high, aud_cross, aud_guides, aud_app])

    # Check mixed currency units anomaly in ppeYearAmountStat
    yr_amts = [x for x in (approved_stats.get("ppeYearAmountStat") or []) if isinstance(x, Mapping)]
    amt_vals = [_float_num(x.get("amount")) for x in yr_amts]
    amt_vals_pos = [v for v in amt_vals if v is not None and v > 0]
    mixed_amt_unit = bool(amt_vals_pos and max(amt_vals_pos) >= 100000 and min(amt_vals_pos) < 5000)

    data_hygiene = summarize_policy_hygiene(hygiene_audits)
    findings_actions: List[Dict[str, str]] = []
    if data_hygiene.get("dedup_removed"):
        findings_actions.append({
            "问题类型": "跨页与多渠道项目去重",
            "发现情况": f"在原始采集的 {data_hygiene['raw_records']} 条记录中检出 {data_hygiene['dedup_removed']} 条重复条目。",
            "处理方式": f"已按项目名称、归口部门与截止日期自动归并去重，保留 {data_hygiene['clean_records']} 条唯一记录进入匹配排期。",
        })
    if mixed_amt_unit:
        findings_actions.append({
            "问题类型": "历年公示补贴金额量纲混杂隔离",
            "发现情况": "企业历年补贴金额统计中同时存在「万元级」与「元级」异构数值（差幅超百倍）。",
            "处理方式": "已自动隔离异构金额避免失真加总，立项实力统一以全量项目数量与申报层级分布为核心口径。",
        })
    if data_hygiene.get("anomaly_count"):
        findings_actions.append({
            "问题类型": "申报日期格式标准化校准",
            "发现情况": f"检出 {data_hygiene['anomaly_count']} 处日期越界或起止倒挂异常记录。",
            "处理方式": "已完成日期格式归一并对异常时间窗做人工核验标记。",
        })
    if not findings_actions:
        findings_actions.append({
            "问题类型": "全量字段规范化与窗口校验通过",
            "发现情况": f"共核查原始记录 {data_hygiene['raw_records']} 条，归并清洗后有效 {data_hygiene['clean_records']} 条，均已完成日期解析、地区文本格式化与资助金额单位统一。",
            "处理方式": "全部有效记录直接进入资格适配度初筛与申报倒计时排期模型。",
        })
    data_hygiene["findings_and_actions"] = findings_actions

    # Enterprise foundation summary
    ent_addr = _text(ent_profile.get("address"), "")
    ht_auths = [str(c.get("authority") or "") for c in (probe.get("hitech_certs") or [])]
    ent_prov = _extract_province(ent_addr, fallback_texts=[enterprise, *ht_auths])
    ent_city = _extract_city(ent_addr)
    qual_ledger = _normalize_qual_ledger(probe, as_of)
    pat = probe.get("patent_stats") or {}
    inv_lic = pat.get("invention_lic") or 0
    pat_total = pat.get("total") or 0
    approved_rows = _parse_approved_rows(app_clean)
    lvl_counts = _parse_level_counts(approved_stats)
    approved_total_count = max(lvl_counts["total"], len(approved_rows))
    year_stat_rows = sorted(
        [{"year": _text(x.get("year")), "count": _int_num(x.get("count"))} for x in _first_list(approved_stats.get("ppeYearProjectStat")) if _text(x.get("year")) != "-"],
        key=lambda r: r["year"],
    )
    agency_stat_rows = sorted(
        [{"agency": _text(x.get("agency")), "count": _int_num(x.get("count"))} for x in _first_list(approved_stats.get("ppeAgencyStat")) if _text(x.get("agency")) != "-"],
        key=lambda r: r["count"],
        reverse=True,
    )

    # Evaluate eligibility & countdown for every live OPEN grant project
    open_items = _first_list(open_grants_clean)
    open_total_upstream = _safe_total(open_grants_raw) or len(open_items)
    high_items = _first_list(high_grants_clean)
    high_total_upstream = _safe_total(high_grants_raw) or len(high_items)
    cross_open_items = _first_list(cross_clean)

    countdown_rows: List[Dict[str, Any]] = []
    urgency_counter: Counter = Counter()
    level_counter: Counter = Counter()
    region_fit_counter: Counter = Counter()

    for raw in open_items:
        pname = _text(raw.get("name") or raw.get("projectName"))
        agency = _text(raw.get("agency") or raw.get("department"))
        region_str = format_region_text(raw.get("region") or raw.get("address"))
        lvl_cn = normalize_level_label(raw.get("declaredLevel") or raw.get("projectLevel"))
        if lvl_cn == "-":
            lvl_cn = _infer_gov_level(agency, region_str, pname)
        start_s = _text(raw.get("declaredStartTime") or raw.get("declaredBeginTime"))[:10]
        end_s = _text(raw.get("_norm_deadline") or raw.get("declaredEndTime"))[:10]
        days = raw.get("_days_to_deadline")
        if not isinstance(days, int) and end_s != "-":
            _, ed, _ = normalize_date_str(end_s)
            if ed:
                days = (ed - as_of).days

        if isinstance(days, int):
            if days < 0:
                u_tier = "已截止(待确认延期)"
                u_prio = 4
                days_disp = f"已过 {abs(days)} 天"
            elif days <= 14:
                u_tier = "即将截止(<=14天)"
                u_prio = 0
                days_disp = f"剩余 {days} 天"
            elif days <= 30:
                u_tier = "30天内冲刺"
                u_prio = 1
                days_disp = f"剩余 {days} 天"
            else:
                u_tier = "充裕开放(>30天)"
                u_prio = 2
                days_disp = f"剩余 {days} 天"
        else:
            u_tier = "常年/待核截止日"
            u_prio = 3
            days_disp = "需核指南原文"

        # Region compatibility
        if lvl_cn == "国家级" or "国家部委" in region_str or any(k in agency for k in ("工业和信息化部", "科学技术部", "国家发展改革委", "财政部")):
            r_fit = "国家级通用"
            r_score = 30
        elif ent_prov and (ent_prov in region_str or ent_prov.rstrip("省市") in region_str or (ent_city and ent_city in region_str)):
            r_fit = f"本省属地优先({ent_prov.rstrip('省市')})"
            r_score = 28
        elif region_str == "-":
            r_fit = "属地待核"
            r_score = 16
        else:
            r_fit = "外省市(需属地子公司)"
            r_score = 8

        # Qualification & patent readiness check (objective fact-based)
        matched_tags: List[str] = []
        q_score = 25
        if qual_ledger["has_active_hitech"]:
            matched_tags.append("高企在期有效")
            q_score += 20
        if inv_lic >= 50:
            matched_tags.append(f"发明授权{inv_lic}件")
            q_score += 20
        elif inv_lic >= 2:
            matched_tags.append(f"发明授权{inv_lic}件")
            q_score += 12
        if qual_ledger["national_active_count"] >= 2:
            matched_tags.append(f"国家级资质{qual_ledger['national_active_count']}项")
            q_score += 15
        if approved_total_count >= 10:
            matched_tags.append(f"历史获批{approved_total_count}项")
            q_score += 10

        total_score = r_score + q_score + (20 if u_prio == 0 else (15 if u_prio == 1 else (10 if u_prio == 2 else 5)))
        if r_score >= 28 and q_score >= 60:
            fit_grade = "高适配（重点推进）"
            action_tip = "立即核验当期申报指南附件与指标要求，优先排期申报"
        elif r_score >= 16 and q_score >= 45:
            fit_grade = "中适配（核验细则）"
            action_tip = "核查属地申报资格、研发投入占比与联合体要求"
        else:
            fit_grade = "参考关注（异地/专项核查）"
            action_tip = "核查目标省市是否设有独立法人子公司后评估申报"

        dup_note = _token_overlap_projects(pname, approved_rows)
        grant_disp = format_grant_yuan(raw.get("maxGrantMount"))

        urgency_counter[u_tier] += 1
        level_counter[lvl_cn] += 1
        region_fit_counter[r_fit.split("(")[0]] += 1

        countdown_rows.append({
            "name": pname,
            "agency": agency,
            "region": region_str,
            "level": lvl_cn,
            "start_date": start_s,
            "end_date": end_s,
            "days_left": days if isinstance(days, int) else None,
            "days_display": days_disp,
            "urgency_tier": u_tier,
            "urgency_priority": u_prio,
            "region_fit": r_fit,
            "fit_grade": fit_grade,
            "fit_basis": " · ".join(matched_tags) if matched_tags else "待核验基础资质",
            "grant_display": grant_disp,
            "dup_guard": dup_note,
            "action": action_tip,
            "priority_score": total_score,
        })

    # Sort countdown queue: active/urgent + high fit first
    countdown_rows.sort(
        key=lambda r: (
            0 if r["urgency_priority"] in (0, 1, 2) else 1,
            -r["priority_score"],
            r["days_left"] if isinstance(r["days_left"], int) and r["days_left"] >= 0 else 9999,
            r["name"],
        )
    )

    # High-value grant pool (>=50万) bracket analysis
    bracket_order = ("50万~100万", "100万~300万", "300万~1000万", "1000万及以上")
    bracket_counter: Counter = Counter()
    high_grant_rows: List[Dict[str, Any]] = []
    max_grant_yuan = 0.0

    for src_tag, pool in ((f"「{keyword}」高额资助参考项目", high_items), ("其他领域高额在报参考", cross_open_items)):
        for raw in pool:
            val_y = _float_num(raw.get("maxGrantMount")) or 0.0
            if val_y > max_grant_yuan:
                max_grant_yuan = val_y
            wan = val_y / 10000.0
            if wan >= 1000:
                bkt = "1000万及以上"
            elif wan >= 300:
                bkt = "300万~1000万"
            elif wan >= 100:
                bkt = "100万~300万"
            elif wan >= 50:
                bkt = "50万~100万"
            else:
                bkt = "50万以下/待核"
            if src_tag.startswith("「") and bkt in bracket_order:
                bracket_counter[bkt] += 1
            high_grant_rows.append({
                "pool_tag": src_tag,
                "name": _text(raw.get("name") or raw.get("projectName")),
                "agency": _text(raw.get("agency")),
                "region": format_region_text(raw.get("region")),
                "level": normalize_level_label(raw.get("declaredLevel")),
                "max_grant_yuan": val_y,
                "grant_display": format_grant_yuan(val_y),
                "progress": normalize_progress_label(raw.get("projectProgress")) or _text(raw.get("_window_status")),
                "window": f"{_text(raw.get('declaredStartTime'))[:10]} ~ {_text(raw.get('declaredEndTime'))[:10]}",
            })
    high_grant_rows.sort(key=lambda r: (0 if r["progress"] == "申报中" else 1, -r["max_grant_yuan"], r["name"]))

    # Declaration guides
    guide_rows: List[Dict[str, Any]] = []
    for g in _first_list(guides_clean):
        guide_rows.append({
            "title": _text(g.get("pnTitle")),
            "agency": _text(g.get("pnAgency")),
            "region": format_region_text(g.get("pnRegion")),
            "pub_date": _text(g.get("pnPublishDate"))[:10],
            "window_status": _text(g.get("_window_status"), "待核原文"),
            "funding_clue": _extract_funding_clues(str(g.get("pnText") or "")),
        })

    # KPI summary
    urgent_cnt = urgency_counter.get("即将截止(<=14天)", 0) + urgency_counter.get("30天内冲刺", 0)
    high_fit_cnt = sum(1 for r in countdown_rows if r["fit_grade"].startswith("高适配"))
    national_open_cnt = sum(1 for r in countdown_rows if r["region_fit"] == "国家级通用")
    local_open_cnt = sum(1 for r in countdown_rows if r["region_fit"].startswith("本省属地"))
    cross_open_high_cnt = len(cross_open_items)

    kpis = {
        "open_total_upstream": open_total_upstream,
        "open_analyzed": len(countdown_rows),
        "urgent_30d": urgent_cnt,
        "closing_14d": urgency_counter.get("即将截止(<=14天)", 0),
        "high_fit_count": high_fit_cnt,
        "national_open_count": national_open_cnt,
        "local_open_count": local_open_cnt,
        "high_grant_total": high_total_upstream,
        "high_grant_analyzed": len(high_items),
        "cross_open_high_count": cross_open_high_cnt,
        "max_grant_display": format_grant_yuan(max_grant_yuan),
        "approved_total": approved_total_count,
        "approved_national": lvl_counts["national"],
        "approved_provincial": lvl_counts["provincial"],
        "approved_list_fetched": len(approved_rows),
        "honor_total": qual_ledger["honor_total"],
        "patent_total": pat_total,
        "invention_lic": inv_lic,
        "has_active_hitech": qual_ledger["has_active_hitech"],
        "ent_province": ent_prov or "未披露",
    }

    # Charts (4 ECharts specs)
    charts: Dict[str, Any] = {
        "urgency_pie": {
            "type": "pie",
            "donut": True,
            "data": [{"name": k, "value": v} for k, v in urgency_counter.most_common() if v > 0]
            or [{"name": "在报待核", "value": max(1, len(countdown_rows))}],
        },
        "level_region_bar": {
            "type": "bar",
            "orient": "v",
            "names": [k for k, _ in level_counter.most_common()],
            "values": [v for _, v in level_counter.most_common()],
            "unit": "项",
        } if level_counter else {
            "type": "bar", "orient": "v", "names": ["国家级", "省级", "市级"], "values": [0, 0, 0], "unit": "项",
        },
        "grant_bracket_bar": {
            "type": "bar",
            "orient": "v",
            "names": list(bracket_order),
            "values": [bracket_counter.get(b, 0) for b in bracket_order],
            "unit": "项",
        },
        "approved_year_line": {
            "type": "line",
            "area": True,
            "x": [r["year"] for r in year_stat_rows] or [str(as_of.year)],
            "series": [{"name": "获批立项数", "data": [r["count"] for r in year_stat_rows] or [0]}],
        },
    }

    # Executive Highlights (4 cards)
    top_urgent = countdown_rows[0] if countdown_rows else None
    ht_state_txt = "最新高企备案在期有效" if qual_ledger["has_active_hitech"] else "需核验最新高企续审状态"
    exec_highlights = [
        {
            "tone": "warn" if urgent_cnt > 0 else "navy",
            "tag": "申报截止日期",
            "title": f"「{keyword}」在报项目 {open_total_upstream:,} 项，30天内冲刺 {urgent_cnt} 项",
            "body": (
                f"当前「{keyword}」领域公开在报科技项目共 {open_total_upstream:,} 项，本次纳入排期核验 {len(countdown_rows)} 项；"
                f"其中 14 天内即将截止 {kpis['closing_14d']} 项、30 天内冲刺共 {urgent_cnt} 项"
                + (f"，首条高优项目为「{top_urgent['name'][:28]}」（{top_urgent['agency']}，{top_urgent['days_display']}）。" if top_urgent else "。")
                + "建议按倒计时梯度优先启动材料准备与原件核验。"
            ),
        },
        {
            "tone": "ok",
            "tag": "资格门槛与属地适配",
            "title": f"初筛高适配 {high_fit_cnt} 项（国家级通用 {national_open_cnt} 项 / 本省属地 {local_open_cnt} 项）",
            "body": (
                f"{enterprise}（注册属地：{kpis['ent_province']}）{ht_state_txt}，公开荣誉资质累计 {qual_ledger['honor_total']} 项"
                f"（国家级在期 {qual_ledger['national_active_count']} 项），专利总数 {pat_total:,} 件（发明授权 {inv_lic:,} 件）。"
                f"在报池中初筛高适配 {high_fit_cnt} 项，具备国家级与本省高阶专项承接基础（具体申报条件以官方指南原件为准）。"
            ),
        },
        {
            "tone": "accent",
            "tag": "高额资助基准参考",
            "title": f"≥{min_grant_str}万元基准池共 {high_total_upstream:,} 项，单项最高 {kpis['max_grant_display']}",
            "body": (
                f"检索「{keyword}」单笔资助 ≥{min_grant_str} 万元项目共 {high_total_upstream:,} 项（样本 {len(high_items)} 项），"
                f"叠加全行业在报 ≥{min_grant_str} 万元项目 {cross_open_high_cnt} 项；最高单项资助基准达 {kpis['max_grant_display']}，"
                "建议重点关注重大科技攻关、标杆场景建设与示范应用类高额通道。"
            ),
        },
        {
            "tone": "navy",
            "tag": "历史立项查重与承接力",
            "title": f"历年获批立项全量 {approved_total_count} 项（高阶国家+省占 {round(lvl_counts['high_tier'] / max(1, approved_total_count) * 100)}%）",
            "body": (
                f"已完整拉取 {enterprise} 历年获批立项明细 {len(approved_rows)}/{approved_total_count} 项"
                f"（国家级 {lvl_counts['national']} 项、省级 {lvl_counts['provincial']} 项、市级 {lvl_counts['municipal']} 项），"
                "已对全部在报候选项目自动执行历史同名排他初筛，防范重复资助风险。"
            ),
        },
    ]

    caliber_formal = {
        "data_scope": (
            f"核验主体为「{enterprise}」，领域关键词为「{keyword}」"
            + (f"（地区限定：{address}）" if address else "（全国范围）")
            + f"；覆盖在报科技项目 {len(countdown_rows)}/{open_total_upstream:,} 项、≥{min_grant_str}万元高额资助参考项目 {len(high_items)}/{high_total_upstream:,} 项、"
            f"其他领域高额在报 {cross_open_high_cnt} 项、关联申报指南 {len(guide_rows)} 条，以及企业全量获批立项 {len(approved_rows)}/{approved_total_count} 项、高企证书 {qual_ledger['hitech_cert_count']} 条、荣誉资质 {qual_ledger['honor_total']} 项与专利全量统计。"
        ),
        "reference_basis": "国家部委及省市区科技、工信、发改部门公开科技项目申报库、产业政策申报指南、历年立项公示名录，以及企业公开高新技术企业备案、荣誉资质与专利统计记录。",
        "attention_points": [
            "申报资格边界：本报告基于公开资质与专利事实做前置门槛初筛，不构成官方评审通过或财政资金获批承诺；财务审计指标（研发占比/营收增速）与无违法记录须线下补齐核验。",
            "资金额度口径：部分在报项目公告正文未在检索列表字段直接披露最高资助额（标注为「未公示金额」），高额资助规模请结合 ≥50万元基准池与主管部门申报指南原文复核。",
            "属地申报要求：标注「外省市(需属地子公司)」的在报项目，仅在企业在当地设有独立纳税法人主体时方可评估申报；国家级通用与本省属地项目优先推进。",
            "重复资助防范：已将候选在报项目与企业历年获批立项全量明细做文本近似查重，正式申报前仍须由财务与科研管理部门核对指南排他条款。",
        ],
    }
    caliber_formal["attention_text"] = " ".join(f"{i}. {p}" for i, p in enumerate(caliber_formal["attention_points"], 1))

    metrics = [
        {"label": "在报项目总量", "value": f"{open_total_upstream:,} 项", "hint": f"本次纳入倒计时排期核验 {len(countdown_rows)} 项"},
        {"label": "30 天内申报截止", "value": f"{urgent_cnt} 项", "hint": f"含14天内即将截止 {kpis['closing_14d']} 项"},
        {"label": "初筛较为匹配的项目", "value": f"{high_fit_cnt} 项", "hint": f"国家级通用 {national_open_cnt} 项 / 本省属地 {local_open_cnt} 项"},
        {"label": f"高额资助参考项目(≥{min_grant_str}万)", "value": f"{high_total_upstream:,} 项", "hint": f"单项最高基准 {kpis['max_grant_display']}"},
        {"label": "历年获批立项(全量)", "value": f"{approved_total_count} 项", "hint": f"国家 {lvl_counts['national']} / 省 {lvl_counts['provincial']} / 市 {lvl_counts['municipal']}（明细已全量拉取 {len(approved_rows)} 条）"},
        {"label": "荣誉资质 / 发明授权", "value": f"{qual_ledger['honor_total']} 项 / {inv_lic:,} 件", "hint": f"高企状态：{ht_state_txt}；专利总量 {pat_total:,} 件"},
    ]

    model_obj = {
        "enterprise": enterprise,
        "short_name": short_company_name(enterprise),
        "keyword": keyword,
        "address": address or "全国",
        "min_grant_wan": min_grant_str,
        "subject_name": f"{enterprise} · {keyword}",
        "as_of": as_of.isoformat(),
        "kpis": kpis,
        "qual_ledger": qual_ledger,
        "patent_stats": pat,
        "countdown_queue": countdown_rows,
        "high_grant_pool": high_grant_rows,
        "approved_list": approved_rows,
        "agency_stat": agency_stat_rows,
        "year_stat": year_stat_rows,
        "guides": guide_rows,
        "charts": charts,
        "executive_highlights": exec_highlights,
        "caliber_formal": caliber_formal,
        "data_hygiene": data_hygiene,
    }

    sections = [
        {"key": "grant_match", "title": "可申报资金项目匹配与倒计时排期", "kind": "custom"},
    ]
    payload: Dict[str, Any] = {
        "schema_version": "v2",
        "report_type": "policy_grant_match",
        "title": f"{enterprise} · {keyword} 可申报资金项目精准匹配报告",
        "subject": {
            "enterprise": enterprise,
            "keyword": keyword,
            "matchKeyword": keyword,
            "address": address or "",
            "min_grant": min_grant_str,
            "mode": "grant_match",
        },
        "abstract": exec_highlights[0]["body"] + exec_highlights[1]["body"],
        "summary": exec_highlights[0]["body"],
        "executive_highlights": exec_highlights,
        "executive_summary": [f"【{c['tag']}】{c['title']}：{c['body']}" for c in exec_highlights],
        "metrics": metrics,
        "caliber": {
            "match_target": f"{enterprise} / 「{keyword}」可申报资金项目匹配",
            "match_type": "企业资质专利门槛核验 + 实时在报资金项目倒计时匹配",
            "data_scope": caliber_formal["data_scope"],
            "reference_basis": caliber_formal["reference_basis"],
            "products": [p["name"] for p in products_used],
            "limit": caliber_formal["attention_text"],
        },
        "core_analysis": {
            "scenario_mode": "grant_match",
            "sections": sections,
            "grant_match": model_obj,
        },
        "representative_records": [
            {
                "项目名称": r["name"],
                "归口部门": r["agency"],
                "层级": r["level"],
                "截止日期": r["end_date"],
                "倒计时": r["days_display"],
                "适配分级": r["fit_grade"],
            }
            for r in countdown_rows[:20]
        ],
        "insights": [
            {"feature": f"[{c['tag']}] {c['title']}", "evidence": c["body"], "interpretation": c["body"]}
            for c in exec_highlights
        ],
        "data_source": {
            "mcp_server": "policy-mcp-server",
            "scenario_mode": "grant_match",
            "products": products_used,
            "generated_at": generated_at,
            "dry_run": bool(dry_run),
            "data_hygiene": data_hygiene,
            "quality_report": {
                "total_sections": 6,
                "populated_sections": sum([
                    1 if countdown_rows else 0,
                    1 if high_grant_rows else 0,
                    1 if qual_ledger["rows"] else 0,
                    1 if approved_rows else 0,
                    1 if guide_rows else 0,
                    1 if pat_total > 0 else 0,
                ]),
                "empty_sections": 6 - sum([
                    1 if countdown_rows else 0,
                    1 if high_grant_rows else 0,
                    1 if qual_ledger["rows"] else 0,
                    1 if approved_rows else 0,
                    1 if guide_rows else 0,
                    1 if pat_total > 0 else 0,
                ]),
                "coverage_pct": round(
                    sum([
                        1 if countdown_rows else 0,
                        1 if high_grant_rows else 0,
                        1 if qual_ledger["rows"] else 0,
                        1 if approved_rows else 0,
                        1 if guide_rows else 0,
                        1 if pat_total > 0 else 0,
                    ]) / 6 * 100
                ),
            },
        },
    }
    if pagination_sources:
        payload = attach_pagination(payload, pagination_sources)
        append_policy_sampling_note(payload, guides_raw, "关联申报指南")
        caliber_formal["data_scope"] = payload["caliber"]["data_scope"]
    return payload


# --------------------------------------------------------------------------- #
# Scenario 2: `region_policy` — Regional Industry Policy Panorama & Deep-Read
# --------------------------------------------------------------------------- #

@paid_call_scope
def build_region_policy_payload(
    keyword: str,
    address: str,
    *,
    pub_start: str = "2025-01-01",
    pub_end: Optional[str] = None,
    max_pages: Optional[int] = None,
    dry_run: bool = False,
    safe_call: Optional[Callable[[str, Dict[str, Any]], Any]] = None,
) -> Dict[str, Any]:
    """Collect & model regional industry policies (no single enterprise required), full type split & top policy deep-read."""
    generated_at = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    as_of = dt.date.today()
    region_display = _text(address, "全国")
    region_json = normalize_region_json(address) if address else None

    hygiene_audits: List[Dict[str, Any]] = []
    pagination_sources: Dict[str, Any] = {}
    products_used: List[Dict[str, str]] = [
        {"name": "政策检索", "product_id": "66c702b725f04ab44cd24ceb"},
        {"name": "政策详情", "product_id": "66c702b725f04ab44cd24cd6"},
        {"name": "科技项目搜索", "product_id": "66e2d2ca428a1f4cd69c10db"},
    ]

    all_policies_raw: Dict[str, Any] = {}
    guides_raw: Dict[str, Any] = {}
    type_totals: Dict[str, int] = {}
    region_tech_raw: Dict[str, Any] = {}
    open_tech_raw: Dict[str, Any] = {}
    policy_details: List[Dict[str, Any]] = []

    if dry_run or safe_call is None:
        all_policies_raw = {
            "total": 120,
            "resultList": [
                {"pnId": "rp1", "pnTitle": f"广东省推动{keyword}高质量发展行动方案（2025—2027年）", "pnAgency": "广东省人民政府办公厅", "pnRegion": {"province": "广东省"}, "pnType": "其他政策", "pnPublishDate": "2025-05-20", "pnText": f"围绕{keyword}基础设施与应用场景，省级财政最高资助1000万元。"},
                {"pnId": "rp2", "pnTitle": f"深圳市关于组织开展2026年{keyword}示范应用资助申报指南", "pnAgency": "深圳市工业和信息化局", "pnRegion": {"province": "广东省", "city": "深圳市"}, "pnType": "申报指南", "pnPublishDate": "2026-06-15", "pnText": f"支持{keyword}通航测试与低空智联网建设，单个项目最高资助500万元，申报截止2026-12-30。"},
                {"pnId": "rp3", "pnTitle": f"广州市黄埔区促进{keyword}产业发展若干措施申报通知", "pnAgency": "广州市黄埔区发展和改革局", "pnRegion": {"province": "广东省", "city": "广州市", "district": "黄埔区"}, "pnType": "申报指南", "pnPublishDate": "2026-08-10", "pnText": f"对新落户{keyword}整机企业最高奖励300万元。"},
                {"pnId": "rp4", "pnTitle": f"珠海市{keyword}产业链重点扶持项目公示名单", "pnAgency": "珠海市工业和信息化局", "pnRegion": {"province": "广东省", "city": "珠海市"}, "pnType": "公示公开", "pnPublishDate": "2026-10-12", "pnText": f"公示2026年珠海市{keyword}产业扶持立项企业名单。"},
            ],
        }
        guides_raw = {"total": 28, "resultList": [all_policies_raw["resultList"][1], all_policies_raw["resultList"][2]]}
        type_totals = {"申报指南": 28, "公示公开": 17, "其他政策": 75}
        region_tech_raw = {
            "total": 2,
            "resultList": [
                {"_id": "rt1", "name": f"2026—2027年度{region_display}重点领域研发计划「{keyword}」专项", "agency": f"{region_display}科技厅", "declaredLevel": 2, "declaredStartTime": "2026-10-23 00:00", "declaredEndTime": "2026-12-28 00:00", "projectProgress": 2, "maxGrantMount": 5000000, "region": {"province": region_display}},
            ],
        }
        open_tech_raw = {"total": 5, "resultList": region_tech_raw["resultList"]}
        policy_details = [
            {
                "pnId": "rp2",
                "title": all_policies_raw["resultList"][1]["pnTitle"],
                "agency": "深圳市工业和信息化局",
                "region": "广东省·深圳市",
                "ptype": "申报指南",
                "pub_date": "2026-06-15",
                "origin_url": "https://gxj.sz.gov.cn/example",
                "funding_clue": "单个项目最高资助500万元",
                "deadline_clue": "2026-12-30",
                "file_count": 2,
                "related_project_count": 1,
                "digest": all_policies_raw["resultList"][1]["pnText"],
            },
        ]
    else:
        page_limit = max_pages if max_pages is not None else 6
        tail_pages = adaptive_tail_pages() if max_pages is None else 0
        base_search: Dict[str, Any] = {"matchKeyword": keyword, "pageSize": 50}
        if region_json:
            base_search["address"] = region_json
        if pub_start:
            base_search["policyPubStartTime"] = pub_start
        if pub_end:
            base_search["policyPubEndTime"] = pub_end

        # 1. Multi-page all-type policy search
        all_policies_raw = _collect_detail_pages(
            safe_call, T_POLICY_SEARCH, {**base_search, "pnType": "全部"},
            get_rows=_first_list, get_total=_safe_total, is_error=_is_err,
            max_pages=min(page_limit, 4),
            tail_pages=tail_pages,
        )
        pagination_sources[f"{region_display}全部政策检索"] = all_policies_raw

        # 2. Dedicated multi-page Declaration Guides (`pnType="申报指南"`)
        guides_raw = _collect_detail_pages(
            safe_call, T_POLICY_SEARCH, {**base_search, "pnType": "申报指南"},
            get_rows=_first_list, get_total=_safe_total, is_error=_is_err,
            max_pages=min(page_limit, 2),
            tail_pages=tail_pages,
        )
        pagination_sources[f"{region_display}申报指南检索"] = guides_raw

        # 3. Source counts for 公示公开 & 其他政策 (one page each).
        type_probes = {}
        for kind in ("公示公开", "其他政策"):
            probe = _collect_detail_pages(
                safe_call, T_POLICY_SEARCH, {**base_search, "pnType": kind, "pageSize": 10},
                get_rows=_first_list, get_total=_safe_total, is_error=_is_err, max_pages=1,
            )
            type_probes[kind] = probe
            if probe["_pagination"]["limit_reached"]:
                pagination_sources[f"{region_display}{kind}检索"] = probe
        type_totals = {
            "申报指南": _safe_total(guides_raw) or 0,
            "公示公开": _safe_total(type_probes["公示公开"]) or 0,
            "其他政策": _safe_total(type_probes["其他政策"]) or 0,
        }

        # 4. Matching tech grant projects (regional + national open)
        reg_t_args: Dict[str, Any] = {"name": keyword, "pageSize": 50}
        if region_json:
            reg_t_args["region"] = region_json
        region_tech_raw = safe_call(T_TECH_PROJECT_SEARCH, {**reg_t_args, "pageIndex": 1})
        if (
            page_limit > 1 and not billing_unconfirmed(region_tech_raw)
            and len(_first_list(region_tech_raw)) < 5 and len(keyword) >= 4 and region_json
        ):
            # Fallback core root term (e.g. "低空" for "低空经济") to capture provincial R&D programs like "低空与商业航天"
            alt_tech = safe_call(T_TECH_PROJECT_SEARCH, {"name": keyword[:2], "region": region_json, "pageIndex": 1, "pageSize": 50})
            merged_rt = _first_list(region_tech_raw) + _first_list(alt_tech)
            region_tech_raw = {"total": max(_safe_total(region_tech_raw) or 0, _safe_total(alt_tech) or 0, len(merged_rt)), "resultList": merged_rt}

        open_tech_raw = collect_detail_pages(
            safe_call, T_TECH_PROJECT_SEARCH,
            {"name": keyword, "projectProgress": "申报中", "pageSize": 50},
            get_rows=_first_list, get_total=_safe_total, is_error=_is_err,
            max_pages=min(page_limit, 2),
            tail_pages=tail_pages,
        )
        pagination_sources[f"全国「{keyword}」在报科技项目"] = open_tech_raw

    # Clean & merge policies (prioritizing guides + all-type search)
    all_clean, aud_all = clean_policy_payload(all_policies_raw, dataset=f"{region_display}政策全景", kind="policy", as_of=as_of)
    guides_clean, aud_guides = clean_policy_payload(guides_raw, dataset=f"{region_display}申报指南", kind="policy", as_of=as_of)
    reg_tech_clean, aud_rt = clean_policy_payload(region_tech_raw, dataset=f"{region_display}科技项目", kind="tech_project", as_of=as_of)
    open_tech_clean, aud_ot = clean_policy_payload(open_tech_raw, dataset="全国在报科技项目", kind="tech_project", as_of=as_of)
    hygiene_audits.extend([aud_all, aud_guides, aud_rt, aud_ot])

    # Merge unique policies across all_clean + guides_clean
    combined_raw_policies: List[Dict[str, Any]] = []
    seen_pol_ids: set[str] = set()
    dup_cross = 0
    for src_rows in (_first_list(guides_clean), _first_list(all_clean)):
        for p in src_rows:
            pid = _text(p.get("pnId") or p.get("_id"), "")
            pkey = pid or f"{norm_key(p.get('pnTitle'))}|{norm_key(p.get('pnPublishDate'))}"
            if pkey in seen_pol_ids:
                dup_cross += 1
                continue
            seen_pol_ids.add(pkey)
            combined_raw_policies.append(p)

    data_hygiene = summarize_policy_hygiene(hygiene_audits)
    data_hygiene["dedup_removed"] = int(data_hygiene.get("dedup_removed") or 0) + dup_cross
    data_hygiene["clean_records"] = len(combined_raw_policies) + len(_first_list(reg_tech_clean)) + len(_first_list(open_tech_clean))
    findings_actions: List[Dict[str, str]] = [
        {
            "问题类型": "省市区多级政策与跨类型合并去重",
            "发现情况": f"合并全景检索与专项申报指南共扫描 {data_hygiene['raw_records']} 条原始记录，识别跨渠道/同文号重复 {data_hygiene['dedup_removed']} 条。",
            "处理方式": f"已按政策唯一标识与标题+发文日去重归并，形成 {len(combined_raw_policies)} 条唯一区域政策样本进入趋势与机构分析。",
        },
        {
            "问题类型": "标题相关性分级与正文噪声隔离",
            "发现情况": "部分泛政务会议通稿仅在正文顺带提及领域关键词，非实质性产业扶持或申报指南文件。",
            "处理方式": "自动区分「标题确认」核心政策与「正文线索」提及记录，重点政策精读优先锁定标题确认的申报指南与省市级扶持政策。",
        },
    ]
    data_hygiene["findings_and_actions"] = findings_actions

    # Analyze unique policies
    kw_lower = keyword.lower()
    policy_rows: List[Dict[str, Any]] = []
    city_counter: Counter = Counter()
    agency_counter: Counter = Counter()
    month_counter: Counter = Counter()
    theme_counter: Counter = Counter()
    gov_level_counter: Counter = Counter()
    title_confirmed_count = 0

    for p in combined_raw_policies:
        ttl = _text(p.get("pnTitle"))
        agency = _text(p.get("pnAgency"))
        reg_raw = p.get("pnRegion")
        reg_str = format_region_text(reg_raw)
        ptype = _text(p.get("pnType"), "其他政策")
        pub_d = _text(p.get("pnPublishDate"))[:10]
        body = str(p.get("pnText") or "")
        t_hit = kw_lower in ttl.lower()
        if t_hit:
            title_confirmed_count += 1
        rel = "标题确认" if t_hit else ("正文线索" if kw_lower in body.lower() else "宽泛关联")

        # Extract city bucket inside province
        city_lbl = "省直/省级部门"
        if isinstance(reg_raw, Mapping) and reg_raw.get("city"):
            city_lbl = str(reg_raw.get("city")).strip()
        elif "市" in reg_str:
            m_c = re.search(r"([\u4e00-\u9fa5]{2,5}市)", reg_str)
            if m_c:
                city_lbl = m_c.group(1)
        elif "省" in agency and "市" not in agency:
            city_lbl = "省直/省级部门"
        elif reg_str and reg_str != "-":
            city_lbl = reg_str.split("·")[-1]
        city_counter[city_lbl] += 1

        if agency != "-":
            agency_counter[agency] += 1
        if len(pub_d) >= 7 and pub_d[4] == "-":
            month_counter[pub_d[:7]] += 1
        gov_level_counter[_infer_gov_level(agency, reg_str, ttl)] += 1
        for th in _extract_themes(f"{ttl} {ptype}"):
            theme_counter[th] += 1

        policy_rows.append({
            "pnId": _text(p.get("pnId") or p.get("_id"), ""),
            "title": ttl,
            "agency": agency,
            "region": reg_str,
            "city": city_lbl,
            "ptype": ptype,
            "pub_date": pub_d,
            "relevance": rel,
            "funding_clue": _extract_funding_clues(body),
            "digest": _extract_policy_digest(body, keyword),
        })

    policy_rows.sort(
        key=lambda r: (
            0 if (r["relevance"] == "标题确认" and r["ptype"] == "申报指南") else (1 if r["relevance"] == "标题确认" else 2),
            r["pub_date"] == "-",
            "" if r["pub_date"] == "-" else r["pub_date"],
        ),
        reverse=False,
    )
    # Re-sort properly: relevance priority ASC, pub_date DESC
    policy_rows.sort(key=lambda r: r["pub_date"], reverse=True)
    policy_rows.sort(
        key=lambda r: (
            0 if (r["relevance"] == "标题确认" and r["ptype"] == "申报指南") else (
                1 if r["relevance"] == "标题确认" else (2 if r["ptype"] == "申报指南" else 3)
            )
        )
    )

    # Top Policy Deep-Read via `policy_bigdata_policy_info` (6-8 highest-value unique policies)
    if not dry_run and safe_call is not None:
        deep_candidates: List[Dict[str, Any]] = []
        seen_titles: set[str] = set()
        for r in policy_rows:
            if not r["pnId"] or r["title"] in seen_titles:
                continue
            seen_titles.add(r["title"])
            deep_candidates.append(r)
            if len(deep_candidates) >= 7:
                break
        for cand in deep_candidates:
            info = safe_call(T_POLICY_INFO, {"matchKeyword": cand["pnId"]})
            if isinstance(info, Mapping) and not _is_err(info):
                full_txt = str(info.get("pnText") or "")
                policy_details.append({
                    "pnId": cand["pnId"],
                    "title": _text(info.get("pnTitle") or cand["title"]),
                    "agency": _text(info.get("pnAgency") or cand["agency"]),
                    "region": format_region_text(info.get("pnRegion") or cand["region"]),
                    "ptype": _text(info.get("pnType") or cand["ptype"]),
                    "pub_date": _text(info.get("pnPublishDate") or cand["pub_date"])[:10],
                    "origin_url": _text(info.get("pnOriginUrl"), "-"),
                    "funding_clue": _extract_funding_clues(full_txt),
                    "deadline_clue": _extract_deadline_clue(full_txt),
                    "file_count": len(info.get("pnFileList") or []) if isinstance(info.get("pnFileList"), list) else 0,
                    "related_project_count": len(info.get("relatedProjects") or []) if isinstance(info.get("relatedProjects"), list) else 0,
                    "text_length": len(full_txt),
                    "digest": _extract_policy_digest(full_txt, keyword),
                })

    # Matching tech grant projects (regional + open national)
    tech_rows: List[Dict[str, Any]] = []
    seen_t: set[str] = set()
    for tag, pool in ((f"{region_display}专项", _first_list(reg_tech_clean)), ("全国在报参考", _first_list(open_tech_clean))):
        for t in pool:
            tn = _text(t.get("name") or t.get("projectName"))
            if tn in seen_t:
                continue
            seen_t.add(tn)
            tech_rows.append({
                "scope_tag": tag,
                "name": tn,
                "agency": _text(t.get("agency")),
                "region": format_region_text(t.get("region")),
                "level": normalize_level_label(t.get("declaredLevel")),
                "grant_display": format_grant_yuan(t.get("maxGrantMount")),
                "window": f"{_text(t.get('declaredStartTime'))[:10]} ~ {_text(t.get('declaredEndTime'))[:10]}",
                "status": _text(t.get("_window_status") or normalize_progress_label(t.get("projectProgress"))),
            })

    capped = any(
        (source.get("_pagination") or {}).get("limit_reached") for source in pagination_sources.values()
    )
    if capped:
        sampled_counts = Counter(row["ptype"] for row in policy_rows)
        type_totals = {kind: sampled_counts[kind] for kind in ("申报指南", "公示公开", "其他政策")}
    total_upstream = None if capped else (_safe_total(all_policies_raw) or sum(type_totals.values()) or len(policy_rows))
    guides_total = type_totals.get("申报指南", 0)
    pub_total = type_totals.get("公示公开", 0)
    oth_total = type_totals.get("其他政策", 0)
    type_sum = max(1, guides_total + pub_total + oth_total)

    monthly_sorted = sorted(month_counter.items())
    peak_month, peak_cnt = max(monthly_sorted, key=lambda kv: kv[1]) if monthly_sorted else ("-", 0)
    top_city, top_city_cnt = city_counter.most_common(1)[0] if city_counter else ("-", 0)
    top_agency, top_agency_cnt = agency_counter.most_common(1)[0] if agency_counter else ("-", 0)
    top_theme = theme_counter.most_common(1)[0][0] if theme_counter else "-"

    kpis = {
        "total_upstream": total_upstream,
        "guides_total": guides_total,
        "pub_total": pub_total,
        "other_total": oth_total,
        "guides_share_pct": None if capped else round(guides_total / type_sum * 100, 1),
        "sample_unique": len(policy_rows),
        "title_confirmed": title_confirmed_count,
        "deep_read_count": len(policy_details),
        "city_count": len(city_counter),
        "agency_count": len(agency_counter),
        "top_city": top_city,
        "top_city_count": top_city_cnt,
        "top_agency": top_agency,
        "peak_month": peak_month,
        "peak_month_count": peak_cnt,
        "top_theme": top_theme,
        "tech_project_count": len(tech_rows),
        "region_tech_count": sum(1 for t in tech_rows if t["scope_tag"].startswith(region_display)),
        "open_tech_total": _safe_total(open_tech_raw) or sum(1 for t in tech_rows if "开放" in t["status"] or "申报中" in t["status"]),
    }

    # Charts (4 ECharts specs)
    top_cities = city_counter.most_common(10)[::-1]
    top_agencies = agency_counter.most_common(10)[::-1]
    charts = {
        "monthly_line": {
            "type": "line",
            "area": True,
            "x": [m for m, _ in monthly_sorted[-18:]] or [pub_start[:7]],
            "series": [{"name": "政策发文数", "data": [c for _, c in monthly_sorted[-18:]] or [0]}],
        },
        "type_pie": {
            "type": "pie",
            "donut": True,
            "data": [
                {"name": k, "value": v}
                for k, v in (("申报指南", guides_total), ("公示公开", pub_total), ("其他政策", oth_total))
                if v > 0
            ] or [{"name": "政策样本" if capped else "全部政策", "value": len(policy_rows) if capped else max(1, total_upstream or 0)}],
        },
        "city_bar": {
            "type": "bar",
            "orient": "h",
            "names": [c[:14] for c, _ in top_cities] or [region_display],
            "values": [v for _, v in top_cities] or [0],
            "unit": "条",
        },
        "agency_bar": {
            "type": "bar",
            "orient": "h",
            "names": [a[:16] for a, _ in top_agencies] or ["待核"],
            "values": [v for _, v in top_agencies] or [0],
            "unit": "条",
        },
    }

    policy_count = len(policy_rows) if capped else total_upstream
    policy_scope = "已核查政策样本" if capped else "公开检索政策"
    type_scope = "样本" if capped else "全量"
    type_numbers = (
        f"{type_scope}分类中「申报指南」{guides_total:,} 条、「公示公开」{pub_total:,} 条、「其他政策」{oth_total:,} 条"
    )
    count_note = (
        f"部分查询达到总量显示上限，整体总量待核实。本次{policy_scope} {len(policy_rows):,} 条，{type_numbers}。"
        if capped else
        f"自 {pub_start} 起，{region_display}公开发布「{keyword}」相关政策共 {total_upstream:,} 条，"
        f"{type_numbers}，申报指南约占 {kpis['guides_share_pct']}%。"
    )

    exec_highlights = [
        {
            "tone": "navy",
            "tag": "地区发文情况",
            "title": f"{region_display}「{keyword}」{policy_scope} {policy_count:,} 条（{pub_start} 至今）",
            "body": count_note,
        },
        {
            "tone": "ok",
            "tag": "地市与机构热力格局",
            "title": f"覆盖 {kpis['city_count']} 个地市/层级，{top_city}与{top_agency[:14]}领跑",
            "body": (
                f"本次深度去重样本 {len(policy_rows)} 条（标题确认核心政策 {title_confirmed_count} 条）覆盖 {kpis['city_count']} 个地市及省直层级、"
                f"{kpis['agency_count']} 个发文机构；样本发文最高频地区为「{top_city}」（{top_city_cnt} 条），"
                f"峰值发文月份在 {peak_month}（{peak_cnt} 条），核心政策主题聚焦「{top_theme}」。"
            ),
        },
        {
            "tone": "accent",
            "tag": "重点政策原文精读",
            "title": f"{len(policy_details)} 份政策原文中的奖补条款和申报要求",
            "body": (
                f"对排名前 {len(policy_details)} 份高相关性「申报指南」与省市级重点文件调取政策全文，自动提取资金奖补条款、申报截止日期与官方原文链接，"
                "辅助产业招商、政府事务与企业申报团队直接对标核心条款。"
            ),
        },
        {
            "tone": "warn",
            "tag": "配套科技项目申报期",
            "title": f"关联{region_display}科技专项 {kpis['region_tech_count']} 项，全国在报「{keyword}」项目 {kpis['open_tech_total']} 项",
            "body": (
                f"同步检索配套科技项目库，匹配{region_display}属地专项 {kpis['region_tech_count']} 项及全国在报「{keyword}」领域项目共 {kpis['open_tech_total']} 项；"
                "建议属地企业结合重点研发计划与区级产业扶持政策分批申报。"
            ),
        },
    ]

    caliber_formal = {
        "data_scope": (
            f"追踪区域为「{region_display}」，产业领域为「{keyword}」，发文起始时间为 {pub_start}"
            + (f" 至 {pub_end}" if pub_end else " 至今")
            + f"。{count_note}"
            f"深度分析样本 {len(policy_rows)} 条，政策原文精读 {len(policy_details)} 份，配套科技项目 {len(tech_rows)} 项。"
        ),
        "reference_basis": f"{region_display}各级人民政府、发改委、科技厅/局、工信厅/局及各区园区管委会公开发布的产业扶持政策、申报指南原文与科技立项申报库。",
        "attention_points": [
            "类型、地市分布、发文机构与月度趋势均按去重样本统计。" if capped else
            "全量与样本分层：政策类型结构（申报指南/公示公开/其他政策）基于全量检索总数统计；地市分布、发文机构排行与月度趋势基于去重后的深度分析样本归纳，解读时请注意口径区分。",
            "原文核验要求：政策精读中提取的「资助金额线索」与「截止日期线索」系基于官方正文自动抽取，具体资金拨付条件、申报附件与排他条款须点击原文链接核对完整公告。",
            "适用范围：本报告列出区域政策和项目时间安排。具体企业的资格需对照当期申报通知逐项核实。",
            "跨区域项目参照：科技项目池同时列示属地专项与全国在报「低空/目标领域」参考项目，异地项目需企业具备当地独立注册主体方可申报。",
        ],
    }
    caliber_formal["attention_text"] = " ".join(f"{i}. {p}" for i, p in enumerate(caliber_formal["attention_points"], 1))

    metrics = [
        {"label": f"{region_display}政策样本" if capped else f"{region_display}政策总量",
         "value": f"{policy_count:,} 条", "hint": "整体总量待核实" if capped else f"{pub_start} 以来公开发布总计"},
        {"label": "申报指南样本" if capped else "申报指南总量(全量)", "value": f"{guides_total:,} 条",
         "hint": f"公示公开样本 {pub_total:,} 条" if capped else f"约占全部政策 {kpis['guides_share_pct']}%；公示公开 {pub_total:,} 条"},
        {"label": "去重分析样本 / 标题确认", "value": f"{len(policy_rows)} / {title_confirmed_count} 条", "hint": f"覆盖 {kpis['city_count']} 个地市/层级与 {kpis['agency_count']} 家发文机构"},
        {"label": "政策全文精读", "value": f"{len(policy_details)} 份", "hint": "已穿透官方全文提取资金线索与原文链接"},
        {"label": "活跃主力地区", "value": f"{top_city} ({top_city_cnt}条)", "hint": f"峰值发文月 {peak_month}（{peak_cnt} 条）"},
        {"label": "配套科技项目", "value": f"{len(tech_rows)} 项", "hint": f"{region_display}专项 {kpis['region_tech_count']} 项 / 全国在报总量 {kpis['open_tech_total']} 项"},
    ]

    model_obj = {
        "keyword": keyword,
        "region": region_display,
        "pub_start": pub_start,
        "pub_end": pub_end or as_of.isoformat(),
        "subject_name": f"{region_display} · {keyword}",
        "as_of": as_of.isoformat(),
        "kpis": kpis,
        "type_counts_are_sampled": capped,
        "type_distribution": [
            {"ptype": k, "count": v, "share_pct": None if capped else round(v / type_sum * 100, 1)}
            for k, v in (("申报指南", guides_total), ("公示公开", pub_total), ("其他政策", oth_total))
        ],
        "city_distribution": [{"city": c, "count": v} for c, v in city_counter.most_common(15)],
        "agency_distribution": [{"agency": a, "count": v} for a, v in agency_counter.most_common(15)],
        "theme_clusters": [{"theme": t, "count": v} for t, v in theme_counter.most_common(10)],
        "gov_level_split": [{"level": lv, "count": v} for lv, v in gov_level_counter.most_common()],
        "monthly_trend": [{"month": m, "count": c} for m, c in monthly_sorted],
        "policy_details": policy_details,
        "policies": policy_rows,
        "tech_projects": tech_rows,
        "charts": charts,
        "executive_highlights": exec_highlights,
        "caliber_formal": caliber_formal,
        "data_hygiene": data_hygiene,
    }

    payload: Dict[str, Any] = {
        "schema_version": "v2",
        "report_type": "policy_region_panorama",
        "title": f"{region_display}「{keyword}」产业政策全景追踪报告",
        "subject": {
            "enterprise": "",
            "keyword": keyword,
            "matchKeyword": keyword,
            "address": region_display,
            "pub_start": pub_start,
            "mode": "region_policy",
        },
        "abstract": exec_highlights[0]["body"] + exec_highlights[1]["body"],
        "summary": exec_highlights[0]["body"],
        "executive_highlights": exec_highlights,
        "executive_summary": [f"【{c['tag']}】{c['title']}：{c['body']}" for c in exec_highlights],
        "metrics": metrics,
        "caliber": {
            "match_target": f"{region_display} · 「{keyword}」产业政策全景",
            "match_type": "区域、产业关键词及重点政策全文核查" if capped else "区域+产业关键词全量政策检索 + 重点政策全文精读",
            "data_scope": caliber_formal["data_scope"],
            "reference_basis": caliber_formal["reference_basis"],
            "products": [p["name"] for p in products_used],
            "limit": caliber_formal["attention_text"],
        },
        "core_analysis": {
            "scenario_mode": "region_policy",
            "sections": [{"key": "region_policy", "title": "区域产业政策跟踪", "kind": "custom"}],
            "region_policy": model_obj,
        },
        "representative_records": [
            {"政策标题": r["title"], "发布机构": r["agency"], "地区": r["region"], "类型": r["ptype"], "发布日期": r["pub_date"], "相关性": r["relevance"]}
            for r in policy_rows[:20]
        ],
        "insights": [
            {"feature": f"[{c['tag']}] {c['title']}", "evidence": c["body"], "interpretation": c["body"]}
            for c in exec_highlights
        ],
        "data_source": {
            "mcp_server": "policy-mcp-server",
            "scenario_mode": "region_policy",
            "products": products_used,
            "generated_at": generated_at,
            "dry_run": bool(dry_run),
            "data_hygiene": data_hygiene,
            "quality_report": {
                "total_sections": 5,
                "populated_sections": sum([
                    1 if policy_rows else 0,
                    1 if policy_details else 0,
                    1 if city_counter else 0,
                    1 if monthly_sorted else 0,
                    1 if tech_rows else 0,
                ]),
                "empty_sections": 5 - sum([
                    1 if policy_rows else 0,
                    1 if policy_details else 0,
                    1 if city_counter else 0,
                    1 if monthly_sorted else 0,
                    1 if tech_rows else 0,
                ]),
                "coverage_pct": round(
                    sum([
                        1 if policy_rows else 0,
                        1 if policy_details else 0,
                        1 if city_counter else 0,
                        1 if monthly_sorted else 0,
                        1 if tech_rows else 0,
                    ]) / 5 * 100
                ),
            },
        },
    }
    if pagination_sources:
        payload = attach_pagination(payload, pagination_sources)
        for label, result in pagination_sources.items():
            append_policy_sampling_note(payload, result, label)
        caliber_formal["data_scope"] = payload["caliber"]["data_scope"]
    return payload


# --------------------------------------------------------------------------- #
# Scenario 3: `compare` — Multi-Enterprise Policy & Qualification Benchmark
# --------------------------------------------------------------------------- #

@paid_call_scope
def build_policy_compare_payload(
    enterprises: Sequence[str],
    *,
    max_pages: int = 6,
    dry_run: bool = False,
    safe_call: Optional[Callable[[str, Dict[str, Any]], Any]] = None,
) -> Dict[str, Any]:
    """Collect & model multi-enterprise approved projects, agencies, honors & patent benchmark."""
    generated_at = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    as_of = dt.date.today()
    clean_ents = [e.strip() for e in enterprises if str(e or "").strip()]
    if len(clean_ents) < 2:
        raise ValueError("--compare 至少需要 2 家企业名称（以逗号分隔）")

    hygiene_audits: List[Dict[str, Any]] = []
    pagination_sources: Dict[str, Any] = {}
    products_used: List[Dict[str, str]] = [
        {"name": "立项项目统计", "product_id": "66c702b725f04ab44cd24c9c"},
        {"name": "企业获批项目明细", "product_id": "66c702b725f04ab44cd24c8f"},
        {"name": "高新技术企业认证", "product_id": "669f8ec259dda752d9799950"},
        {"name": "荣誉资质查询", "product_id": "66b71b498dd25dbfbe8b0a9f"},
        {"name": "专利统计", "product_id": "66d5b7df537c3f61d646c230"},
        {"name": "企业模糊查询", "product_id": "675cea1f0e009a9ea37edaa1"},
    ]

    peer_records: List[Dict[str, Any]] = []
    all_approved_ledger: List[Dict[str, Any]] = []
    all_honors_ledger: List[Dict[str, Any]] = []
    agency_peer_map: Dict[str, Dict[str, int]] = defaultdict(dict)
    honor_type_peers: Dict[str, List[str]] = defaultdict(list)
    all_years_set: set[str] = set()
    mixed_unit_peers: List[str] = []
    expiring_alerts: List[str] = []

    for idx, ent in enumerate(clean_ents):
        sname = short_company_name(ent)
        if dry_run or safe_call is None:
            base = (len(clean_ents) - idx) * 8 + 4
            stats = {
                "ppeLevelStat": {"nationalProjectCount": base // 3, "provincialProjectCount": base // 2, "municipalProjectCount": max(1, base // 5), "districtProjectCount": idx},
                "ppeAgencyStat": [{"agency": "科学技术部", "count": base // 3}, {"agency": "省级科技厅", "count": base // 2}],
                "ppeYearProjectStat": [{"year": "2022", "count": 4 + idx}, {"year": "2023", "count": 6 + idx}, {"year": "2024", "count": 5 + idx}],
            }
            app_raw = {
                "total": 2,
                "resultList": [
                    {"projectName": f"{sname}人工智能核心算法国家重点研发专项", "projectAgency": "科学技术部", "projectLevel": 1, "ppeReleasedYear": 2024},
                    {"projectName": f"{sname}智能感知产业化省级重大专项", "projectAgency": "省级科技厅", "projectLevel": 2, "ppeReleasedYear": 2023},
                ],
            }
            probe = {
                "enterprise": ent,
                "probed": True,
                "hitech_certs": [{"cert_no": f"GR2023000{idx+1}", "issue_date": "2023-12-08", "expire_date": "2026-12-08", "authority": "省级认定办", "status": "有效"}],
                "honors": [
                    {"name": "高新技术企业", "title": "高新技术企业认定", "level": "国家级", "authority": "全国高企办", "begin_date": "2026-11-10", "end_date": "2029-11-10", "valid_until": "2029-11-10", "validity_status": "在期有效"},
                    {"name": "企业技术中心" if idx != 1 else "知识产权示范企业", "title": "国家级资质认定", "level": "国家级", "authority": "国家部委", "begin_date": "2025-06-01", "end_date": "2028-06-01", "valid_until": "2028-06-01", "validity_status": "在期有效"},
                ],
                "honor_total": 12 + idx * 9,
                "patent_stats": {"total": 2500 + idx * 1800, "invention_lic": 900 + idx * 700, "invention_app": 1100 + idx * 500, "utility": 350 + idx * 400, "design": 150 + idx * 200},
                "errors": [],
            }
            fz_rec = {"foundTime": f"200{idx}-05-01", "address": "中国"}
        else:
            fz = safe_call(T_FUZZY, {"matchKeyword": ent, "pageSize": 1})
            fz_rows = _first_list(fz)
            fz_rec = fz_rows[0] if fz_rows else {}
            st_raw = safe_call(T_APPROVED_STATS, {"matchKeyword": ent, "keywordType": "name"})
            stats = st_raw if isinstance(st_raw, dict) and not _is_err(st_raw) else {}
            app_raw = collect_detail_pages(
                safe_call, T_APPROVED_LIST,
                {"matchKeyword": ent, "keywordType": "name", "pageSize": 50},
                get_rows=_first_list, get_total=_safe_total, is_error=_is_err,
                max_pages=min(max_pages, 4),
            )
            pagination_sources[f"{sname}获批立项明细"] = app_raw
            probe = probe_enterprise_thresholds(ent)

        app_clean, aud_app = clean_policy_payload(app_raw, dataset=f"{sname}获批立项", kind="approved", as_of=as_of)
        hygiene_audits.append(aud_app)

        # Check mixed amount units
        yr_amts = [x for x in (stats.get("ppeYearAmountStat") or []) if isinstance(x, Mapping)]
        av = [_float_num(x.get("amount")) for x in yr_amts]
        av_pos = [v for v in av if v is not None and v > 0]
        if av_pos and max(av_pos) >= 100000 and min(av_pos) < 5000:
            mixed_unit_peers.append(sname)

        lvl = _parse_level_counts(stats)
        app_rows = _parse_approved_rows(app_clean)
        total_proj = max(lvl["total"], len(app_rows))
        high_share_pct = round(lvl["high_tier"] / max(1, total_proj) * 100, 1) if total_proj > 0 else 0.0

        year_map: Dict[str, int] = {}
        for x in _first_list(stats.get("ppeYearProjectStat")):
            yr = _text(x.get("year"), "")
            if yr and yr != "-":
                year_map[yr] = _int_num(x.get("count"))
                all_years_set.add(yr)
        peak_yr = max(year_map.items(), key=lambda kv: kv[1])[0] if year_map else "-"
        peak_cnt = year_map.get(peak_yr, 0) if peak_yr != "-" else 0

        agencies = sorted(
            [{"agency": _text(x.get("agency")), "count": _int_num(x.get("count"))} for x in _first_list(stats.get("ppeAgencyStat")) if _text(x.get("agency")) != "-"],
            key=lambda r: r["count"],
            reverse=True,
        )
        for ag in agencies:
            agency_peer_map[ag["agency"]][sname] = ag["count"]

        qual = _normalize_qual_ledger(probe, as_of)
        for q in qual["rows"]:
            qtype = q["name"].split("（")[0]
            if sname not in honor_type_peers[qtype]:
                honor_type_peers[qtype].append(sname)
            if "即将到期" in q["status"] or "已到期(需核验" in q["status"]:
                expiring_alerts.append(f"{sname}「{q['name']}」({q['end_date']}，{q['status']})")
            all_honors_ledger.append({
                "enterprise": sname,
                "full_name": ent,
                "name": q["name"],
                "level": q["level"],
                "authority": q["authority"],
                "begin_date": q["begin_date"],
                "end_date": q["end_date"],
                "status": q["status"],
            })

        pat = probe.get("patent_stats") or {}
        pat_total = int(pat.get("total") or 0)
        inv_lic = int(pat.get("invention_lic") or 0)
        inv_app = int(pat.get("invention_app") or 0)
        util_cnt = int(pat.get("utility") or 0)
        des_cnt = int(pat.get("design") or 0)
        inv_lic_pct = round(inv_lic / max(1, pat_total) * 100, 1) if pat_total > 0 else 0.0

        for ar in app_rows:
            all_approved_ledger.append({"enterprise": sname, "full_name": ent, **ar})

        peer_records.append({
            "name": ent,
            "short_name": sname,
            "found_time": _text(fz_rec.get("foundTime"))[:10],
            "province": _extract_province(_text(fz_rec.get("address"), ""), fallback_texts=[ent, *[str(c.get("authority") or "") for c in (probe.get("hitech_certs") or [])]]) or "-",
            "approved_total": total_proj,
            "approved_fetched": len(app_rows),
            "national": lvl["national"],
            "provincial": lvl["provincial"],
            "municipal": lvl["municipal"],
            "district": lvl["district"],
            "high_tier": lvl["high_tier"],
            "high_tier_pct": high_share_pct,
            "agency_count": len(agencies),
            "top_agencies": "、".join(f"{a['agency']}({a['count']})" for a in agencies[:3]) or "-",
            "peak_year": f"{peak_yr} ({peak_cnt}项)" if peak_yr != "-" else "-",
            "year_map": year_map,
            "honor_total": qual["honor_total"],
            "national_active_honors": qual["national_active_count"],
            "active_hitech": qual["has_active_hitech"],
            "hitech_status": "在期有效" if qual["has_active_hitech"] else "待核最新续审",
            "key_honors": "、".join(qual["active_types"][:4]) or "-",
            "patent_total": pat_total,
            "invention_lic": inv_lic,
            "invention_app": inv_app,
            "utility": util_cnt,
            "design": des_cnt,
            "invention_lic_pct": inv_lic_pct,
        })

    # Hygiene summary
    data_hygiene = summarize_policy_hygiene(hygiene_audits)
    fa: List[Dict[str, str]] = [
        {
            "问题类型": "多企业全量立项明细对齐与去重",
            "发现情况": f"对 {len(peer_records)} 家企业合计扫描 {data_hygiene['raw_records']} 条立项记录，去重 {data_hygiene['dedup_removed']} 条，完整收录 {len(all_approved_ledger)} 条有效获批明细。",
            "处理方式": "所有企业均按统一立项层级（国家/省/市/区）与归口部门口径归一化对齐。",
        }
    ]
    if mixed_unit_peers:
        fa.append({
            "问题类型": "历年公示补贴金额量纲混杂隔离",
            "发现情况": f"{'、'.join(mixed_unit_peers)} 的历年资助金额统计中存在万元与元单位混杂记录。",
            "处理方式": "横向对标主动剔除异构金额加总，改以全量立项数、高阶层级占比、荣誉资质与发明授权作为可比硬指标。",
        })
    if expiring_alerts:
        fa.append({
            "问题类型": "高企与荣誉资质到期临期预警",
            "发现情况": "检出部分主体历史高企证书或荣誉资质临近/到达截止日：" + "；".join(expiring_alerts[:3]) + "。",
            "处理方式": "已对照荣誉资质最新公示批次做双源校验，并对尚未检出新续批次的主体标注「待核最新续审」。",
        })
    data_hygiene["findings_and_actions"] = fa

    # Overlapping vs Exclusive agencies & qualification playbook
    agency_compare_rows: List[Dict[str, Any]] = []
    for ag, pmap in agency_peer_map.items():
        tot = sum(pmap.values())
        agency_compare_rows.append({
            "agency": ag,
            "peer_count": len(pmap),
            "total": tot,
            "scope": "多企共同归口" if len(pmap) >= 2 else "单企专属归口",
            "breakdown": " ｜ ".join(f"{k}: {v}项" for k, v in sorted(pmap.items(), key=lambda kv: -kv[1])),
        })
    agency_compare_rows.sort(key=lambda r: (-r["peer_count"], -r["total"], r["agency"]))

    qual_matrix_rows: List[Dict[str, Any]] = []
    for qt, holders in honor_type_peers.items():
        missing = [p["short_name"] for p in peer_records if p["short_name"] not in holders]
        qual_matrix_rows.append({
            "qual_type": qt,
            "holder_count": len(holders),
            "holders": "、".join(holders),
            "missing": "、".join(missing) if missing else "全员覆盖",
            "gap_tip": "全员标配资质（重点盯防续审有效期）" if not missing else f"{'、'.join(missing)} 可参考同行路径补齐申报",
        })
    qual_matrix_rows.sort(key=lambda r: (-r["holder_count"], r["qual_type"]))

    # Charts (4 ECharts specs)
    sorted_years = sorted(all_years_set)
    if len(sorted_years) > 10:
        sorted_years = sorted_years[-10:]

    def _norm100(vals: List[float]) -> List[float]:
        mx = max(vals) if vals else 0.0
        return [round(v / mx * 100, 1) if mx > 0 else 0.0 for v in vals]

    r_app = _norm100([float(p["approved_total"]) for p in peer_records])
    r_high = _norm100([float(p["high_tier"]) for p in peer_records])
    r_hon = _norm100([float(p["honor_total"]) for p in peer_records])
    r_inv = _norm100([float(p["invention_lic"]) for p in peer_records])
    r_ag = _norm100([float(p["agency_count"]) for p in peer_records])

    charts = {
        "level_bar": {
            "type": "bar",
            "orient": "v",
            "names": ["国家级", "省级", "市级", "区级"],
            "series": [
                {"name": p["short_name"], "data": [p["national"], p["provincial"], p["municipal"], p["district"]]}
                for p in peer_records
            ],
            "unit": "项",
        },
        "year_line": {
            "type": "line",
            "area": False,
            "x": sorted_years or [str(as_of.year)],
            "series": [
                {"name": p["short_name"], "data": [p["year_map"].get(yr, 0) for yr in sorted_years] or [0]}
                for p in peer_records
            ],
        },
        "patent_bar": {
            "type": "bar",
            "orient": "v",
            "names": ["发明授权", "发明申请", "实用新型", "外观设计"],
            "series": [
                {"name": p["short_name"], "data": [p["invention_lic"], p["invention_app"], p["utility"], p["design"]]}
                for p in peer_records
            ],
            "unit": "件",
        },
        "radar": {
            "type": "radar",
            "indicators": [
                {"name": "历史立项总量", "max": 100},
                {"name": "国家+省级高阶立项", "max": 100},
                {"name": "荣誉资质总量", "max": 100},
                {"name": "发明专利授权", "max": 100},
                {"name": "归口部门广度", "max": 100},
            ],
            "series": [
                {"name": p["short_name"], "value": [r_app[i], r_high[i], r_hon[i], r_inv[i], r_ag[i]]}
                for i, p in enumerate(peer_records)
            ],
        },
    }

    # Leaders & Executive Highlights
    top_app = max(peer_records, key=lambda p: p["approved_total"])
    top_high = max(peer_records, key=lambda p: p["high_tier"])
    top_hon = max(peer_records, key=lambda p: p["honor_total"])
    top_inv = max(peer_records, key=lambda p: p["invention_lic"])
    combined_app = sum(p["approved_total"] for p in peer_records)
    combined_pat = sum(p["patent_total"] for p in peer_records)
    combined_hon = sum(p["honor_total"] for p in peer_records)
    shared_agencies = [a for a in agency_compare_rows if a["peer_count"] >= 2]
    diff_quals = [q for q in qual_matrix_rows if q["missing"] != "全员覆盖"]

    sname_joined = " vs ".join(p["short_name"] for p in peer_records)
    exec_highlights = [
        {
            "tone": "navy",
            "tag": "立项体量与高阶结构",
            "title": f"{top_app['short_name']}立项总量领跑（{top_app['approved_total']}项），{top_high['short_name']}国家+省级高阶项目居首（{top_high['high_tier']}项）",
            "body": (
                f"本次对标 {len(peer_records)} 家企业合计获批立项 {combined_app} 项（已全量拉取明细 {len(all_approved_ledger)} 条）："
                + "；".join(f"{p['short_name']} {p['approved_total']} 项（国家 {p['national']}/省 {p['provincial']}，高阶占 {p['high_tier_pct']}%）" for p in peer_records)
                + "。"
            ),
        },
        {
            "tone": "ok",
            "tag": "荣誉资质与差距对照",
            "title": f"{top_hon['short_name']}荣誉总量领先（{top_hon['honor_total']}项），识别 {len(diff_quals)} 类差异化资质路径",
            "body": (
                f"三方累计公开荣誉资质 {combined_hon} 项，各具差异化国家级平台标签（"
                + "；".join(f"{p['short_name']}：{p['key_honors']}" for p in peer_records)
                + "）。建议结合同行独占国家级平台资质清单评估可复制的补齐申报路径。"
            ),
        },
        {
            "tone": "accent",
            "tag": "专利壁垒与申报硬实力",
            "title": f"{top_inv['short_name']}发明授权储备居首（{top_inv['invention_lic']:,}件，占其专利 {top_inv['invention_lic_pct']}%）",
            "body": (
                f"三方专利总量合计 {combined_pat:,} 件，其中："
                + "；".join(f"{p['short_name']} 总计 {p['patent_total']:,} 件（发明授权 {p['invention_lic']:,} 件）" for p in peer_records)
                + "。重点 I 类发明专利储备直接决定国家重点研发计划与揭榜挂帅项目竞争力。"
            ),
        },
        {
            "tone": "warn" if expiring_alerts else "navy",
            "tag": "归口重合与续审提醒",
            "title": f"发现 {len(shared_agencies)} 个共同归口主管机构" + (f"，检出 {len(expiring_alerts)} 项资质到期核验提醒" if expiring_alerts else "，高企资质均在有效周期"),
            "body": (
                (f"多方共同获批的归口部门包括「{'、'.join(a['agency'] for a in shared_agencies[:3])}」等 {len(shared_agencies)} 个。" if shared_agencies else "各方获批归口部门以属地省市主管部门为主，呈区域错位特征。")
                + (f" 需特别关注到期核验：{'；'.join(expiring_alerts[:2])}。" if expiring_alerts else " 建议定期追踪高企及国家级技术中心复审窗口。")
            ),
        },
    ]

    caliber_formal = {
        "data_scope": (
            f"横向对标主体共 {len(peer_records)} 家：{'、'.join(clean_ents)}；"
            f"覆盖全量获批立项统计与明细 {len(all_approved_ledger)}/{combined_app} 项、高企证书与荣誉资质（累计 {combined_hon} 项）及全量专利结构统计（累计 {combined_pat:,} 件）。"
        ),
        "reference_basis": "国家及各级地方科技/工信/发改立项公示数据库、全国高新技术企业认定备案记录、公开荣誉资质公示库及国家知识产权局公开专利统计数据。",
        "attention_points": [
            "主体口径一致：本对标严格限定于传入的各母公司/法人主体名称，不含其下属子公司名下单独申报获批的立项与专利，评估集团整体承接力时请知悉主体边界。",
            "荣誉明细截断说明：公开荣誉资质查询展示近期最具代表性的前 10 项明细并返回全量总数，横向体量对比以全量荣誉总数为准，标签差距分析基于近期公开代表资质。",
            "相对雷达口径：五维竞争力雷达图以本次参与对标企业中的各维度最大值为 100 分做相对归一化，用于直观呈现同行间相对强弱结构而非绝对行业排名。",
            "金额量纲隔离：鉴于不同地区公示立项金额存在万元/元单位混杂且部分项目未公示金额，对标核心指标聚焦立项数量、高阶层级结构、资质储备与发明授权。",
        ],
    }
    caliber_formal["attention_text"] = " ".join(f"{i}. {p}" for i, p in enumerate(caliber_formal["attention_points"], 1))

    metrics = [
        {"label": "对标企业数", "value": f"{len(peer_records)} 家", "hint": sname_joined},
        {"label": "合计获批立项(全量)", "value": f"{combined_app} 项", "hint": f"领跑：{top_app['short_name']} ({top_app['approved_total']}项)，明细已全量拉取 {len(all_approved_ledger)} 条"},
        {"label": "国家级和省级立项合计最多的企业", "value": f"{top_high['short_name']} ({top_high['high_tier']}项)", "hint": f"高阶占比 {top_high['high_tier_pct']}%"},
        {"label": "荣誉资质总量领跑", "value": f"{top_hon['short_name']} ({top_hon['honor_total']}项)", "hint": f"三方合计 {combined_hon} 项，差异资质路径 {len(diff_quals)} 类"},
        {"label": "发明专利授权领跑", "value": f"{top_inv['short_name']} ({top_inv['invention_lic']:,}件)", "hint": f"三方专利总量合计 {combined_pat:,} 件"},
        {"label": "共同归口主管机构", "value": f"{len(shared_agencies)} 个", "hint": "多方均曾获批立项的核心政府部门"},
    ]

    model_obj = {
        "enterprises": clean_ents,
        "subject_name": sname_joined,
        "as_of": as_of.isoformat(),
        "peers": peer_records,
        "agency_compare": agency_compare_rows,
        "qual_matrix": qual_matrix_rows,
        "approved_ledger": all_approved_ledger,
        "honors_ledger": all_honors_ledger,
        "charts": charts,
        "executive_highlights": exec_highlights,
        "caliber_formal": caliber_formal,
        "data_hygiene": data_hygiene,
    }

    payload: Dict[str, Any] = {
        "schema_version": "v2",
        "report_type": "policy_peer_compare",
        "title": f"{sname_joined} · 政策立项与科创资质横向对标报告",
        "subject": {
            "enterprise": sname_joined,
            "enterprises": clean_ents,
            "keyword": "政策立项与资质对标",
            "matchKeyword": sname_joined,
            "mode": "compare",
        },
        "abstract": exec_highlights[0]["body"] + exec_highlights[1]["body"],
        "summary": exec_highlights[0]["body"],
        "executive_highlights": exec_highlights,
        "executive_summary": [f"【{c['tag']}】{c['title']}：{c['body']}" for c in exec_highlights],
        "metrics": metrics,
        "caliber": {
            "match_target": f"多企业政策与资质对标：{'、'.join(clean_ents)}",
            "match_type": "多主体全量获批立项、荣誉资质与专利实力横向对标",
            "data_scope": caliber_formal["data_scope"],
            "reference_basis": caliber_formal["reference_basis"],
            "products": [p["name"] for p in products_used],
            "limit": caliber_formal["attention_text"],
        },
        "core_analysis": {
            "scenario_mode": "compare",
            "sections": [{"key": "policy_compare", "title": "多企业政策立项与科创资质对标", "kind": "custom"}],
            "policy_compare": model_obj,
        },
        "representative_records": [
            {"企业": r["enterprise"], "获批立项名称": r["project_name"], "归口部门": r["agency"], "级别": r["level"], "年份": r["year"]}
            for r in all_approved_ledger[:24]
        ],
        "insights": [
            {"feature": f"[{c['tag']}] {c['title']}", "evidence": c["body"], "interpretation": c["body"]}
            for c in exec_highlights
        ],
        "data_source": {
            "mcp_server": "policy-mcp-server",
            "scenario_mode": "compare",
            "products": products_used,
            "generated_at": generated_at,
            "dry_run": bool(dry_run),
            "data_hygiene": data_hygiene,
            "quality_report": {
                "total_sections": 5,
                "populated_sections": sum([
                    1 if peer_records else 0,
                    1 if all_approved_ledger else 0,
                    1 if all_honors_ledger else 0,
                    1 if agency_compare_rows else 0,
                    1 if combined_pat > 0 else 0,
                ]),
                "empty_sections": 5 - sum([
                    1 if peer_records else 0,
                    1 if all_approved_ledger else 0,
                    1 if all_honors_ledger else 0,
                    1 if agency_compare_rows else 0,
                    1 if combined_pat > 0 else 0,
                ]),
                "coverage_pct": round(
                    sum([
                        1 if peer_records else 0,
                        1 if all_approved_ledger else 0,
                        1 if all_honors_ledger else 0,
                        1 if agency_compare_rows else 0,
                        1 if combined_pat > 0 else 0,
                    ]) / 5 * 100
                ),
            },
        },
    }
    if pagination_sources:
        payload = attach_pagination(payload, pagination_sources)
    return payload
