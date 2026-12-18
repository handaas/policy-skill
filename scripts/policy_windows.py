"""Budgeted policy sampling by explicit publication-date ranges."""

from datetime import date
import re
import sys
from typing import Any, Dict, List, Mapping, Optional, Tuple

from common import _pagination_total, collect_detail_pages

CAP = 10_000
START_ARG = "policyPubStartTime"
END_ARG = "policyPubEndTime"
DateWindow = Tuple[date, date]


def parse_date_windows(spec: str) -> List[DateWindow]:
    windows = []
    for item in spec.split(","):
        try:
            start, end = (date.fromisoformat(value.strip()) for value in item.split(":"))
        except ValueError as exc:
            raise ValueError("发布时间分层须使用 YYYY-MM-DD:YYYY-MM-DD，以逗号分隔") from exc
        if start > end:
            raise ValueError("发布时间分层起始日期须早于或等于结束日期")
        windows.append((start, end))
    windows.sort()
    if any(left[1] >= right[0] for left, right in zip(windows, windows[1:])):
        raise ValueError("发布时间分层的日期范围须互不重叠")
    return windows


def validate_date_windows(windows: List[DateWindow], max_pages: int, start=None, end=None) -> None:
    if len(windows) > max_pages:
        raise ValueError("发布时间分层每层至少需要 1 页，请增加 --max-pages")
    if windows and ((start and date.fromisoformat(start) > windows[0][0])
                    or (end and date.fromisoformat(end) < windows[-1][1])):
        raise ValueError("发布时间分层须落在 --pub-start 和 --pub-end 指定的范围内")


def _mark_display_limit(
    payload: Dict[str, Any], limit: Optional[int], visible_total: Optional[int],
) -> Dict[str, Any]:
    info = payload["_pagination"]
    info.update(
        display_limit=limit,
        limit_reached=limit is not None,
        visible_total=visible_total if limit is not None else info["upstream_total"],
    )
    if limit is None:
        return payload
    info["disclosed_at_cap"] = limit
    for key in ("upstream_total", "latest_total", "total_pages", "remaining_rows", "unfetched_rows", "remaining_pages"):
        info[key] = None
    info["source_exhausted"] = False
    if info["stop_reason"] in ("total_exhausted", "max_pages", "target_reached", "stratified_budget"):
        info["stop_reason"] = "capped_total"
    payload.pop("total", None)
    return payload


def collect_policy_pages(
    call, tool, arguments, *, get_rows, get_total, is_error, max_pages, windows=None, **options,
):
    def collect(query: Dict[str, Any], budget: int, **page_options) -> Dict[str, Any]:
        limit: Optional[int] = None
        visible: Optional[int] = None

        def checked_rows(payload):
            nonlocal limit, visible
            if limit is None and isinstance(payload, Mapping):
                total = _pagination_total(get_total(payload))
                meta = payload.get("meta")
                if isinstance(meta, Mapping) and (meta.get("limitReached") is True or meta.get("totalCapped") is True):
                    limit = _pagination_total(meta.get("displayLimit")) or CAP
                    visible = _pagination_total(meta.get("visibleTotal"))
                elif total == CAP:
                    limit = CAP
                if limit is not None:
                    if visible is None and total is not None:
                        visible = min(total, limit)
                    kind = "申报指南" if query.get("pnType") == "申报指南" else "政策检索"
                    print(f"{kind}可能已达来源总量显示上限 {limit:,} 条，整体总量待核实。", file=sys.stderr)
            return get_rows(payload)

        result = collect_detail_pages(
            call, tool, query, max_pages=budget, get_rows=checked_rows,
            get_total=get_total, is_error=is_error, **page_options,
        )
        return _mark_display_limit(result, limit, visible)

    if not windows:
        return collect(arguments, max_pages, **options)
    validate_date_windows(windows, max_pages, arguments.get(START_ARG), arguments.get(END_ARG))
    rows: List[Mapping[str, Any]] = []
    date_strata: List[Dict[str, Any]] = []
    seen = set()
    spent = 0
    stop_reason = "stratified_budget"
    for index, (start, end) in enumerate(windows):
        pending = len(windows) - index
        budget = (max_pages - spent + pending - 1) // pending
        result = collect({**arguments, START_ARG: start.isoformat(), END_ARG: end.isoformat()}, budget)
        info = result["_pagination"]
        spent += info["pages_fetched"]
        accepted, invalid, duplicates = 0, 0, 0
        for row in get_rows(result):
            if not isinstance(row, Mapping):
                invalid += 1
                continue
            identity = row.get("pnId") or row.get("_id")
            try:
                published = date.fromisoformat(str(row.get("pnPublishDate"))[:10])
            except ValueError:
                published = None
            if not isinstance(identity, (str, int)) or isinstance(identity, bool) or not str(identity).strip() or not (
                published and start <= published <= end
            ):
                invalid += 1
            elif str(identity) in seen:
                duplicates += 1
            else:
                seen.add(str(identity))
                rows.append(row)
                accepted += 1
        if info["stop_reason"] in ("billing_unconfirmed", "checkpoint_interrupted"):
            stop_reason = info["stop_reason"]
        total_verified = not (invalid or duplicates) and info["stop_reason"] not in {
            "total_changed", "count_mismatch", "repeated_page", "duplicate_rows",
        }
        date_strata.append({
            **info, "start": start.isoformat(), "end": end.isoformat(), "rows_scanned": accepted,
            "invalid_rows": invalid, "duplicate_rows": duplicates,
            "disclosed_total": info["upstream_total"],
            "upstream_total": info["upstream_total"] if total_verified else None,
            "total_pages": info["total_pages"] if total_verified else None,
            "remaining_rows": info["remaining_rows"] if total_verified else None,
            "unfetched_rows": info["unfetched_rows"] if total_verified else None,
            "remaining_pages": info["remaining_pages"] if total_verified else None,
            "source_exhausted": total_verified and info["source_exhausted"],
        })
        if stop_reason != "stratified_budget":
            break
    pagination = {
        "collection_mode": "publication_date_strata", "page_size": arguments["pageSize"], "max_pages": max_pages,
        "call_budget": max_pages, "pages_fetched": spent,
        "pages_requested": sum(item.get("pages_requested", item["pages_fetched"]) for item in date_strata),
        "pages_succeeded": sum(item["pages_succeeded"] for item in date_strata),
        "rows_fetched": sum(item["rows_fetched"] for item in date_strata),
        "rows_scanned": len(rows), "rows_accepted": len(rows),
        "upstream_total": None, "latest_total": None, "total_pages": None, "remaining_rows": None,
        "remaining_pages": None, "source_exhausted": False, "stop_reason": stop_reason, "date_strata": date_strata,
        "unqueried_date_strata": [{"start": start.isoformat(), "end": end.isoformat()}
                                for start, end in windows[len(date_strata):]],
    }
    limits = [layer["display_limit"] for layer in date_strata if layer["limit_reached"]]
    pagination.update(display_limit=min(limits) if limits else None, limit_reached=bool(limits), visible_total=None)
    payload = {"resultList": rows, "_pagination": pagination}
    if stop_reason == "billing_unconfirmed":
        pagination["billing_status"] = payload["billing_status"] = "unconfirmed"
    return payload


