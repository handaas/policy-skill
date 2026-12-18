#!/usr/bin/env python3
"""First-step MCP data hygiene (policy dedup, date normalization, open/expired window detection) for policy-skill."""
from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

_SENTINELS = {"", "-", "—", "--", "null", "none", "n/a", "暂无", "无", "未知"}

_PROGRESS_CODE_MAP = {
    "1": "即将开放",
    "2": "申报中",
    "3": "已截止",
}

_DECLARED_LEVEL_MAP = {
    "1": "国家级",
    "2": "省级",
    "3": "市级",
    "4": "区县/园区级",
}


def normalize_region_json(raw: Any) -> Optional[str]:
    """Convert plain region strings like '广东省' or '广东省,深圳市' into the 2D JSON list '[[\"广东省\"]]' required by policy MCP."""
    if raw in (None, ""):
        return None
    s = str(raw).strip()
    if not s:
        return None
    if s.startswith("["):
        try:
            parsed = json.loads(s)
            if isinstance(parsed, list) and parsed:
                if all(isinstance(x, list) for x in parsed):
                    return json.dumps(parsed, ensure_ascii=False)
                if all(isinstance(x, str) for x in parsed):
                    return json.dumps([parsed], ensure_ascii=False)
        except Exception:
            pass
    # Split multi-region by ';' or '；', hierarchy levels by ',' or '、' or '/'
    groups: List[List[str]] = []
    for grp in re.split(r"[;；|]+", s):
        grp = grp.strip()
        if not grp:
            continue
        parts = [p.strip() for p in re.split(r"[,，、/\s]+", grp) if p.strip()]
        if parts:
            groups.append(parts)
    return json.dumps(groups, ensure_ascii=False) if groups else None


def format_region_text(val: Any) -> str:
    """Format dict/string region like {'province':'广东省','city':'广州市','district':'番禺区'} into clean Chinese text."""
    if val in (None, "", [], {}):
        return "-"
    if isinstance(val, Mapping):
        parts = [str(val.get(k)).strip() for k in ("province", "city", "district") if val.get(k) and str(val.get(k)).strip() not in _SENTINELS]
        return "·".join(dict.fromkeys(parts)) if parts else "-"
    s = " ".join(str(val).split())
    if s.startswith("{") and s.endswith("}"):
        try:
            import ast
            obj = ast.literal_eval(s)
            if isinstance(obj, Mapping):
                return format_region_text(obj)
        except Exception:
            pass
    return s or "-"


def format_grant_yuan(val: Any) -> str:
    """Format tech_project_search maxGrantMount (in 元; 0 means unspecified) into readable Chinese currency."""
    if val in (None, "", "-", "—") or isinstance(val, bool):
        return "未公示金额"
    try:
        v = float(str(val).replace(",", "").strip())
    except (ValueError, TypeError):
        return str(val).strip() or "未公示金额"
    if v <= 0:
        return "未公示金额"
    if v >= 1e8:
        return f"最高 {v / 1e8:.2f} 亿元"
    if v >= 1e4:
        wan = v / 1e4
        return f"最高 {int(wan) if wan.is_integer() else round(wan, 2)} 万元"
    return f"最高 {int(v) if v.is_integer() else round(v, 2)} 元"


def normalize_progress_label(val: Any) -> str:
    if val in (None, ""):
        return ""
    s = str(val).strip()
    return _PROGRESS_CODE_MAP.get(s, s)


def normalize_level_label(val: Any) -> str:
    if val in (None, ""):
        return "-"
    s = str(val).strip()
    return _DECLARED_LEVEL_MAP.get(s, s)


def norm_key(val: Any) -> str:
    if val in (None, ""):
        return ""
    s = str(val).strip().replace("（", "(").replace("）", ")").replace("　", " ")
    s = re.sub(r"\s+", " ", s).strip()
    return "" if s.casefold() in _SENTINELS else s.casefold()


def normalize_date_str(val: Any) -> Tuple[str, Optional[dt.date], Optional[str]]:
    if val in (None, "", [], {}):
        return "", None, None
    now_year = dt.datetime.now().year
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        iv = int(val)
        if abs(iv) >= 100_000_000_000:
            try:
                d = dt.datetime.fromtimestamp(iv / 1000.0).date()
                s = d.strftime("%Y-%m-%d")
                if 1950 <= d.year <= now_year + 5:
                    return s, d, None
                return s, d, f"时间戳年份越界({d.year})"
            except (OverflowError, OSError, ValueError):
                return "-", None, f"非法时间戳({iv})"
    s_raw = str(val).strip()
    if s_raw.casefold() in _SENTINELS:
        return "", None, None
    m = re.search(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})", s_raw)
    if m:
        y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if not (1950 <= y <= now_year + 5) or not (1 <= mo <= 12) or not (1 <= da <= 31):
            return f"{y:04d}-{mo:02d}-{da:02d}", None, f"日期越界({s_raw})"
        try:
            d = dt.date(y, mo, da)
            return d.strftime("%Y-%m-%d"), d, None
        except ValueError:
            return f"{y:04d}-{mo:02d}-{da:02d}", None, f"无效公历日期({s_raw})"
    return s_raw, None, None


