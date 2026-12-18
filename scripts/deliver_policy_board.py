#!/usr/bin/env python3
"""Offline interactive Policy Subsidy Pool, L3 Forensics & Opt-In L4 Threshold Board HTML generator."""
from __future__ import annotations

import html
import json
import pathlib
from typing import Any, Dict, List, Mapping

from policy_match_model import build_policy_match_model
from policy_forensics import build_policy_forensics
from static_charts import embed_static_charts


def _esc(val: Any) -> str:
    return html.escape("" if val is None else str(val), quote=True)


def _chart_block(title: str, chart_type: str, spec: Dict[str, Any]) -> str:
    spec_json = html.escape(json.dumps(spec, ensure_ascii=False), quote=True)
    return (
        '<div class="chart-card">'
        f'<div class="panel-title">{_esc(title)}</div>'
        f'<div class="chart-canvas" data-chart="{_esc(chart_type)}" data-spec="{spec_json}"></div>'
        '</div>'
    )


def render_policy_board_html(payload: Mapping[str, Any]) -> str:
    """Render standalone offline Policy Matching Pool, L3 Forensics & Opt-In L4 Threshold Board HTML."""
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

    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""

    charts: List[str] = []
    if model.get("level_dist"):
        charts.append(
            _chart_block(
                "企业获批项目层级结构",
                "pie",
                {"type": "pie", "donut": True, "data": [{"name": r["level"], "value": r["count"]} for r in model["level_dist"]]},
            )
        )
    if forensics.get("gov_level_split"):
        charts.append(
            _chart_block(
                "政策发文政府层级分布",
                "pie",
                {"type": "pie", "donut": True, "data": [{"name": r["level"], "value": r["count"]} for r in forensics["gov_level_split"]]},
            )
        )
    if model.get("agency_stat"):
        top_a = model["agency_stat"][:8][::-1]
        charts.append(
            _chart_block(
                "获批项目归口部门分布",
                "bar",
                {"type": "bar", "orient": "h", "names": [r["agency"][:16] for r in top_a], "values": [r["count"] for r in top_a]},
            )
        )
    if model.get("monthly_trend"):
        mt = model["monthly_trend"]
        charts.append(
            _chart_block(
                "检索政策发布时间趋势",
                "line",
                {"type": "line", "area": True, "x": [m["month"] for m in mt], "series": [{"name": "政策数量", "data": [m["count"] for m in mt]}]},
            )
        )
    if not charts:
        qr = ds.get("quality_report") or {}
        cov = int(qr.get("coverage_pct") or 0)
        pop, tot = qr.get("populated_sections", 0), qr.get("total_sections", 0)
        charts.append(
            _chart_block(
                "政策维度证据覆盖度（补贴条件需以主管部门指南为准）",
                "gauge",
                {"type": "gauge", "value": cov, "max": 100, "level": f"覆盖 {cov}%（{pop}/{tot} 节）"},
            )
        )
    charts_html = f'<div class="chart-grid">{"".join(charts)}</div>'

    fk = forensics.get("summary_kpis") or {}
    kpis = [k for k in (model.get("kpis") or []) if ext_on or "扩展" not in str(k.get("label") or "")]
    kpis.append({"label": "政府层级主力", "value": str(fk.get("top_gov_level", "-")), "hint": f"主力激励主题：{fk.get('top_theme', '-')}"})
    if deep_on:
        inv_l = fk.get("invention_lic")
        kpis.append({
            "label": "资质/发明门槛核验",
            "value": f"高企 {fk.get('hitech_count', 0)} / 发明 {inv_l if inv_l is not None else '-'}",
            "hint": f"荣誉资质 {fk.get('honor_count', 0)} 项（资质与专利实证核验）",
        })
    kpi_html = "".join(
        f'<div class="kpi"><div class="kl">{_esc(k["label"])}</div>'
        f'<div class="kv">{_esc(k["value"])}</div>'
        f'<div class="kh">{_esc(k["hint"])}</div></div>'
        for k in kpis
    )
    disc_html = '<div class="notice">' + "".join(f'<div>• {_esc(d)}</div>' for d in model.get("disclosures") or []) + "</div>"
    hygiene_bar = f'<div class="hygiene-bar"><strong>首步数据核查：</strong>{_esc(hygiene_text)}</div>' if hygiene_text else ""

    # L3 Urgency Queue + Theme Clusters
    u_rows = "".join(
        f'<tr><td><span class="badge-warn">{_esc(q["window_tier"])}</span></td>'
        f'<td><strong>{_esc(q["title"])}</strong></td>'
        f'<td>{_esc(q["agency"])}</td><td>{_esc(q["deadline"])}</td>'
        f'<td>{_esc(q["days_display"])}</td><td>{_esc(q["action"])}</td></tr>'
        for q in (forensics.get("urgency_queue") or [])[:15]
    )
    theme_chips = "".join(
        f'<span class="badge" style="margin:0 6px 6px 0;">{_esc(t["theme"])} ({t["count"]})</span>'
        for t in (forensics.get("theme_clusters") or [])
    )
    l3_html = (
        '<div class="card">'
        '<div class="panel-title">申报期期紧迫度与资助主题聚类</div>'
        f'<div style="margin-bottom:10px;">{theme_chips or "<span style=color:var(--muted)>暂无主题聚类</span>"}</div>'
        '<table><thead><tr><th>窗口状态</th><th>政策/项目标题</th><th>机构</th><th>截止日期</th><th>倒计时</th><th>跟进建议</th></tr></thead>'
        f'<tbody>{u_rows or "<tr><td colspan=6 style=color:#64748b;>当前未命中带窗口期的政策条目。</td></tr>"}</tbody></table>'
        '</div>'
    )

    # L4 Cross-MCP Qualification & Patent Threshold Panel — STRICTLY omitted when deep_on=False
    l4_html = ""
    if deep_on:
        tp = forensics.get("threshold_probe") or {}
        align = list(forensics.get("threshold_alignment") or [])
        if align:
            a_rows = "".join(
                f'<tr><td><strong>{_esc(x["threshold"])}</strong></td>'
                f'<td>{_esc(x["enterprise_fact"])}</td>'
                f'<td>{_esc(x["alignment_note"])}</td></tr>'
                for x in align
            )
            l4_body = f'<table><thead><tr><th>前置门槛类别</th><th>企业资质与专利实证事实</th><th>对照与复核建议</th></tr></thead><tbody>{a_rows}</tbody></table>'
        else:
            msg = "未指定可解析的企业主体，跳过企业资质与专利门槛对照。" if not tp.get("probed") else "已完成资质与专利实证核验，暂未检出对应记录。"
            l4_body = f'<p style="margin:0;color:var(--muted);font-size:12.5px;">{_esc(msg)}</p>'
        honors_list = list(tp.get("honors") or [])
        honor_html = ""
        if honors_list:
            h_rows = "".join(
                f'<tr><td><strong>{_esc(h.get("name"))}</strong></td>'
                f'<td><span class="badge">{_esc(h.get("level"))}</span></td>'
                f'<td>{_esc(h.get("authority"))}</td>'
                f'<td>{_esc(h.get("begin_date") or "-")} ~ {_esc(h.get("end_date") or h.get("valid_until") or "-")}</td>'
                f'<td><span class="badge-warn">{_esc(h.get("validity_status") or "待核")}</span></td></tr>'
                for h in honors_list[:15]
            )
            honor_html = (
                f'<div class="panel-title" style="margin-top:14px;">企业荣誉资质与有效期核验（总计 {int(tp.get("honor_total") or len(honors_list))} 项，展示近期 {min(len(honors_list), 15)} 项）</div>'
                f'<table><thead><tr><th>资质类型</th><th>认定级别</th><th>发证/公示机关</th><th>有效期限</th><th>有效状态</th></tr></thead><tbody>{h_rows}</tbody></table>'
            )
        l4_html = (
            '<div class="card">'
            '<div class="panel-title">企业申报门槛实证对照（高企 / 专精特新 / 发明专利）</div>'
            f'{l4_body}{honor_html}</div>'
        )

    pol_rows = "".join(
        f'<tr data-ptype="{_esc(p["ptype"])}"><td><strong>{_esc(p["title"])}</strong></td>'
        f'<td>{_esc(p["agency"])}</td><td>{_esc(p["region"])}</td>'
        f'<td><span class="badge">{_esc(p["ptype"])}</span></td><td>{_esc(p["pub_date"])}</td>'
        f'<td><span class="badge-warn">{_esc(p["status_note"])}</span></td></tr>'
        for p in model.get("policies") or []
    ) or '<tr><td colspan="6" style="color:#64748b;">当前未返回政策检索样本记录。</td></tr>'

    # Approved project list & Tech project pool — STRICTLY omitted when --basic-only (ext_on=False)
    app_html = ""
    tech_html = ""
    if ext_on:
        app_list = model.get("approved_list") or []
        if app_list:
            app_rows = "".join(
                f'<tr><td><strong>{_esc(a["project_name"])}</strong></td><td>{_esc(a["agency"])}</td>'
                f'<td><span class="badge">{_esc(a["level"])}</span></td><td>{_esc(a["year"])}</td>'
                f'<td>{_esc(a["amount"])}</td></tr>'
                for a in app_list[:60]
            )
            app_html = (
                f'<div class="card"><div class="panel-title">企业历年获批立项全量明细（共 {len(app_list)} 项）</div>'
                f'<table><thead><tr><th>获批立项名称</th><th>主管归口部门</th><th>项目级别</th><th>立项年份</th><th>公示金额</th></tr></thead><tbody>{app_rows}</tbody></table></div>'
            )
        tech_list = model.get("tech_projects") or []
        tech_rows = "".join(
            f'<tr><td><strong>{_esc(t["name"])}</strong></td><td>{_esc(t["agency"])}</td>'
            f'<td>{_esc(t["region"])}</td><td><span class="badge">{_esc(t.get("level") or "-")}</span></td>'
            f'<td>{_esc(t["grant_range"])}</td>'
            f'<td>{_esc(t["window"])}</td><td><span class="badge-warn">{_esc(t.get("window_status") or t["match_status"])}</span></td></tr>'
            for t in tech_list[:60]
        ) or '<tr><td colspan="7" style="color:#64748b;">当前关键词未返回科技项目目录。</td></tr>'
        tech_html = (
            f'<div class="card"><div class="panel-title">科技项目申报检索池（共收录 {len(tech_list)} 项，展示前 {min(len(tech_list), 60)} 项）</div>'
            f'<table><thead><tr><th>项目名称</th><th>归口部门</th><th>地区</th><th>申报层级</th><th>资助金额参考</th><th>申报时间</th><th>窗口状态</th></tr></thead><tbody>{tech_rows}</tbody></table></div>'
        )

    ptypes = sorted({str(p.get("ptype") or "") for p in (model.get("policies") or []) if p.get("ptype")})
    opts = '<option value="">全部政策类型</option>' + "".join(f'<option value="{_esc(t)}">{_esc(t)}</option>' for t in ptypes)

    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(model.get('subject_name'))} · 政策匹配与申报核验看板</title>
