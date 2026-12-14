"""OpenObserve 查询适配：POST /api/{org}/_search（SQL）。

说明：
- OpenObserve 只提供 Loki 兼容的写入接口，没有 Loki 兼容查询，因此单独实现适配器；
- 时间范围使用微秒，响应中 `_timestamp` 也是微秒；
- 查询语句无参数绑定，所有字符串需转义，stream 与字段名需通过标识符白名单校验。
"""
from __future__ import annotations

import base64
import re
from typing import Any

import httpx

from app.integrations.logs.base import LogPlatformClient, LogQuery
from app.integrations.logs.log_helpers import deep_get, guess_level, split_keywords

# 允许的 stream / 字段标识符（防止 SQL 结构注入）
_IDENT_RE = re.compile(r"^[A-Za-z0-9_.\-]+$")
# 关键词为空时用于检索全部字段的伪字段名
_ALL_FIELDS = "__all__"


class OpenObserveClient(LogPlatformClient):
    platform = "openobserve"

    def __init__(self, conf: dict) -> None:
        super().__init__(conf)
        url = (conf.get("url") or "").rstrip("/")
        if not url:
            raise self._error("OpenObserve 地址未配置")
        self.url = url
        self.org = self._identifier(conf.get("org") or "default", "org")
        self.stream = self._identifier(conf.get("stream") or "default", "stream")
        self.host_field = self._identifier(conf.get("host_field") or "host", "host_field")
        self.message_field = conf.get("message_field") or "message"
        if self.message_field != _ALL_FIELDS:
            self.message_field = self._identifier(self.message_field, "message_field")
        self.level_field = self._identifier(conf.get("level_field") or "level", "level_field")
        self.source_field = self._identifier(conf.get("source_field") or "service", "source_field")
        self.username = conf.get("username", "")
        self.password = conf.get("password", "")
        self.verify_ssl = bool(conf.get("verify_ssl", True))

    def _identifier(self, value: str, name: str) -> str:
        value = str(value or "").strip()
        if not _IDENT_RE.match(value):
            raise self._error(f"{name} 含非法字符：{value!r}")
        return value

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.username:
            raw = f"{self.username}:{self.password}".encode()
            headers["Authorization"] = "Basic " + base64.b64encode(raw).decode()
        return headers

    @staticmethod
    def _quote(value: str) -> str:
        """SQL 单引号字符串转义（O2 查询接口无参数绑定）。"""
        return "'" + str(value).replace("'", "''") + "'"

    def _build_sql(self, q: LogQuery) -> str:
        conditions: list[str] = []
        words = q.keywords if q.keywords is not None else split_keywords(q.keyword)
        if not words and q.keyword.strip():
            words = [q.keyword.strip()]
        words = [w for w in words if w]
        if words:
            if self.message_field == _ALL_FIELDS:
                conds = [f"match_all({self._quote(w)})" for w in words]
            else:
                conds = [
                    f'str_match("{self.message_field}", {self._quote(w)})' for w in words
                ]
            conditions.append("(" + " OR ".join(conds) + ")")
        if q.host.strip():
            conditions.append(f'"{self.host_field}" = {self._quote(q.host.strip())}')
        sql = f'SELECT * FROM "{self.stream}"'
        if conditions:
            sql += " WHERE " + " AND ".join(conditions)
        return sql + " ORDER BY _timestamp ASC"

    async def list_streams(self) -> list[str]:
        """列出组织下所有日志流（stream_type=logs）。"""
        try:
            async with httpx.AsyncClient(verify=self.verify_ssl,
                                        timeout=self.timeout) as http:
                resp = await http.get(
                    f"{self.url}/api/{self.org}/streams", headers=self._headers(),
                )
        except httpx.HTTPError as exc:
            raise self._error(f"请求 OpenObserve 失败: {exc}") from exc
        if resp.status_code != 200:
            raise self._error(f"HTTP {resp.status_code}", resp.text[:300])
        try:
            data = resp.json()
        except ValueError as exc:
            raise self._error("返回非 JSON", resp.text[:300]) from exc
        return sorted(
            s.get("name", "") for s in (data.get("list") or [])
            if s.get("stream_type") == "logs" and s.get("name")
        )

    async def _stream_not_found(self, detail: str) -> None:
        """日志流不存在时，把可用日志流补充到提示里，便于排查。"""
        try:
            streams = await self.list_streams()
        except Exception:  # noqa: BLE001
            streams = []
        hint = f"，可用日志流：{', '.join(streams)}" if streams else ""
        raise self._error(f"日志流 {self.stream!r} 不存在{hint}", detail)

    async def query(self, q: LogQuery) -> list[dict]:
        body: dict[str, Any] = {
            "query": {
                "sql": self._build_sql(q),
                "start_time": q.start_ts * 1_000_000,
                "end_time": q.end_ts * 1_000_000,
                "from": 0,
                "size": min(q.limit, 500),
            },
            "search_type": "ui",
            "timeout": int(self.timeout),
        }
        try:
            async with httpx.AsyncClient(verify=self.verify_ssl,
                                        timeout=self.timeout) as http:
                resp = await http.post(
                    f"{self.url}/api/{self.org}/_search",
                    json=body, headers=self._headers(),
                )
        except httpx.HTTPError as exc:
            raise self._error(f"请求 OpenObserve 失败: {exc}") from exc
        if resp.status_code != 200:
            if "stream not found" in (resp.text or "").lower():
                await self._stream_not_found(resp.text[:300])
            raise self._error(f"HTTP {resp.status_code}", resp.text[:300])
        try:
            data = resp.json()
        except ValueError as exc:
            raise self._error("返回非 JSON", resp.text[:300]) from exc
        if data.get("error"):
            raise self._error("OpenObserve 返回错误", str(data)[:300])

        rows: list[dict] = []
        for hit in data.get("hits") or []:
            try:
                ts = int(hit.get("_timestamp") or 0) // 1_000_000
            except (TypeError, ValueError):
                ts = 0
            host = deep_get(hit, self.host_field) or hit.get("host") or ""
            message = deep_get(hit, self.message_field, "") if self.message_field != _ALL_FIELDS else ""
            if not message:
                message = hit.get("message") or hit.get("log") or ""
            level = (deep_get(hit, self.level_field) or hit.get("level")
                     or guess_level(str(message)))
            source = deep_get(hit, self.source_field) or hit.get("service") or self.stream
            rows.append(self.normalize(
                ts=ts,
                host=str(host),
                source=str(source),
                level=str(level or ""),
                message=str(message),
                raw=hit,
            ))
        rows.sort(key=lambda r: r["ts"])
        return self._filter_rows(rows, q)
