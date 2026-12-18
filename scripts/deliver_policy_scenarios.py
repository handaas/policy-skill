#!/usr/bin/env python3
"""Bespoke V2 multi-format deliverables for policy-skill scenarios (`grant_match`, `region_policy`, `compare`).

Generates all four synchronized outputs reusing institutional design tokens,
offline ECharts SVG pre-rendering via Node.js, and 2x Retina Word figures:
  1. Flagship Dual-Mode HTML (Interactive Board + native @media print A4/PDF)
  2. Multi-sheet Excel Workbook (.xlsx)
  3. Editable Word Report (.docx) with styled cover, callouts & chart PNGs
  4. Executive IM Markdown Brief (.md)
"""
from __future__ import annotations

import html
import io
import json
import math
import pathlib
import re
import tempfile
import unicodedata
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import docx
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from policy_forensics import build_policy_forensics
from policy_match_model import build_policy_match_model
from policy_scenarios import get_scenario_meta, resolve_scenario_mode
from static_charts import embed_static_charts
from v2_visual_kit import (
    DOMAIN_GLOSSARY,
    V2_ENHANCE_CSS,
    _extract_caliber,
    highlight_conclusion_html,
    highlight_conclusion_markdown,
    sanitize_scope_copy,
)

# --------------------------------------------------------------------------- #
# Scenario-Specific Glossaries
# --------------------------------------------------------------------------- #

_SCENARIO_GLOSSARY: Dict[str, List[Tuple[str, str]]] = {
    "grant_match": [
        ("申报期倒计时分级", "按申报截止日期距当前日期的天数，将在报科技项目划分为「即将截止(<=14天)」「30天内冲刺」「充裕开放(>30天)」与「常年/待核截止日」，辅助团队按紧迫度分配材料编制资源。"),
        ("资格初筛适配分级", "综合企业注册属地、有效高企资质、国家级平台荣誉、发明专利授权储备与项目层级自动初筛为高适配/中适配/参考关注，用于排序聚焦而非官方审核通过承诺。"),
        ("高额资助参考项目(≥50万)", "筛选单笔公示资助额达到 50 万元及以上的同一领域的项目，直观反映重大科技攻关、标杆场景与购置补助等高额度资金通道的历史与在报基准水平。"),
        ("高企与荣誉双库核验", "交叉比对高新技术企业历史证书库与荣誉资质最新备案公示批次，精准识别「历史证书刚到期但最新批次已完成新续认定」的真实状态，避免误判。"),
        ("历年获批立项查重", "将全部候选在报项目与企业历年已获批立项全量明细做关键词重叠筛查，提前提示核验同类财政资金排他条款，防范重复资助合规风险。"),
        ("属地法人适配性", "区分全国通用的国家级项目、企业注册地本省属地项目与外省市地方项目；外省市项目需确认企业在当地设有独立纳税法人主体后方可评估申报。"),
    ],
    "region_policy": [
        ("政策类型结构", "对目标区域和时段内的公开政策按类型统计，表头注明全量或样本口径。统计结果用于观察政策发布与项目申报的结构。"),
        ("标题确认与正文线索", "将标题直接命中目标产业关键词的文件标注为「标题确认」核心政策，仅在正文提及的标注为「正文线索」，有效过滤泛政务会议通稿的统计噪声。"),
        ("政策原文全文精读", "对高相关性申报指南与省市级核心文件逐份穿透政策正文，自动提取最高资助金额线索、申报截止日期、附件清单及官方原文链接。"),
        ("省直与地市热力分布", "基于政策发布地区字段拆分省直部门与各地市发文密度，帮助产业招商与政府事务团队快速定位政策扶持力度最强的核心城市群。"),
        ("多级转发去重", "自动按政策唯一标识与标题+发文日归并跨渠道与多级转发的重复条目，确保月度发文趋势与机构排行反映真实政策供给频次。"),
        ("配套科技项目申报期", "同步关联目标区域的专项科技立项库与全国同一领域的在报项目池，便于逐项核对政策文件和具体申报通知。"),
    ],
    "compare": [
        ("高阶立项占比（国家+省）", "将企业历年获批的国家级与省级立项数之和除以总立项数，衡量企业承接高能级重大科技专项的核心项目及认定情况。"),
        ("全量获批明细对齐", "按统一口径拉取各对标企业历年获批立项全量清单，对比各自在科技部、工信部及属地科技/经信厅的渠道深耕结构。"),
        ("荣誉资质差距矩阵", "横向比对各企业持有的高企、国家企业技术中心、重点实验室、工业设计中心、绿色工厂与知识产权示范企业等标签，识别可对标补齐的空白资质。"),
        ("五维竞争力相对雷达", "以参与对标企业中各维度（立项总量、高阶立项、荣誉总量、发明授权、归口广度）的最大值为 100 分做相对归一化，直观展现同行间强弱结构。"),
        ("发明专利授权占比", "发明专利授权数占企业专利总量的比例用于比较专利构成。申报所需的知识产权类型及数量以各项目指南为准。"),
        ("异构金额量纲隔离", "针对部分地区历史立项公示中存在的「万元」与「元」混杂问题，对标阶段主动隔离异构金额加总，确保横向对比口径严谨无失真。"),
    ],
}

# --------------------------------------------------------------------------- #
# Common HTML helpers
# --------------------------------------------------------------------------- #

_INTERACTIVE_JS = r"""
function filterTableRows(inputId, bodyId, selId, selCol){
  var q = (document.getElementById(inputId) ? document.getElementById(inputId).value : '').trim().toLowerCase();
  var sv = (selId && document.getElementById(selId)) ? document.getElementById(selId).value : '';
  var tbody = document.getElementById(bodyId);
  if(!tbody) return;
  var filtering = !!(q || sv);
  var shown = 0;
  tbody.querySelectorAll('tr').forEach(function(tr){
    if(tr.classList.contains('empty-row')) return;
    var okQ = !q || tr.textContent.toLowerCase().indexOf(q) >= 0;
    var okS = true;
    if(sv && typeof selCol === 'number'){
      var td = tr.children[selCol];
      okS = td ? td.textContent.trim().indexOf(sv) >= 0 : false;
    }
    var okFold = filtering || tr.getAttribute('data-expanded') === '1' || !tr.classList.contains('row-extra');
    var vis = okQ && okS && okFold;
    tr.style.display = vis ? 'table-row' : 'none';
    if(vis) shown++;
  });
  var pill = document.getElementById(bodyId + '_cnt');
  if(pill) pill.textContent = '当前显示 ' + shown + ' 条';
}

function toggleFoldRows(bodyId, btn){
  var tbody = document.getElementById(bodyId);
  if(!tbody) return;
  var nextOpen = btn.getAttribute('data-open') !== '1';
  btn.setAttribute('data-open', nextOpen ? '1' : '0');
  tbody.querySelectorAll('tr.row-extra').forEach(function(tr){
    tr.setAttribute('data-expanded', nextOpen ? '1' : '0');
    tr.style.display = nextOpen ? 'table-row' : 'none';
  });
  var tot = btn.getAttribute('data-total') || '';
  var lim = btn.getAttribute('data-limit') || '20';
  btn.textContent = nextOpen ? ('收起至前 ' + lim + ' 条') : ('展开全部 ' + tot + ' 条');
  var vis = 0;
  tbody.querySelectorAll('tr').forEach(function(tr){
    if(!tr.classList.contains('empty-row') && window.getComputedStyle(tr).display !== 'none') vis++;
  });
  var pill = document.getElementById(bodyId + '_cnt');
  if(pill) pill.textContent = '当前显示 ' + vis + ' 条';
}

function exportScenarioCsv(tableId, filename){
  var tbl = document.getElementById(tableId);
  if(!tbl) return;
  var rows = [];
  tbl.querySelectorAll('tr').forEach(function(tr){
    if(tr.classList.contains('empty-row')) return;
    if(tr.style.display === 'none' && !tr.classList.contains('row-extra')) return;
    var cols = [];
    tr.querySelectorAll('th,td').forEach(function(cell){
      var t = (cell.textContent || '').replace(/\s+/g, ' ').trim().replace(/"/g, '""');
      cols.push('"' + t + '"');
    });
    if(cols.length) rows.push(cols.join(','));
  });
  var blob = new Blob(['\uFEFF' + rows.join('\n')], {type: 'text/csv;charset=utf-8;'});
  var a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  setTimeout(function(){ URL.revokeObjectURL(a.href); a.remove(); }, 300);
}

(function(){
  if(typeof echarts === 'undefined' || typeof handaasChartOption !== 'function') return;
  var charts = [];
  document.querySelectorAll('.chart-frame').forEach(function(frame){
    var c = frame.querySelector('.chart-canvas');
    if(!c) return;
    try{
      var spec = JSON.parse(c.getAttribute('data-spec') || 'null');
      var opt = handaasChartOption(spec);
      if(!opt) return;
      var inst = echarts.init(c);
      inst.setOption(opt);
      frame.setAttribute('data-chart-state', 'ready');
      charts.push(inst);
    }catch(e){}
  });
  if(charts.length){
    window.addEventListener('resize', function(){
      charts.forEach(function(ch){ try{ ch.resize(); }catch(e){} });
    });
  }
})();
"""


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else "-"), quote=True)


def _sec_head_html(num: str, title: str, sub: str = "", badge: str = "") -> str:
    sub_h = f'<p class="bv-sec-sub">{_esc(sub)}</p>' if sub else ""
    bdg_h = f'<span class="v2-badge">{_esc(badge)}</span>' if badge else ""
    return (
        '<div class="bv-sec-head"><div>'
        f'<div class="bv-sec-title-row"><span class="bv-sec-num">{_esc(num)}</span><h2 class="bv-sec-h2">{_esc(title)}</h2></div>'
        f'{sub_h}</div>{bdg_h}</div>'
    )


def _exec_strip_html(cards: Sequence[Mapping[str, Any]], gen_date: str, tag_label: str) -> str:
    parts: List[str] = []
    for c in cards[:4]:
        tone = str(c.get("tone") or "navy")
        cls = f"exec-card tone-{tone}" if tone in ("accent", "warn", "ok") else "exec-card"
        parts.append(
            f'<article class="{cls}">'
            f'<div class="exec-head"><span class="exec-tag">{_esc(c.get("tag", "核心研判"))}</span>'
            f'<strong class="exec-title">{_esc(c.get("title", ""))}</strong></div>'
            f'<div class="exec-body">{highlight_conclusion_html(c.get("body", ""))}</div>'
            '</article>'
        )
    return (
        '<section class="exec-strip" id="v2-exec">'
        '<div class="exec-strip-head">'
        f'<span class="exec-strip-pill">{_esc(tag_label)}</span>'
        f'<span class="exec-strip-meta">数据生成日期：{_esc(gen_date)} ｜ 多维结构化研判</span>'
        '</div>'
        f'<div class="exec-grid">{"".join(parts)}</div>'
        '</section>'
    )


def _caliber_bento_html(cf: Mapping[str, Any]) -> str:
    pts = [p for p in (cf.get("attention_points") or []) if str(p or "").strip()]
    attn_cards = "".join(
        f'<div class="bv-attn-item"><span class="bv-attn-num">{i:02d}</span><span>{highlight_conclusion_html(pt)}</span></div>'
        for i, pt in enumerate(pts, start=1)
    )
    attn_block = (
        f'<div class="bv-cal-attn"><div class="bv-cal-k">需要注意的点</div><div class="bv-attn-grid">{attn_cards}</div></div>'
        if attn_cards else ""
    )
    return (
        '<div class="bv-bento-caliber">'
        '<div class="bv-cal-top">'
        f'<div class="bv-cal-box"><div class="bv-cal-k">数据范围</div><div class="bv-cal-v">{highlight_conclusion_html(cf.get("data_scope") or "-")}</div></div>'
        f'<div class="bv-cal-box ref"><div class="bv-cal-k">参考依据</div><div class="bv-cal-v">{highlight_conclusion_html(cf.get("reference_basis") or "-")}</div></div>'
        '</div>'
        f'{attn_block}'
        '</div>'
    )


def _hygiene_section_html(hyg: Mapping[str, Any]) -> str:
    raw_c = int(hyg.get("raw_records") or 0)
    cln_c = int(hyg.get("clean_records") or 0)
    ded_c = int(hyg.get("dedup_removed") or 0)
    ano_c = int(hyg.get("anomaly_count") or 0)
    funnel = (
        '<div class="bv-funnel">'
        f'<div class="bv-fcard"><div class="bv-flbl">原始采集记录</div><div class="bv-fval">{raw_c:,} 条</div></div>'
        f'<div class="bv-fcard ok"><div class="bv-flbl">清洗有效可用</div><div class="bv-fval">{cln_c:,} 条</div></div>'
        f'<div class="bv-fcard info"><div class="bv-flbl">去重归并拦截</div><div class="bv-fval">{ded_c:,} 条</div></div>'
        f'<div class="bv-fcard warn"><div class="bv-flbl">标注日期/异构异常</div><div class="bv-fval">{ano_c:,} 处</div></div>'
        '</div>'
    )
    findings = list(hyg.get("findings_and_actions") or [])
    cards = "".join(
        '<article class="bv-issue-card">'
        f'<div class="bv-issue-head"><span class="bv-issue-title">{_esc(it.get("问题类型") or "数据核查")}</span><span class="bv-issue-badge">已核查处理</span></div>'
        f'<div class="bv-issue-find"><strong>发现情况：</strong>{highlight_conclusion_html(it.get("发现情况") or "-")}</div>'
        f'<div class="bv-issue-fix"><strong>处理方式：</strong>{highlight_conclusion_html(it.get("处理方式") or "-")}</div>'
        '</article>'
        for it in findings
    )
    return f'{funnel}<div class="bv-issue-grid">{cards}</div>'


def _glossary_grid_html(glossary: Sequence[Tuple[str, str]]) -> str:
    items = "".join(
        f'<div class="bv-gloss-item"><div class="bv-gloss-term">{_esc(term)}</div><div class="bv-gloss-def">{_esc(defn)}</div></div>'
        for term, defn in glossary
    )
    return f'<div class="bv-gloss-grid">{items}</div>'


def _chart_card_html(title: str, subtitle: str, spec: Mapping[str, Any]) -> str:
    spec_json = html.escape(json.dumps(spec, ensure_ascii=False), quote=True)
    sub = f'<div class="chart-sub">{_esc(subtitle)}</div>' if subtitle else ""
    return (
        '<div class="chart-card">'
        f'<div class="panel-title"><span>{_esc(title)}</span><span class="badge">ECharts</span></div>'
        f'{sub}'
        f'<div class="chart-canvas" data-chart="{_esc(spec.get("type", "bar"))}" data-spec="{spec_json}"></div>'
        '</div>'
    )


def _pill_cls(text: str) -> str:
    if any(k in text for k in ("即将截止", "已到期", "排他", "待核最新")):
        return "pill-risk"
    if any(k in text for k in ("30天内", "即将到期", "中适配", "需核")):
        return "pill-warn"
    if any(k in text for k in ("高适配", "在期有效", "开放", "申报中", "国家级", "标题确认", "无历史同名")):
        return "pill-ok"
    return "badge"


def _scenario_html_shell(
    *,
    title: str,
    subject_name: str,
    hero_sub: str,
    hero_pill: str,
    nav_links: Sequence[Tuple[str, str]],
    body_html: str,
    gen_date: str,
) -> str:
    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"
    vendor_js = vendor_path.read_text(encoding="utf-8") if vendor_path.exists() else ""
    nav_html = (
        '<nav class="v2-quicknav" aria-label="板块直达"><div class="v2-quicknav-in">'
        '<span style="font-size:11.5px;font-weight:700;color:var(--muted);">板块直达：</span>'
        + "".join(f'<a class="v2-qlink" href="{h}">{_esc(l)}</a>' for h, l in nav_links)
        + '</div></nav>'
    )
    doc = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(subject_name)} · {_esc(title)}</title>
