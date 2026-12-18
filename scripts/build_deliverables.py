#!/usr/bin/env python3
"""V3 Step 2 — Compile data.json (+ optional ai_insights.json) into final deliverables.

Final V3 deliverables for ALL `policy-skill` scenarios (`default`/`enterprise`,
`grant_match`, `region_policy`, `compare`):
  1. Institutional Editable Word Report (`.docx`) with deep-navy cover, colored
     one-sentence 「数据洞察」, embedded 2x Retina ECharts PNG charts, structured
     tables, and clean 「口径与边界」+「指标口径与专业术语注释」appendices.
  2. Clean structured `data.json`.

Retired formats (`.html`, `.xlsx`, `.md`, `.pdf`, `.pptx`) are never emitted and any
stale copies in `output_dir` are purged before compilation.
Automatically executes `verify_gate.py` at completion.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import pathlib
import re
import sys
from typing import Any, Dict, List, Mapping, Optional

from common import json_dumps, print_json
from deliver_policy_scenarios import (
    build_policy_scenario_docx,
    render_grant_match_html,
    render_policy_compare_html,
    render_region_policy_html,
)
from policy_forensics import build_policy_forensics
from policy_match_model import build_policy_match_model
from policy_scenarios import get_scenario_meta, resolve_scenario_mode
from v2_visual_kit import sanitize_scope_copy
from verify_gate import verify_directory

RETIRED_EXT_GLOBS = ("*.html", "*.md", "*.xlsx", "*.pdf", "*.pptx")


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\s]+', "_", str(name or "").strip()).strip("_")
    return (cleaned or "政策分析")[:40]


def _merge_ai_insights(payload: Dict[str, Any], insights: Mapping[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(payload)
    if isinstance(insights, Mapping) and isinstance(insights.get("data_insights"), list) and insights.get("data_insights"):
        out["data_insights"] = list(insights["data_insights"])
        out["data_insights_source"] = "ai_override"
    ds = out.setdefault("data_source", {})
    exec_hl = insights.get("executive_highlights")
    if isinstance(exec_hl, list) and exec_hl:
        out["executive_highlights"] = [dict(c) for c in exec_hl if isinstance(c, Mapping) and c.get("body")][:4]
    if isinstance(insights.get("executive_summary"), list) and insights["executive_summary"]:
        out["executive_summary"] = [str(x) for x in insights["executive_summary"] if str(x).strip()]
    if isinstance(insights.get("insights"), list) and insights["insights"]:
        out["insights"] = [dict(x) for x in insights["insights"] if isinstance(x, Mapping)]
    if insights.get("summary"):
        out["summary"] = str(insights["summary"])
    ds["ai_insights_applied"] = True
    ds["ai_insights_at"] = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    return out


_REPORT_COPY = (
    ('国家+省级高阶立项领跑', '国家级和省级立项合计最多的企业'),
    ('30天内冲刺窗口', '30 天内申报截止'),
    ('初筛高适配项目', '初筛较为匹配的项目'),
    ('财务研发占比与合规一票否决项', '研发投入占比和申报资格限制'),
    ('非单企业绑定视角：本报告面向区域产业研判与通用申报排期，不绑定单一企业资质；若需评估具体企业的申报命中率，请配合企业资质与专利门槛专项核验。', '适用范围：本报告列出区域政策和项目时间安排。具体企业的资格需对照当期申报通知逐项核实。'),
    ('以已授权发明专利数占企业专利总量的比例衡量核心知识产权壁垒，直接对应国家重点研发计划与揭榜挂帅项目对 I 类知识产权的硬性门槛。', '发明专利授权数占企业专利总量的比例用于比较专利构成。申报所需的知识产权类型及数量以各项目指南为准。'),
    ('跨区域项目参照：科技项目池同时列示属地专项与全国在报「低空/目标赛道」参考项目，异地项目需企业具备当地独立注册主体方可申报。', '跨区域项目：本地和全国项目分别列示。异地企业可否申报，以各项目对注册地、经营地的要求为准。'),
    ('以已授权发明专利数占企业专利总量的比例衡量核心知识产权壁垒', '以发明专利授权数占企业专利总量的比例比较专利构成'),
    ('打通「顶层产业政策文件 → 可申报落地资金项目」的决策链路', '便于逐项核对政策文件和具体申报通知'),
    ('多主体全量获批立项、荣誉资质差距与发明专利壁垒横向对标', '获批项目、荣誉资质和发明专利比较'),
    ('适用场景：报告结论服务于政策分析', '适用范围：本报告用于核对政策'),
    ('区域产业政策全景追踪', '区域产业政策跟踪'),
    ('竞争力与背书含金量', '项目及认定情况'),
    ('区域政策全景密度', '地区发文情况'),
    ('黄金窗口倒计时', '申报截止日期'),
    ('高额资助基准池', '高额资助参考项目'),
    ('检索赛道关键词', '检索关键词'),
    ('发明专利壁垒', '发明专利授权情况'),
    ('科技项目窗口', '科技项目申报期'),
    ('实务推进上应', '建议'),
    ('发明专利背书', '发明专利授权情况'),
    ('高额基准池', '高额资助参考项目'),
    ('政策研判', '政策分析'),
    ('申报窗口', '申报期'),
    ('产业赛道', '产业领域'),
    ('梯次申报', '分批申报'),
    ('优势印证', '比较结果'),
    ('研判维度', '分析项目'),
    ('高含金量', '重点'),
    ('同赛道', '同一领域的'),
    ('跨赛道', '其他领域'),
    ('赛道', '领域'),
)
_REPORT_FIELDS = frozenset({
    "summary", "abstract", "executive_summary", "headline", "body", "feature", "evidence",
    "interpretation", "topic", "sentence", "conclusion", "tag", "scope_note", "data_scope",
    "attention_points", "attention_text", "reference_basis", "limit", "hint", "label", "match_type",
    "action", "summary_text", "summary_line", "action_takeaway", "methodology_note", "fto_disclaimer",
    "executive_judgment", "source_tag", "pool_tag", "处理方式", "发现情况", "问题类型",
    'threshold',
})


def _refresh_report_copy(bundle: Dict[str, Any]) -> None:
    """Update earlier report prose only. Keep record titles, source text, codes and totals intact."""
    def rewrite(value, field):
        if isinstance(value, str) and field in _REPORT_FIELDS:
            value = re.sub(r"完成 ([\d,]+) 份高价值政策全文穿透，锁定资金与申报入口", r"\1 份政策原文中的奖补条款和申报要求", value)
            for old, new in _REPORT_COPY:
                value = value.replace(old, new)
            return value
        if isinstance(value, list):
            for index, item in enumerate(value):
                value[index] = rewrite(item, field)
            return value
        if isinstance(value, dict):
            for key, item in value.items():
                value[key] = rewrite(item, key)
            return value
        return value

    # Titles in original records (news, patents, projects) and all identifier fields stay as supplied.
    for key in ("title", "subtitle", "summary", "abstract", "executive_summary", "executive_highlights",
                "insights", "data_insights", "decision_evidence", "metrics", "caliber", "caliber_formal",
                "synthesized_conclusions", "core_analysis"):
        if key in bundle:
            bundle[key] = rewrite(bundle[key], "headline" if key in ("title", "subtitle") else key)
    region = (bundle.get("core_analysis") or {}).get("region_policy") or {}
    for item in region.get("executive_highlights") or []:
        if isinstance(item, dict) and "title" in item:
            item["title"] = rewrite(item["title"], "headline")
    for item in bundle.get("executive_highlights") or []:
        if isinstance(item, dict) and "title" in item:
            item["title"] = rewrite(item["title"], "headline")
    for key in ("quality_report", "data_hygiene"):
        source = bundle.get("data_source") or {}
        if key in source:
            source[key] = rewrite(source[key], key)


def _scrub_user_copy(obj: Any, *, key: str = "") -> Any:
    if key in (
        "mcp_server", "mcp_servers", "server", "server_name", "server_dir",
        "tool", "tools", "analysis_mode", "scenario_mode", "keywordType", "schema_version",
        "report_type", "domain", "kind", "path", "url", "origin_url", "pnOriginUrl",
    ):
        return obj
    if key == "products" and isinstance(obj, list):
        return [_scrub_user_copy(x) for x in obj]
    if isinstance(obj, str):
        return sanitize_scope_copy(obj)
    if isinstance(obj, list):
        return [_scrub_user_copy(x) for x in obj]
    if isinstance(obj, dict):
        return {k: _scrub_user_copy(v, key=str(k)) for k, v in obj.items()}
    return obj


def _clean_v2_bundle(payload: Mapping[str, Any]) -> Dict[str, Any]:
    out = _scrub_user_copy(copy.deepcopy(dict(payload)))
    out["schema_version"] = "v2"
    ds = out.setdefault("data_source", {})
    ds.pop("semantic_review", None)
    for k in ("abstract", "summary"):
        if out.get(k):
            out[k] = sanitize_scope_copy(out[k])
    if isinstance(out.get("executive_summary"), list):
        out["executive_summary"] = [sanitize_scope_copy(x) for x in out["executive_summary"]]
    if isinstance(out.get("caliber"), dict) and out["caliber"].get("limit"):
        out["caliber"]["limit"] = sanitize_scope_copy(out["caliber"]["limit"])
    return out


def _purge_retired_files(out_dir: pathlib.Path) -> None:
    for legacy_name in ("report.html", "report.md"):
        leg = out_dir / legacy_name
        if leg.is_file():
            leg.unlink()
    for ext in RETIRED_EXT_GLOBS:
        for old_f in out_dir.glob(ext):
            if old_f.is_file():
                old_f.unlink()


def compile_deliverables(
    payload: Mapping[str, Any],
    output_dir: pathlib.Path,
    *,
    ai_insights: Optional[Mapping[str, Any]] = None,
    emit_pdf: bool = False,
) -> Dict[str, Any]:
    _ = emit_pdf  # Retained as harmless no-op CLI/API parameter under V3 pure Word + data.json spec.
    _ndg_dir = str(pathlib.Path(__file__).resolve().parent)
    if _ndg_dir not in sys.path:
        sys.path.insert(0, _ndg_dir)
    from no_data_guard import abort_if_no_data as _abort_if_no_data
    _abort_if_no_data(payload, domain_slug="policy-skill", domain_label="产业政策与科技补贴")
    out_dir = pathlib.Path(output_dir).expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # Purge all stale & retired deliverable artifacts before fresh compilation
    _purge_retired_files(out_dir)
    for old_dx in out_dir.glob("*.docx"):
        if old_dx.is_file():
            old_dx.unlink()

    bundle = _clean_v2_bundle(payload)
    if isinstance(ai_insights, Mapping) and ai_insights:
        bundle = _merge_ai_insights(bundle, ai_insights)

    from policy_windows import apply_policy_limits_to_snapshot
    from report_evidence import enrich_report
    apply_policy_limits_to_snapshot(bundle)
    enrich_report(bundle, "policy")
    _refresh_report_copy(bundle)

    mode = resolve_scenario_mode(bundle)
    meta = get_scenario_meta(mode)
    core = bundle.setdefault("core_analysis", {})
    ds = bundle.get("data_source") or {}
    subj = bundle.get("subject") or {}

    if mode in ("grant_match", "region_policy", "compare"):
        sub_obj = core.get("grant_match") or core.get("region_policy") or core.get("policy_compare") or {}
        raw_name = str(
            sub_obj.get("subject_name")
            or subj.get("enterprise")
            or subj.get("keyword")
            or subj.get("matchKeyword")
            or "政策分析"
        )
        if mode == "grant_match":
            in_memory_html = render_grant_match_html(bundle)
        elif mode == "region_policy":
            in_memory_html = render_region_policy_html(bundle)
        else:
            in_memory_html = render_policy_compare_html(bundle)
    else:
        en = ds.get("enabled_modules") or {}
        deep_on = bool(en.get("deep_probe_enabled", True))
        ext_on = bool(en.get("extended_enabled", True))
        if "policy_match" not in core:
            core["policy_match"] = build_policy_match_model(bundle, dry_run=bool(ds.get("dry_run")))
        if "policy_forensics" not in core:
            core["policy_forensics"] = build_policy_forensics(
                bundle, dry_run=bool(ds.get("dry_run")), deep_probe_enabled=deep_on, extended_enabled=ext_on
            )
        raw_name = str(subj.get("enterprise") or subj.get("keyword") or subj.get("matchKeyword") or "目标政策")
        in_memory_html = ""

    safe_name = _safe_filename(raw_name)
    docx_path = out_dir / f"{meta['docx_prefix']}_{safe_name}.docx"
    build_policy_scenario_docx(bundle, docx_path, cockpit_html=in_memory_html)

    data_path = out_dir / "data.json"
    deliverables: List[Dict[str, Any]] = [
        {"kind": "docx", "title": f"{meta['docx_prefix']}（Word）", "path": str(docx_path)},
        {"kind": "data_json", "title": "结构化分析数据包", "path": str(data_path)},
    ]
    bundle["deliverables"] = deliverables
    from data_insights_engine import build_data_insights as _build_di
    bundle["data_insights"] = _build_di(bundle)
    data_path.write_text(json_dumps(bundle, pretty=True), encoding="utf-8")

    from report_layout_flow import apply_institutional_docx_flow as _apply_docx_flow
    _apply_docx_flow(docx_path, bundle)

    # Final safeguard: ensure zero retired files remain on disk
    _purge_retired_files(out_dir)

    gate = verify_directory(out_dir)
    return {
        "ok": gate["ok"],
        "output_dir": str(out_dir),
        "ai_insights_applied": bool((bundle.get("data_source") or {}).get("ai_insights_applied")),
        "deliverables": deliverables,
        "verify_gate": gate,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="V3 Step 2: Compile data.json (+ optional ai_insights.json) into final Word (.docx) + data.json deliverables."
    )
    parser.add_argument("--input", required=True, help="Input data.json path")
    parser.add_argument("--insights", help="Optional ai_insights.json from host AI agent")
    parser.add_argument("--output-dir", required=True, help="Output directory")
    parser.add_argument("--pdf", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    payload = json.loads(pathlib.Path(args.input).expanduser().resolve().read_text(encoding="utf-8"))
    ai_ins = json.loads(pathlib.Path(args.insights).expanduser().resolve().read_text(encoding="utf-8")) if args.insights else None
    res = compile_deliverables(payload, pathlib.Path(args.output_dir), ai_insights=ai_ins, emit_pdf=args.pdf)
    print_json(res)
    if not res["ok"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
