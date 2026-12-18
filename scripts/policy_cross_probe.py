#!/usr/bin/env python3
"""Cross-MCP enterprise qualification & patent threshold probe for policy-skill.

Probes target enterprise via:
  - policy-mcp-server (`policy_bigdata_hitech_enterprise_cert`, `policy_bigdata_honor_qualifications`)
  - policy-mcp-server (`policy_bigdata_patent_stats`)
to objectively align enterprise qualifications/patents against common policy thresholds
(高企 / 专精特新 / 发明专利门槛) without ever guaranteeing subsidy eligibility.
"""
from __future__ import annotations

import asyncio
import contextlib
from common import record_tool_attempt
import json
import os
import threading
import time
import pathlib
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence

from mcp_server_wrapper import local_stdio_env


# 单 MCP 闭环配置：生产环境严格仅连接当前 Skill 专属 MCP 服务（policy-mcp-server）；
# 仅在研发测试阶段显式设置 HANDAAS_ALLOW_EXPERIMENTAL_CROSS_MCP=1 时才允许跨源实验探查。
OWN_ENV_PREFIX = 'POLICY'
OWN_SERVER_DIR = 'policy-mcp-server'
SINGLE_MCP_ONLY = True
OWN_ALLOWED_TOOLS = frozenset(['policy_bigdata_approved_project_list', 'policy_bigdata_approved_project_stats', 'policy_bigdata_fuzzy_search', 'policy_bigdata_hitech_enterprise_cert', 'policy_bigdata_honor_qualifications', 'policy_bigdata_patent_stats', 'policy_bigdata_policy_info', 'policy_bigdata_policy_search', 'policy_bigdata_tech_project_search'])
PRUNED_TOOLS = frozenset([])


def _allow_experimental_cross_mcp() -> bool:
    return os.environ.get("HANDAAS_ALLOW_EXPERIMENTAL_CROSS_MCP", "").strip().lower() in ("1", "true", "yes")


def _is_placeholder(value: str) -> bool:
    t = (value or "").strip().lower()
    return not t or "your_" in t or "example" in t or t in {"todo", "xxx"}


def _find_repo_root() -> Optional[pathlib.Path]:
    env_root = os.environ.get("HANDAAS_MCP_SERVER_ROOT", "").strip()
    if env_root:
        p = pathlib.Path(env_root).expanduser()
        if p.exists():
            return p
    here = pathlib.Path(__file__).resolve()
    for parent in here.parents:
        cand = parent / "handaas-mcp-server"
        if cand.is_dir():
            return cand
    return None


def _get_own_connection() -> Optional[Dict[str, str]]:
    url = os.environ.get(f"{OWN_ENV_PREFIX}_MCP_URL", "").strip() or os.environ.get("HANDAAS_MCP_URL", "").strip()
    if url and not _is_placeholder(url):
        tok = os.environ.get(f"{OWN_ENV_PREFIX}_MCP_TOKEN", "").strip()
        return {"mode": "remote", "url": url, "token": tok}
    repo_root = _find_repo_root()
    if repo_root:
        spath = repo_root / OWN_SERVER_DIR / "server" / "mcp_server.py"
        if spath.is_file():
            return {"mode": "local", "server_path": str(spath)}
    return None


def _get_experimental_connection(domain: str) -> Optional[Dict[str, str]]:
    if not _allow_experimental_cross_mcp():
        return None
    raw_map = os.environ.get("HANDAAS_EXPERIMENTAL_CROSS_SERVERS", "").strip()
    if not raw_map:
        return None
    try:
        mapping = json.loads(raw_map)
    except Exception:
        return None
    cfg = mapping.get(domain) if isinstance(mapping, dict) else None
    if isinstance(cfg, dict):
        url = str(cfg.get("url") or "").strip()
        if url and not _is_placeholder(url):
            return {"mode": "remote", "url": url, "token": str(cfg.get("token") or "").strip()}
        sdir = str(cfg.get("server_dir") or "").strip()
        repo_root = _find_repo_root()
        if sdir and repo_root:
            spath = repo_root / sdir / "server" / "mcp_server.py"
            if spath.is_file():
                return {"mode": "local", "server_path": str(spath)}
    return None