def _extract_deadline_from_text(text: str) -> Optional[dt.date]:
    if not text:
        return None
    m = re.search(
        r"(?:截止(?:时间|日期)?|申报截止|截至|至)\s*[:：]?\s*(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})",
        text,
    )
    if not m:
        return None
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def classify_declaration_window(
    begin_dt: Optional[dt.date],
    end_dt: Optional[dt.date],
    pub_dt: Optional[dt.date],
    *,
    progress_hint: str = "",
    as_of: Optional[dt.date] = None,
) -> Tuple[str, Optional[int]]:
    ref = as_of or dt.date.today()
    if end_dt is not None:
        days_left = (end_dt - ref).days
        if days_left < 0:
            return "已截止归档", days_left
        if begin_dt is not None and begin_dt > ref:
            return "即将开放", (begin_dt - ref).days
        if days_left <= 14:
            return "即将截止(<=14天)", days_left
        return "申报开放中", days_left
    if any(k in progress_hint for k in ("申报中", "进行中", "受理中", "开放")):
        return "申报开放中", None
    if any(k in progress_hint for k in ("即将开放", "未开始")):
        return "即将开放", None
    if any(k in progress_hint for k in ("已截止", "已结束", "过期")):
        return "已截止归档", None
    if pub_dt is not None:
        age_days = (ref - pub_dt).days
        if age_days > 365:
            return "历史归档参考(>1年)", -age_days
        return "窗口日期待核(近期发文)", None
    return "窗口日期待核", None


def _extract_list_container(payload: Any) -> Tuple[Optional[str], List[Any], bool]:
    if isinstance(payload, list):
        return None, payload, True
    if isinstance(payload, Mapping):
        for k in ("resultList", "projectList", "list", "items", "records", "data"):
            v = payload.get(k)
            if isinstance(v, list):
                return k, v, True
        res = payload.get("result")
        if isinstance(res, Mapping):
            for k in ("resultList", "projectList", "list", "items", "records", "data"):
                v = res.get(k)
                if isinstance(v, list):
                    return f"result.{k}", v, True
        elif isinstance(res, list):
            return "result", res, True
    return None, [], False


def _write_back_container(payload: Any, container_key: Optional[str], cleaned: List[Any]) -> Any:
    if isinstance(payload, list) or container_key is None:
        return cleaned
    out = dict(payload)
    if container_key == "result":
        out["result"] = cleaned
    elif container_key.startswith("result."):
        sub_k = container_key.split(".", 1)[1]
        sub = dict(out.get("result") or {})
        sub[sub_k] = cleaned
        out["result"] = sub
    else:
        out[container_key] = cleaned
    return out


