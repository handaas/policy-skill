#!/usr/bin/env python3
"""Cross-MCP enterprise qualification & patent threshold probe for policy-skill.

Probes target enterprise via:
  - qualification-mcp-server (`qualification_bigdata_hitech_enterprise_cert`, `qualification_bigdata_honor_qualifications`)
  - patent-mcp-server (`patent_bigdata_patent_stats`)
to objectively align enterprise qualifications/patents against common policy thresholds
(高企 / 专精特新 / 发明专利门槛) without ever guaranteeing subsidy eligibility.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import pathlib
import sys
from typing import Any, Dict, List, Mapping, Optional, Sequence


_SERVER_MAP = {
    "qualification": ("QUALIFICATION", "qualification-mcp-server"),
    "patent": ("PATENT", "patent-mcp-server"),
}


def _find_repo_root() -> Optional[pathlib.Path]:
    env_root = os.environ.get("HANDAAS_MCP_SERVER_ROOT")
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


def _get_connection(domain: str) -> Optional[Dict[str, str]]:
    prefix, server_dir = _SERVER_MAP[domain]
    url = os.environ.get(f"{prefix}_MCP_URL", "").strip()
    tok = os.environ.get(f"{prefix}_MCP_TOKEN", "").strip()
    if url:
        return {"mode": "remote", "url": url, "token": tok}
    repo_root = _find_repo_root()
    if repo_root:
        spath = repo_root / server_dir / "server" / "mcp_server.py"
        if spath.is_file():
            return {"mode": "local", "server_path": str(spath)}
    return None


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


class _SiblingClient:
    """Scoped cross-MCP client for qualification + patent servers."""

    def __init__(self, domains: Sequence[str]) -> None:
        self._domains = list(domains)
        self._sessions: Dict[str, Any] = {}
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
                wrapper = str(pathlib.Path(__file__).resolve().parents[2] / "assets" / "mcp_server_wrapper.py")
                params = StdioServerParameters(command=_sys_exec(), args=[wrapper, str(spath)], env=None, cwd=cwd)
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
        sess = await self.ensure(domain)
        if sess is None:
            return {"_error": f"{domain} MCP 不可用"}
        if self._tools.get(domain) and tool not in self._tools[domain]:
            return {"_error": f"{domain}:{tool} 未注册"}
        try:
            res = await asyncio.wait_for(sess.call_tool(tool, args), timeout=timeout)
            return _extract_result(res)
        except Exception as exc:
            return {"_error": f"[{domain}:{tool}] {exc}"}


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
    return {"total": total, "invention_lic": inv_lic, "invention_app": inv_app, "utility": util, "design": des}


async def _probe_async(enterprise: str) -> Dict[str, Any]:
    errors: List[str] = []
    hitech_certs: List[Dict[str, str]] = []
    honors: List[Dict[str, str]] = []
    patent_stats: Dict[str, Optional[int]] = {"total": None, "invention_lic": None, "invention_app": None, "utility": None, "design": None}

    async with _SiblingClient(["qualification", "patent"]) as cli:
        ht_res, hn_res, pt_res = await asyncio.gather(
            cli.call("qualification", "qualification_bigdata_hitech_enterprise_cert", {"matchKeyword": enterprise, "keywordType": "name", "pageIndex": 1, "pageSize": 10}),
            cli.call("qualification", "qualification_bigdata_honor_qualifications", {"matchKeyword": enterprise, "keywordType": "name"}),
            cli.call("patent", "patent_bigdata_patent_stats", {"matchKeyword": enterprise, "keywordType": "name"}),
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

        if _is_err(hn_res):
            errors.append(f"荣誉资质探测失败: {hn_res.get('_error')}")
        else:
            for item in _first_list(hn_res)[:20]:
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
                valid_until = _text(
                    item.get("eaqEndDate")
                    or item.get("endDate")
                    or item.get("expireDate")
                    or item.get("validPeriod")
                    or item.get("eaqBeginDate")
                    or item.get("eaqPublishDate"),
                    limit=20,
                ) or "-"
                honors.append({
                    "name": h_name,
                    "level": _text(item.get("eaqRecognitionLevel") or item.get("level") or item.get("honorLevel") or item.get("grade")) or "-",
                    "authority": _text(item.get("eaqAuthority") or item.get("authority") or item.get("department") or item.get("issueUnit")) or "-",
                    "valid_until": valid_until,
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
        "patent_stats": patent_stats,
        "errors": errors[:6],
    }


def probe_enterprise_thresholds(enterprise: str) -> Dict[str, Any]:
    """Synchronously cross-probe enterprise qualification & patent stats for policy threshold matching."""
    if not enterprise or enterprise in ("-", "未指定企业"):
        return {"enterprise": "", "probed": False, "hitech_certs": [], "honors": [], "patent_stats": {}, "errors": []}
    try:
        return asyncio.run(_probe_async(enterprise))
    except Exception as exc:
        return {
            "enterprise": enterprise,
            "probed": False,
            "hitech_certs": [],
            "honors": [],
            "patent_stats": {},
            "errors": [f"跨MCP资质专利门槛探测异常: {exc}"],
        }