<style>
:root{{--bg:#f4f7fb;--card:#fff;--ink:#0f172a;--muted:#475569;--navy:#0b3768;--accent:#0284c7;--border:#dbe3ef;--amber-bg:#fef3c7;--amber-fg:#92400e;--badge:#e8f1fa;--badge-fg:#0b3768;--ok-bg:#ecfdf5;--ok-fg:#065f46;}}
body.theme-dark{{--bg:#0b1220;--card:#111a2e;--ink:#e2e8f0;--muted:#94a3b8;--navy:#1e3a5f;--accent:#38bdf8;--border:#24324d;--amber-bg:#3b2d12;--amber-fg:#fcd34d;--badge:#1b2c48;--badge-fg:#93c5fd;--ok-bg:#0d2f24;--ok-fg:#6ee7b7;}}
*{{box-sizing:border-box;}}body{{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;line-height:1.55;}}
.topbar{{background:var(--navy);color:#fff;padding:18px 28px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;}}
.topbar h1{{margin:0;font-size:20px;}}.topbar .sub{{font-size:12px;opacity:.85;margin-top:4px;}}
.actions{{display:flex;gap:8px;}}.btn{{border:1px solid rgba(255,255,255,.3);background:rgba(255,255,255,.12);color:#fff;padding:6px 12px;border-radius:6px;cursor:pointer;font-size:12px;}}
.wrap{{max-width:1280px;margin:0 auto;padding:20px;display:flex;flex-direction:column;gap:16px;}}
.notice{{background:var(--amber-bg);color:var(--amber-fg);border-left:4px solid #d97706;padding:10px 14px;border-radius:8px;font-size:12.5px;}}
.hygiene-bar{{background:var(--ok-bg);color:var(--ok-fg);border-left:4px solid #10b981;padding:9px 14px;border-radius:8px;font-size:12.5px;}}
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;}}
.kpi{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:14px;}}
.kl{{font-size:12px;color:var(--muted);}}.kv{{font-size:19px;font-weight:700;color:var(--navy);margin:4px 0;}}body.theme-dark .kv{{color:var(--accent);}}.kh{{font-size:11.5px;color:var(--muted);}}
.chart-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:16px;}}
.chart-card,.card{{background:var(--card);border:1px solid var(--border);border-radius:10px;padding:15px;}}
.panel-title{{font-weight:700;color:var(--navy);font-size:14px;margin-bottom:10px;border-bottom:2px solid var(--border);padding-bottom:6px;}}
body.theme-dark .panel-title{{color:var(--accent);}}
.chart-canvas{{width:100%;height:280px;}}
.filter-bar{{display:flex;gap:10px;margin-bottom:10px;}}.filter-bar input,.filter-bar select{{padding:6px 10px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--ink);font-size:13px;}}
table{{width:100%;border-collapse:collapse;font-size:13px;}}th{{background:var(--navy);color:#fff;text-align:left;padding:8px 10px;}}td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11.5px;}}
.badge-warn{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--amber-bg);color:var(--amber-fg);font-size:11px;font-weight:600;}}
@media print{{.actions,.filter-bar{{display:none !important;}}}}
</style>
</head>
<body>
<div class="topbar">
  <div>
    <h1>{_esc(model.get('subject_name'))} · 政策补贴筛选与申报核验看板</h1>
    <div class="sub">生成时间：{_esc(model.get('generated_at'))} | 全条目默认“待核验”，禁止视为确认获批资金 | 离线自包含</div>
  </div>
  <div class="actions">
    <button class="btn" onclick="document.body.classList.toggle('theme-dark')">深浅切换</button>
    <button class="btn" onclick="window.print()">打印/导出 PDF</button>
  </div>
</div>
<div class="wrap">
  {disc_html}
  {hygiene_bar}
  <div class="kpi-grid">{kpi_html}</div>
  {charts_html}
  {l3_html}
  {l4_html}
  {app_html}
  {tech_html}
  <div class="card">
    <div class="panel-title">政策检索与补贴适用性待核验池（共 {len(model.get("policies") or [])} 条）</div>
    <div class="filter-bar">
      <input id="pFilter" type="search" placeholder="筛选政策标题 / 部门 / 地区..." oninput="filterPolicy()">
      <select id="pType" onchange="filterPolicy()">{opts}</select>
    </div>
    <table><thead><tr><th>政策标题</th><th>发布机构</th><th>发布地区</th><th>类型</th><th>发布日期</th><th>申报核验结论</th></tr></thead><tbody id="polBody">{pol_rows}</tbody></table>
  </div>
</div>
<script>{vendor_js}</script>
<script>
function filterPolicy(){{
  var q=(document.getElementById('pFilter').value||'').trim().toLowerCase();
  var t=document.getElementById('pType').value||'';
  document.querySelectorAll('#polBody tr[data-ptype]').forEach(function(tr){{
    var ok=(!q||tr.textContent.toLowerCase().indexOf(q)>=0)&&(!t||tr.getAttribute('data-ptype')===t);
    tr.style.display=ok?'':'none';
  }});
}}
(function(){{
  if(typeof echarts==='undefined'||typeof handaasChartOption!=='function')return;
  document.querySelectorAll('.chart-frame').forEach(function(frame){{
    var c=frame.querySelector('.chart-canvas');if(!c)return;
    try{{
      var opt=handaasChartOption(JSON.parse(c.getAttribute('data-spec')||'null'));
      if(!opt)return;c.style.display='block';
      var ch=echarts.init(c);ch.setOption(opt);
      frame.setAttribute('data-chart-state','ready');
      var st=frame.querySelector('.chart-static');if(st)st.style.display='none';
    }}catch(e){{}}
  }});
}})();
</script>
</body>
</html>"""
    if 'class="chart-canvas"' in html_doc:
        return embed_static_charts(html_doc, vendor_path)
    return html_doc


def write_policy_board_html(payload: Mapping[str, Any], output_path: str | pathlib.Path) -> pathlib.Path:
    out = pathlib.Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_policy_board_html(payload), encoding="utf-8")
    return out
