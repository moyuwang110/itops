"""Zabbix JSON-RPC 客户端（兼容 6.0 / 7.0 / 8.0）。

认证方式随版本变化：
- 6.0：token/session 放在请求体 ``auth`` 字段
- 6.4+：同时支持 ``Authorization: Bearer <token>`` 头
- 7.0+：**移除** ``auth`` 字段，传了会报 ``unexpected parameter "auth"``

因此默认走 Bearer 头；若对端是 6.0 这类老版本（Bearer 不被识别），
收到鉴权错误后自动降级为请求体 ``auth`` 方式重试一次。
"""
from __future__ import annotations

import itertools
import logging
from typing import Any

import httpx

from app.core.config import settings
from app.core.exceptions import IntegrationError

logger = logging.getLogger(__name__)

# Zabbix 主机 Agent 可用性：0 未知 / 1 可用 / 2 不可用
_AVAILABLE_LABEL = {"0": "未知", "1": "可用", "2": "不可用"}

# 共享 httpx 客户端池：按 verify_ssl 分组复用，避免每次 RPC 重新建连/TLS 握手。
# httpx 不支持 per-request verify，因此按配置分组维护客户端。
_shared_clients: dict[bool, httpx.AsyncClient] = {}

# 版本缓存：{base_url: version}。客户端每次请求都会新建实例，
# 用模块级缓存避免每次都探测 apiinfo.version。
_VERSION_CACHE: dict[str, str] = {}


def _major_version(version: str) -> int:
    try:
        return int(str(version).split(".")[0])
    except (ValueError, IndexError):
        return 0


def _get_http_client(verify_ssl: bool) -> httpx.AsyncClient:
    client = _shared_clients.get(verify_ssl)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(verify=verify_ssl)
        _shared_clients[verify_ssl] = client
    return client


async def close_shared_clients() -> None:
    """关闭所有共享 httpx 客户端（应用停止时调用）。"""
    for client in _shared_clients.values():
        if not client.is_closed:
            await client.aclose()
    _shared_clients.clear()