def clean_policy_payload(
    payload: Any,
    *,
    dataset: str,
    kind: str = "policy",
    as_of: Optional[dt.date] = None,
) -> Tuple[Any, Dict[str, Any]]:
    """Deduplicate policy/project lists, normalize publish & deadline dates, classify open vs expired windows."""
    empty_audit = {
        "dataset": dataset,
        "raw_count": 0,
        "dedup_removed": 0,
        "clean_count": 0,
        "open_count": 0,
        "closing_soon_count": 0,
        "expired_count": 0,
        "anomaly_count": 0,
        "anomalies": [],
    }
    if payload is None or (isinstance(payload, Mapping) and ("_error" in payload or payload.get("error"))):
        return payload, empty_audit

    ckey, rows, found = _extract_list_container(payload)
    if not found:
        return payload, empty_audit

    ref_date = as_of or dt.date.today()
    raw_count = 0
    dedup_removed = 0
    open_count = 0
    closing_soon_count = 0
    expired_count = 0
    seen: set[Tuple[str, ...]] = set()
    cleaned: List[Dict[str, Any]] = []
    anomalies: List[Dict[str, str]] = []

    for raw in rows:
        if not isinstance(raw, Mapping):
            continue
        raw_count += 1
        row = dict(raw)

        title_raw = row.get("pnTitle") or row.get("title") or row.get("政策标题") or row.get("标题") or row.get("projectName") or row.get("name") or "-"
        item_label = str(title_raw)[:38]

        # Normalize date fields in-place without adding extraneous business fields
        pub_dt: Optional[dt.date] = None
        begin_dt: Optional[dt.date] = None
        end_dt: Optional[dt.date] = None

        for df in ("pnPublishDate", "pubDate", "publishDate", "发布日期"):
            if df in row and row[df] not in (None, ""):
                ns, d, err = normalize_date_str(row[df])
                if ns:
                    row[df] = ns
                if d and pub_dt is None:
                    pub_dt = d
                if err:
                    anomalies.append({"dataset": dataset, "item": item_label, "issue": err})

        for df in ("declaredStartTime", "declaredBeginTime", "applyBeginTime", "beginTime", "startDate"):
            if df in row and row[df] not in (None, ""):
                ns, d, err = normalize_date_str(row[df])
                if ns:
                    row[df] = ns
                if d and begin_dt is None:
                    begin_dt = d
                if err:
                    anomalies.append({"dataset": dataset, "item": item_label, "issue": err})

        for df in ("declaredEndTime", "applyEndTime", "endTime", "endDate", "deadline"):
            if df in row and row[df] not in (None, ""):
                ns, d, err = normalize_date_str(row[df])
                if ns:
                    row[df] = ns
                if d and end_dt is None:
                    end_dt = d
                if err:
                    anomalies.append({"dataset": dataset, "item": item_label, "issue": err})

        if begin_dt and end_dt and end_dt < begin_dt:
            anomalies.append({"dataset": dataset, "item": item_label, "issue": f"申报截止早于开始({begin_dt} > {end_dt})"})

        if end_dt is None and kind in ("policy", "tech_project"):
            txt = f"{title_raw} {row.get('pnText') or row.get('summary') or ''}"
            end_dt = _extract_deadline_from_text(txt)

        if kind == "policy":
            pid = norm_key(row.get("policyId") or row.get("_id") or row.get("pnId") or row.get("id"))
            tkey = norm_key(title_raw)
            dkey = norm_key(pub_dt.isoformat() if pub_dt else (row.get("pnPublishDate") or row.get("pubDate") or row.get("发布日期")))
            sig: Tuple[str, ...] = ("pid", pid) if pid else ("title_date", tkey, dkey)
        elif kind == "tech_project":
            tkey = norm_key(row.get("name") or row.get("projectName") or row.get("title"))
            akey = norm_key(row.get("agency") or row.get("department"))
            dkey = norm_key(end_dt.isoformat() if end_dt else row.get("declaredEndTime"))
            sig = ("tech", tkey, akey, dkey)
        else:  # approved
            tkey = norm_key(row.get("projectName") or row.get("title") or row.get("name"))
            ykey = norm_key(row.get("ppeReleasedYear") or row.get("year") or row.get("approvedYear") or row.get("pubDate"))
            akey = norm_key(row.get("projectAgency") or row.get("agency"))
            sig = ("approved", tkey, ykey, akey)

        if any(sig[1:]):
            if sig in seen:
                dedup_removed += 1
                continue
            seen.add(sig)

        if kind in ("policy", "tech_project"):
            progress_hint = normalize_progress_label(row.get("projectProgress") or row.get("status") or "")
            wstatus, wdays = classify_declaration_window(begin_dt, end_dt, pub_dt, progress_hint=progress_hint, as_of=ref_date)
            row["_window_status"] = wstatus
            row["_days_to_deadline"] = wdays
            if end_dt:
                row["_norm_deadline"] = end_dt.isoformat()
            if wstatus == "申报开放中":
                open_count += 1
            elif wstatus.startswith("即将截止"):
                closing_soon_count += 1
            elif "截止" in wstatus or "归档" in wstatus:
                expired_count += 1

        cleaned.append(row)

    audit = {
        "dataset": dataset,
        "raw_count": raw_count,
        "dedup_removed": dedup_removed,
        "clean_count": len(cleaned),
        "open_count": open_count,
        "closing_soon_count": closing_soon_count,
        "expired_count": expired_count,
        "anomaly_count": len(anomalies),
        "anomalies": anomalies[:10],
    }
    return _write_back_container(payload, ckey, cleaned), audit


def summarize_policy_hygiene(audits: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    raw_total = sum(int(a.get("raw_count") or 0) for a in audits)
    dedup_total = sum(int(a.get("dedup_removed") or 0) for a in audits)
    clean_total = sum(int(a.get("clean_count") or 0) for a in audits)
    open_total = sum(int(a.get("open_count") or 0) for a in audits)
    soon_total = sum(int(a.get("closing_soon_count") or 0) for a in audits)
    exp_total = sum(int(a.get("expired_count") or 0) for a in audits)
    anoms: List[Dict[str, str]] = []
    for a in audits:
        anoms.extend(a.get("anomalies") or [])

    parts = [f"核查政策/项目原始记录 {raw_total} 条，去重清洗后有效 {clean_total} 条"]
    if dedup_total:
        parts.append(f"按(ID/标题+发文日)去重剔除 {dedup_total} 条")
    if open_total or soon_total or exp_total:
        parts.append(f"申报窗口识别：开放中 {open_total} 条、即将截止 {soon_total} 条、已截止/归档 {exp_total} 条")
    if anoms:
        parts.append(f"标注日期异常 {len(anoms)} 处")
    return {
        "raw_records": raw_total,
        "dedup_removed": dedup_total,
        "clean_records": clean_total,
        "open_windows": open_total,
        "closing_soon": soon_total,
        "expired_archive": exp_total,
        "anomaly_count": len(anoms),
        "anomalies": anoms[:12],
        "datasets": [dict(a) for a in audits],
        "summary_text": "；".join(parts) + "。",
    }