<style>
:root {{
  --bg:#f4f7fb; --card:#ffffff; --ink:#0f172a; --muted:#64748b;
  --navy:#0f3a6e; --accent:#0284c7; --border:#dbe5f0; --badge:#e8f2fc; --badge-fg:#0b4f94;
}}
body.theme-dark {{
  --bg:#09111f; --card:#101c30; --ink:#e2e8f0; --muted:#94a3b8;
  --navy:#1d4ed8; --accent:#38bdf8; --border:#1e304d; --badge:#172b4d; --badge-fg:#93c5fd;
}}
*{{box-sizing:border-box;}}
html{{scroll-behavior:smooth;}}
body{{margin:0;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;background:var(--bg);color:var(--ink);line-height:1.55;}}
.topbar{{background:linear-gradient(120deg,#082040,#0f4c81 62%,#0284c7);color:#fff;padding:20px 26px;display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:14px;}}
.topbar-title-row{{display:flex;align-items:center;gap:10px;flex-wrap:wrap;}}
.topbar h1{{margin:0;font-size:20px;letter-spacing:.2px;}}
.hero-pill{{background:rgba(255,255,255,.16);border:1px solid rgba(255,255,255,.32);color:#fff;padding:2px 10px;border-radius:999px;font-size:11px;font-weight:700;}}
.sub{{font-size:12px;opacity:.9;margin-top:5px;}}
.actions{{display:flex;gap:8px;flex-wrap:wrap;}}
.btn{{border:1px solid rgba(255,255,255,.35);background:rgba(255,255,255,.12);color:#fff;padding:7px 12px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}}
.btn:hover{{background:rgba(255,255,255,.24);}}
.btn-primary{{background:#ffffff;color:#0b2952;border-color:#ffffff;font-weight:700;}}
.btn-mini{{border:1px solid var(--border);background:var(--bg);color:var(--ink);padding:4px 10px;border-radius:6px;cursor:pointer;font-size:12px;font-weight:600;}}
.btn-mini:hover{{background:var(--navy);color:#fff;border-color:var(--navy);}}
.wrap{{max-width:1380px;margin:0 auto;padding:18px 20px 44px;display:flex;flex-direction:column;gap:16px;}}
.kpi-grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;}}
.kpi{{background:var(--bg);border:1px solid var(--border);border-top:3px solid var(--navy);border-radius:10px;padding:13px 15px;}}
.kpi .label{{font-size:12px;color:var(--muted);font-weight:600;}}
.kpi .val{{font-size:20px;font-weight:800;color:var(--navy);margin:4px 0;font-variant-numeric:tabular-nums;}}
body.theme-dark .kpi .val{{color:var(--accent);}}
.kpi .hint{{font-size:11.5px;color:var(--muted);line-height:1.45;}}
.chart-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin-top:14px;}}
@media (max-width:920px){{.chart-grid{{grid-template-columns:1fr;}}}}
.chart-card,.card{{background:var(--card);border:1px solid var(--border);border-radius:11px;padding:16px 18px;scroll-margin-top:56px;}}
.panel-title{{font-weight:700;color:var(--navy);font-size:14.5px;margin-bottom:8px;border-bottom:2px solid var(--border);padding-bottom:6px;display:flex;justify-content:space-between;align-items:center;gap:8px;}}
body.theme-dark .panel-title{{color:var(--accent);}}
.chart-sub{{font-size:11.5px;color:var(--muted);margin:-2px 0 8px;}}
.chart-canvas{{width:100%;height:300px;}}
.card-head-row{{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px;}}
.filter-bar{{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px;}}
.filter-bar input[type="search"],.filter-bar select{{padding:6px 10px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--ink);font-size:12.5px;}}
.filter-bar input[type="search"]{{min-width:240px;}}
.cnt-pill{{font-size:11.5px;color:var(--muted);margin-left:auto;}}
table{{width:100%;border-collapse:collapse;font-size:12.5px;}}
th{{background:var(--navy);color:#fff;text-align:left;padding:8px 10px;font-weight:600;white-space:nowrap;}}
td{{padding:8px 10px;border-bottom:1px solid var(--border);vertical-align:top;}}
tbody tr:nth-child(even){{background:rgba(148,163,184,.05);}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;background:var(--badge);color:var(--badge-fg);font-size:11px;font-weight:600;white-space:nowrap;}}
.pill-ok{{display:inline-block;padding:2px 8px;border-radius:999px;background:#dcfce7;color:#166534;font-size:11px;font-weight:700;white-space:nowrap;}}
.pill-warn{{display:inline-block;padding:2px 8px;border-radius:999px;background:#fef3c7;color:#92400e;font-size:11px;font-weight:700;white-space:nowrap;}}
.pill-risk{{display:inline-block;padding:2px 8px;border-radius:999px;background:#fee2e2;color:#b91c1c;font-size:11px;font-weight:700;white-space:nowrap;}}
.row-extra{{display:none;}}tr.row-extra[data-expanded="1"],tr.row-extra[data-open="1"]{{display:table-row;}}
.num-col{{text-align:right;font-variant-numeric:tabular-nums;font-weight:600;white-space:nowrap;}}
.detail-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px;}}
@media (max-width:860px){{.detail-grid{{grid-template-columns:1fr;}}}}
.detail-card{{background:var(--bg);border:1px solid var(--border);border-left:4px solid var(--navy);border-radius:9px;padding:12px 14px;display:flex;flex-direction:column;gap:6px;}}
.detail-title{{font-size:13.5px;font-weight:800;color:var(--ink);line-height:1.45;}}
.detail-meta{{font-size:11.5px;color:var(--muted);display:flex;gap:8px;flex-wrap:wrap;align-items:center;}}
.detail-clue{{font-size:12px;background:rgba(2,132,199,.08);border-left:3px solid #0284c7;padding:6px 9px;border-radius:5px;}}
.detail-digest{{font-size:12px;color:var(--ink);line-height:1.58;}}
{V2_ENHANCE_CSS}
@media print{{
  .chart-grid,.detail-grid{{grid-template-columns:repeat(2,minmax(0,1fr)) !important;gap:10px !important;}}
  .chart-frame{{height:240px !important;}}
  .btn-mini{{display:none !important;}}
}}
</style>
</head>
<body>
<header class="topbar">
  <div>
    <div class="topbar-title-row">
      <h1>{_esc(subject_name)} · {_esc(title)}</h1>
      <span class="hero-pill">{_esc(hero_pill)}</span>
    </div>
    <div class="sub">{_esc(hero_sub)}</div>
  </div>
  <div class="actions">
    <button class="btn" onclick="document.body.classList.toggle('theme-dark')">深浅切换</button>
    <button class="btn btn-primary" onclick="window.print()">打印 / 导出 PDF</button>
  </div>
</header>
{nav_html}
<main class="wrap">
{body_html}
<footer class="v2-print-footer">{_esc(subject_name)} · {_esc(title)} · 生成时间 {_esc(gen_date)}</footer>
</main>
<script>{vendor_js}</script>
<script>{_INTERACTIVE_JS}</script>
</body>
</html>"""
    if 'class="chart-canvas"' in doc:
        return embed_static_charts(doc, vendor_path)
    return doc


# --------------------------------------------------------------------------- #
# 1. HTML Renderers (`grant_match`, `region_policy`, `compare`)
# --------------------------------------------------------------------------- #

def render_grant_match_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("grant_match") or {}
    kpis = m.get("kpis") or {}
    qual = m.get("qual_ledger") or {}
    countdown = list(m.get("countdown_queue") or [])
    high_pool = list(m.get("high_grant_pool") or [])
    approved = list(m.get("approved_list") or [])
    guides = list(m.get("guides") or [])
    charts = m.get("charts") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    sname = str(m.get("subject_name") or "可申报资金项目匹配")
    ent = str(m.get("enterprise") or "-")
    kw = str(m.get("keyword") or "-")

    blocks: List[str] = []
    blocks.append(_exec_strip_html(m.get("executive_highlights") or [], gen_date, "核心申报研判摘要"))
    blocks.append(
        '<section class="card" id="sec-caliber">'
        + _sec_head_html("01", "口径与边界", "明确核验企业主体、实时在报资金项目池与资质门槛核查边界", "数据范围 · 参考依据 · 注意事项")
        + _caliber_bento_html(m.get("caliber_formal") or {})
        + '</section>'
    )
    blocks.append(
        '<section class="card" id="sec-hygiene">'
        + _sec_head_html("02", "数据问题发现以及处理方式", sanitize_scope_copy((m.get("data_hygiene") or {}).get("summary_text") or ""), "透明披露 · 自动净化")
        + _hygiene_section_html(m.get("data_hygiene") or {})
        + '</section>'
    )

    # 03 KPI + 4 Charts
    kpi_html = (
        '<div class="kpi-grid">'
        f'<div class="kpi"><div class="label">「{_esc(kw)}」在报总量</div><div class="val">{int(kpis.get("open_total_upstream") or 0):,} 项</div><div class="hint">本次纳入倒计时排期核验 {kpis.get("open_analyzed", 0)} 项</div></div>'
        f'<div class="kpi"><div class="label">30 天内申报截止</div><div class="val">{kpis.get("urgent_30d", 0)} 项</div><div class="hint">含 14 天内即将截止 {kpis.get("closing_14d", 0)} 项</div></div>'
        f'<div class="kpi"><div class="label">初筛高适配项目</div><div class="val">{kpis.get("high_fit_count", 0)} 项</div><div class="hint">国家级通用 {kpis.get("national_open_count", 0)} / 本省属地 {kpis.get("local_open_count", 0)}</div></div>'
        f'<div class="kpi"><div class="label">高额资助参考项目(≥{_esc(m.get("min_grant_wan", "50"))}万)</div><div class="val">{int(kpis.get("high_grant_total") or 0):,} 项</div><div class="hint">单项最高基准 {_esc(kpis.get("max_grant_display"))}</div></div>'
        f'<div class="kpi"><div class="label">历年获批立项(全量)</div><div class="val">{kpis.get("approved_total", 0)} 项</div><div class="hint">国家 {kpis.get("approved_national", 0)} / 省 {kpis.get("approved_provincial", 0)}（已全量拉取 {kpis.get("approved_list_fetched", 0)} 条）</div></div>'
        f'<div class="kpi"><div class="label">荣誉资质 / 发明授权</div><div class="val">{kpis.get("honor_total", 0)} 项 / {int(kpis.get("invention_lic") or 0):,} 件</div><div class="hint">专利总量 {int(kpis.get("patent_total") or 0):,} 件；属地：{_esc(kpis.get("ent_province"))}</div></div>'
        '</div>'
    )
    charts_html = (
        '<div class="chart-grid">'
        + _chart_card_html("在报资金项目截止窗口紧迫度分布", "按距申报截止日期剩余天数自动分级", charts.get("urgency_pie") or {})
        + _chart_card_html("在报项目申报层级分布", "国家级 / 省级 / 市级 / 区县级在报结构", charts.get("level_region_bar") or {})
        + _chart_card_html(f"高额资助参考项目金额档位分布（≥{m.get('min_grant_wan', '50')}万元）", "基于同一领域的高额项目池公示最高资助额分档", charts.get("grant_bracket_bar") or {})
        + _chart_card_html("企业历年获批立项年度走势", f"{ent} 全量历史获批项目年度统计", charts.get("approved_year_line") or {})
        + '</div>'
    )
    blocks.append(
        '<section class="card" id="sec-overview">'
        + _sec_head_html("03", "申报机会全景与四维可视化研判", "统筹在报倒计时紧迫度、层级结构、高额资助基准与企业历史承接力", "实时在报 · 精准排期")
        + kpi_html
        + charts_html
        + '</section>'
    )

    # 04 Live Open Grant Countdown & Eligibility Table
    cd_lim = 25
    cd_parts: List[str] = []
    for idx, r in enumerate(countdown):
        ec = ' class="row-extra"' if idx >= cd_lim else ""
        cd_parts.append(
            f'<tr{ec}>'
            f'<td><span class="{_pill_cls(r["urgency_tier"])}">{_esc(r["urgency_tier"])}</span><div style="font-size:11px;color:var(--muted);margin-top:2px;">{_esc(r["days_display"])}</div></td>'
            f'<td><strong>{_esc(r["name"])}</strong><div style="font-size:11px;color:var(--muted);">归口：{_esc(r["agency"])} ｜ 地区：{_esc(r["region"])}</div></td>'
            f'<td><span class="badge">{_esc(r["level"])}</span><div style="font-size:11px;color:var(--muted);margin-top:2px;">{_esc(r["region_fit"])}</div></td>'
            f'<td style="white-space:nowrap;">{_esc(r["start_date"])}<br><strong style="color:var(--navy);">至 {_esc(r["end_date"])}</strong></td>'
            f'<td><span class="{_pill_cls(r["fit_grade"])}">{_esc(r["fit_grade"])}</span><div style="font-size:11px;color:var(--muted);margin-top:2px;">{_esc(r["fit_basis"])}</div></td>'
            f'<td><span class="{_pill_cls(r["dup_guard"])}">{_esc(r["dup_guard"])}</span><div style="font-size:11px;color:var(--muted);margin-top:2px;">{_esc(r["action"])}</div></td>'
            '</tr>'
        )
    cd_tr = "".join(cd_parts) or '<tr class="empty-row"><td colspan="6" style="color:var(--muted);">当前未检索到开放申报中的科技项目记录。</td></tr>'
    cd_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(countdown)}" data-limit="{cd_lim}" '
        f'onclick="toggleFoldRows(\'cdBody\',this)">展开全部 {len(countdown)} 条</button>'
        if len(countdown) > cd_lim else ""
    )
    blocks.append(
        '<section class="card" id="sec-countdown">'
        + _sec_head_html("04", "可申报资金项目倒计时排期与资格适配清单", "按紧迫度 × 属地适配 × 企业资质储备综合排序，附历史同名查重提示", f"共 {len(countdown)} 项在报")
        + '<div class="card-head-row"><div class="filter-bar" style="margin:0;">'
        + '<input id="cdFilter" type="search" placeholder="筛选项目名称、归口部门、省市..." oninput="filterTableRows(\'cdFilter\',\'cdBody\',\'cdFitSel\',4)">'
        + '<select id="cdFitSel" onchange="filterTableRows(\'cdFilter\',\'cdBody\',\'cdFitSel\',4)"><option value="">全部适配分级</option><option value="高适配">仅看高适配（重点推进）</option><option value="中适配">仅看中适配</option><option value="参考关注">仅看参考关注</option></select>'
        + f'<span class="cnt-pill" id="cdBody_cnt">当前显示 {min(len(countdown), cd_lim)} 条</span></div>'
        + f'<div style="display:flex;gap:6px;">{cd_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'cdTable\',\'可申报资金项目倒计时清单_{_esc(sname)}.csv\')">导出 CSV</button></div></div>'
        + '<table id="cdTable"><thead><tr><th>紧迫度/倒计时</th><th>在报项目名称与归口</th><th>层级与属地适配</th><th>申报期期</th><th>资格初筛适配</th><th>查重与推进建议</th></tr></thead>'
        + f'<tbody id="cdBody">{cd_tr}</tbody></table>'
        + '</section>'
    )

    # 05 Enterprise Qualification Validity & Patent Readiness
    q_rows = list(qual.get("rows") or [])
    q_tr = "".join(
        f'<tr><td><strong>{_esc(q["name"])}</strong><div style="font-size:11px;color:var(--muted);">{_esc(q["detail"][:55])}</div></td>'
        f'<td><span class="badge">{_esc(q["level"])}</span></td>'
        f'<td>{_esc(q["authority"])}</td>'
        f'<td style="white-space:nowrap;">{_esc(q["begin_date"])} ~ {_esc(q["end_date"])}</td>'
        f'<td><span class="{_pill_cls(q["status"])}">{_esc(q["status"])}</span></td></tr>'
        for q in q_rows[:20]
    ) or '<tr class="empty-row"><td colspan="5" style="color:var(--muted);">暂未检出公开资质与高企证书记录。</td></tr>'
    blocks.append(
        '<section class="card" id="sec-qual">'
        + _sec_head_html("05", "企业资质有效期核验与历史获批查重库", f"高企证书 + 荣誉资质双库交叉核验，联动历年获批立项全量 {len(approved)} 项查重", f"荣誉总计 {qual.get('honor_total', 0)} 项")
        + '<div class="panel-title"><span>资质有效期核验明细</span><span class="badge">双库校验</span></div>'
        + '<table><thead><tr><th>资质/证书名称</th><th>认定级别</th><th>发证/公示机关</th><th>有效期限</th><th>有效状态</th></tr></thead>'
        + f'<tbody>{q_tr}</tbody></table>'
    )

    # Historical Approved full list (collapsible)
    ap_lim = 15
    ap_parts = [
        f'<tr{(" class=&quot;row-extra&quot;" if False else "")}{(" class=" + chr(34) + "row-extra" + chr(34) if i >= ap_lim else "")}>'
        f'<td><strong>{_esc(a["project_name"])}</strong></td>'
        f'<td>{_esc(a["agency"])}</td>'
        f'<td><span class="badge">{_esc(a["level"])}</span></td>'
        f'<td style="white-space:nowrap;">{_esc(a["year"])}</td>'
        f'<td>{_esc(a["amount"])}</td></tr>'
        for i, a in enumerate(approved)
    ]
    ap_tr = "".join(ap_parts) or '<tr class="empty-row"><td colspan="5" style="color:var(--muted);">暂未检出企业历史获批立项明细。</td></tr>'
    ap_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(approved)}" data-limit="{ap_lim}" '
        f'onclick="toggleFoldRows(\'apBody\',this)">展开全部 {len(approved)} 条</button>'
        if len(approved) > ap_lim else ""
    )
    blocks[-1] += (
        f'<div class="card-head-row" style="margin-top:16px;"><div class="panel-title" style="margin:0;border:0;padding:0;"><span>企业历年获批立项全量明细（共 {len(approved)} 项 · 查重基准库）</span></div>'
        f'<div style="display:flex;gap:6px;">{ap_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'apTable\',\'历年获批立项清单_{_esc(sname)}.csv\')">导出 CSV</button></div></div>'
        '<table id="apTable"><thead><tr><th>获批立项名称</th><th>主管归口部门</th><th>项目级别</th><th>立项年份</th><th>公示金额</th></tr></thead>'
        f'<tbody id="apBody">{ap_tr}</tbody></table></section>'
    )

    # 06 High-Value Grant Pool (>=50万) & Declaration Guides
    hg_lim = 15
    hg_parts = [
        f'<tr{(" class=" + chr(34) + "row-extra" + chr(34) if i >= hg_lim else "")}>'
        f'<td><span class="badge">{_esc(h["pool_tag"])}</span></td>'
        f'<td><strong>{_esc(h["name"])}</strong><div style="font-size:11px;color:var(--muted);">{_esc(h["agency"])} ｜ {_esc(h["region"])}</div></td>'
        f'<td class="num-col"><strong style="color:#0b4f94;">{_esc(h["grant_display"])}</strong></td>'
        f'<td><span class="{_pill_cls(h["progress"])}">{_esc(h["progress"])}</span></td>'
        f'<td style="white-space:nowrap;">{_esc(h["window"])}</td></tr>'
        for i, h in enumerate(high_pool[:50])
    ]
    hg_tr = "".join(hg_parts) or '<tr class="empty-row"><td colspan="5" style="color:var(--muted);">当前未检索到高额资助基准项目。</td></tr>'
    hg_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{min(len(high_pool), 50)}" data-limit="{hg_lim}" '
        f'onclick="toggleFoldRows(\'hgBody\',this)">展开全部 {min(len(high_pool), 50)} 条</button>'
        if len(high_pool) > hg_lim else ""
    )
    gd_tr = "".join(
        f'<tr><td><strong>{_esc(g["title"])}</strong></td><td>{_esc(g["agency"])}</td><td>{_esc(g["region"])}</td>'
        f'<td style="white-space:nowrap;">{_esc(g["pub_date"])}</td><td>{_esc(g["funding_clue"])}</td></tr>'
        for g in guides[:12]
    ) or '<tr class="empty-row"><td colspan="5" style="color:var(--muted);">暂未检索到关联申报指南文件。</td></tr>'

    blocks.append(
        '<section class="card" id="sec-highgrant">'
        + _sec_head_html("06", f"高额资助参考项目（≥{m.get('min_grant_wan', '50')}万元）与关联申报指南", "对标同一领域的高额补贴通道金额量级与最新官方申报指南资金线索", f"基准池 {len(high_pool)} 项")
        + f'<div class="card-head-row"><div class="panel-title" style="margin:0;border:0;padding:0;"><span>高额资助项目基准池</span></div>'
        + f'<div style="display:flex;gap:6px;">{hg_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'hgTable\',\'高额资助参考项目_{_esc(sname)}.csv\')">导出 CSV</button></div></div>'
        + '<table id="hgTable"><thead><tr><th>池来源</th><th>项目名称与归口地区</th><th>最高资助基准</th><th>项目状态</th><th>申报期期</th></tr></thead>'
        + f'<tbody id="hgBody">{hg_tr}</tbody></table>'
        + f'<div class="panel-title" style="margin-top:16px;"><span>关联官方申报指南精选（近期 {min(len(guides), 12)} 条）</span></div>'
        + '<table><thead><tr><th>申报指南标题</th><th>发文机构</th><th>地区</th><th>发布日期</th><th>正文资助线索</th></tr></thead>'
        + f'<tbody>{gd_tr}</tbody></table>'
        + '</section>'
    )

    # 07 Glossary
    blocks.append(
        '<section class="card" id="sec-glossary">'
        + _sec_head_html("注释", "指标口径与专业术语注释", "便于政府事务、财务与管理层统一解读匹配规则与倒计时口径", "术语注释")
        + _glossary_grid_html(_SCENARIO_GLOSSARY["grant_match"])
        + '</section>'
    )

    nav_links = [
        ("#v2-exec", "核心研判"),
        ("#sec-caliber", "口径与边界"),
        ("#sec-hygiene", "数据清洗"),
        ("#sec-overview", "全景与图表"),
        ("#sec-countdown", "倒计时清单"),
        ("#sec-qual", "资质与立项"),
        ("#sec-highgrant", "高额资助参考项目"),
        ("#sec-glossary", "术语注释"),
    ]
    return _scenario_html_shell(
        title="可申报资金项目匹配与倒计时看板",
        subject_name=sname,
        hero_sub=f"生成时间：{gen_date} ｜ 核验企业：{ent} ｜ 目标领域：{kw} ｜ 全部资格适配均需以官方当期申报指南原件为准",
        hero_pill="资金项目精准匹配",
        nav_links=nav_links,
        body_html="\n".join(blocks),
        gen_date=gen_date,
    )


def render_region_policy_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("region_policy") or {}
    kpis = m.get("kpis") or {}
    details = list(m.get("policy_details") or [])
    policies = list(m.get("policies") or [])
    techs = list(m.get("tech_projects") or [])
    charts = m.get("charts") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    sname = str(m.get("subject_name") or "区域产业政策全景")
    reg = str(m.get("region") or "-")
    kw = str(m.get("keyword") or "-")

    capped_types = m.get("type_counts_are_sampled")
    type_scope = "样本" if capped_types else "全量"
    blocks: List[str] = []
    blocks.append(_exec_strip_html(m.get("executive_highlights") or [], gen_date, "区域政策全景研判摘要"))
    blocks.append(
        '<section class="card" id="sec-caliber">'
        + _sec_head_html("01", "口径与边界", f"区域政策{type_scope}类型统计、去重分析与原文精读范围", "数据范围 · 参考依据 · 注意事项")
        + _caliber_bento_html(m.get("caliber_formal") or {})
        + '</section>'
    )
    blocks.append(
        '<section class="card" id="sec-hygiene">'
        + _sec_head_html("02", "数据问题发现以及处理方式", sanitize_scope_copy((m.get("data_hygiene") or {}).get("summary_text") or ""), "透明披露 · 噪声隔离")
        + _hygiene_section_html(m.get("data_hygiene") or {})
        + '</section>'
    )

    total_kpi = (
        f'<div class="kpi"><div class="label">已核查政策样本</div><div class="val">{int(kpis.get("sample_unique") or 0):,} 条</div><div class="hint">整体总量待核实</div></div>'
        f'<div class="kpi"><div class="label">申报指南样本</div><div class="val">{int(kpis.get("guides_total") or 0):,} 条</div><div class="hint">公示公开样本 {int(kpis.get("pub_total") or 0):,} 条</div></div>'
    ) if capped_types else (
        f'<div class="kpi"><div class="label">{_esc(reg)}政策总量</div><div class="val">{int(kpis.get("total_upstream") or 0):,} 条</div><div class="hint">{_esc(m.get("pub_start"))} 至 {_esc(m.get("pub_end"))}</div></div>'
        f'<div class="kpi"><div class="label">申报指南(全量)</div><div class="val">{int(kpis.get("guides_total") or 0):,} 条</div><div class="hint">占比约 {kpis.get("guides_share_pct", 0)}% ｜ 公示公开 {int(kpis.get("pub_total") or 0):,} 条</div></div>'
    )
    kpi_html = (
        '<div class="kpi-grid">'
        + total_kpi +
        f'<div class="kpi"><div class="label">去重深度样本</div><div class="val">{kpis.get("sample_unique", 0)} 条</div><div class="hint">其中标题确认核心政策 {kpis.get("title_confirmed", 0)} 条</div></div>'
        f'<div class="kpi"><div class="label">政策全文精读</div><div class="val">{kpis.get("deep_read_count", 0)} 份</div><div class="hint">逐份穿透提取资金条款与原文入口</div></div>'
        f'<div class="kpi"><div class="label">最活跃地区 / 峰值月</div><div class="val">{_esc(kpis.get("top_city"))}</div><div class="hint">峰值月 {_esc(kpis.get("peak_month"))}（{kpis.get("peak_month_count", 0)} 条）</div></div>'
        f'<div class="kpi"><div class="label">配套科技项目</div><div class="val">{kpis.get("tech_project_count", 0)} 项</div><div class="hint">{_esc(reg)}专项 {kpis.get("region_tech_count", 0)} / 全国在报 {kpis.get("open_tech_total", 0)}</div></div>'
        '</div>'
    )
    charts_html = (
        '<div class="chart-grid">'
        + _chart_card_html(f"{reg}「{kw}」政策发布月度趋势", "基于去重政策样本按发布月份统计", charts.get("monthly_line") or {})
        + _chart_card_html(f"政策{type_scope}类型结构分布",
                           "按去重后的政策样本统计" if capped_types else "基于全量政策检索总数按三大类型拆分", charts.get("type_pie") or {})
        + _chart_card_html(f"{reg}地市/省直政策活跃度 TOP 10", "按发文地区归属统计政策供给热力", charts.get("city_bar") or {})
        + _chart_card_html("核心发文主管机构 TOP 10", "识别区域内主导产业扶持的核心政府部门", charts.get("agency_bar") or {})
        + '</div>'
    )
    blocks.append(
        '<section class="card" id="sec-overview">'
        + _sec_head_html("03", "区域政策供给格局与四维可视化分析", "全景洞察发文节奏、类型落地结构、地市热力与核心主管机构", f"{type_scope}结构 · 样本趋势")
        + kpi_html
        + charts_html
        + '</section>'
    )

    # 04 Top Policy Deep-Read Cards
    detail_cards = "".join(
        '<article class="detail-card">'
        f'<div class="detail-title">{_esc(d["title"])}</div>'
        f'<div class="detail-meta"><span class="badge">{_esc(d["ptype"])}</span><span>{_esc(d["agency"])}</span><span>{_esc(d["region"])}</span><span>发布：{_esc(d["pub_date"])}</span></div>'
        f'<div class="detail-clue"><strong>资金/条款线索：</strong>{highlight_conclusion_html(d["funding_clue"])}'
        + (f' ｜ <strong>截止提示：</strong>{_esc(d["deadline_clue"])}' if d.get("deadline_clue") and d["deadline_clue"] != "-" else "")
        + '</div>'
        f'<div class="detail-digest">{_esc(d["digest"])}</div>'
        + (f'<div style="font-size:11.5px;color:var(--muted);">原文入口：<a href="{_esc(d["origin_url"])}" target="_blank" rel="noopener" style="color:var(--accent);word-break:break-all;">{_esc(d["origin_url"])}</a></div>' if d.get("origin_url") and str(d["origin_url"]).startswith("http") else "")
        + '</article>'
        for d in details
    ) or '<p style="color:var(--muted);margin:0;">当前暂未获取到重点政策全文精读条目。</p>'
    blocks.append(
        '<section class="card" id="sec-deepread">'
        + _sec_head_html("04", "重点扶持政策全文精读与资金条款摘录", "优先穿透标题确认的申报指南与省市级核心文件，直达核心条款与原文入口", f"精读 {len(details)} 份全文")
        + f'<div class="detail-grid">{detail_cards}</div>'
        + '</section>'
    )

    # 05 Policy Ledger (filterable + collapsible + CSV)
    pol_lim = 25
    pol_parts = [
        f'<tr{(" class=" + chr(34) + "row-extra" + chr(34) if i >= pol_lim else "")}>'
        f'<td><span class="{_pill_cls(p["relevance"])}">{_esc(p["relevance"])}</span><div style="margin-top:3px;"><span class="badge">{_esc(p["ptype"])}</span></div></td>'
        f'<td><strong>{_esc(p["title"])}</strong><div style="font-size:11px;color:var(--muted);margin-top:2px;">{_esc(p["funding_clue"])}</div></td>'
        f'<td>{_esc(p["agency"])}</td>'
        f'<td>{_esc(p["region"])}</td>'
        f'<td style="white-space:nowrap;">{_esc(p["pub_date"])}</td></tr>'
        for i, p in enumerate(policies)
    ]
    pol_tr = "".join(pol_parts) or '<tr class="empty-row"><td colspan="5" style="color:var(--muted);">暂未检索到区域政策明细。</td></tr>'
    pol_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(policies)}" data-limit="{pol_lim}" '
        f'onclick="toggleFoldRows(\'rpPolBody\',this)">展开全部 {len(policies)} 条</button>'
        if len(policies) > pol_lim else ""
    )
    blocks.append(
        '<section class="card" id="sec-policies">'
        + _sec_head_html("05", f"{reg}「{kw}」政策明细台账", "支持按政策类型、地市、发文机构或关键词实时筛选并导出 CSV", f"去重 {len(policies)} 条")
        + '<div class="card-head-row"><div class="filter-bar" style="margin:0;">'
        + '<input id="rpFilter" type="search" placeholder="筛选政策标题、地市、发文部门..." oninput="filterTableRows(\'rpFilter\',\'rpPolBody\',\'rpTypeSel\',0)">'
        + '<select id="rpTypeSel" onchange="filterTableRows(\'rpFilter\',\'rpPolBody\',\'rpTypeSel\',0)"><option value="">全部政策类型</option><option value="申报指南">仅看申报指南</option><option value="公示公开">仅看公示公开</option><option value="其他政策">仅看其他政策</option><option value="标题确认">仅看标题确认</option></select>'
        + f'<span class="cnt-pill" id="rpPolBody_cnt">当前显示 {min(len(policies), pol_lim)} 条</span></div>'
        + f'<div style="display:flex;gap:6px;">{pol_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'rpPolTable\',\'区域政策明细_{_esc(sname)}.csv\')">导出 CSV</button></div></div>'
        + '<table id="rpPolTable"><thead><tr><th>相关性/类型</th><th>政策标题与资金线索</th><th>发文机构</th><th>地区</th><th>发布日期</th></tr></thead>'
        + f'<tbody id="rpPolBody">{pol_tr}</tbody></table>'
        + '</section>'
    )

    # 06 Matching Tech Grant Projects
    t_lim = 20
    t_parts = [
        f'<tr{(" class=" + chr(34) + "row-extra" + chr(34) if i >= t_lim else "")}>'
        f'<td><span class="badge">{_esc(t["scope_tag"])}</span></td>'
        f'<td><strong>{_esc(t["name"])}</strong><div style="font-size:11px;color:var(--muted);">{_esc(t["agency"])}</div></td>'
        f'<td>{_esc(t["region"])}</td>'
        f'<td><span class="badge">{_esc(t["level"])}</span></td>'
        f'<td class="num-col">{_esc(t["grant_display"])}</td>'
        f'<td style="white-space:nowrap;">{_esc(t["window"])}</td>'
        f'<td><span class="{_pill_cls(t["status"])}">{_esc(t["status"])}</span></td></tr>'
        for i, t in enumerate(techs)
    ]
    t_tr = "".join(t_parts) or '<tr class="empty-row"><td colspan="7" style="color:var(--muted);">当前未匹配到配套科技立项项目。</td></tr>'
    t_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(techs)}" data-limit="{t_lim}" '
        f'onclick="toggleFoldRows(\'rpTechBody\',this)">展开全部 {len(techs)} 条</button>'
        if len(techs) > t_lim else ""
    )
    blocks.append(
        '<section class="card" id="sec-tech">'
        + _sec_head_html("06", "配套科技立项与资金申报项目池", f"打通{reg}属地专项与全国「{kw}」在报科技项目", f"共 {len(techs)} 项")
        + f'<div class="card-head-row"><div></div><div style="display:flex;gap:6px;">{t_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'rpTechTable\',\'配套科技项目池_{_esc(sname)}.csv\')">导出 CSV</button></div></div>'
        + '<table id="rpTechTable"><thead><tr><th>适用范围</th><th>科技项目名称与归口</th><th>地区</th><th>级别</th><th>资助基准</th><th>申报期期</th><th>窗口状态</th></tr></thead>'
        + f'<tbody id="rpTechBody">{t_tr}</tbody></table>'
        + '</section>'
    )

    blocks.append(
        '<section class="card" id="sec-glossary">'
        + _sec_head_html("注释", "指标口径与专业术语注释", f"区域政策{type_scope}类型口径、正文抽取规则与项目适用范围", "术语注释")
        + _glossary_grid_html(_SCENARIO_GLOSSARY["region_policy"])
        + '</section>'
    )

    nav_links = [
        ("#v2-exec", "核心研判"),
        ("#sec-caliber", "口径与边界"),
        ("#sec-hygiene", "数据清洗"),
        ("#sec-overview", "全景与图表"),
        ("#sec-deepread", "重点精读"),
        ("#sec-policies", "政策明细"),
        ("#sec-tech", "配套项目"),
        ("#sec-glossary", "术语注释"),
    ]
    return _scenario_html_shell(
        title="区域产业政策跟踪看板",
        subject_name=sname,
        hero_sub=f"生成时间：{gen_date} ｜ 追踪区域：{reg} ｜ 产业领域：{kw} ｜ 发文时间：{m.get('pub_start')} 至今",
        hero_pill="区域政策全景追踪",
        nav_links=nav_links,
        body_html="\n".join(blocks),
        gen_date=gen_date,
    )


def render_policy_compare_html(payload: Mapping[str, Any]) -> str:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("policy_compare") or {}
    peers = list(m.get("peers") or [])
    agencies = list(m.get("agency_compare") or [])
    qmat = list(m.get("qual_matrix") or [])
    app_ledger = list(m.get("approved_ledger") or [])
    hon_ledger = list(m.get("honors_ledger") or [])
    charts = m.get("charts") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    sname = str(m.get("subject_name") or "多企业政策对标")

    blocks: List[str] = []
    blocks.append(_exec_strip_html(m.get("executive_highlights") or [], gen_date, "多企业政策承接力对标研判"))
    blocks.append(
        '<section class="card" id="sec-caliber">'
        + _sec_head_html("01", "口径与边界", "明确参与对标的法人主体边界、全量立项统计与专利资质对齐口径", "数据范围 · 参考依据 · 注意事项")
        + _caliber_bento_html(m.get("caliber_formal") or {})
        + '</section>'
    )
    blocks.append(
        '<section class="card" id="sec-hygiene">'
        + _sec_head_html("02", "数据问题发现以及处理方式", sanitize_scope_copy((m.get("data_hygiene") or {}).get("summary_text") or ""), "透明披露 · 同口径对齐")
        + _hygiene_section_html(m.get("data_hygiene") or {})
        + '</section>'
    )

    # 03 Peer Matrix + 4 Charts
    peer_tr = "".join(
        f'<tr><td><strong>{_esc(p["name"])}</strong><div style="font-size:11px;color:var(--muted);">简称：{_esc(p["short_name"])} ｜ 成立：{_esc(p["found_time"])} ｜ {_esc(p["province"])}</div></td>'
        f'<td class="num-col">{p["approved_total"]} 项<div style="font-size:11px;color:var(--muted);">国{p["national"]} / 省{p["provincial"]} / 市{p["municipal"]} / 区{p["district"]}</div></td>'
        f'<td class="num-col"><span class="pill-ok">{p["high_tier_pct"]}%</span><div style="font-size:11px;color:var(--muted);">峰值：{p["peak_year"]}</div></td>'
        f'<td class="num-col">{p["honor_total"]} 项<div style="font-size:11px;color:var(--muted);"><span class="{_pill_cls(p["hitech_status"])}">高企:{_esc(p["hitech_status"])}</span></div></td>'
        f'<td class="num-col">{p["patent_total"]:,} 件<div style="font-size:11px;color:var(--muted);">发明授权 {p["invention_lic"]:,} ({p["invention_lic_pct"]}%)</div></td>'
        f'<td>{_esc(p["top_agencies"])}</td>'
        f'<td>{_esc(p["key_honors"])}</td></tr>'
        for p in peers
    ) or '<tr class="empty-row"><td colspan="7" style="color:var(--muted);">暂无对标企业数据。</td></tr>'

    charts_html = (
        '<div class="chart-grid">'
        + _chart_card_html("多企业获批立项申报层级对比", "按国家级 / 省级 / 市级 / 区级全量立项数分组对照", charts.get("level_bar") or {})
        + _chart_card_html("多企业历年获批立项年度走势对比", "各企业公开立项年度节奏对比", charts.get("year_line") or {})
        + _chart_card_html("多企业专利结构与发明授权实力对比", "发明授权 / 发明申请 / 实用新型 / 外观设计对照", charts.get("patent_bar") or {})
        + _chart_card_html("五维政策承接力与科创资质相对雷达图", "以对标组各维度最高值为 100 分做相对归一化", charts.get("radar") or {})
        + '</div>'
    )
    blocks.append(
        '<section class="card" id="sec-matrix">'
        + _sec_head_html("03", "多企业政策承接力全景矩阵与四维图表", "全量对比历年立项层级、年度节奏、荣誉资质与发明专利授权情况", f"对标 {len(peers)} 家主体")
        + f'<div class="card-head-row"><div class="panel-title" style="margin:0;border:0;padding:0;"><span>核心指标横向对标矩阵</span></div>'
        + f'<button class="btn-mini" onclick="exportScenarioCsv(\'cmpPeerTable\',\'多企业政策对标矩阵_{_esc(sname)}.csv\')">导出 CSV</button></div>'
        + '<table id="cmpPeerTable"><thead><tr><th>对标企业</th><th>全量获批立项</th><th>国家+省高阶占比</th><th>荣誉资质与高企</th><th>专利与发明授权</th><th>核心归口部门</th><th>在期代表资质</th></tr></thead>'
        + f'<tbody>{peer_tr}</tbody></table>'
        + charts_html
        + '</section>'
    )

    # 04 Qualification Gap Playbook & Agency Overlap
    qm_tr = "".join(
        f'<tr><td><strong>{_esc(q["qual_type"])}</strong></td>'
        f'<td><span class="pill-ok">{_esc(q["holders"])}</span></td>'
        f'<td><span class="{"badge" if q["missing"] == "全员覆盖" else "pill-warn"}">{_esc(q["missing"])}</span></td>'
        f'<td>{_esc(q["gap_tip"])}</td></tr>'
        for q in qmat
    ) or '<tr class="empty-row"><td colspan="4" style="color:var(--muted);">暂无资质标签差距记录。</td></tr>'

    ag_tr = "".join(
        f'<tr><td><span class="{"pill-ok" if a["peer_count"] >= 2 else "badge"}">{_esc(a["scope"])}</span></td>'
        f'<td><strong>{_esc(a["agency"])}</strong></td>'
        f'<td class="num-col">{a["total"]} 项</td>'
        f'<td>{_esc(a["breakdown"])}</td></tr>'
        for a in agencies[:20]
    ) or '<tr class="empty-row"><td colspan="4" style="color:var(--muted);">暂无归口主管机构分布记录。</td></tr>'

    blocks.append(
        '<section class="card" id="sec-gaps">'
        + _sec_head_html("04", "荣誉资质差距路径与主管归口部门对照", "挖掘同行差异化国家级平台资质与共同/独占申报通道", "资质对标 · 通道复用")
        + '<div class="panel-title"><span>荣誉资质覆盖矩阵与补齐路径</span></div>'
        + '<table><thead><tr><th>荣誉资质类别</th><th>已持有企业</th><th>尚未检出企业</th><th>对标补齐建议</th></tr></thead>'
        + f'<tbody>{qm_tr}</tbody></table>'
        + '<div class="panel-title" style="margin-top:16px;"><span>主管归口部门分布对照（Top 20）</span></div>'
        + '<table><thead><tr><th>通道属性</th><th>主管归口部门</th><th>合计立项</th><th>各企业分布</th></tr></thead>'
        + f'<tbody>{ag_tr}</tbody></table>'
        + '</section>'
    )

    # 05 Full Approved Projects Ledger across all peers
    ap_lim = 25
    ap_parts = [
        f'<tr{(" class=" + chr(34) + "row-extra" + chr(34) if i >= ap_lim else "")}>'
        f'<td><span class="badge">{_esc(r["enterprise"])}</span></td>'
        f'<td><strong>{_esc(r["project_name"])}</strong></td>'
        f'<td>{_esc(r["agency"])}</td>'
        f'<td><span class="{_pill_cls(r["level"])}">{_esc(r["level"])}</span></td>'
        f'<td style="white-space:nowrap;">{_esc(r["year"])}</td></tr>'
        for i, r in enumerate(app_ledger)
    ]
    ap_tr = "".join(ap_parts) or '<tr class="empty-row"><td colspan="5" style="color:var(--muted);">暂无获批立项明细。</td></tr>'
    ap_opts = "".join(f'<option value="{_esc(p["short_name"])}">仅看 {_esc(p["short_name"])}</option>' for p in peers)
    ap_btn = (
        f'<button class="btn-mini" data-open="0" data-total="{len(app_ledger)}" data-limit="{ap_lim}" '
        f'onclick="toggleFoldRows(\'cmpAppBody\',this)">展开全部 {len(app_ledger)} 条</button>'
        if len(app_ledger) > ap_lim else ""
    )
    blocks.append(
        '<section class="card" id="sec-ledger">'
        + _sec_head_html("05", f"多企业全量获批立项明细台账（合计 {len(app_ledger)} 项）", "支持按企业、项目名称与归口部门筛选并导出 CSV", "全量立项明细")
        + '<div class="card-head-row"><div class="filter-bar" style="margin:0;">'
        + '<input id="cmpAppFilter" type="search" placeholder="筛选项目名称、归口部门、年份..." oninput="filterTableRows(\'cmpAppFilter\',\'cmpAppBody\',\'cmpAppSel\',0)">'
        + f'<select id="cmpAppSel" onchange="filterTableRows(\'cmpAppFilter\',\'cmpAppBody\',\'cmpAppSel\',0)"><option value="">全部对标企业</option>{ap_opts}</select>'
        + f'<span class="cnt-pill" id="cmpAppBody_cnt">当前显示 {min(len(app_ledger), ap_lim)} 条</span></div>'
        + f'<div style="display:flex;gap:6px;">{ap_btn}<button class="btn-mini" onclick="exportScenarioCsv(\'cmpAppTable\',\'多企业获批立项全量明细_{_esc(sname)}.csv\')">导出 CSV</button></div></div>'
        + '<table id="cmpAppTable"><thead><tr><th>企业</th><th>获批立项名称</th><th>主管归口部门</th><th>项目级别</th><th>立项年份</th></tr></thead>'
        + f'<tbody id="cmpAppBody">{ap_tr}</tbody></table>'
        + '</section>'
    )

    # 06 Honors Validity Ledger
    hn_tr = "".join(
        f'<tr><td><span class="badge">{_esc(h["enterprise"])}</span></td>'
        f'<td><strong>{_esc(h["name"])}</strong></td>'
        f'<td><span class="badge">{_esc(h["level"])}</span></td>'
        f'<td>{_esc(h["authority"])}</td>'
        f'<td style="white-space:nowrap;">{_esc(h["begin_date"])} ~ {_esc(h["end_date"])}</td>'
        f'<td><span class="{_pill_cls(h["status"])}">{_esc(h["status"])}</span></td></tr>'
        for h in hon_ledger[:45]
    ) or '<tr class="empty-row"><td colspan="6" style="color:var(--muted);">暂无荣誉资质明细。</td></tr>'
    blocks.append(
        '<section class="card" id="sec-honors">'
        + _sec_head_html("06", "各企业荣誉资质与有效期明细对照", "集中检视各企业高企与国家级平台资质的起止有效期及续审状态", f"共 {len(hon_ledger)} 条记录")
        + '<table><thead><tr><th>企业</th><th>资质名称</th><th>级别</th><th>发证/公示机关</th><th>有效期限</th><th>有效状态</th></tr></thead>'
        + f'<tbody>{hn_tr}</tbody></table>'
        + '</section>'
    )

    blocks.append(
        '<section class="card" id="sec-glossary">'
        + _sec_head_html("注释", "指标口径与专业术语注释", "便于业务、科研管理与决策层对齐对标口径", "术语注释")
        + _glossary_grid_html(_SCENARIO_GLOSSARY["compare"])
        + '</section>'
    )

    nav_links = [
        ("#v2-exec", "核心研判"),
        ("#sec-caliber", "口径与边界"),
        ("#sec-hygiene", "数据清洗"),
        ("#sec-matrix", "全景矩阵"),
        ("#sec-gaps", "资质差距"),
        ("#sec-ledger", "全量立项"),
        ("#sec-honors", "荣誉明细"),
        ("#sec-glossary", "术语注释"),
    ]
    return _scenario_html_shell(
        title="多企业政策立项与资质对标看板",
        subject_name=sname,
        hero_sub=f"生成时间：{gen_date} ｜ 对标主体：{'、'.join(m.get('enterprises') or [])}",
        hero_pill="多企业政策对标",
        nav_links=nav_links,
        body_html="\n".join(blocks),
        gen_date=gen_date,
    )


# --------------------------------------------------------------------------- #
# 2. Multi-Sheet Excel Workbooks (`grant_match`, `region_policy`, `compare`)
# --------------------------------------------------------------------------- #

_NAVY_FILL = PatternFill("solid", fgColor="FF0F3A6E")
_WHITE_FILL = PatternFill("solid", fgColor="FFFFFFFF")
_ZEBRA_FILL = PatternFill("solid", fgColor="FFF8FBFF")
_AMBER_FILL = PatternFill("solid", fgColor="FFFEF3C7")
_GOOD_FILL = PatternFill("solid", fgColor="FFDCFCE7")
_RISK_FILL = PatternFill("solid", fgColor="FFFEE2E2")

_HEADER_FONT = Font(name="PingFang SC", size=10, bold=True, color="FFFFFFFF")
_TITLE_FONT = Font(name="PingFang SC", size=13, bold=True, color="FF0F3A6E")
_SEC_FONT = Font(name="PingFang SC", size=11, bold=True, color="FF0F3A6E")
_BODY_FONT = Font(name="PingFang SC", size=10, color="FF1E293B")
_BOLD_FONT = Font(name="PingFang SC", size=10, bold=True, color="FF0F172A")
_MUTED_FONT = Font(name="PingFang SC", size=9, color="FF64748B")
_THIN = Side(style="thin", color="FFCBD5E1")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _vw(text: str) -> float:
    return sum(2.05 if unicodedata.east_asian_width(ch) in ("W", "F") else 1.0 for ch in text)


def _est_lines(text: str, width: float) -> int:
    if not text:
        return 1
    usable = max(8.0, width - 2.5)
    return max(1, sum(max(1, math.ceil((_vw(ln) * 1.08) / usable)) for ln in str(text).split("\n")))


def _xl_banner(ws, max_col: int, title: str, subtitle: str) -> int:
    ws.views.sheetView[0].showGridLines = True
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    ws.cell(1, 1, sanitize_scope_copy(title)).font = _TITLE_FONT
    ws.cell(2, 1, sanitize_scope_copy(subtitle)).font = _MUTED_FONT
    ws.row_dimensions[1].height = 28
    ws.row_dimensions[2].height = 22
    return 4


def _xl_table(
    ws,
    start_row: int,
    headers: Sequence[str],
    rows: Sequence[Sequence[Any]],
    widths: Sequence[float],
    *,
    wrap_cols: set[int] | None = None,
    center_cols: set[int] | None = None,
    empty_msg: str = "当前无对应记录。",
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
            clean_v = sanitize_scope_copy(val) if isinstance(val, str) else (val if val not in (None, "") else "-")
            cell = ws.cell(cur, c_i, clean_v)
            txt = str(cell.value)
            if any(k in txt for k in ("即将截止", "已到期(需核验", "排他条款")):
                cell.fill = _RISK_FILL
            elif any(k in txt for k in ("30天内", "即将到期", "中适配")):
                cell.fill = _AMBER_FILL
            elif any(k in txt for k in ("高适配", "在期有效", "国家级通用")):
                cell.fill = _GOOD_FILL
            else:
                cell.fill = _ZEBRA_FILL if zebra else _WHITE_FILL
            cell.font = _BOLD_FONT if c_i == 1 else _BODY_FONT
            horiz = "center" if c_i in center_cols else ("right" if isinstance(val, (int, float)) else "left")
            cell.alignment = Alignment(horizontal=horiz, vertical="top" if c_i in wrap_cols else "center", wrap_text=(c_i in wrap_cols))
            cell.border = _BORDER
            if c_i in wrap_cols:
                max_ln = max(max_ln, _est_lines(txt, widths[c_i - 1]))
        ws.row_dimensions[cur].height = max(22, min(115, max_ln * 15 + 8))
        cur += 1
    return cur + 1


def build_grant_match_workbook(payload: Mapping[str, Any], output_path: pathlib.Path) -> pathlib.Path:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("grant_match") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    sname = str(m.get("subject_name") or "资金项目匹配")
    wb = openpyxl.Workbook()

    # Sheet 1: 申报匹配总览
    ws1 = wb.active
    ws1.title = "申报匹配总览"
    r = _xl_banner(ws1, 3, f"{sname} · 可申报资金项目匹配总览", f"生成日期：{gen_date} ｜ 严禁视为必然获批承诺，申报条件以主管部门原件为准")
    ws1.cell(r, 1, "一、核心量化指标").font = _SEC_FONT
    r = _xl_table(
        ws1, r + 1,
        ["核心指标", "当前值", "口径说明"],
        [[x["label"], x["value"], x["hint"]] for x in (payload.get("metrics") or [])],
        [26, 28, 56], wrap_cols={3},
    )
    ws1.cell(r, 1, "二、核心决策研判").font = _SEC_FONT
    _xl_table(
        ws1, r + 1,
        ["分析项目", "核心结论", "详细依据与建议"],
        [[c["tag"], c["title"], c["body"]] for c in (m.get("executive_highlights") or [])],
        [20, 36, 56], wrap_cols={2, 3},
    )
    ws1.freeze_panes = "A5"

    # Sheet 2: 可申报资金项目倒计时清单 (EXPLICIT required sheet name!)
    ws2 = wb.create_sheet("可申报资金项目倒计时清单")
    cd = list(m.get("countdown_queue") or [])
    r2 = _xl_banner(ws2, 10, f"{sname} · 可申报资金项目倒计时清单（共 {len(cd)} 项）", "按紧迫度 × 属地适配 × 资质储备自动排序；高适配与临期项目已高亮标示")
    _xl_table(
        ws2, r2,
        ["窗口紧迫度", "倒计时", "项目名称", "归口部门", "适用地区", "层级与属地适配", "申报起止窗口", "资格初筛适配", "资助基准", "历史查重与推进建议"],
        [
            [
                x["urgency_tier"], x["days_display"], x["name"], x["agency"], x["region"],
                f"{x['level']} / {x['region_fit']}", f"{x['start_date']} ~ {x['end_date']}",
                f"{x['fit_grade']}（{x['fit_basis']}）", x["grant_display"], f"{x['dup_guard']}；{x['action']}",
            ]
            for x in cd
        ],
        [18, 13, 34, 24, 18, 22, 22, 30, 16, 36],
        wrap_cols={3, 4, 8, 10}, center_cols={1, 2, 7},
    )
    ws2.freeze_panes = "A5"

    # Sheet 3: 企业资质有效期与门槛核验
    ws3 = wb.create_sheet("企业资质有效期与门槛核验")
    ql = m.get("qual_ledger") or {}
    r3 = _xl_banner(ws3, 6, f"{m.get('enterprise')} · 资质有效期与专利门槛核验", f"公开荣誉资质总计 {ql.get('honor_total', 0)} 项；高企与荣誉双库交叉校验")
    r3 = _xl_table(
        ws3, r3,
        ["来源库", "资质/证书名称", "认定级别", "发证/公示机关", "有效期限", "当前有效状态"],
        [[q["source"], q["name"], q["level"], q["authority"], f"{q['begin_date']} ~ {q['end_date']}", q["status"]] for q in (ql.get("rows") or [])],
        [14, 30, 12, 34, 24, 24],
        wrap_cols={2, 4}, center_cols={1, 3, 5, 6},
    )
    pat = m.get("patent_stats") or {}
    ws3.cell(r3, 1, "企业专利结构统计").font = _SEC_FONT
    _xl_table(
        ws3, r3 + 1,
        ["专利总量", "发明授权", "发明申请", "实用新型", "外观设计"],
        [[pat.get("total", "-"), pat.get("invention_lic", "-"), pat.get("invention_app", "-"), pat.get("utility", "-"), pat.get("design", "-")]],
        [16, 16, 16, 16, 16], center_cols={1, 2, 3, 4, 5},
    )
    ws3.freeze_panes = "A5"

    # Sheet 4: 高额资助参考项目(50万+)
    ws4 = wb.create_sheet("高额资助参考项目(50万+)")
    hg = list(m.get("high_grant_pool") or [])
    r4 = _xl_banner(ws4, 7, f"高额资助项目基准池（≥{m.get('min_grant_wan', '50')}万元，共收录 {len(hg)} 项）", "按最高资助基准与在报状态排序，用于对标高额财政通道量级")
    _xl_table(
        ws4, r4,
        ["池来源", "项目名称", "归口部门", "适用地区", "申报层级", "最高资助基准", "项目状态与窗口期"],
        [[x["pool_tag"], x["name"], x["agency"], x["region"], x["level"], x["grant_display"], f"{x['progress']} ({x['window']})"] for x in hg],
        [20, 36, 24, 18, 14, 18, 28],
        wrap_cols={2, 3, 7}, center_cols={1, 5, 6},
    )
    ws4.freeze_panes = "A5"

    # Sheet 5: 历年获批立项查重库(全量)
    ws5 = wb.create_sheet("历年获批立项查重库(全量)")
    ap = list(m.get("approved_list") or [])
    r5 = _xl_banner(ws5, 5, f"{m.get('enterprise')} · 历年获批立项全量明细（共 {len(ap)} 项）", "全量拉取用于申报前重复资助排他核查")
    _xl_table(
        ws5, r5,
        ["获批立项名称", "主管归口部门", "项目级别", "立项年份", "公示金额"],
        [[x["project_name"], x["agency"], x["level"], x["year"], x["amount"]] for x in ap],
        [44, 28, 14, 12, 18], wrap_cols={1, 2}, center_cols={3, 4},
    )
    ws5.freeze_panes = "A5"

    # Sheet 6: 关联申报指南与口径说明
    ws6 = wb.create_sheet("关联申报指南与口径说明")
    cf = m.get("caliber_formal") or {}
    r6 = _xl_banner(ws6, 5, "关联官方申报指南与数据口径边界", "申报前请结合官方原文核对完整条件与附件清单")
    ws6.cell(r6, 1, "一、近期关联申报指南").font = _SEC_FONT
    r6 = _xl_table(
        ws6, r6 + 1,
        ["申报指南标题", "发文机构", "地区", "发布日期", "正文资金线索"],
        [[g["title"], g["agency"], g["region"], g["pub_date"], g["funding_clue"]] for g in (m.get("guides") or [])],
        [38, 24, 18, 14, 38], wrap_cols={1, 5}, center_cols={4},
    )
    ws6.cell(r6, 1, "二、口径与边界").font = _SEC_FONT
    _xl_table(
        ws6, r6 + 1,
        ["口径项", "详细说明"],
        [["数据范围", cf.get("data_scope", "-")], ["参考依据", cf.get("reference_basis", "-")], ["需要注意的点", cf.get("attention_text", "-")]],
        [20, 88], wrap_cols={2},
    )
    ws6.freeze_panes = "A5"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


def build_region_policy_workbook(payload: Mapping[str, Any], output_path: pathlib.Path) -> pathlib.Path:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("region_policy") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    sname = str(m.get("subject_name") or "区域产业政策")
    wb = openpyxl.Workbook()

    ws1 = wb.active
    ws1.title = "区域政策全景总览"
    r = _xl_banner(ws1, 3, f"{sname} · 区域产业政策全景总览", f"发文区间：{m.get('pub_start')} 至 {m.get('pub_end')} ｜ 生成日期：{gen_date}")
    ws1.cell(r, 1, "一、核心量化指标").font = _SEC_FONT
    r = _xl_table(ws1, r + 1, ["指标名称", "当前值", "口径说明"], [[x["label"], x["value"], x["hint"]] for x in (payload.get("metrics") or [])], [26, 26, 56], wrap_cols={3})
    sampled = m.get("type_counts_are_sampled")
    scope = "样本" if sampled else "全量"
    ws1.cell(r, 1, f"二、{scope}政策类型结构").font = _SEC_FONT
    distribution = [[t["ptype"], t["count"]] for t in (m.get("type_distribution") or [])]
    if not sampled:
        for row, detail in zip(distribution, m.get("type_distribution") or []):
            row.append(f"约 {detail['share_pct']}%")
    _xl_table(ws1, r + 1, ["政策类型", f"{scope}发文数"] + ([] if sampled else ["全量占比"]),
              distribution, [24, 18] if sampled else [24, 18, 18], center_cols={1, 3})
    ws1.freeze_panes = "A5"

    ws2 = wb.create_sheet("重点政策精读与资金条款")
    dets = list(m.get("policy_details") or [])
    r2 = _xl_banner(ws2, 7, f"{sname} · 重点政策全文精读（共 {len(dets)} 份）", "已逐份穿透官方全文提取资金奖补线索、截止提示与原文入口")
    _xl_table(
        ws2, r2,
        ["政策标题", "发文机构", "地区", "类型/日期", "正文资金条款线索", "截止提示", "正文摘要与原文链接"],
        [[d["title"], d["agency"], d["region"], f"{d['ptype']} / {d['pub_date']}", d["funding_clue"], d["deadline_clue"], f"{d['digest']} | 原文：{d['origin_url']}"] for d in dets],
        [34, 22, 18, 20, 32, 14, 46], wrap_cols={1, 5, 7}, center_cols={4, 6},
    )
    ws2.freeze_panes = "A5"

    ws3 = wb.create_sheet("申报指南与扶持政策明细")
    pols = list(m.get("policies") or [])
    r3 = _xl_banner(ws3, 6, f"{sname} · 去重政策明细台账（共 {len(pols)} 条）", "按标题确认与申报指南优先排序")
    _xl_table(
        ws3, r3,
        ["相关性", "政策类型", "政策标题", "发文机构", "地区", "发布日期 / 资金线索"],
        [[p["relevance"], p["ptype"], p["title"], p["agency"], p["region"], f"{p['pub_date']} | {p['funding_clue']}"] for p in pols],
        [14, 14, 38, 24, 20, 42], wrap_cols={3, 4, 6}, center_cols={1, 2},
    )
    ws3.freeze_panes = "A5"

    ws4 = wb.create_sheet("地市与发文机构分布")
    r4 = _xl_banner(ws4, 3, f"{sname} · 地市热力与主管机构分布统计", "基于去重深度样本统计")
    ws4.cell(r4, 1, "一、省直/地市政策分布").font = _SEC_FONT
    r4 = _xl_table(ws4, r4 + 1, ["地区/层级", "政策数量", "说明"], [[c["city"], c["count"], "区域内发文频次"] for c in (m.get("city_distribution") or [])], [26, 16, 36], center_cols={2})
    ws4.cell(r4, 1, "二、高频发文主管机构 TOP 15").font = _SEC_FONT
    _xl_table(ws4, r4 + 1, ["主管机构", "发文条数", "说明"], [[a["agency"], a["count"], "核心发文部门"] for a in (m.get("agency_distribution") or [])], [36, 16, 26], center_cols={2})
    ws4.freeze_panes = "A5"

    ws5 = wb.create_sheet("配套科技立项项目池")
    techs = list(m.get("tech_projects") or [])
    r5 = _xl_banner(ws5, 7, f"{sname} · 配套科技立项项目池（共 {len(techs)} 项）", "含属地专项与全国同一领域的在报参考项目")
    _xl_table(
        ws5, r5,
        ["适用范围", "科技项目名称", "归口部门", "地区", "申报层级", "资助基准", "窗口期与状态"],
        [[t["scope_tag"], t["name"], t["agency"], t["region"], t["level"], t["grant_display"], f"{t['status']} ({t['window']})"] for t in techs],
        [16, 36, 24, 18, 14, 16, 28], wrap_cols={2, 3, 7}, center_cols={1, 5, 6},
    )
    ws5.freeze_panes = "A5"

    ws6 = wb.create_sheet("口径与核查说明")
    cf = m.get("caliber_formal") or {}
    r6 = _xl_banner(ws6, 2, "口径与边界及数据清洗披露", "请结合全量统计与样本趋势分层解读")
    _xl_table(
        ws6, r6,
        ["核查维度", "详细说明"],
        [
            ["数据范围", cf.get("data_scope", "-")],
            ["参考依据", cf.get("reference_basis", "-")],
            ["需要注意的点", cf.get("attention_text", "-")],
            ["数据清洗总结", (m.get("data_hygiene") or {}).get("summary_text", "-")],
        ],
        [20, 90], wrap_cols={2},
    )
    ws6.freeze_panes = "A5"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


def build_policy_compare_workbook(payload: Mapping[str, Any], output_path: pathlib.Path) -> pathlib.Path:
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    m = core.get("policy_compare") or {}
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    sname = str(m.get("subject_name") or "多企业政策对标")
    wb = openpyxl.Workbook()

    ws1 = wb.active
    ws1.title = "对标综合总览"
    r = _xl_banner(ws1, 3, f"{sname} · 多企业政策立项与资质对标总览", f"生成日期：{gen_date} ｜ 严格按法人主体全量立项与专利资质对齐")
    ws1.cell(r, 1, "一、核心对标指标").font = _SEC_FONT
    r = _xl_table(ws1, r + 1, ["指标名称", "对标结论", "说明"], [[x["label"], x["value"], x["hint"]] for x in (payload.get("metrics") or [])], [26, 28, 56], wrap_cols={3})
    ws1.cell(r, 1, "二、核心研判摘要").font = _SEC_FONT
    _xl_table(ws1, r + 1, ["维度", "标题", "研判详情"], [[c["tag"], c["title"], c["body"]] for c in (m.get("executive_highlights") or [])], [20, 36, 56], wrap_cols={2, 3})
    ws1.freeze_panes = "A5"

    ws2 = wb.create_sheet("多企业指标矩阵与资质差距")
    peers = list(m.get("peers") or [])
    r2 = _xl_banner(ws2, 10, f"{sname} · 多企业核心指标横向对标矩阵", "覆盖全量获批立项层级、荣誉资质与发明专利授权储备")
    r2 = _xl_table(
        ws2, r2,
        ["企业全称", "立项总数", "国家级", "省级", "市/区级", "高阶占比", "荣誉总数", "高企状态", "专利总数", "发明授权(占比)"],
        [[p["name"], p["approved_total"], p["national"], p["provincial"], p["municipal"] + p["district"], f"{p['high_tier_pct']}%", p["honor_total"], p["hitech_status"], p["patent_total"], f"{p['invention_lic']:,} ({p['invention_lic_pct']}%)"] for p in peers],
        [30, 12, 10, 10, 10, 12, 12, 16, 12, 20], center_cols={2, 3, 4, 5, 6, 7, 8, 9, 10},
    )
    ws2.cell(r2, 1, "荣誉资质覆盖差距矩阵").font = _SEC_FONT
    _xl_table(
        ws2, r2 + 1,
        ["荣誉资质类别", "已持有企业", "尚未检出企业", "对标补齐建议"],
        [[q["qual_type"], q["holders"], q["missing"], q["gap_tip"]] for q in (m.get("qual_matrix") or [])],
        [24, 28, 24, 44], wrap_cols={2, 3, 4},
    )
    ws2.freeze_panes = "A5"

    ws3 = wb.create_sheet("全量获批立项明细对标")
    apps = list(m.get("approved_ledger") or [])
    r3 = _xl_banner(ws3, 5, f"{sname} · 全量获批立项明细对标（合计 {len(apps)} 项）", "已全量拉取各对标企业历年获批立项清单")
    _xl_table(
        ws3, r3,
        ["企业", "获批立项名称", "主管归口部门", "项目级别", "立项年份"],
        [[a["enterprise"], a["project_name"], a["agency"], a["level"], a["year"]] for a in apps],
        [16, 44, 28, 14, 12], wrap_cols={2, 3}, center_cols={1, 4, 5},
    )
    ws3.freeze_panes = "A5"

    ws4 = wb.create_sheet("荣誉资质与有效期对标")
    hons = list(m.get("honors_ledger") or [])
    r4 = _xl_banner(ws4, 6, f"{sname} · 荣誉资质与有效期明细对照（共 {len(hons)} 条）", "含高企证书库与荣誉资质最新公示批次校验")
    _xl_table(
        ws4, r4,
        ["企业", "资质名称", "认定级别", "发证/公示机关", "有效期限", "当前有效状态"],
        [[h["enterprise"], h["name"], h["level"], h["authority"], f"{h['begin_date']} ~ {h['end_date']}", h["status"]] for h in hons],
        [16, 30, 12, 34, 24, 24], wrap_cols={2, 4}, center_cols={1, 3, 5, 6},
    )
    ws4.freeze_panes = "A5"

    ws5 = wb.create_sheet("归口部门与专利结构对标")
    r5 = _xl_banner(ws5, 4, f"{sname} · 主管归口部门与专利细分结构对标", "识别多企共同归口渠道与专利类型壁垒")
    ws5.cell(r5, 1, "一、主管归口部门分布对照").font = _SEC_FONT
    r5 = _xl_table(
        ws5, r5 + 1,
        ["通道属性", "主管归口部门", "合计立项", "各企业分布"],
        [[a["scope"], a["agency"], a["total"], a["breakdown"]] for a in (m.get("agency_compare") or [])],
        [16, 32, 12, 46], wrap_cols={4}, center_cols={1, 3},
    )
    ws5.cell(r5, 1, "二、专利细分结构对照").font = _SEC_FONT
    _xl_table(
        ws5, r5 + 1,
        ["企业", "发明授权", "发明申请", "实用新型 / 外观设计"],
        [[p["short_name"], p["invention_lic"], p["invention_app"], f"{p['utility']:,} / {p['design']:,}"] for p in peers],
        [20, 16, 16, 26], center_cols={2, 3, 4},
    )
    ws5.freeze_panes = "A5"

    ws6 = wb.create_sheet("口径与核查说明")
    cf = m.get("caliber_formal") or {}
    r6 = _xl_banner(ws6, 2, "对标口径与数据清洗说明", "统一法人主体口径，隔离异构金额干扰")
    _xl_table(
        ws6, r6,
        ["核查维度", "详细说明"],
        [
            ["数据范围", cf.get("data_scope", "-")],
            ["参考依据", cf.get("reference_basis", "-")],
            ["需要注意的点", cf.get("attention_text", "-")],
            ["数据清洗总结", (m.get("data_hygiene") or {}).get("summary_text", "-")],
        ],
        [20, 90], wrap_cols={2},
    )
    ws6.freeze_panes = "A5"

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    return output_path


# --------------------------------------------------------------------------- #
# 3. Editable Word (.docx) Renderer (all scenarios + Retina ECharts figures)
# --------------------------------------------------------------------------- #

_NAVY_RGB = RGBColor(0x0F, 0x3A, 0x6E)
_INK_RGB = RGBColor(0x0F, 0x17, 0x2A)
_MUTED_RGB = RGBColor(0x64, 0x74, 0x8B)
_WHITE_RGB = RGBColor(0xFF, 0xFF, 0xFF)

_TONE_HEX = {
    "navy": ("0F3A6E", "F1F5FB"),
    "accent": ("0284C7", "F0F9FF"),
    "ok": ("16A34A", "F0FDF4"),
    "warn": ("D97706", "FFFBEB"),
}


def _set_cell_bg(cell, hex_color: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{hex_color}"/>')
    tcPr.append(shd)


def _set_cell_margins(cell, top: int = 80, bottom: int = 80, left: int = 110, right: int = 110) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement("w:tcMar")
    for m, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{m}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tcMar.append(node)
    tcPr.append(tcMar)


def _set_table_borders(table, color: str = "CBD5E1") -> None:
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="4" w:space="0" w:color="{color}"/>'
        f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="0F3A6E"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{color}"/>'
        f'<w:left w:val="none"/><w:right w:val="none"/><w:insideV w:val="none"/>'
        "</w:tblBorders>"
    )
    tblPr.append(borders)


def _style_run(run, *, size: float = 9.5, bold: bool = False, color: RGBColor = _INK_RGB) -> None:
    run.font.name = "PingFang SC"
    r_pr = run._r.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    for attr in ("ascii", "hAnsi", "eastAsia"):
        r_fonts.set(qn(f"w:{attr}"), "PingFang SC")
    run.font.size = Pt(size)
    run.bold = bold
    run.font.color.rgb = color


def _doc_cover(doc: docx.Document, *, title: str, subtitle: str, tag: str, gen_date: str, meta_lines: Sequence[str]) -> None:
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    cell.width = Cm(17.0)
    _set_cell_bg(cell, "0F3A6E")
    _set_cell_margins(cell, top=360, bottom=360, left=280, right=280)
    p0 = cell.paragraphs[0]
    _style_run(p0.add_run(tag), size=10.0, bold=True, color=RGBColor(0x93, 0xC5, 0xFD))
    p1 = cell.add_paragraph()
    p1.paragraph_format.space_before = Pt(10)
    _style_run(p1.add_run(sanitize_scope_copy(title)), size=20.0, bold=True, color=_WHITE_RGB)
    p2 = cell.add_paragraph()
    p2.paragraph_format.space_before = Pt(6)
    _style_run(p2.add_run(sanitize_scope_copy(subtitle)), size=10.5, color=RGBColor(0xE2, 0xE8, 0xF0))
    for ml in meta_lines:
        pm = cell.add_paragraph()
        pm.paragraph_format.space_before = Pt(4)
        _style_run(pm.add_run(sanitize_scope_copy(ml)), size=9.5, color=RGBColor(0xCB, 0xD5, 0xE1))
    pf = cell.add_paragraph()
    pf.paragraph_format.space_before = Pt(14)
    _style_run(pf.add_run(f"生成日期：{gen_date} ｜ 公开数据客观核验，严禁视为补贴获批承诺"), size=9.0, color=RGBColor(0x93, 0xC5, 0xFD))
    doc.add_paragraph()


def _doc_heading(doc: docx.Document, title: str, sub: str = "") -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(12)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    _style_run(p.add_run(sanitize_scope_copy(title)), size=13.0, bold=True, color=_NAVY_RGB)
    if sub:
        ps = doc.add_paragraph()
        ps.paragraph_format.space_after = Pt(5)
        ps.paragraph_format.keep_with_next = True
        _style_run(ps.add_run(sanitize_scope_copy(sub)), size=8.5, color=_MUTED_RGB)


def _doc_callout(doc: docx.Document, title: str, body: str, tone: str = "navy") -> None:
    bd_hex, bg_hex = _TONE_HEX.get(tone, _TONE_HEX["navy"])
    tbl = doc.add_table(rows=1, cols=1)
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    cell = tbl.cell(0, 0)
    cell.width = Cm(17.0)
    _set_cell_bg(cell, bg_hex)
    _set_cell_margins(cell, top=90, bottom=90, left=140, right=120)
    tcPr = cell._tc.get_or_add_tcPr()
    tcPr.append(
        parse_xml(
            f'<w:tcBorders {nsdecls("w")}>'
            f'<w:left w:val="single" w:sz="24" w:space="0" w:color="{bd_hex}"/>'
            '<w:top w:val="none"/><w:right w:val="none"/><w:bottom w:val="none"/>'
            "</w:tcBorders>"
        )
    )
    p = cell.paragraphs[0]
    p.paragraph_format.space_after = Pt(3)
    _style_run(p.add_run(sanitize_scope_copy(title)), size=10.0, bold=True, color=_NAVY_RGB)
    p2 = cell.add_paragraph()
    p2.paragraph_format.space_after = Pt(0)
    _style_run(p2.add_run(sanitize_scope_copy(body)), size=9.2, color=_INK_RGB)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_before = Pt(0)
    sp.paragraph_format.space_after = Pt(4)


def _doc_sub_heading(doc: docx.Document, title: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(7)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    _style_run(p.add_run(sanitize_scope_copy(title)), size=10.0, bold=True, color=RGBColor(0x03, 0x69, 0xA1))


def _doc_table(doc: docx.Document, headers: Sequence[str], rows: Sequence[Sequence[Any]], col_widths_cm: Sequence[float]) -> None:
    deduped: List[List[str]] = []
    seen_rows: set[Tuple[str, ...]] = set()
    for row in rows:
        cleaned = [sanitize_scope_copy(str(val if val not in (None, "") else "-")) for val in row]
        key = tuple(cleaned)
        if key not in seen_rows:
            seen_rows.add(key)
            deduped.append(cleaned)
    tbl = doc.add_table(rows=1 + max(1, len(deduped)), cols=len(headers))
    tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    tbl.autofit = False
    _set_table_borders(tbl)
    hdr_trPr = tbl.rows[0]._tr.get_or_add_trPr()
    hdr_trPr.append(OxmlElement("w:tblHeader"))
    hdr_trPr.append(OxmlElement("w:cantSplit"))
    for j, (h, w) in enumerate(zip(headers, col_widths_cm)):
        cell = tbl.cell(0, j)
        cell.width = Cm(w)
        _set_cell_bg(cell, "0F3A6E")
        _set_cell_margins(cell, top=75, bottom=75, left=85, right=85)
        p = cell.paragraphs[0]
        p.paragraph_format.space_after = Pt(0)
        _style_run(p.add_run(sanitize_scope_copy(h)), size=8.8, bold=True, color=_WHITE_RGB)
    if not deduped:
        cell = tbl.cell(1, 0)
        _set_cell_bg(cell, "F8FBFF")
        _style_run(cell.paragraphs[0].add_run("当前无对应记录。"), size=8.5, color=_MUTED_RGB)
        return
    for i, row in enumerate(deduped):
        row_trPr = tbl.rows[i + 1]._tr.get_or_add_trPr()
        row_trPr.append(OxmlElement("w:cantSplit"))
        bg = "F8FBFF" if i % 2 == 1 else "FFFFFF"
        for j, (val, w) in enumerate(zip(row, col_widths_cm)):
            cell = tbl.cell(i + 1, j)
            cell.width = Cm(w)
            _set_cell_bg(cell, bg)
            _set_cell_margins(cell, top=65, bottom=65, left=85, right=85)
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            _style_run(p.add_run(val), size=8.5, bold=(j == 0), color=_INK_RGB)
    sp = doc.add_paragraph()
    sp.paragraph_format.space_after = Pt(4)


def _extract_chart_svgs(html_str: str) -> List[Tuple[str, str]]:
    """Extract (chart_title, svg_markup) pairs from in-memory rendered HTML."""
    out: List[Tuple[str, str]] = []
    if not html_str:
        return out
    for m in re.finditer(
        r'<div class="chart-card">.*?<div class="panel-title">(.*?)</div>.*?<div class="chart-static">(.*?)</div>',
        html_str,
        flags=re.S,
    ):
        raw_t = re.sub(r'<span class="[^"]*(?:badge|sub)[^"]*">.*?</span>', "", m.group(1), flags=re.S)
        title = html.unescape(re.sub(r"<[^>]+>", "", raw_t)).strip()
        svg_m = re.search(r"<svg\b.*?</svg>", m.group(2), flags=re.S)
        if svg_m:
            out.append((title or f"图表 {len(out) + 1}", svg_m.group(0)))
    return out


from chart_evidence import bind_chart_sources, launch_chart_browser


@bind_chart_sources
def _rasterize_svgs_batch(svgs: Sequence[Tuple[str, str]]) -> Dict[int, bytes]:
    """Render all extracted ECharts SVGs to crisp 2x PNG bytes in memory (zero disk HTML)."""
    if not svgs:
        return {}
    result: Dict[int, bytes] = {}
    blocks = "".join(
        f'<div id="fig_{i}" style="width:760px;height:360px;background:#fff;padding:6px;display:inline-block;">{svg}</div>'
        for i, (_, svg) in enumerate(svgs)
    )
    page_html = f'<!doctype html><html><head><meta charset="utf-8"></head><body style="margin:0;background:#fff;">{blocks}</body></html>'
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = launch_chart_browser(p)
            ctx = browser.new_context(viewport={"width": 900, "height": 1800}, device_scale_factor=2)
            page = ctx.new_page()
            page.set_content(page_html, wait_until="load")
            page.wait_for_timeout(150)
            for i in range(len(svgs)):
                loc = page.locator(f"#fig_{i}")
                if loc.count() > 0:
                    result[i] = loc.screenshot(type="png")
            browser.close()
    except Exception:
        pass
    return result


def _render_enterprise_charts_html(
    payload: Mapping[str, Any],
    model: Mapping[str, Any],
    forensics: Mapping[str, Any],
) -> str:
    """Build in-memory HTML containing high-value ECharts SVGs for enterprise/default policy Word reports."""
    ds = payload.get("data_source") or {}
    vendor_path = pathlib.Path(__file__).resolve().parents[1] / "assets" / "vendor" / "echarts.min.js"

    def _card(title: str, spec: Mapping[str, Any]) -> str:
        sj = html.escape(json.dumps(spec, ensure_ascii=False), quote=True)
        ct = str(spec.get("type") or "bar")
        return (
            '<div class="chart-card">'
            f'<div class="panel-title">{_esc(title)}</div>'
            f'<div class="chart-canvas" data-chart="{_esc(ct)}" data-spec="{sj}"></div>'
            '</div>'
        )

    cards: List[str] = []
    if model.get("level_dist"):
        cards.append(
            _card(
                "企业获批项目层级结构",
                {"type": "pie", "donut": True, "data": [{"name": r["level"], "value": int(r["count"])} for r in model["level_dist"]]},
            )
        )
    if forensics.get("gov_level_split"):
        cards.append(
            _card(
                "政策发文政府层级分布",
                {"type": "pie", "donut": True, "data": [{"name": r["level"], "value": int(r["count"])} for r in forensics["gov_level_split"]]},
            )
        )
    if model.get("agency_stat"):
        top_a = list(model["agency_stat"])[:8][::-1]
        cards.append(
            _card(
                "获批项目归口部门分布 TOP8",
                {"type": "bar", "orient": "h", "names": [str(r["agency"])[:16] for r in top_a], "values": [int(r["count"]) for r in top_a], "unit": "项"},
            )
        )
    ys = list(model.get("year_stat") or [])
    mt = list(model.get("monthly_trend") or [])
    if len(ys) >= 2:
        cards.append(
            _card(
                "企业历年获批立项年度走势",
                {"type": "bar", "orient": "v", "names": [str(r["year"]) for r in ys], "values": [int(r["count"]) for r in ys], "unit": "项"},
            )
        )
    elif mt:
        cards.append(
            _card(
                "检索政策发布时间趋势",
                {"type": "line", "area": True, "x": [str(m["month"]) for m in mt], "series": [{"name": "政策数量", "data": [int(m["count"]) for m in mt]}]},
            )
        )
    tc = list(forensics.get("theme_clusters") or [])
    if len(tc) >= 2:
        top_tc = tc[:8][::-1]
        cards.append(
            _card(
                "政策资助主题聚类分布",
                {"type": "bar", "orient": "h", "names": [str(r["theme"])[:14] for r in top_tc], "values": [int(r["count"]) for r in top_tc], "unit": "条"},
            )
        )
    if not cards:
        qr = ds.get("quality_report") or {}
        cov = int(qr.get("coverage_pct") or 0)
        pop, tot = qr.get("populated_sections", 0), qr.get("total_sections", 0)
        cards.append(
            _card(
                "政策维度证据覆盖度",
                {"type": "gauge", "value": cov, "max": 100, "level": f"覆盖 {cov}%（{pop}/{tot} 节）"},
            )
        )
    raw_html = f"<!doctype html><html><body>{''.join(cards)}</body></html>"
    return embed_static_charts(raw_html, vendor_path)


def _tone_from_policy_severity(sev: str) -> str:
    s = str(sev or "")
    if any(k in s for k in ("高关注", "预警", "紧急", "冲刺")):
        return "warn"
    if any(k in s for k in ("核心发现", "优势", "领先")):
        return "accent"
    if any(k in s for k in ("高适配", "合规有效")):
        return "ok"
    return "navy"


def build_policy_enterprise_docx(
    payload: Mapping[str, Any],
    output_path: pathlib.Path,
    *,
    cockpit_html: str = "",
) -> pathlib.Path:
    """Institutional Word report builder for `default` / `enterprise` policy mode (e.g. policy_ai_iflytek)."""
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    en = ds.get("enabled_modules") or {}
    dry_run = bool(ds.get("dry_run"))
    meta = get_scenario_meta("default")
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"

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

    subj = payload.get("subject") or {}
    enterprise = str(model.get("enterprise") or subj.get("enterprise") or "").strip()
    keyword = str(model.get("keyword") or subj.get("keyword") or subj.get("matchKeyword") or "产业政策").strip()
    sname = str(model.get("subject_name") or (f"{enterprise} · {keyword}" if enterprise else keyword))

    chart_html = _render_enterprise_charts_html(payload, model, forensics)
    svgs = _extract_chart_svgs(chart_html)
    if not svgs and cockpit_html:
        svgs = _extract_chart_svgs(cockpit_html)
    pngs = _rasterize_svgs_batch(svgs)

    doc = docx.Document()
    sec0 = doc.sections[0]
    sec0.page_width = Cm(21.0)
    sec0.page_height = Cm(29.7)
    sec0.top_margin = Cm(1.8)
    sec0.bottom_margin = Cm(1.8)
    sec0.left_margin = Cm(2.0)
    sec0.right_margin = Cm(2.0)
    sec0.different_first_page_header_footer = True

    app_list = list(model.get("approved_list") or [])
    tech_list = list(model.get("tech_projects") or [])
    pol_list = list(model.get("policies") or [])
    lvl_summary = " / ".join(f"{r.get('level')} {r.get('count')}项" for r in (model.get("level_dist") or [])) or "详见正文"

    _doc_cover(
        doc,
        title=f"{sname} · {meta['docx_prefix']}",
        subtitle="国家与地方产业政策检索 × 实时申报期排期 × 历年获批立项与科创门槛核验",
        tag=meta["cover_tag"],
        gen_date=gen_date,
        meta_lines=[
            f"核验主体：{enterprise or '不限单一企业'} ｜ 检索关键词：{keyword}",
            f"企业历年获批立项：{lvl_summary} ｜ 在报科技项目池：{len(tech_list)} 项 ｜ 政策检索样本：{len(pol_list)} 条",
        ],
    )
    _style_run(sec0.header.paragraphs[0].add_run(f"{sname} · {meta['docx_prefix']}"), size=8.0, color=_MUTED_RGB)

    # Executive KPI Summary Table (placed right beneath cover, before Chapter 1)
    fk = forensics.get("summary_kpis") or {}
    kpi_rows: List[List[str]] = []
    for k in (model.get("kpis") or []):
        if ext_on or "扩展" not in str(k.get("label") or ""):
            kpi_rows.append([str(k.get("label") or "-"), str(k.get("value") or "-"), str(k.get("hint") or "-")])
    for m_item in (payload.get("metrics") or []):
        if not isinstance(m_item, Mapping):
            continue
        lbl = str(m_item.get("label") or "")
        if lbl in ("国家级项目", "省级项目", "市级项目", "政策检索结果", "政策明细样本"):
            if not any(r[0] == lbl for r in kpi_rows):
                delta = f"（{m_item['delta']}）" if m_item.get("delta") else ""
                kpi_rows.append([lbl, f"{m_item.get('value', '-')}{delta}", str(m_item.get("hint") or "-")])
    kpi_rows.append([
        "政策政府层级与主力方向",
        f"{fk.get('top_gov_level', '-')}为主 / {fk.get('top_theme', '-')}",
        f"当前排期开放中窗口 {fk.get('open_windows', 0)} 条，主题覆盖 {len(forensics.get('theme_clusters') or [])} 大方向",
    ])
    if deep_on:
        inv_l = fk.get("invention_lic")
        kpi_rows.append([
            "企业高企/资质/发明核验",
            f"高企记录 {fk.get('hitech_count', 0)} / 荣誉 {fk.get('honor_count', 0)} 项 / 发明授权 {inv_l if inv_l is not None else '-'} 件",
            "基于公开资质证书与专利统计客观核验，具体申报条件以当期官方指南为准",
        ])
    if kpi_rows:
        _doc_table(doc, ["核心指标", "当前值", "业务口径说明"], kpi_rows, [4.2, 4.4, 8.4])

    # Chapter 1: Core Policy Assessment & Strategy
    _doc_heading(doc, "一、核心政策分析与申报策略", "综合实时在报项目窗口、企业历史获批立项结构与高企/专利前置门槛输出核心判断")
    conclusions = [c for c in (forensics.get("synthesized_conclusions") or []) if isinstance(c, Mapping)]
    if conclusions:
        for c in conclusions[:4]:
            tone = _tone_from_policy_severity(str(c.get("severity") or ""))
            body = f"{c.get('headline', '')}。依据：{c.get('evidence', '')}。{c.get('action', '')}"
            _doc_callout(doc, f"【{c.get('severity', '核心发现')}｜{c.get('layer', '研判')}】", body, tone=tone)
    else:
        for ins in (payload.get("insights") or [])[:4]:
            if isinstance(ins, Mapping):
                _doc_callout(doc, f"【{ins.get('feature', '研判')}】", f"{ins.get('evidence', '')} {ins.get('interpretation', '')}", tone="navy")

    # Chapter 2: High-DPI Visual Charts
    if pngs:
        _doc_heading(doc, "二、政策层级分布、归口部门与立项趋势图表", "基于全量获批统计与多页实采政策样本生成的高清可视化图表")
        for i, (ctitle, _) in enumerate(svgs):
            if i in pngs:
                p_cap = doc.add_paragraph()
                p_cap.paragraph_format.space_before = Pt(6)
                p_cap.paragraph_format.space_after = Pt(2)
                p_cap.paragraph_format.keep_with_next = True
                _style_run(p_cap.add_run(f"图 {i + 1}：{ctitle}"), size=9.2, bold=True, color=_NAVY_RGB)
                p_img = doc.add_paragraph()
                p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_img.paragraph_format.space_before = Pt(0)
                p_img.paragraph_format.space_after = Pt(8)
                p_img.add_run().add_picture(io.BytesIO(pngs[i]), width=Cm(15.5))

    # Chapter 3: Application Window Urgency & Tech Project Subsidy Highlights
    urgency_q = list(forensics.get("urgency_queue") or [])
    if urgency_q or (ext_on and tech_list):
        _doc_heading(doc, "三、申报期紧迫度排期与高优科技项目清单", "按申报截止倒计时与开放状态排序，完整结构化清单详见同目录 data.json")
        if urgency_q:
            _doc_table(
                doc,
                ["窗口状态", "政策/项目名称", "主管归口机构", "截止日期", "倒计时", "跟进建议"],
                [[q.get("window_tier"), q.get("title"), q.get("agency"), q.get("deadline"), q.get("days_display"), q.get("action")] for q in urgency_q[:15]],
                [2.2, 4.8, 3.2, 2.0, 1.8, 3.0],
            )
        if ext_on and tech_list:
            # Prioritize items with disclosed grant amount or open window
            tech_sorted = sorted(
                tech_list,
                key=lambda t: (
                    0 if "未公示" not in str(t.get("grant_range") or "") else 1,
                    0 if "开放" in str(t.get("window_status") or "") or "申报中" in str(t.get("progress") or "") else 1,
                ),
            )
            _doc_table(
                doc,
                ["#", "科技项目名称", "归口部门", "层级/地区", "资助基准参考", "申报期期", "窗口状态"],
                [
                    [
                        str(idx),
                        t.get("name"),
                        t.get("agency"),
                        f"{t.get('level') or '-'} / {t.get('region') or '-'}",
                        t.get("grant_range"),
                        t.get("window"),
                        t.get("window_status") or t.get("match_status"),
                    ]
                    for idx, t in enumerate(tech_sorted[:18], start=1)
                ],
                [0.8, 4.6, 3.0, 2.2, 2.0, 2.4, 2.0],
            )

    # Chapter 4: Enterprise Qualification & Patent Threshold Alignment
    tp = forensics.get("threshold_probe") or {}
    align = list(forensics.get("threshold_alignment") or [])
    honors_list = list(tp.get("honors") or [])
    if deep_on and (align or honors_list):
        _doc_heading(doc, "四、企业申报门槛实证对照与荣誉资质核验", "交叉比对高新技术企业、荣誉平台资质及发明专利授权储备")
        if align:
            _doc_table(
                doc,
                ["前置门槛类别", "企业资质与专利实证事实", "对照与复核建议"],
                [[x.get("threshold"), x.get("enterprise_fact"), x.get("alignment_note")] for x in align],
                [3.4, 6.8, 6.8],
            )
        if honors_list:
            _doc_table(
                doc,
                ["资质名称", "认定级别", "发证/公示机关", "有效期限", "有效状态"],
                [
                    [
                        h.get("name"),
                        h.get("level"),
                        h.get("authority"),
                        f"{h.get('begin_date') or '-'} ~ {h.get('end_date') or h.get('valid_until') or '-'}",
                        h.get("validity_status") or "待核",
                    ]
                    for h in honors_list[:15]
                ],
                [3.6, 1.8, 4.4, 3.8, 3.4],
            )

    # Chapter 5: Approved Projects History & Matched Policy Highlights
    if (ext_on and app_list) or pol_list:
        _doc_heading(doc, "五、企业历年获批立项明细与代表性政策检索池", "历史立项用于重复资助查重避撞，政策池优先聚焦申报指南与标题确认条目")
        if ext_on and app_list:
            _doc_table(
                doc,
                ["#", "获批立项名称", "主管归口部门", "项目级别", "立项年份", "公示金额"],
                [[str(idx), a.get("project_name"), a.get("agency"), a.get("level"), a.get("year"), a.get("amount")] for idx, a in enumerate(app_list[:20], start=1)],
                [0.8, 6.4, 4.0, 1.8, 1.8, 2.2],
            )
        if pol_list:
            relevance_summary = core.get("relevance_summary") or {}
            sample_labels = []
            for key, label in (("标题确认去重样本数", "标题确认相关去重样本"), ("正文线索样本数", "正文线索")):
                count = relevance_summary.get(key)
                if count not in (None, "", "-"):
                    sample_labels.append(f"{label} {count} 条")
            if sample_labels:
                _doc_callout(doc, "政策样本核对", "。".join(sample_labels) + "。")
            pol_sorted = sorted(
                pol_list,
                key=lambda p: (
                    0 if str(p.get("ptype") or "") == "申报指南" else (1 if str(p.get("ptype") or "") == "公示公开" else 2),
                    0 if "标题" in str(p.get("relevance") or "") else 1,
                ),
            )
            _doc_table(
                doc,
                ["#", "政策标题", "发布机构", "发布地区", "类型", "相关性", "发布日期"],
                [[str(idx), p.get("title"), p.get("agency"), p.get("region"), p.get("ptype"), p.get("relevance"), p.get("pub_date")] for idx, p in enumerate(pol_sorted[:15], start=1)],
                [0.8, 5.6, 3.0, 1.8, 1.6, 2.0, 2.2],
            )

    # Chapter 6: Actionable Application Roadmap & Compliance Verification Checklist
    _doc_heading(doc, "六、申报落地行动路线图与合规核验清单", "结合在报窗口倒计时、主体资质储备与历史立项记录制定分阶段推进方案")
    first_proj = str((urgency_q[0].get("title") if urgency_q else (tech_list[0].get("name") if tech_list else f"{keyword}重点专项")))
    roadmap_rows = [
        [
            "第 1 阶段（T+7 天）\n窗口冲刺与指南精读",
            f"优先核验开放中窗口（首推「{first_proj}」等 {min(len(urgency_q), 5)} 项），下载主管部门当期正式通知原件与申报书模板",
            "逐条核对申报截止时间、线上填报系统入口及属地推荐名额限制",
            "政府事务 / 研发项目办",
        ],
        [
            "第 2 阶段（T+15 天）\n资质与财务前置核验",
            "复核高新技术企业证书在期状态、核心 I 类发明专利权属与研发费用归集比例，补齐无违法违规信用证明",
            "按申报指南核对研发投入占比、人员结构、信用记录和纳税情况",
            "财务部 / 法务知产部",
        ],
        [
            "第 3 阶段（T+30 天）\n查重避撞与梯队申报",
            f"对照企业已获批 {len(app_list)} 项历史立项记录做内容与财政资金查重，优先切入国家级/省级高能级未覆盖专项",
            "严防同一研发内容重复申报同类财政补贴，明确牵头/联合申报单位分工",
            "研发负责人 / 业务事业部",
        ],
        [
            "第 4 阶段（持续跟踪）\n资质补齐与属地联动",
            f"围绕「{keyword}」政策主力方向持续追踪工信/科技/发改属地指南，按梯度评估未覆盖荣誉平台资质",
            "建立年度申报日历，前置储备科技成果评价、查新报告与示范应用场景案例",
            "战略合作 / 政策专员",
        ],
    ]
    _doc_table(doc, ["推进阶段", "核心动作与重点对象", "关键核验与风控要点", "牵头部门"], roadmap_rows, [3.0, 5.8, 5.4, 2.8])

    checklist = list(model.get("checklist_rows") or [])
    if checklist:
        _doc_table(
            doc,
            ["合规核验项", "核验依据与动作要点", "当前核验状态"],
            [[r.get("item"), r.get("basis"), r.get("status")] for r in checklist],
            [3.6, 9.2, 4.2],
        )

    # Appendix: Caliber & Glossary ONLY (ZERO 数据问题发现以及处理方式)
    cf = _extract_caliber(payload)
    _doc_heading(doc, "口径与边界", "明确本次政策分析的数据范围、参考依据与使用边界")
    _doc_table(
        doc,
        ["口径项", "详细说明"],
        [
            ["数据范围", cf.get("data_scope") or "-"],
            ["参考依据", cf.get("reference_basis") or "-"],
            ["需要注意的点", cf.get("attention_text") or "-"],
        ],
        [3.2, 13.8],
    )
    _doc_heading(doc, "指标口径与专业术语注释", "统一政策分析核心指标与专业术语口径")
    _doc_table(doc, ["专业术语", "口径定义"], [[t, d] for t, d in DOMAIN_GLOSSARY], [4.2, 12.8])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    return output_path


def build_policy_scenario_docx(
    payload: Mapping[str, Any],
    output_path: pathlib.Path,
    *,
    cockpit_html: str = "",
) -> pathlib.Path:
    mode = resolve_scenario_mode(payload)
    if mode not in ("grant_match", "region_policy", "compare"):
        return build_policy_enterprise_docx(payload, output_path, cockpit_html=cockpit_html)

    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    meta = get_scenario_meta(mode)
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"

    if not cockpit_html:
        if mode == "grant_match":
            cockpit_html = render_grant_match_html(payload)
        elif mode == "region_policy":
            cockpit_html = render_region_policy_html(payload)
        else:
            cockpit_html = render_policy_compare_html(payload)

    doc = docx.Document()
    sec0 = doc.sections[0]
    sec0.page_width = Cm(21.0)
    sec0.page_height = Cm(29.7)
    sec0.top_margin = Cm(1.8)
    sec0.bottom_margin = Cm(1.8)
    sec0.left_margin = Cm(2.0)
    sec0.right_margin = Cm(2.0)
    sec0.different_first_page_header_footer = True

    svgs = _extract_chart_svgs(cockpit_html) if cockpit_html else []
    pngs = _rasterize_svgs_batch(svgs)

    if mode == "grant_match":
        m = core.get("grant_match") or {}
        sname = str(m.get("subject_name") or "资金项目匹配")
        _doc_cover(
            doc,
            title=f"{sname} · {meta['docx_prefix']}",
            subtitle="实时在报资金项目倒计时排期 × 企业资质专利门槛实证核验",
            tag=meta["cover_tag"],
            gen_date=gen_date,
            meta_lines=[
                f"核验企业：{m.get('enterprise', '-')} ｜ 目标领域：{m.get('keyword', '-')}",
                f"在报排期核验：{len(m.get('countdown_queue') or [])} 项 ｜ 全量获批立项查重库：{len(m.get('approved_list') or [])} 项",
            ],
        )
        _style_run(sec0.header.paragraphs[0].add_run(f"{sname} · {meta['docx_prefix']}"), size=8.0, color=_MUTED_RGB)
        _doc_heading(doc, "一、核心申报研判与优先行动", "基于实时在报科技项目池、高额资助基准与企业资质双库核验")
        for c in (m.get("executive_highlights") or [])[:4]:
            _doc_callout(doc, f"【{c.get('tag', '研判')}】{c.get('title', '')}", str(c.get("body", "")), str(c.get("tone") or "navy"))
        if pngs:
            _doc_heading(doc, "二、申报机会与历年立项核心图表")
            for i, (ctitle, _) in enumerate(svgs):
                if i in pngs:
                    p_img = doc.add_paragraph()
                    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p_img.add_run().add_picture(io.BytesIO(pngs[i]), width=Cm(15.5))
                    p_cap = doc.add_paragraph()
                    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    _style_run(p_cap.add_run(f"图 {i + 1}：{ctitle}"), size=8.5, color=_MUTED_RGB)
        _doc_heading(doc, "三、高优可申报资金项目倒计时清单（Top 20）", "完整结构化清单详见同目录 data.json；申报前请以属地主管部门最新通知原件为准")
        _doc_table(
            doc,
            ["紧迫度/倒计时", "项目名称与归口", "层级/属地", "截止日期", "适配分级与查重"],
            [[f"{x['urgency_tier']} ({x['days_display']})", f"{x['name']}（{x['agency']}）", f"{x['level']} / {x['region_fit']}", x["end_date"], f"{x['fit_grade']}｜{x['dup_guard']}"] for x in (m.get("countdown_queue") or [])[:20]],
            [2.8, 5.4, 2.8, 2.0, 4.0],
        )
        _doc_heading(doc, "四、企业资质有效期核验")
        _doc_table(
            doc,
            ["资质名称", "级别", "发证/公示机关", "有效期限", "有效状态"],
            [[q["name"], q["level"], q["authority"], f"{q['begin_date']} ~ {q['end_date']}", q["status"]] for q in ((m.get("qual_ledger") or {}).get("rows") or [])[:15]],
            [3.6, 1.6, 4.6, 3.6, 3.6],
        )
        cf = m.get("caliber_formal") or {}
        _doc_heading(doc, "口径与边界")
        _doc_table(doc, ["口径项", "详细说明"], [["数据范围", cf.get("data_scope", "-")], ["参考依据", cf.get("reference_basis", "-")], ["需要注意的点", cf.get("attention_text", "-")]], [3.2, 13.8])
        _doc_heading(doc, "指标口径与专业术语注释")
        _doc_table(doc, ["专业术语", "口径定义"], [[t, d] for t, d in _SCENARIO_GLOSSARY["grant_match"]], [4.2, 12.8])

    elif mode == "region_policy":
        m = core.get("region_policy") or {}
        sname = str(m.get("subject_name") or "区域产业政策")
        type_dist = list(m.get("type_distribution") or [])
        sampled_types = m.get("type_counts_are_sampled")
        type_scope = "样本" if sampled_types else "全量"
        total_display = (m.get("kpis") or {}).get("sample_unique" if sampled_types else "total_upstream")
        gov_split = list(m.get("gov_level_split") or [])
        city_dist = list(m.get("city_distribution") or [])
        agency_dist = list(m.get("agency_distribution") or [])
        pol_details = list(m.get("policy_details") or [])
        tech_all = list(m.get("tech_projects") or [])
        policies_all = list(m.get("policies") or [])
        _doc_cover(
            doc,
            title=f"{sname} · {meta['docx_prefix']}",
            subtitle=f"{m.get('pub_start')} 至 {m.get('pub_end')} {type_scope}类型统计、地市热力与重点政策原文精读",
            tag=meta["cover_tag"],
            gen_date=gen_date,
            meta_lines=[
                f"追踪区域：{m.get('region', '-')} ｜ 产业领域：{m.get('keyword', '-')}",
                f"{type_scope}政策 {int(total_display or 0):,} 条 ｜ 精读全文 {len(pol_details)} 份 ｜ 配套项目 {len(tech_all)} 项",
            ],
        )
        _style_run(sec0.header.paragraphs[0].add_run(f"{sname} · {meta['docx_prefix']}"), size=8.0, color=_MUTED_RGB)

        _doc_heading(
            doc,
            "一、区域政策类型结构、政府层级与地市部门热力分布",
            f"覆盖 {m.get('pub_start')} 至 {m.get('pub_end')} 期间「{m.get('region', '')} · {m.get('keyword', '')}」{type_scope}发文结构",
        )
        sub1 = 1
        if type_dist:
            _doc_sub_heading(doc, f"1.{sub1} 政策{type_scope}类型结构分布")
            sub1 += 1
            _doc_table(
                doc,
                ["政策类型", f"{type_scope}发文数"] + ([] if sampled_types else ["占比（推算）"]),
                [[t.get("ptype"), f"{int(t.get('count') or 0):,} 条"] +
                 ([] if sampled_types else [f"约 {t.get('share_pct', '-')}%"]) for t in type_dist],
                [9.0, 8.0] if sampled_types else [6.6, 5.2, 5.2],
            )
        if gov_split:
            gov_tot = sum(int(g.get("count") or 0) for g in gov_split) or 1
            _doc_sub_heading(doc, f"1.{sub1} 政策发文政府层级结构（样本共 {gov_tot} 条）")
            sub1 += 1
            _doc_table(
                doc,
                ["政府层级", "样本发文数", "占样本比例（推算）"],
                [[g.get("level"), f"{int(g.get('count') or 0)} 条", f"约 {int(g.get('count') or 0) * 100.0 / gov_tot:.1f}%"] for g in gov_split],
                [6.6, 5.2, 5.2],
            )
        if city_dist:
            c_tot = max(1, len(policies_all) or sum(int(c.get("count") or 0) for c in city_dist))
            _doc_sub_heading(doc, f"1.{sub1} 区域地市/省直政策活跃度分布（Top {min(len(city_dist), 12)} / 共 {len(city_dist)} 个区域）")
            sub1 += 1
            _doc_table(
                doc,
                ["#", "地市 / 省直层级", "样本发文数", "占样本比例（推算）"],
                [[str(i), c.get("city"), f"{int(c.get('count') or 0)} 条", f"约 {int(c.get('count') or 0) * 100.0 / c_tot:.1f}%"] for i, c in enumerate(city_dist[:12], start=1)],
                [1.2, 8.2, 3.8, 3.8],
            )
        if agency_dist:
            a_tot = max(1, len(policies_all) or sum(int(a.get("count") or 0) for a in agency_dist))
            _doc_sub_heading(doc, f"1.{sub1} 核心发文主管机构分布（Top {min(len(agency_dist), 12)} / 共 {len(agency_dist)} 个机构）")
            sub1 += 1
            _doc_table(
                doc,
                ["#", "发文主管机构", "样本发文数", "占样本比例（推算）"],
                [[str(i), a.get("agency"), f"{int(a.get('count') or 0)} 条", f"约 {int(a.get('count') or 0) * 100.0 / a_tot:.1f}%"] for i, a in enumerate(agency_dist[:12], start=1)],
                [1.2, 9.2, 3.3, 3.3],
            )
        if pngs:
            _doc_sub_heading(doc, f"1.{sub1} 区域政策趋势与四维可视化图谱（共 {len(pngs)} 图）")
            for i, (ctitle, _) in enumerate(svgs):
                if i in pngs:
                    p_img = doc.add_paragraph()
                    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p_img.add_run().add_picture(io.BytesIO(pngs[i]), width=Cm(15.5))
                    p_cap = doc.add_paragraph()
                    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    _style_run(p_cap.add_run(f"图 {i + 1}：{ctitle}"), size=8.5, color=_MUTED_RGB)

        def _clean_policy_digest_for_docx(raw_d: Any) -> str:
            s = html.unescape(re.sub(r"<[^>]+>", " ", str(raw_d or "")))
            s = re.sub(r"^.{0,80}?[\"']\s*>\s*", "", s)
            s = re.sub(r"^…?\s*[^。\u4e00-\u9fff]{0,60}(?:[\"'>;]|style\s*=)[^。\u4e00-\u9fff]{0,20}", "", s)
            s = re.sub(r"<[a-zA-Z/][^>]{0,80}$", "", s)
            s = re.sub(r"\b(?:style|class|align|font-size|text-align|line-height|display|margin|padding)\s*[:=][^。\u4e00-\u9fff]{0,60}", " ", s, flags=re.I)
            s = re.sub(r"[\u200b\u200c\u200d\ufeff]+", "", s)
            s = re.sub(r"\s+", " ", s).strip(" ；;，,>\"'…")
            if not s or len(re.findall(r"[\u4e00-\u9fff]", s)) < 6:
                return "详见政策原文条款"
            from docx_report_kit import _fit_complete_clauses

            return _fit_complete_clauses(s, max_chars=130, end_period=True)

        _doc_heading(
            doc,
            f"二、重点政策全文精读与资金条款摘录（共 {len(pol_details)} 份）",
            "穿透提取核心扶持政策正文资助条款、申报对象与重点支持方向",
        )
        _doc_table(
            doc,
            ["政策标题", "发文机构/地区", "日期/类型", "正文资金条款与摘要"],
            [[d["title"], f"{d['agency']}（{d['region']}）", f"{d['pub_date']} / {d['ptype']}", f"资金线索：{d['funding_clue']}；摘要：{_clean_policy_digest_for_docx(d.get('digest'))}"] for d in pol_details],
            [4.4, 3.4, 2.4, 6.8],
        )

        # Top 30 active + historical regional tech projects (prioritize active + include historical archive items, deduped)
        active_tp = [t for t in tech_all if "开放" in str(t.get("status") or "") or "申报中" in str(t.get("status") or "")]
        hist_tp = [t for t in tech_all if t not in active_tp]
        ordered_tp = active_tp[:26] + hist_tp[:4]
        if len(ordered_tp) < 30:
            rem = [t for t in tech_all if t not in ordered_tp]
            ordered_tp.extend(rem[: 30 - len(ordered_tp)])
        seen_tp: set[Tuple[str, str]] = set()
        top_tp: List[Mapping[str, Any]] = []
        for t in ordered_tp:
            tk = (str(t.get("name") or "").strip(), str(t.get("agency") or "").strip())
            if tk not in seen_tp:
                seen_tp.add(tk)
                top_tp.append(t)
            if len(top_tp) >= 30:
                break
        _doc_heading(
            doc,
            f"三、区域配套科技立项与扶持项目清单（精选前 {len(top_tp)} / 共 {len(tech_all)} 项）",
            f"涵盖申报开放中项目（共 {len(active_tp)} 项）与历史归档标杆项目（共 {len(hist_tp)} 项），按窗口状态与属地归口排序",
        )
        _doc_table(
            doc,
            ["#", "范围", "项目名称", "归口部门", "资助基准", "状态与窗口期"],
            [[str(i), t.get("scope_tag"), t.get("name"), t.get("agency"), t.get("grant_display"), f"{t.get('status')} ({t.get('window')})"] for i, t in enumerate(top_tp, start=1)],
            [0.8, 2.0, 5.2, 3.0, 2.2, 3.8],
        )

        # Chapter 4: Top 25 Representative Regional Policy Index
        if policies_all:
            pol_ranked = sorted(
                policies_all,
                key=lambda x: (
                    0 if str(x.get("ptype") or "") == "申报指南" else (1 if str(x.get("ptype") or "") == "公示公开" else 2),
                    0 if "最高" in str(x.get("funding_clue") or "") or "万" in str(x.get("funding_clue") or "") else 1,
                    0 if "标题" in str(x.get("relevance") or "") else 1,
                ),
            )
            seen_pol: set[Tuple[str, str]] = set()
            top_pols: List[Mapping[str, Any]] = []
            for p_it in pol_ranked:
                pk = (str(p_it.get("title") or "").strip(), str(p_it.get("pub_date") or "").strip())
                if pk[0] and pk not in seen_pol:
                    seen_pol.add(pk)
                    top_pols.append(p_it)
                if len(top_pols) >= 25:
                    break
            _doc_heading(
                doc,
                f"四、代表性区域产业政策与申报指南索引（前 {len(top_pols)} / 共 {len(policies_all)} 条）",
                "优先遴选含明确资助线索的「申报指南」与标题确认政策，便于政府事务团队精准跟踪",
            )
            _doc_table(
                doc,
                ["#", "政策标题", "发文机构/地市", "类型/日期", "资金与核心支持线索"],
                [[str(i), x.get("title"), f"{x.get('agency')}（{x.get('city') or x.get('region')}）", f"{x.get('ptype')} / {x.get('pub_date')}", str(x.get("funding_clue") or "-")[:54]] for i, x in enumerate(top_pols, start=1)],
                [0.8, 5.4, 3.4, 2.4, 5.0],
            )

        cf = m.get("caliber_formal") or {}
        _doc_heading(doc, "口径与边界")
        _doc_table(doc, ["口径项", "详细说明"], [["数据范围", cf.get("data_scope", "-")], ["参考依据", cf.get("reference_basis", "-")], ["需要注意的点", cf.get("attention_text", "-")]], [3.2, 13.8])
        _doc_heading(doc, "指标口径与专业术语注释")
        _doc_table(doc, ["专业术语", "口径定义"], [[t, d] for t, d in _SCENARIO_GLOSSARY["region_policy"]], [4.2, 12.8])

    else:  # compare
        m = core.get("policy_compare") or {}
        sname = str(m.get("subject_name") or "多企业政策对标")
        peers = list(m.get("peers") or [])
        qual_matrix = list(m.get("qual_matrix") or [])
        agency_cmp = list(m.get("agency_compare") or [])
        approved_all = list(m.get("approved_ledger") or [])
        honors_all = list(m.get("honors_ledger") or [])
        _doc_cover(
            doc,
            title=f"{sname} · {meta['docx_prefix']}",
            subtitle="获批项目、荣誉资质和发明专利比较",
            tag=meta["cover_tag"],
            gen_date=gen_date,
            meta_lines=[
                f"对标主体：{'、'.join(m.get('enterprises') or [])}",
                f"全量获批立项明细：{len(approved_all)} 项 ｜ 资质校验记录：{len(honors_all)} 条",
            ],
        )
        _style_run(sec0.header.paragraphs[0].add_run(f"{sname} · {meta['docx_prefix']}"), size=8.0, color=_MUTED_RGB)

        _doc_heading(
            doc,
            "一、多企业政策承接力核心指标矩阵与可视化",
            "横向比较全量获批立项结构、高阶项目占比、荣誉资质储备与发明专利授权情况",
        )
        _doc_sub_heading(doc, "1.1 多企业核心政策与科创指标横向对照表")
        _doc_table(
            doc,
            ["企业", "全量立项", "国/省/市/区", "高阶占比", "荣誉总数", "高企状态", "发明授权(总量)"],
            [[p["short_name"], f"{p['approved_total']}项", f"{p['national']}/{p['provincial']}/{p['municipal']}/{p['district']}", f"{p['high_tier_pct']}%", f"{p['honor_total']}项", p["hitech_status"], f"{p['invention_lic']:,} ({p['patent_total']:,})"] for p in peers],
            [2.4, 1.8, 2.6, 1.8, 1.8, 2.4, 4.2],
        )
        if pngs:
            _doc_sub_heading(doc, f"1.2 四维横向对标可视化图谱（共 {len(pngs)} 图）")
            for i, (ctitle, _) in enumerate(svgs):
                if i in pngs:
                    p_img = doc.add_paragraph()
                    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p_img.add_run().add_picture(io.BytesIO(pngs[i]), width=Cm(15.5))
                    p_cap = doc.add_paragraph()
                    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    _style_run(p_cap.add_run(f"图 {i + 1}：{ctitle}"), size=8.5, color=_MUTED_RGB)

        _doc_heading(
            doc,
            "二、荣誉资质差距路径与主管归口部门对照",
            f"覆盖 {len(qual_matrix)} 类核心荣誉资质对标矩阵与 {len(agency_cmp)} 个主管归口部门资源分布",
        )
        if qual_matrix:
            _doc_sub_heading(doc, f"2.1 荣誉资质差距矩阵与补齐路径（共 {len(qual_matrix)} 类）")
            _doc_table(doc, ["资质类别", "已持有企业", "未检出企业", "补齐建议"], [[q["qual_type"], q["holders"], q["missing"], q["gap_tip"]] for q in qual_matrix[:20]], [3.4, 3.8, 3.2, 6.6])
        if agency_cmp:
            _doc_sub_heading(doc, f"2.2 获批立项主管归口部门对照（Top {min(len(agency_cmp), 18)} / 共 {len(agency_cmp)} 个部门）")
            _doc_table(
                doc,
                ["#", "主管归口部门", "覆盖主体", "合计立项", "归口属性", "各企立项分布"],
                [[str(i), a.get("agency"), f"{a.get('peer_count', 0)}家", f"{a.get('total', 0)}项", a.get("scope"), a.get("breakdown")] for i, a in enumerate(agency_cmp[:18], start=1)],
                [0.8, 4.8, 1.6, 1.6, 2.4, 5.8],
            )

        def _balanced_pick(items: Sequence[Mapping[str, Any]], key_fn, limit: int) -> List[Mapping[str, Any]]:
            by_ent: Dict[str, List[Mapping[str, Any]]] = {}
            for it in items:
                en = str(it.get("enterprise") or "-")
                by_ent.setdefault(en, []).append(it)
            picked: List[Mapping[str, Any]] = []
            seen_k: set[Tuple[str, ...]] = set()
            # Round-robin across enterprises so smaller peers are fully represented
            queues = list(by_ent.values())
            while len(picked) < limit and any(queues):
                next_q = []
                for q in queues:
                    if not q or len(picked) >= limit:
                        continue
                    item = q.pop(0)
                    kk = key_fn(item)
                    if kk not in seen_k:
                        seen_k.add(kk)
                        picked.append(item)
                    if q:
                        next_q.append(q)
                queues = next_q
            return picked

        top_app = _balanced_pick(
            approved_all,
            lambda a: (str(a.get("enterprise") or ""), str(a.get("project_name") or ""), str(a.get("agency") or ""), str(a.get("year") or "")),
            30,
        )
        if top_app:
            _doc_heading(
                doc,
                f"三、多企业全量获批立项代表台账（精选前 {len(top_app)} / 共 {len(approved_all)} 项）",
                "均衡抽取各对标企业国家级与省级重点立项记录，便于识别竞品政策切入口与查重对标",
            )
            _doc_table(
                doc,
                ["#", "企业", "获批立项名称", "主管归口部门", "项目级别", "年份", "公示金额"],
                [[str(i), a.get("enterprise"), a.get("project_name"), a.get("agency"), a.get("level"), a.get("year"), a.get("amount")] for i, a in enumerate(top_app, start=1)],
                [0.8, 2.0, 5.4, 3.6, 1.6, 1.4, 2.2],
            )

        top_hon = _balanced_pick(
            honors_all,
            lambda h: (str(h.get("enterprise") or ""), str(h.get("name") or ""), str(h.get("authority") or ""), str(h.get("end_date") or "")),
            25,
        )
        if top_hon:
            _doc_heading(
                doc,
                f"四、多企业荣誉资质与有效期核验台账（精选前 {len(top_hon)} / 共 {len(honors_all)} 条）",
                "核查各对标主体国家级/省级核心荣誉平台资质、发证机关与在期有效状态",
            )
            _doc_table(
                doc,
                ["#", "企业", "荣誉/资质名称", "认定级别", "发证/公示机关", "有效期限", "有效状态"],
                [[str(i), h.get("enterprise"), h.get("name"), h.get("level"), h.get("authority"), f"{h.get('begin_date') or '-'} ~ {h.get('end_date') or '-'}", h.get("status")] for i, h in enumerate(top_hon, start=1)],
                [0.8, 2.0, 3.4, 1.6, 4.0, 3.2, 2.0],
            )

        cf = m.get("caliber_formal") or {}
        _doc_heading(doc, "口径与边界")
        _doc_table(doc, ["口径项", "详细说明"], [["数据范围", cf.get("data_scope", "-")], ["参考依据", cf.get("reference_basis", "-")], ["需要注意的点", cf.get("attention_text", "-")]], [3.2, 13.8])
        _doc_heading(doc, "指标口径与专业术语注释")
        _doc_table(doc, ["专业术语", "口径定义"], [[t, d] for t, d in _SCENARIO_GLOSSARY["compare"]], [4.2, 12.8])

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output_path))
    return output_path


# --------------------------------------------------------------------------- #
# 4. Executive IM Brief Markdown Renderer (all 3 scenarios)
# --------------------------------------------------------------------------- #

def render_policy_scenario_brief_md(payload: Mapping[str, Any]) -> str:
    mode = resolve_scenario_mode(payload)
    core = payload.get("core_analysis") or {}
    ds = payload.get("data_source") or {}
    meta = get_scenario_meta(mode)
    gen_date = str(ds.get("generated_at") or "")[:10] or "-"
    metrics = [x for x in (payload.get("metrics") or []) if isinstance(x, Mapping)]

    if mode == "grant_match":
        m = core.get("grant_match") or {}
        sname = str(m.get("subject_name") or "资金项目匹配")
        cf = m.get("caliber_formal") or {}
        hyg = m.get("data_hygiene") or {}
        gloss = _SCENARIO_GLOSSARY["grant_match"]
        extra_lines: List[str] = ["", "## 四、高优在报资金项目倒计时精选（Top 10）", "", "| 紧迫度/倒计时 | 项目名称 | 归口部门 | 层级/属地 | 截止日期 | 适配分级 |", "| --- | --- | --- | --- | --- | --- |"]
        for r in (m.get("countdown_queue") or [])[:10]:
            extra_lines.append(f"| **{r['urgency_tier']}** ({r['days_display']}) | {r['name']} | {r['agency']} | {r['level']} / {r['region_fit']} | `{r['end_date']}` | {r['fit_grade']} |")
        extra_lines.extend(["", f"## 五、高额资助基准参考（≥{m.get('min_grant_wan', '50')}万元 Top 5）", ""])
        for h in (m.get("high_grant_pool") or [])[:5]:
            extra_lines.append(f"- **`{h['grant_display']}`** {h['name']}（{h['agency']} · {h['region']} · {h['progress']}）")
    elif mode == "region_policy":
        m = core.get("region_policy") or {}
        sname = str(m.get("subject_name") or "区域产业政策")
        cf = m.get("caliber_formal") or {}
        hyg = m.get("data_hygiene") or {}
        gloss = _SCENARIO_GLOSSARY["region_policy"]
        sampled = m.get("type_counts_are_sampled")
        type_scope = "样本" if sampled else "全量"
        extra_lines = ["", f"## 四、{type_scope}政策类型结构与重点原文精读", "",
                       f"| 政策类型 | {type_scope}发文数 |" + ("" if sampled else " 占比（推算） |"),
                       "| --- | ---: |" + ("" if sampled else " ---: |")]
        for t in (m.get("type_distribution") or []):
            extra_lines.append(f"| **{t['ptype']}** | `{t['count']:,} 条` |" + ("" if sampled else f" `约 {t['share_pct']}%` |"))
        extra_lines.extend(["", "### 重点政策全文精读摘录", ""])
        for d in (m.get("policy_details") or [])[:6]:
            extra_lines.append(f"- **《{d['title']}》**（{d['agency']} · {d['pub_date']} · {d['ptype']}）：{highlight_conclusion_markdown(d['funding_clue'])}")
    else:
        m = core.get("policy_compare") or {}
        sname = str(m.get("subject_name") or "多企业政策对标")
        cf = m.get("caliber_formal") or {}
        hyg = m.get("data_hygiene") or {}
        gloss = _SCENARIO_GLOSSARY["compare"]
        extra_lines = ["", "## 四、多企业核心指标横向对照", "", "| 企业 | 全量获批立项 | 国家/省级 | 高阶占比 | 荣誉总数 | 高企状态 | 发明授权 / 专利总量 |", "| --- | ---: | --- | ---: | ---: | --- | --- |"]
        for p in (m.get("peers") or []):
            extra_lines.append(f"| **{p['short_name']}** | `{p['approved_total']} 项` | `{p['national']} / {p['provincial']}` | `{p['high_tier_pct']}%` | `{p['honor_total']} 项` | {p['hitech_status']} | `{p['invention_lic']:,} / {p['patent_total']:,}` |")
        extra_lines.extend(["", "### 荣誉资质差距与补齐路径", ""])
        for q in (m.get("qual_matrix") or [])[:8]:
            extra_lines.append(f"- **{q['qual_type']}**：已持有 `{q['holders']}` ｜ 未检出 `{q['missing']}` → {q['gap_tip']}")

    lines: List[str] = [
        f"# {meta['brief_prefix']} · {sname}",
        "",
        "## 一、核心决策研判",
        "",
    ]
    for c in (m.get("executive_highlights") or [])[:4]:
        lines.append(f"- **【{c.get('tag', '研判')}】{c.get('title', '')}**：{highlight_conclusion_markdown(c.get('body', ''))}")
    lines.extend([
        "",
        "## 二、口径与边界",
        "",
        f"- **数据范围**：{highlight_conclusion_markdown(cf.get('data_scope', '-'))}",
        f"- **参考依据**：{sanitize_scope_copy(cf.get('reference_basis', '-'))}",
        f"- **需要注意的点**：{sanitize_scope_copy(cf.get('attention_text', '-'))}",
        "",
        "## 三、核心量化指标一览",
        "",
        "| 指标 | 数值 | 口径说明 |",
        "| --- | --- | --- |",
    ])
    for x in metrics[:12]:
        lines.append(f"| **{x.get('label', '-')}** | `{x.get('value', '-')}` | {sanitize_scope_copy(x.get('hint', '-'))} |")
    lines.extend(extra_lines)
    lines.extend([
        "",
        "## 数据问题发现以及处理方式",
        "",
        f"- **核查总览**：{highlight_conclusion_markdown(hyg.get('summary_text', '-'))}",
    ])
    for fa in (hyg.get("findings_and_actions") or []):
        lines.append(f"- **{fa.get('问题类型', '-')}**：{highlight_conclusion_markdown(fa.get('发现情况', '-'))} → 处理方式：{highlight_conclusion_markdown(fa.get('处理方式', '-'))}")
    lines.extend(["", "## 指标口径与专业术语注释", ""])
    for t, d in gloss:
        lines.append(f"- **{t}**：{d}")
    lines.extend([
        "",
        "---",
        f"注：完整交互式筛选看板、离线图表与可编辑台账请查看同目录 `.html`、`.pdf`、`.xlsx` 与 `.docx` 文件（生成时间：{gen_date}）。",
    ])
    return sanitize_scope_copy("\n".join(lines).rstrip() + "\n")