def _get_connection(domain: str = "own") -> Optional[Dict[str, str]]:
    if domain in ("", "own", OWN_SERVER_DIR):
        return _get_own_connection()
    return _get_experimental_connection(domain)


def _resolve_wrapper_path() -> pathlib.Path:
    return pathlib.Path(__file__).resolve().parent / "mcp_server_wrapper.py"

def _sys_exec() -> str:
    py = os.environ.get("HANDAAS_MCP_PYTHON", "").strip()
    if py:
        return py
    repo_root = _find_repo_root()
    if repo_root:
        venv_py = repo_root / "mcp_env" / "bin" / "python"
        if venv_py.is_file():
            return str(venv_py)
    return sys.executable or "python3"


def _plain(obj: Any) -> Any:
    if hasattr(obj, "model_dump"):
        return _plain(obj.model_dump())
    if isinstance(obj, dict):
        return {k: _plain(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_plain(v) for v in obj]
    return obj


def _extract_result(res: Any) -> Any:
    raw = _plain(res)
    if isinstance(raw, dict):
        sc = raw.get("structuredContent")
        if sc is not None:
            return sc
        for blk in raw.get("content") or []:
            if isinstance(blk, dict) and isinstance(blk.get("text"), str):
                txt = blk["text"].strip()
                try:
                    return json.loads(txt)
                except Exception:
                    return {"text": txt}
    return raw


def _as_result(raw: Any) -> Any:
    if isinstance(raw, dict) and isinstance(raw.get("result"), (dict, list)):
        return raw["result"]
    return raw


def _is_err(res: Any) -> bool:
    return isinstance(res, dict) and "_error" in res


def _text(v: Any, limit: int = 0) -> str:
    if v in (None, "", [], {}):
        return ""
    s = " ".join(str(v).split())
    return s[:limit] if limit and len(s) > limit else s


def _int_val(v: Any) -> Optional[int]:
    if v in (None, "", "-", "—", []) or isinstance(v, bool):
        return None
    try:
        return int(float(str(v).replace(",", "").strip()))
    except (ValueError, TypeError):
        return None


def _first_list(raw: Any) -> List[Dict[str, Any]]:
    obj = _as_result(raw)
    if isinstance(obj, list):
        return [x for x in obj if isinstance(x, dict)]
    if isinstance(obj, Mapping):
        for k in ("resultList", "items", "list", "rows", "records", "data"):
            v = obj.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    return []


DEFAULT_PRODUCT_QPS = 5.0

_TOOL_PRODUCT_IDS: Dict[str, tuple[str, ...]] = {
    "policy_bigdata_patent_stats": ("66d5b7df537c3f61d646c230",),
    "policy_bigdata_hitech_enterprise_cert": ("669f8ec259dda752d9799950",),
    "policy_bigdata_honor_qualifications": ("66b71b498dd25dbfbe8b0a9f",),
}


def _resolve_product_qps(default: float = DEFAULT_PRODUCT_QPS) -> float:
    raw = os.environ.get("HANDAAS_PRODUCT_QPS")
    if raw is None or not str(raw).strip():
        return default
    try:
        val = float(str(raw).strip())
    except ValueError:
        return default
    if val != val or val == float("inf") or val == float("-inf"):
        return default
    return val


def _product_keys_for_tool(tool: str) -> tuple[str, ...]:
    return _TOOL_PRODUCT_IDS.get(tool) or (tool,)


class _AsyncProductRateLimiter:
    """相同 product_id 的异步频率限制器（默认 5 QPS，不同商品互不阻塞）。"""

    def __init__(self, qps: Optional[float] = None) -> None:
        self._fixed_qps = qps
        self._lock = threading.Lock()
        self._next_allowed: Dict[str, float] = {}

    def _qps(self) -> float:
        return _resolve_product_qps() if self._fixed_qps is None else self._fixed_qps

    def _reserve_wait(self, product_ids: Sequence[str]) -> float:
        qps = self._qps()
        keys = tuple(dict.fromkeys(pid for pid in product_ids if pid))
        if qps <= 0 or not keys:
            return 0.0
        interval = 1.0 / qps
        with self._lock:
            now = time.monotonic()
            if len(self._next_allowed) > 1024:
                self._next_allowed = {k: v for k, v in self._next_allowed.items() if v > now}
            scheduled = max([now, *(self._next_allowed.get(k, now) for k in keys)])
            next_slot = scheduled + interval
            for k in keys:
                self._next_allowed[k] = next_slot
            return max(0.0, scheduled - now)

    async def acquire(self, *product_ids: str) -> float:
        wait = self._reserve_wait(product_ids)
        if wait > 0:
            await asyncio.sleep(wait)
        return wait

    def reset(self, product_id: Optional[str] = None) -> None:
        with self._lock:
            if product_id is None:
                self._next_allowed.clear()
            else:
                self._next_allowed.pop(product_id, None)


_PRODUCT_RATE_LIMITER = _AsyncProductRateLimiter()


class _SiblingClient:
    """Scoped cross-MCP client for qualification + patent servers."""

    def __init__(self, domains: Sequence[str]) -> None:
        self._domains = list(domains)
        self._sessions: Dict[str, Any] = {}
        self._domain_locks: Dict[str, asyncio.Lock] = {}
        self._tools: Dict[str, set[str]] = {}
        self._stack = contextlib.AsyncExitStack()

    async def __aenter__(self) -> "_SiblingClient":
        await self._stack.__aenter__()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        try:
            await self._stack.__aexit__(*exc)
        except BaseException:
            pass
        self._sessions.clear()

    async def ensure(self, domain: str) -> Optional[Any]:
        if domain in self._sessions:
            return self._sessions[domain]
        lock = self._domain_locks.setdefault(domain, asyncio.Lock())
        async with lock:
            return await self._ensure_locked(domain)

    async def _ensure_locked(self, domain: str) -> Optional[Any]:
        if domain in self._sessions:
            return self._sessions[domain]
        conn = _get_connection(domain)
        if not conn:
            return None
        try:
            from mcp import ClientSession, StdioServerParameters
            if conn["mode"] == "remote":
                import httpx
                from mcp.client.streamable_http import streamable_http_client

                headers: Dict[str, str] = {}
                tok = conn.get("token", "")
                if tok and "token=" not in conn["url"]:
                    headers["Authorization"] = f"Bearer {tok}"
                hc = await self._stack.enter_async_context(
                    httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(60, read=120), follow_redirects=True)
                )
                streams = await self._stack.enter_async_context(streamable_http_client(url=conn["url"], http_client=hc))
                r, w, *_ = streams
            else:
                from mcp.client.stdio import stdio_client

                spath = pathlib.Path(conn["server_path"])
                cwd = str(spath.resolve().parents[1])
                wp = _resolve_wrapper_path()
                wrapper_args = [str(wp), str(spath)]
                params = StdioServerParameters(command=_sys_exec(), args=wrapper_args, env=local_stdio_env(), cwd=cwd)
                streams = await self._stack.enter_async_context(stdio_client(params))
                r, w, *_ = streams
            session = await self._stack.enter_async_context(ClientSession(r, w))
            await session.initialize()
            tlist = _plain(await session.list_tools())
            self._tools[domain] = {str(t.get("name")) for t in (tlist.get("tools") or []) if isinstance(t, dict) and t.get("name")}
            self._sessions[domain] = session
            return session
        except Exception:
            return None

    async def call(self, domain: str, tool: str, args: Dict[str, Any], *, timeout: int = 45) -> Any:
        if tool in PRUNED_TOOLS:
            return {"_pruned": True, "_error": f"已剔除低价值冗余工具: {tool}"}
        if tool in OWN_ALLOWED_TOOLS:
            target_domain = "own"
        elif _allow_experimental_cross_mcp():
            target_domain = domain
        else:
            return {"_error": f"单MCP闭环模式已禁止运行时跨源调用: {tool}"}
        sess = await self.ensure(target_domain)
        if sess is None:
            return {"_error": f"{OWN_SERVER_DIR} MCP 不可用"}
        if self._tools.get(target_domain) and tool not in self._tools[target_domain]:
            return {"_error": f"{OWN_SERVER_DIR}:{tool} 未注册"}
        try:
            await _PRODUCT_RATE_LIMITER.acquire(*_product_keys_for_tool(tool))
            record_tool_attempt()
            res = await asyncio.wait_for(sess.call_tool(tool, args), timeout=timeout)
            return _extract_result(res)
        except Exception as exc:
            return {"_error": f"[{OWN_SERVER_DIR}:{tool}] {exc}"}