class ZabbixClient:
    def __init__(self, conf: dict[str, Any]) -> None:
        url = (conf.get("url") or "").rstrip("/")
        if not url:
            raise IntegrationError("zabbix", "Zabbix URL 未配置")
        self.base_url = url
        if not self.base_url.endswith("api_jsonrpc.php"):
            self.base_url = f"{self.base_url}/api_jsonrpc.php"
        self.username = conf.get("username", "")
        self.password = conf.get("password", "")
        self.api_token = conf.get("api_token", "")
        self.verify_ssl = bool(conf.get("verify_ssl", True))
        self._token: str | None = (self.api_token or "").strip() or None
        # False = 用 Authorization: Bearer 头（7.0+）；True = 用请求体 auth（6.0）
        self._auth_in_body = False
        self._mode_detected = False
        self._ids = itertools.count(1)

    # ---------- 底层 ----------

    async def _rpc(self, method: str, params: dict[str, Any] | None = None,
                   auth: str | None = None, retry_login: bool = True) -> Any:
        payload = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params or {},
            "id": next(self._ids),
        }
        headers = {"Content-Type": "application/json-rpc"}
        if auth:
            if self._auth_in_body:
                payload["auth"] = auth
            else:
                headers["Authorization"] = f"Bearer {auth}"
        http = _get_http_client(self.verify_ssl)
        try:
            resp = await http.post(
                self.base_url, json=payload, headers=headers,
                timeout=settings.http_timeout,
            )
        except httpx.HTTPError as exc:
            raise IntegrationError("zabbix", f"请求 Zabbix 失败: {exc}") from exc

        if resp.status_code != 200:
            raise IntegrationError(
                "zabbix",
                f"Zabbix HTTP {resp.status_code}",
                detail=resp.text[:500],
            )
        try:
            data = resp.json()
        except ValueError as exc:
            raise IntegrationError("zabbix", "Zabbix 返回非 JSON 内容",
                                   detail=resp.text[:500]) from exc
        if "error" in data:
            err = data["error"]
            msg = f"{err.get('message', '')}: {err.get('data', '')}"
            lowered = msg.lower()
            # 安全网：对端拒绝请求体 auth（7.0+）时切回 Bearer 头重试一次
            if (auth and self._auth_in_body
                    and "unexpected parameter" in lowered and "auth" in lowered):
                self._auth_in_body = False
                return await self._rpc(method, params, auth=auth,
                                       retry_login=retry_login)
            # token 过期时尝试重新登录一次（账号密码模式）
            if (retry_login and not self.api_token and auth
                    and ("re-login" in msg or "session" in lowered
                         or "not authorized" in lowered
                         or "not authorised" in lowered)):
                self._token = None
                return await self._rpc(method, params, auth=await self._login(),
                                       retry_login=False)
            raise IntegrationError("zabbix", f"Zabbix API 错误: {msg}")
        return data.get("result")

    async def _api_version(self) -> str:
        """查询 Zabbix 版本（无需认证），结果按 base_url 缓存。"""
        cached = _VERSION_CACHE.get(self.base_url)
        if cached:
            return cached
        result = await self._rpc("apiinfo.version", {})
        version = str(result or "")
        if version:
            _VERSION_CACHE[self.base_url] = version
        return version

    async def call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        """通用 API 调用入口（供巡检报告等只读场景使用）。"""
        return await self._call(method, params)

    async def api_version(self) -> str:
        """对外暴露版本查询。"""
        return await self._api_version()

    async def _detect_auth_mode(self) -> None:
        """按版本选择认证方式：7.0+ 只能用 Bearer 头，6.x 用请求体 auth。"""
        self._mode_detected = True
        try:
            version = await self._api_version()
        except IntegrationError:
            return
        major = _major_version(version)
        # 版本探测失败时按新版处理（Bearer 头更通用）
        self._auth_in_body = 0 < major < 7

    async def _login(self) -> str:
        if not self._mode_detected:
            await self._detect_auth_mode()
        if self._token:
            return self._token
        if self.api_token:
            self._token = self.api_token.strip()
            return self._token
        if not (self.username and self.password):
            raise IntegrationError("zabbix", "需配置 API Token 或用户名/密码")
        result = await self._rpc(
            "user.login",
            {"username": self.username, "password": self.password},
        )
        if not isinstance(result, str) or not result:
            raise IntegrationError("zabbix", "Zabbix 登录失败：未返回 token")
        self._token = result
        return result

    async def _call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        return await self._rpc(method, params, auth=await self._login())

    # ---------- 连通性 ----------

    async def test_connection(self) -> tuple[bool, str]:
        try:
            hosts = await self.search_hosts(limit=1)
            version = _VERSION_CACHE.get(self.base_url, "")
            prefix = f"Zabbix {version}，" if version else ""
            return True, f"连接成功，{prefix}可访问主机 {len(hosts)} 台（采样正常）"
        except IntegrationError as exc:
            return False, exc.message

    # ---------- 业务查询 ----------

    async def search_hosts(self, keyword: str = "", limit: int = 100) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "output": ["hostid", "host", "name", "status"],
            "selectInterfaces": ["ip", "dns", "useip"],
            "limit": limit,
        }
        if keyword:
            params["search"] = {"host": keyword, "name": keyword}
            params["searchByAny"] = True
        rows = await self._call("host.get", params)
        return [self._norm_host(r) for r in (rows or [])]

    @staticmethod
    def _norm_host(row: dict[str, Any]) -> dict[str, Any]:
        interfaces = row.get("interfaces") or []
        ip = ""
        if interfaces:
            itf = interfaces[0]
            ip = itf.get("ip") if itf.get("useip") == "1" else itf.get("dns")
        return {
            "host_id": row.get("hostid"),
            "host": row.get("host"),
            "name": row.get("name"),
            "ip": ip or "",
            "monitored": str(row.get("status")) == "0",
        }

    async def get_hosts_ip_map(self, host_ids: list[str]) -> dict[str, str]:
        """批量查询主机接口 IP，返回 {host_id: ip}。"""
        if not host_ids:
            return {}
        rows = await self._call("host.get", {
            "hostids": list(host_ids),
            "output": ["hostid"],
            "selectInterfaces": ["ip", "dns", "useip"],
        })
        result: dict[str, str] = {}
        for r in rows or []:
            hid = str(r.get("hostid") or "")
            interfaces = r.get("interfaces") or []
            ip = ""
            if interfaces:
                itf = interfaces[0]
                ip = itf.get("ip") if itf.get("useip") == "1" else itf.get("dns")
            result[hid] = ip or ""
        return result

    # ---------- 主机概览与资源使用率 ----------

    async def list_hosts_overview(self, keyword: str = "", limit: int = 500) -> list[dict[str, Any]]:
        """主机清单：主机名、接口 IP、主机组、Agent 可用性、监控状态。"""
        params: dict[str, Any] = {
            "output": ["hostid", "host", "name", "status", "available",
                       "active_available", "error", "description"],
            "selectInterfaces": ["ip", "dns", "useip", "type", "port", "available", "error"],
            "selectHostGroups": ["groupid", "name"],
            "selectInventory": ["os", "os_full", "location", "serialno_a",
                                "model", "vendor", "contact"],
            "sortfield": "host",
            "limit": limit,
        }
        if keyword:
            params["search"] = {"host": keyword, "name": keyword}
            params["searchByAny"] = True
        rows = await self._call("host.get", params)
        out: list[dict[str, Any]] = []
        for row in rows or []:
            base = self._norm_host(row)
            groups = [g.get("name") or "" for g in (row.get("hostgroups") or [])]
            available = self._host_available(row)
            inv = row.get("inventory") or {}
            out.append({
                **base,
                "status": str(row.get("status", "0")),
                "enabled": str(row.get("status")) == "0",
                "available": available,
                "available_label": _AVAILABLE_LABEL.get(available, "未知"),
                "active_available": str(row.get("active_available", "0")),
                "error": self._host_error(row),
                "description": row.get("description") or "",
                "hostgroups": [g for g in groups if g],
                "os": self._host_os(inv),
                "location": inv.get("location") or "",
                "serial_no": inv.get("serialno_a") or "",
                "model": inv.get("model") or "",
                "vendor": inv.get("vendor") or "",
                "contact": inv.get("contact") or "",
            })
        return out

    @staticmethod
    def _host_os(inv: dict[str, Any]) -> str:
        """主机操作系统：优先清单里的 os_full，其次 os。"""
        for key in ("os_full", "os"):
            value = (inv.get(key) or "").strip()
            if value:
                return value
        return ""

    @staticmethod
    def _host_available(row: dict[str, Any]) -> str:
        """可用性取值：6.x 用 host.available，7.0+ 该字段移除，改读接口级 available。"""
        raw = row.get("available")
        if raw not in (None, ""):
            return str(raw)
        interfaces = row.get("interfaces") or []
        # 优先 Agent 接口（type=1），其次任意接口
        for itf in interfaces:
            if str(itf.get("type")) == "1" and itf.get("available") not in (None, ""):
                return str(itf["available"])
        for itf in interfaces:
            if itf.get("available") not in (None, ""):
                return str(itf["available"])
        return str(row.get("active_available") or "0")

    @staticmethod
    def _host_error(row: dict[str, Any]) -> str:
        if row.get("error"):
            return str(row["error"])
        for itf in row.get("interfaces") or []:
            if itf.get("error"):
                return str(itf["error"])
        return ""

    async def host_usage_map(self) -> dict[str, dict[str, float | None]]:
        """批量汇总每台主机的 CPU / 内存 / 磁盘使用率（百分数）。

        依据 Zabbix 监控项 key 前缀匹配，取最新值（lastvalue）：
        - CPU：system.cpu.util / system.cpu.utilization（idle 类做 100-value 转换）
        - 内存：vm.memory.utilization 优先，其次 vm.memory.size[pused]
        - 磁盘：vfs.fs.size[...,pused] 取所有文件系统最大值
        返回 {host_id: {"cpu": x, "memory": y, "disk": z}}，取不到的项为 None。
        """
        usage: dict[str, dict[str, float | None]] = {}

        def _bucket(host_id: str) -> dict[str, float | None]:
            return usage.setdefault(host_id, {"cpu": None, "memory": None, "disk": None})

        async def _fetch(search_key: str) -> list[dict[str, Any]]:
            return await self._call("item.get", {
                "output": ["itemid", "hostid", "key_", "lastvalue", "status"],
                "search": {"key_": search_key},
                "filter": {"status": 0},
            }) or []

        # CPU
        for r in await _fetch("system.cpu.util"):
            host_id = str(r.get("hostid") or "")
            if not host_id:
                continue
            key = str(r.get("key_") or "")
            # 多核汇总项无需展示；优先取 avg1 的 idle 或非 idle 项
            if key.startswith("system.cpu.util[") and "#" in key:
                continue
            try:
                val = float(r.get("lastvalue"))
            except (TypeError, ValueError):
                continue
            if ",idle" in key:
                val = 100.0 - val
            b = _bucket(host_id)
            if b["cpu"] is None or "avg1" in key:
                b["cpu"] = round(max(0.0, min(100.0, val)), 1)

        # 内存：utilization 优先
        for r in await _fetch("vm.memory.utilization"):
            host_id = str(r.get("hostid") or "")
            try:
                val = float(r.get("lastvalue"))
            except (TypeError, ValueError):
                continue
            if host_id:
                _bucket(host_id)["memory"] = round(max(0.0, min(100.0, val)), 1)
        # 内存兜底：pused
        for r in await _fetch("vm.memory.size[pused]"):
            host_id = str(r.get("hostid") or "")
            if not host_id or _bucket(host_id)["memory"] is not None:
                continue
            try:
                val = float(r.get("lastvalue"))
            except (TypeError, ValueError):
                continue
            _bucket(host_id)["memory"] = round(max(0.0, min(100.0, val)), 1)

        # 磁盘：取所有文件系统 pused 最大值（兼容 vfs.fs.size 与 vfs.fs.dependent.size）
        for r in await _fetch("vfs.fs."):
            key = str(r.get("key_") or "")
            if "pused" not in key or "inode" in key:
                continue
            host_id = str(r.get("hostid") or "")
            try:
                val = float(r.get("lastvalue"))
            except (TypeError, ValueError):
                continue
            if not host_id:
                continue
            b = _bucket(host_id)
            val = round(max(0.0, min(100.0, val)), 1)
            if b["disk"] is None or val > b["disk"]:
                b["disk"] = val

        return usage

    async def list_items(self, host_id: str, keyword: str = "",
                         limit: int = 500) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "hostids": host_id,
            "output": ["itemid", "name", "key_", "value_type", "units",
                       "lastvalue", "state", "status"],
            "sortfield": "name",
            "limit": limit,
        }
        if keyword:
            params["search"] = {"name": keyword}
        rows = await self._call("item.get", params)
        out = []
        for r in rows or []:
            out.append({
                "item_id": r.get("itemid"),
                "name": r.get("name"),
                "key_": r.get("key_"),
                "value_type": int(r.get("value_type", 0)),
                "units": r.get("units", ""),
                "last_value": r.get("lastvalue", ""),
                "enabled": str(r.get("status")) == "0",
            })
        return out

    async def get_host(self, host_id: str) -> dict[str, Any] | None:
        """按 hostid 查询单台主机信息。"""
        rows = await self._call("host.get", {
            "hostids": [str(host_id)],
            "output": ["hostid", "host", "name", "status"],
            "selectInterfaces": ["ip", "dns", "useip"],
        })
        if not rows:
            return None
        return self._norm_host(rows[0])

    async def items_for_analysis(self, host_id: str, limit: int = 2000) -> list[dict[str, Any]]:
        """主机的数值型监控项清单（供运行分析分类取数）。"""
        rows = await self._call("item.get", {
            "hostids": str(host_id),
            "output": ["itemid", "name", "key_", "value_type", "units",
                       "lastvalue", "state", "status"],
            "filter": {"status": 0},
            "sortfield": "name",
            "limit": limit,
        })
        out: list[dict[str, Any]] = []
        for r in rows or []:
            try:
                value_type = int(r.get("value_type", 0))
            except (TypeError, ValueError):
                continue
            if value_type not in (0, 3):  # 仅数值型（浮点/无符号整数）
                continue
            out.append({
                "item_id": r.get("itemid"),
                "name": r.get("name") or r.get("key_"),
                "key_": r.get("key_") or "",
                "value_type": value_type,
                "units": r.get("units") or "",
            })
        return out

    async def history(self, item_id: str, value_type: int,
                      time_from: int, time_till: int,
                      limit: int = 1000) -> list[dict[str, Any]]:
        """返回升序时间序列 [{ts, value}]，ts 为秒级 Unix 时间戳。"""
        params = {
            "history": value_type,
            "itemids": item_id,
            "time_from": int(time_from),
            "time_till": int(time_till),
            "output": "extend",
            "sortfield": "clock",
            "sortorder": "ASC",
            "limit": limit,
        }
        rows = await self._call("history.get", params)
        points: list[dict[str, Any]] = []
        for r in rows or []:
            try:
                value = float(r.get("value", 0))
            except (TypeError, ValueError):
                continue
            points.append({"ts": int(r["clock"]), "value": value})
        points.sort(key=lambda p: p["ts"])
        return points

    async def trend(self, item_id: str, value_type: int,
                    time_from: int, time_till: int,
                    limit: int = 1000) -> list[dict[str, Any]]:
        history_type = 0 if int(value_type) == 0 else 3
        params = {
            "itemids": item_id,
            "time_from": int(time_from),
            "time_till": int(time_till),
            "output": ["clock", "num", "value_min", "value_avg", "value_max"],
            "limit": limit,
        }
        rows = await self._call(f"trend{history_type}.get", params)
        points = []
        for r in rows or []:
            points.append({
                "ts": int(r["clock"]),
                "value_min": float(r.get("value_min", 0)),
                "value_avg": float(r.get("value_avg", 0)),
                "value_max": float(r.get("value_max", 0)),
            })
        points.sort(key=lambda p: p["ts"])
        return points

    async def current_problems(self, limit: int = 50, host: str | None = None,
                               severities: list[int] | None = None) -> list[dict[str, Any]]:
        params = {
            "output": "extend",
            "recent": True,
            "sortfield": "eventid",
            "sortorder": "DESC",
            "limit": limit,
        }
        # 级别筛选：problem.get 原生支持 severities
        if severities:
            params["severities"] = severities
        # 主机筛选：先按主机名解析 hostid，再传入 hostids
        if host:
            host_rows = await self._call("host.get", {
                "output": ["hostid"],
                "search": {"host": host, "name": host},
                "searchByAny": True,
                "limit": 100,
            })
            host_ids = [h["hostid"] for h in (host_rows or [])]
            if not host_ids:
                return []
            params["hostids"] = host_ids
        rows = await self._call("problem.get", params)
        out: list[dict[str, Any]] = []
        trigger_ids: set[str] = set()
        for r in rows or []:
            obj_id = r.get("objectid")
            if obj_id:
                trigger_ids.add(str(obj_id))
            out.append({
                "event_id": r.get("eventid") or r.get("objectid"),
                "name": r.get("name"),
                "severity": r.get("severity"),
                "clock": int(r.get("clock", 0)),
                "acknowledged": str(r.get("acknowledged")) == "1",
                # 若 problem.get 已返回 hosts（部分版本支持 selectHosts）直接保留，
                # 否则通过下方 trigger.get 补全
                "hosts": r.get("hosts"),
                "_trigger_id": str(obj_id) if obj_id else None,
            })

        # problem.get 不支持 selectHosts 时，用 trigger.get 关联主机
        need_lookup = any(p["hosts"] is None for p in out)
        if need_lookup and trigger_ids:
            triggers = await self._call("trigger.get", {
                "triggerids": list(trigger_ids),
                "selectHosts": ["hostid", "host", "name"],
                "output": ["triggerid"],
            })
            host_map: dict[str, list[dict[str, Any]]] = {}
            for t in triggers or []:
                host_map[str(t.get("triggerid"))] = t.get("hosts") or []
            for p in out:
                if p["hosts"] is None and p["_trigger_id"]:
                    p["hosts"] = host_map.get(p["_trigger_id"], [])

        result = []
        for p in out:
            p.pop("_trigger_id", None)
            p["hosts"] = [
                {"host_id": h.get("hostid"), "host": h.get("host"),
                 "name": h.get("name")}
                for h in (p.get("hosts") or [])
            ]
            result.append(p)
        return result

    # ---------- 可执行脚本（自动处置） ----------

    async def list_scripts(self, name: str | None = None,
                           limit: int = 200) -> list[dict[str, Any]]:
        """查询 Zabbix 中已定义的脚本（用于 Runbook 白名单映射核对）。"""
        params: dict[str, Any] = {
            "output": ["scriptid", "name", "scope", "type", "command"],
            "sortfield": "name",
            "limit": limit,
        }
        if name:
            params["search"] = {"name": name}
        rows = await self._call("script.get", params)
        return [
            {
                "script_id": r.get("scriptid"),
                "name": r.get("name"),
                "scope": r.get("scope"),
                "type": r.get("type"),
                "command": r.get("command"),
            }
            for r in (rows or [])
        ]

    async def execute_script(self, script_id: str, host_id: str) -> dict[str, Any]:
        """在指定主机上执行 Zabbix 预置脚本，返回 {response, value}。"""
        result = await self._call("script.execute", {
            "scriptid": script_id,
            "hostid": host_id,
        })
        return result or {}


async def zabbix_tester(conf: dict[str, Any]) -> tuple[bool, str]:
    return await ZabbixClient(conf).test_connection()
