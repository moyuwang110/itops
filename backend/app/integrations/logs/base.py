"""日志平台适配器基类与归一化结构。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from app.core.exceptions import IntegrationError


@dataclass
class LogQuery:
    start_ts: int
    end_ts: int
    keyword: str = ""          # 原始查询串（用户输入，平台原生语法）
    host: str = ""
    level: str = ""            # 日志级别筛选（归一化后匹配，如 error/warn/info）
    source: str = ""           # 来源筛选（如 graylog input / loki job / es index）
    limit: int = 100
    # 多关键词（任一匹配，OR 语义）；为空则回退到 keyword
    keywords: list[str] | None = None


class LogPlatformClient:
    platform = "base"

    def __init__(self, conf: dict) -> None:
        self.conf = conf
        self.timeout = float(conf.get("timeout") or 15)

    async def query(self, q: LogQuery) -> list[dict]:  # pragma: no cover - 抽象
        raise NotImplementedError

    async def test(self) -> int:
        """连通性测试：返回采样条数。"""
        now = int(datetime.now(timezone.utc).timestamp())
        rows = await self.query(LogQuery(now - 300, now, limit=5))
        return len(rows)

    def _filter_rows(self, rows: list[dict], q: LogQuery) -> list[dict]:
        """归一化后按 level / source 过滤（跨平台统一）。"""
        if not q.level and not q.source:
            return rows
        lv = q.level.strip().lower()
        src = q.source.strip().lower()
        out: list[dict] = []
        for r in rows:
            if lv and lv not in (r.get("level") or "").lower():
                continue
            if src and src not in (r.get("source") or "").lower():
                continue
            out.append(r)
        return out

    def _error(self, message: str, detail=None) -> IntegrationError:
        return IntegrationError(self.platform, message, detail=detail)

    def _build_kv_query(self, q: LogQuery, host_field: str,
                        fallback_star: bool = False) -> str:
        """构造关键字 + 主机过滤表达式（Graylog / Elasticsearch 共用）。

        fallback_star: 无任何过滤条件时是否回退为 "*"（匹配全部）。
        """
        from app.integrations.logs.log_helpers import or_expression, split_keywords
        parts: list[str] = []
        words = q.keywords if q.keywords is not None else split_keywords(q.keyword)
        if words:
            parts.append(or_expression(words))
        elif q.keyword.strip():
            parts.append(f"({q.keyword.strip()})")
        if q.host.strip():
            parts.append(f'{host_field}:"{q.host.strip()}"')
        joined = " AND ".join(parts)
        return joined or ("*" if fallback_star else joined)

    @staticmethod
    def normalize(ts: int | float | None, host: str, source: str,
                  level: str, message: str, raw: dict | None = None) -> dict:
        if ts:
            iso = datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat()
        else:
            iso = ""
        return {
            "ts": int(ts) if ts else 0,
            "timestamp": iso,
            "host": host or "",
            "source": source or "",
            "level": str(level or ""),
            "message": message or "",
            "raw": raw or {},
        }