def _extract_patent_numbers(pat_raw: Any) -> Dict[str, Optional[int]]:
    obj = _as_result(pat_raw)
    if not isinstance(obj, Mapping):
        return {"total": None, "invention_lic": None, "invention_app": None, "utility": None, "design": None}

    type_dict = obj.get("patentTypeStat") if isinstance(obj.get("patentTypeStat"), Mapping) else {}

    def _pick(*keys: str) -> Optional[int]:
        for src in (obj, type_dict):
            for k in keys:
                if k in src and src[k] not in (None, ""):
                    iv = _int_val(src[k])
                    if iv is not None:
                        return iv
        return None

    total = _pick("total", "patentTotal", "totalCount", "patentCount")
    inv_lic = _pick("inventionLicPatentCount", "inventionAuthorizeCount", "inventionLicensedCount", "inventionGrantCount")
    inv_app = _pick("inventionAppPatentCount", "inventionApplyCount", "inventionPublishCount")
    util = _pick("utilityModelPatentCount", "utilityCount", "utilityModelCount")
    des = _pick("appearanceDesignPatentCount", "designCount", "appearanceCount")

    # Also check type distribution lists if top-level/dict keys absent
    for lk in ("patentTypeStat", "typeStat", "patentTypeList", "typeDistribution"):
        arr = obj.get(lk)
        if isinstance(arr, list):
            for it in arr:
                if not isinstance(it, Mapping):
                    continue
                nm = _text(it.get("type") or it.get("name") or it.get("patentType"))
                cnt = _int_val(it.get("count") or it.get("value") or it.get("num"))
                if cnt is None:
                    continue
                if "发明授权" in nm and inv_lic is None:
                    inv_lic = cnt
                elif "发明" in nm and inv_app is None:
                    inv_app = cnt
                elif "实用" in nm and util is None:
                    util = cnt
                elif "外观" in nm and des is None:
                    des = cnt
    if total is None and any(x is not None for x in (inv_lic, inv_app, util, des)):
        total = sum(x or 0 for x in (inv_lic, inv_app, util, des))
    return {
        "total": total,
        "invention_lic": inv_lic,
        "invention_app": inv_app,
        "utility": util,
        "design": des,
        "annual_trend": obj.get("patentTypeAppTimeStat") if isinstance(obj.get("patentTypeAppTimeStat"), list) else [],
        "legal_stat": obj.get("patentDivAppLegalStat") if isinstance(obj.get("patentDivAppLegalStat"), list) else [],
    }