def append_policy_sampling_note(report: Dict[str, Any], result: Mapping[str, Any], label: str) -> None:
    info = result.get("_pagination") or {}
    notes = []
    if info.get("limit_reached"):
        limit = info["display_limit"]
        checked = info["rows_scanned"]
        scope = "部分日期范围显示" if info.get("date_strata") else "显示"
        notes.append(f"{label}{scope} {limit:,} 条，可能已达总量显示上限，已核查 {checked:,} 条，整体总量待核实。")
    for layer in info.get("date_strata", []):
        start, end = layer["start"], layer["end"]
        total = layer["upstream_total"]
        status: Optional[str]
        if layer.get("limit_reached"):
            status = f"显示 {layer['display_limit']:,} 条，可能已达总量显示上限，区间总量待核实"
        elif layer["invalid_rows"] or layer["duplicate_rows"]:
            status = f"剔除日期或标识未核实的记录 {layer['invalid_rows']} 条及重复记录 {layer['duplicate_rows']} 条"
        elif layer.get("query_empty"):
            status = "已确认查无记录"
        elif total is not None:
            status = f"来源披露 {total} 条"
        else:
            status = "可核对的总量待确认"
        notes.append(f"{label}按发布时间 {start} 至 {end} 核查 {layer['rows_scanned']} 条，{status}。")
    for layer in info.get("unqueried_date_strata", []):
        notes.append(f"{layer['start']} 至 {layer['end']} 的{label}尚未核查。")
    if notes:
        caliber = report.setdefault("caliber", {})
        base_scope = str(caliber.get("data_scope") or "")
        separator = "。" if base_scope and not base_scope.endswith(("。", "！", "？")) else ""
        caliber["data_scope"] = base_scope + separator + "".join(notes)


def apply_policy_limits_to_snapshot(report: Dict[str, Any]) -> None:
    """Apply the current scope rules to a report built from a legacy snapshot."""
    pagination = (report.get("data_source") or {}).get("pagination") or {}
    core = report.get("core_analysis") or {}
    for label, info in pagination.items():
        if not (isinstance(info, dict) and ("政策检索" in label or "申报指南检索" in label)
                and CAP in (_pagination_total(info.get("upstream_total")), _pagination_total(info.get("latest_total")))
                and not info.get("limit_reached")):
            continue
        result = _mark_display_limit({"_pagination": info}, CAP, CAP)
        append_policy_sampling_note(report, result, label)
        caliber = report["caliber"]
        # Old messages gave estimated total pages and a remaining count for the display limit.
        old_limit = str(caliber.get("limit") or "")
        caliber["limit"] = re.sub(re.escape(label) + r"：[^。]*?(?:10,?000)[^。]*\u3002", "", old_limit)
        for model_key in ("grant_match", "region_policy"):
            model = core.get(model_key)
            if isinstance(model, dict):
                model.setdefault("caliber_formal", {})["data_scope"] = caliber["data_scope"]
        if label != "政策检索":
            continue
        sample_count = info["rows_scanned"]
        note = f"来源总量显示上限 {CAP:,} 条，本次核查 {sample_count:,} 条，整体总量待核实。"
        for model in (report, core.get("policy_match") or {}):
            for metric in model.get("metrics", []):
                if metric.get("label") == "政策检索结果":
                    metric.update(label="政策明细样本", value=f"{sample_count:,} 条", hint=note)
        for name in ("abstract", "summary"):
            if isinstance(report.get(name), str):
                report[name] = re.sub(r"政策检索结果 10,?000\b", f"政策检索已核查 {sample_count:,} 条", report[name])
        for section in core.get("sections", []):
            if section.get("key") == "search_records":
                section["note"] = note
        relevance = core.get("relevance_summary")
        if isinstance(relevance, dict):
            relevance["公开记录总量"] = None