def _classify_qual_validity(begin_date: str, end_date: str, *, as_of: Optional[Any] = None) -> str:
    import datetime as _dt
    import re as _re
    ref = as_of or _dt.date.today()
    if end_date and end_date != "-":
        m = _re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", end_date)
        if m:
            try:
                ed = _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                days = (ed - ref).days
                if days < 0:
                    return f"已到期({abs(days)}天前)"
                if days <= 90:
                    return f"即将到期(剩{days}天)"
                return "在期有效"
            except ValueError:
                pass
    if begin_date and begin_date != "-":
        return "长期/未披露截止日"
    return "有效期未披露"


async def _probe_async(enterprise: str) -> Dict[str, Any]:
    errors: List[str] = []
    hitech_certs: List[Dict[str, str]] = []
    honors: List[Dict[str, str]] = []
    patent_stats: Dict[str, Optional[int]] = {"total": None, "invention_lic": None, "invention_app": None, "utility": None, "design": None}

    async with _SiblingClient(["own"]) as cli:
        ht_res, hn_res, pt_res = await asyncio.gather(
            cli.call("qualification", "policy_bigdata_hitech_enterprise_cert", {"matchKeyword": enterprise, "keywordType": "name", "pageIndex": 1, "pageSize": 10}),
            cli.call("qualification", "policy_bigdata_honor_qualifications", {"matchKeyword": enterprise, "keywordType": "name"}),
            cli.call("patent", "policy_bigdata_patent_stats", {"matchKeyword": enterprise, "keywordType": "name"}),
        )
        if _is_err(ht_res):
            errors.append(f"高企证书探测失败: {ht_res.get('_error')}")
        else:
            for item in _first_list(ht_res)[:10]:
                hitech_certs.append({
                    "cert_no": _text(item.get("certId") or item.get("certificateNo") or item.get("certNo") or item.get("code")) or "-",
                    "cert_type": _text(item.get("certType") or item.get("qualificationType")) or "高新技术企业认证",
                    "issue_date": _text(item.get("certPublishTime") or item.get("issueDate") or item.get("pubDate") or item.get("startDate"), limit=10) or "-",
                    "expire_date": _text(item.get("certExpireTime") or item.get("expireDate") or item.get("endDate") or item.get("validDate"), limit=10) or "-",
                    "authority": _text(item.get("certAuthority") or item.get("authority") or item.get("department") or item.get("issueUnit")) or "-",
                    "status": _text(item.get("certStatus") or item.get("status")) or "-",
                })

        honor_total: Optional[int] = None
        if _is_err(hn_res):
            errors.append(f"荣誉资质探测失败: {hn_res.get('_error')}")
        else:
            hn_obj = _as_result(hn_res)
            if isinstance(hn_obj, Mapping) and hn_obj.get("total") is not None:
                honor_total = _int_val(hn_obj.get("total"))
            for item in _first_list(hn_res)[:30]:
                h_name = _text(
                    item.get("eaqType")
                    or item.get("eaqTitle")
                    or item.get("honorName")
                    or item.get("name")
                    or item.get("qualificationName")
                    or item.get("title")
                )
                if not h_name:
                    continue
                begin_date = _text(item.get("eaqBeginDate") or item.get("startDate") or item.get("eaqPublishDate"), limit=10) or "-"
                end_date = _text(item.get("eaqEndDate") or item.get("endDate") or item.get("expireDate"), limit=10) or "-"
                valid_until = end_date if end_date != "-" else (_text(item.get("validPeriod") or begin_date, limit=20) or "-")
                honors.append({
                    "name": h_name,
                    "title": _text(item.get("eaqTitle") or item.get("title") or h_name),
                    "level": _text(item.get("eaqRecognitionLevel") or item.get("level") or item.get("honorLevel") or item.get("grade")) or "-",
                    "authority": _text(item.get("eaqAuthority") or item.get("authority") or item.get("department") or item.get("issueUnit")) or "-",
                    "begin_date": begin_date,
                    "end_date": end_date,
                    "valid_until": valid_until,
                    "validity_status": _classify_qual_validity(begin_date, end_date),
                })

        if _is_err(pt_res):
            errors.append(f"专利统计探测失败: {pt_res.get('_error')}")
        else:
            patent_stats = _extract_patent_numbers(pt_res)

    return {
        "enterprise": enterprise,
        "probed": True,
        "hitech_certs": hitech_certs,
        "honors": honors,
        "honor_total": honor_total if honor_total is not None else len(honors),
        "patent_stats": patent_stats,
        "errors": errors[:6],
    }


def probe_enterprise_thresholds(enterprise: str) -> Dict[str, Any]:
    """Synchronously probe enterprise qualification & patent stats for policy threshold matching."""
    if not enterprise or enterprise in ("-", "未指定企业"):
        return {"enterprise": "", "probed": False, "hitech_certs": [], "honors": [], "honor_total": 0, "patent_stats": {}, "errors": []}
    try:
        return asyncio.run(_probe_async(enterprise))
    except Exception as exc:
        return {
            "enterprise": enterprise,
            "probed": False,
            "hitech_certs": [],
            "honors": [],
            "honor_total": 0,
            "patent_stats": {},
            "errors": [f"企业资质与专利门槛核查异常: {exc}"],
        }
