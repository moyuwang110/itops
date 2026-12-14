"""服务器（虚拟机）运行情况分析服务。

统一以 Zabbix 为唯一数据源：按主机 + 时间窗口拉取核心指标
（CPU / 内存 / 磁盘空间 / 磁盘 IO / 网络带宽 / 进程数），
完成清洗、聚合、异常归纳与数据缺口检测，并支持 Excel 导出。

数据策略：
- 时间窗口 <= 72 小时：走 history.get 分页拉原始值；
- 超过 72 小时：走 trend.get 小时级聚合（Zabbix 自身对长窗口的保留策略），
  每 1 小时一个桶（min/avg/max），保证长窗口无遗漏。
"""
from __future__ import annotations

import io
import math
import statistics
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BizError, IntegrationError
from app.services import zabbix_service
from app.services.zabbix_service import ZabbixClient  # noqa: F401  类型标注用

# 拉取分页与上限
PAGE_SIZE = 10000
MAX_POINTS_PER_ITEM = 120_000
ROW_CAP_EXPORT = 200_000
HISTORY_MAX_RANGE_S = 72 * 3600  # 超过该窗口使用 trend 小时聚合

# 展示降采样点数（导出仍使用全量数据）
DISPLAY_POINTS = 1200
ANOMALY_POINT_CAP = 100  # 返回给前端标点的异常点上限
GAP_CAP = 200

CATEGORY_LABEL = {
    "cpu": "CPU",
    "memory": "内存",
    "disk_space": "磁盘空间",
    "disk_io": "磁盘IO",
    "network": "网络带宽",
    "process": "进程",
}
PCT_CATEGORIES = {"cpu", "memory", "disk_space"}
WARN_THRESHOLD = 90.0
CRIT_THRESHOLD = 95.0

IO_KEY_PATTERNS = ("vfs.dev.read", "vfs.dev.write", "disk.read", "disk.write",
                   "physicaldisk.read", "physicaldisk.write")
NET_KEY_PREFIXES = ("net.if.in", "net.if.out")
NET_EXCLUDE = ("errors", "dropped", "packets", "collisions", "total")


def _classify(key: str) -> str | None:
    """按监控项 Key 归类指标类别。"""
    k = (key or "").lower()
    if k.startswith("system.cpu.util") or k.startswith("system.cpu.utilization"):
        return "cpu"
    if "vm.memory.utilization" in k or "vm.memory.size[pused]" in k:
        return "memory"
    if "vfs.fs." in k and "pused" in k and "inode" not in k:
        return "disk_space"
    if any(p in k for p in IO_KEY_PATTERNS):
        return "disk_io"
    if k.startswith(NET_KEY_PREFIXES) and not any(x in k for x in NET_EXCLUDE):
        return "network"
    if k.startswith("proc.num"):
        return "process"
    return None


def _fs_path(key: str) -> str:
    """从 vfs.fs.size[/,pused] 中提取文件系统路径。"""
    try:
        inner = key[key.index("[") + 1:key.rindex("]")]
        return inner.split(",")[0] or "/"
    except ValueError:
        return key


def _iface_name(key: str) -> str:
    """从 net.if.in[eth0] 中提取接口名。"""
    try:
        inner = key[key.index("[") + 1:key.rindex("]")]
        return inner.split(",")[0] or "iface"
    except ValueError:
        return "iface"


def _is_cpu_idle_item(key: str, name: str) -> bool:
    low = f"{key} {name}".lower()
    return "idle" in low


def _clean_points(points: list[dict[str, Any]], category: str) -> list[dict[str, Any]]:
    """清洗：丢弃非法值、去重时间戳、排序；百分数收敛到 0~100。"""
    cleaned: dict[int, dict[str, Any]] = {}
    for p in points:
        ts = int(p.get("ts") or 0)
        if ts <= 0:
            continue
        try:
            v = float(p.get("value"))
        except (TypeError, ValueError):
            continue
        if math.isnan(v) or math.isinf(v):
            continue
        if category in PCT_CATEGORIES:
            v = max(0.0, min(100.0, v))
        cleaned[ts] = {"ts": ts, "value": v,
                       "min": p.get("min"), "max": p.get("max")}
    out = [cleaned[ts] for ts in sorted(cleaned)]
    return out


def _pick_percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    data = sorted(values)
    idx = max(0, min(len(data) - 1, round(q * (len(data) - 1))))
    return data[idx]


def _detect_gaps(points: list[dict[str, Any]], start: int, end: int) -> list[dict[str, Any]]:
    """基于中位间隔检测数据缺口（间隔 > 2.5×中位 且 >= 5 分钟）。"""
    n = len(points)
    if n < 2:
        return [{"from": start, "to": end, "duration": end - start}] if n == 0 else []
    intervals = [points[i]["ts"] - points[i - 1]["ts"] for i in range(1, n)]
    median_it = statistics.median(intervals)
    thr = max(median_it * 2.5, 300)
    gaps: list[dict[str, Any]] = []
    if points[0]["ts"] - start >= thr:
        gaps.append({"from": start, "to": points[0]["ts"],
                     "duration": points[0]["ts"] - start})
    for i in range(1, n):
        d = points[i]["ts"] - points[i - 1]["ts"]
        if d >= thr:
            gaps.append({"from": points[i - 1]["ts"], "to": points[i]["ts"], "duration": d})
    if end - points[-1]["ts"] >= thr:
        gaps.append({"from": points[-1]["ts"], "to": end,
                     "duration": end - points[-1]["ts"]})
    return gaps[:GAP_CAP]


def _detect_anomalies(category: str, points: list[dict[str, Any]]) -> dict[str, Any]:
    """异常点检测：百分数类用固定阈值；速率类用均值+3σ 尖峰。"""
    values = [p["value"] for p in points]
    if not values:
        return {"threshold": None, "critical_threshold": None,
                "count": 0, "peak": None, "peak_ts": None, "first_ts": None,
                "last_ts": None, "points": [], "level": "normal"}
    peak = max(values)
    peak_pt = max(points, key=lambda p: p["value"])
    result: dict[str, Any] = {"threshold": None, "critical_threshold": None,
                              "count": 0, "peak": round(peak, 2),
                              "peak_ts": peak_pt["ts"], "first_ts": None,
                              "last_ts": None, "points": [], "level": "normal"}

    if category in PCT_CATEGORIES:
        result["threshold"] = WARN_THRESHOLD
        result["critical_threshold"] = CRIT_THRESHOLD
        bad = [p for p in points if p["value"] >= WARN_THRESHOLD]
        result["count"] = len(bad)
        if bad:
            result["first_ts"] = bad[0]["ts"]
            result["last_ts"] = bad[-1]["ts"]
            result["points"] = [
                {"ts": p["ts"], "value": round(p["value"], 2),
                 "level": "critical" if p["value"] >= CRIT_THRESHOLD else "warning"}
                for p in bad[-ANOMALY_POINT_CAP:]
            ]
            result["level"] = ("critical" if any(p["value"] >= CRIT_THRESHOLD for p in bad)
                               else "warning")
        return result

    # 速率类：均值 + 3σ 尖峰检测（样本足够且波动有效时才启用）
    if len(values) >= 10:
        mean = statistics.fmean(values)
        stdev = statistics.pstdev(values)
        if stdev > 0:
            thr = mean + 3 * stdev
            bad = [p for p in points if p["value"] >= thr]
            result["threshold"] = round(thr, 2)
            result["count"] = len(bad)
            if bad:
                result["first_ts"] = bad[0]["ts"]
                result["last_ts"] = bad[-1]["ts"]
                result["points"] = [{"ts": p["ts"], "value": round(p["value"], 2),
                                     "level": "warning"} for p in bad[-ANOMALY_POINT_CAP:]]
                result["level"] = "warning"
    return result


def _summary(points: list[dict[str, Any]], category: str) -> dict[str, Any]:
    values = [p["value"] for p in points]
    if not values:
        return {"count": 0, "min": None, "avg": None, "max": None,
                "last": None, "p95": None, "peak_ts": None}
    digits = 2 if category in PCT_CATEGORIES else 3
    r = lambda v: round(v, digits)  # noqa: E731
    return {
        "count": len(values),
        "min": r(min(values)),
        "avg": r(statistics.fmean(values)),
        "max": r(max(values)),
        "last": r(values[-1]),
        "p95": r(_pick_percentile(values, 0.95) or 0),
        "peak_ts": max(points, key=lambda p: p["value"])["ts"],
    }


def _downsample(points: list[dict[str, Any]], max_points: int) -> list[dict[str, Any]]:
    """按时间等分桶取均值，用于图表展示（分析统计仍基于全量）。"""
    if max_points <= 0 or len(points) <= max_points:
        return points
    bucket = math.ceil(len(points) / max_points)
    out: list[dict[str, Any]] = []
    for i in range(0, len(points), bucket):
        chunk = points[i:i + bucket]
        vals = [p["value"] for p in chunk]
        out.append({"ts": chunk[0]["ts"],
                    "value": round(statistics.fmean(vals), 3),
                    "max": max(p.get("max") if p.get("max") is not None else p["value"]
                               for p in chunk)})
    return out


async def _fetch_series(client: ZabbixClient, item: dict[str, Any],
                        start: int, end: int) -> tuple[list[dict[str, Any]], str]:
    """拉取单个监控项时间序列，返回 (清洗后数据点, 数据来源)。"""
    category = item["category"]
    if end - start <= HISTORY_MAX_RANGE_S:
        rows: list[dict[str, Any]] = []
        frm = start
        while frm <= end and len(rows) < MAX_POINTS_PER_ITEM:
            batch = await client.history(item["item_id"], item["value_type"],
                                         frm, end, limit=PAGE_SIZE)
            if not batch:
                break
            rows.extend(batch)
            if len(batch) < PAGE_SIZE:
                break
            last_ts = batch[-1]["ts"]
            if last_ts <= frm:
                break
            frm = last_ts + 1
        source = "history"
    else:
        rows = []
        frm = start
        while frm <= end and len(rows) < MAX_POINTS_PER_ITEM:
            batch = await client.trend(item["item_id"], item["value_type"],
                                       frm, end, limit=PAGE_SIZE)
            if not batch:
                break
            for r in batch:
                rows.append({"ts": r["ts"], "value": r.get("value_avg", 0),
                             "min": r.get("value_min"), "max": r.get("value_max")})
            if len(batch) < PAGE_SIZE:
                break
            last_ts = batch[-1]["ts"]
            if last_ts <= frm:
                break
            frm = last_ts + 1
        source = "trend"
    return _clean_points(rows, category), source


def _score_cpu_item(key: str) -> int:
    """CPU 项择优：整体（首个参数为空）> avg1 > 其他。"""
    score = 0
    try:
        first = key[key.index("[") + 1:key.index("]")].split(",")[0]
        if first == "":
            score += 4  # 整体 CPU 而非单核
        else:
            score -= 2
    except ValueError:
        pass
    if "avg1" in key:
        score += 2
    if "nice" in key or "iowait" in key or "steal" in key:
        score -= 1
    return score


def _build_metric(item: dict[str, Any], points: list[dict[str, Any]], source: str,
                  start: int, end: int) -> dict[str, Any]:
    category = item["category"]
    return {
        "category": category,
        "category_label": CATEGORY_LABEL.get(category, category),
        "item_id": item["item_id"],
        "name": item["name"],
        "key_": item["key_"],
        "units": item["units"],
        "source": source,
        "primary": item.get("primary", False),
        "summary": _summary(points, category),
        "anomalies": _detect_anomalies(category, points),
        "gaps": _detect_gaps(points, start, end),
        "raw": points,          # 全量数据（导出用，响应中会替换为展示采样）
        "display": _downsample(points, DISPLAY_POINTS),
    }


def _fmt_ts(ts: int | None) -> str:
    if not ts:
        return "-"
    return datetime.fromtimestamp(ts, tz=timezone(timedelta(hours=8))) \
        .strftime("%Y-%m-%d %H:%M")


async def analyze_host(db: AsyncSession, host_id: str, start: int, end: int, *,
                       include_raw: bool = False) -> dict[str, Any]:
    """主入口：拉取 + 清洗 + 聚合 + 异常归纳。"""
    if end - start > 366 * 86400:
        raise BizError("时间范围最长 366 天", code="bad_range")
    if start >= end:
        raise BizError("开始时间必须早于结束时间", code="bad_range")

    client = await zabbix_service.get_zabbix_client(db)
    host = await client.get_host(host_id)
    if host is None:
        raise BizError(f"Zabbix 中未找到主机（host_id={host_id}）", code="host_not_found")

    items = await client.items_for_analysis(host_id)
    if not items:
        raise BizError("该主机没有可用的数值型监控项", code="no_items")

    # 分类 + CPU/内存择优标记
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        cat = _classify(it["key_"])
        if cat:
            it = {**it, "category": cat}
            by_cat.setdefault(cat, []).append(it)
    for it in by_cat.get("cpu", []):
        if _is_cpu_idle_item(it["key_"], it["name"]):
            it["idle_like"] = True
    cpu_items = by_cat.get("cpu", [])
    if cpu_items:
        best = max(cpu_items, key=lambda i: _score_cpu_item(i["key_"]))
        best["primary"] = True
    mem_items = by_cat.get("memory", [])
    if mem_items:
        util = [i for i in mem_items if "utilization" in i["key_"].lower()]
        (util or mem_items)[0]["primary"] = True

    metrics: list[dict[str, Any]] = []
    fetch_errors: list[str] = []
    for cat, cat_items in by_cat.items():
        for it in cat_items:
            try:
                points, source = await _fetch_series(client, it, start, end)
            except IntegrationError as exc:
                fetch_errors.append(f"{it['name']}: {exc.message}")
                continue
            if it.get("idle_like"):
                for p in points:
                    p["value"] = round(100.0 - p["value"], 3)
                    p["max"] = None  # idle 转换后不再提供 min/max
            metrics.append(_build_metric(it, points, source, start, end))

    if not metrics or all(m["summary"]["count"] == 0 for m in metrics):
        raise BizError(
            "所选时间窗口内没有取到任何监控数据（请确认主机在监控中、窗口内有无数据）"
            + ("；部分项取数失败: " + "; ".join(fetch_errors) if fetch_errors else ""),
            code="no_data",
        )

    # 异常归纳清单
    issues: list[dict[str, Any]] = []
    for m in metrics:
        anom = m["anomalies"]
        label = m["category_label"]
        if anom["count"]:
            peak_txt = f"峰值 {anom['peak']}{m['units'] or ''}"
            thr_txt = f"（阈值 {anom['threshold']}{m['units'] or ''}）" if anom["threshold"] else "（尖峰检测）"
            issues.append({
                "level": anom["level"],
                "category": m["category"],
                "metric": m["name"],
                "message": (f"{label}「{m['name']}」超出阈值{thr_txt}：{peak_txt}，"
                            f"异常点 {anom['count']} 个，"
                            f"时段 {_fmt_ts(anom['first_ts'])} ~ {_fmt_ts(anom['last_ts'])}"),
            })
        for g in m["gaps"]:
            issues.append({
                "level": "gap",
                "category": m["category"],
                "metric": m["name"],
                "message": (f"{label}「{m['name']}」数据缺口 "
                            f"{_fmt_ts(g['from'])} ~ {_fmt_ts(g['to'])}，"
                            f"持续 {round(g['duration'] / 60)} 分钟"),
            })

    level_rank = {"critical": 2, "warning": 1, "gap": 0, "normal": -1}
    overall = "normal"
    if any(m["anomalies"]["level"] == "critical" for m in metrics):
        overall = "critical"
    elif any(m["anomalies"]["level"] == "warning" for m in metrics):
        overall = "warning"

    total_points = sum(m["summary"]["count"] for m in metrics)
    total_gaps = sum(len(m["gaps"]) for m in metrics)
    total_anomalies = sum(m["anomalies"]["count"] for m in metrics)

    # 响应裁剪：raw 全量默认不出接口（导出走 include_raw=True）
    out_metrics = []
    for m in metrics:
        mm = {k: v for k, v in m.items() if k != "raw"}
        if include_raw:
            mm["raw"] = m["raw"]
        out_metrics.append(mm)

    return {
        "host": {"host_id": host["host_id"], "host": host["host"],
                 "name": host["name"], "ip": host["ip"]},
        "window": {"start": start, "end": end,
                   "start_label": _fmt_ts(start), "end_label": _fmt_ts(end)},
        "overall": {"status": overall,
                    "status_label": {"normal": "正常", "warning": "存在警告",
                                     "critical": "存在严重异常"}[overall],
                    "total_points": total_points,
                    "total_anomalies": total_anomalies,
                    "total_gaps": total_gaps,
                    "sources": sorted({m["source"] for m in metrics})},
        "missing_categories": [c for c in CATEGORY_LABEL if c not in by_cat],
        "fetch_errors": fetch_errors,
        "issues": sorted(issues, key=lambda i: -level_rank.get(i["level"], 0)),
        "metrics": out_metrics,
    }


MAX_HOSTS_PER_QUERY = 10


async def analyze_hosts(db: AsyncSession, host_ids: list[str],
                        start: int, end: int, *, include_raw: bool = False) -> dict[str, Any]:
    """批量分析多台主机：逐台隔离失败，单台异常不影响整体请求。"""
    if not host_ids:
        raise BizError("请至少选择一台主机", code="no_host")
    if len(host_ids) > MAX_HOSTS_PER_QUERY:
        raise BizError(f"单次最多查询 {MAX_HOSTS_PER_QUERY} 台主机", code="too_many_hosts")
    results: list[dict[str, Any]] = []
    for hid in host_ids:
        try:
            results.append(await analyze_host(db, hid, start, end, include_raw=include_raw))
        except (BizError, IntegrationError) as exc:
            message = exc.message if hasattr(exc, "message") else str(exc)
            results.append({
                "host": {"host_id": hid, "host": hid, "name": hid, "ip": ""},
                "error": message,
            })
    return {
        "window": {"start": start, "end": end,
                   "start_label": _fmt_ts(start), "end_label": _fmt_ts(end)},
        "results": results,
    }


# ---------------- HTML / PDF 报告 ----------------

_REPORT_COLORS = {"cpu": "#2563eb", "memory": "#7c3aed", "disk_space": "#d97706"}
_EXTRA_COLORS = ["#059669", "#dc2626", "#0891b2", "#65a30d"]
_LEVEL_CLASS = {"normal": "ok", "warning": "warn", "critical": "crit", "gap": "gap"}
_LEVEL_TEXT = {"normal": "正常", "warning": "警告", "critical": "严重", "gap": "缺口"}
_STATUS_TEXT = {"normal": "正常", "warning": "存在警告", "critical": "存在严重异常"}
_SOURCE_TEXT = {"history": "历史值", "trend": "小时聚合"}


def _svg_chart(series: list[dict[str, Any]], start: int, end: int,
               width: int = 780, height: int = 250) -> str:
    """内联 SVG 折线图（百分数 0~100，含 90/95 阈值线）。"""
    l, r, t, b = 48, 14, 16, 30
    pw, ph = width - l - r, height - t - b
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
             f'width="{width}" height="{height}" role="img">']
    parts.append(f'<rect x="0" y="0" width="{width}" height="{height}" fill="#ffffff"/>')
    # 横向网格与 Y 轴刻度
    for gy in (0, 25, 50, 75, 100):
        y = t + (1 - gy / 100) * ph
        parts.append(f'<line x1="{l}" y1="{y:.1f}" x2="{width - r}" y2="{y:.1f}" '
                     f'stroke="#e5e7eb" stroke-width="1"/>')
        parts.append(f'<text x="{l - 8}" y="{y + 4:.1f}" text-anchor="end" '
                     f'font-size="11" fill="#6b7280">{gy}%</text>')
    # 阈值线
    for thr, color in ((90, "#f59e0b"), (95, "#dc2626")):
        y = t + (1 - thr / 100) * ph
        parts.append(f'<line x1="{l}" y1="{y:.1f}" x2="{width - r}" y2="{y:.1f}" '
                     f'stroke="{color}" stroke-width="1.2" stroke-dasharray="5,4" opacity=".8"/>')
    # X 轴时间标注
    span = max(end - start, 1)

    def _x(ts: int) -> float:
        return l + (ts - start) / span * pw

    def _y(v: float) -> float:
        return t + (1 - max(0.0, min(100.0, v))) / 100 * ph

    for label, ts in (("开始", start), ("结束", end)):
        parts.append(f'<text x="{_x(ts):.1f}" y="{height - 8}" text-anchor="middle" '
                     f'font-size="11" fill="#6b7280">{_fmt_ts(ts)[5:16]}</text>')
    # 数据折线
    for s in series:
        pts = s.get("points") or []
        if len(pts) < 2:
            continue
        d = " ".join(f"{_x(p['ts']):.1f},{_y(p['value']):.1f}" for p in pts)
        parts.append(f'<polyline points="{d}" fill="none" stroke="{s["color"]}" '
                     f'stroke-width="2" stroke-linejoin="round" stroke-linecap="round" '
                     f'opacity=".92"/>')
    parts.append("</svg>")
    return "".join(parts)


def _escape(v: Any) -> str:
    import html as _html
    return _html.escape(str(v if v is not None else "-"))


def _num(v: Any) -> str:
    if v is None:
        return "--"
    try:
        n = float(v)
    except (TypeError, ValueError):
        return "--"
    if abs(n) >= 100:
        return f"{n:.0f}"
    return f"{n:.2f}".rstrip("0").rstrip(".")


def _host_chart_series(result: dict[str, Any]) -> list[dict[str, Any]]:
    """取百分数类指标绘制报告图：CPU / 内存主项 + 磁盘空间前 3 项。"""
    series: list[dict[str, Any]] = []
    for cat in ("cpu", "memory"):
        items = [m for m in result.get("metrics", []) if m["category"] == cat]
        if not items:
            continue
        primary = next((m for m in items if m.get("primary")), items[0])
        series.append({"name": f"{CATEGORY_LABEL[cat]}·{primary['name']}",
                       "color": _REPORT_COLORS[cat],
                       "points": primary["display"]})
    disk = [m for m in result.get("metrics", []) if m["category"] == "disk_space"][:3]
    for i, m in enumerate(disk):
        series.append({"name": f"磁盘·{m['name']}",
                       "color": _EXTRA_COLORS[i % len(_EXTRA_COLORS)],
                       "points": m["display"]})
    return series


def build_html_report(window: dict[str, Any], results: list[dict[str, Any]],
                      auto_print: bool = False) -> str:
    """生成自包含 HTML 报告（无外链资源，可直接打印 / 另存 PDF）。"""
    now_label = _fmt_ts(int(datetime.now(tz=timezone.utc).timestamp()))
    ok_hosts = [r for r in results if not r.get("error")]
    total_points = sum(r["overall"]["total_points"] for r in ok_hosts)
    total_anom = sum(r["overall"]["total_anomalies"] for r in ok_hosts)
    total_gaps = sum(r["overall"]["total_gaps"] for r in ok_hosts)

    h = ['<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">',
         '<meta name="viewport" content="width=device-width, initial-scale=1">',
         "<title>服务器运行分析报告</title>",
         "<style>",
         "*{box-sizing:border-box;margin:0;padding:0}",
         "body{font-family:'Microsoft YaHei','PingFang SC','Segoe UI',sans-serif;"
         "background:#f5f7fa;color:#111827;font-size:14px;line-height:1.6;padding:28px}",
         ".wrap{max-width:1000px;margin:0 auto}",
         ".rp-head{background:linear-gradient(135deg,#1e3a8a,#2563eb);color:#fff;"
         "border-radius:12px;padding:22px 28px;margin-bottom:20px}",
         ".rp-head h1{font-size:22px;margin-bottom:6px}",
         ".rp-head .meta{font-size:12px;opacity:.85}",
         ".stat-bar{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:20px}",
         ".stat{flex:1 1 120px;background:#fff;border:1px solid #e5e7eb;border-radius:10px;"
         "padding:12px 16px;text-align:center}",
         ".stat b{display:block;font-size:20px}",
         ".stat span{font-size:12px;color:#6b7280}",
         "section.host{background:#fff;border:1px solid #e5e7eb;border-radius:12px;"
         "padding:20px 24px;margin-bottom:20px;page-break-inside:avoid}",
         ".host-head{display:flex;align-items:center;gap:12px;margin-bottom:12px;"
         "padding-bottom:10px;border-bottom:2px solid #f1f5f9}",
         ".host-head h2{font-size:17px}",
         ".host-head .ip{color:#6b7280;font-size:13px}",
         ".badge{font-size:12px;color:#fff;border-radius:10px;padding:2px 10px}",
         ".badge.ok{background:#16a34a}.badge.warn{background:#d97706}"
         ".badge.crit{background:#dc2626}.badge.err{background:#6b7280}",
         ".kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:14px}",
         ".kpi{background:#f8fafc;border:1px solid #eef2f7;border-radius:8px;padding:10px 12px}",
         ".kpi span{font-size:12px;color:#6b7280;display:block}",
         ".kpi b{font-size:17px}",
         ".chart-block{border:1px solid #eef2f7;border-radius:8px;padding:10px;margin-bottom:14px}"
         ".chart-title{font-size:13px;color:#374151;margin-bottom:6px;font-weight:600}",
         ".legend{display:flex;gap:14px;flex-wrap:wrap;margin-top:6px;font-size:12px;color:#4b5563}"
         ".legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px}",
         "table{width:100%;border-collapse:collapse;font-size:12.5px;margin-bottom:14px}",
         "th{background:#f1f5f9;color:#334155;text-align:left;padding:7px 9px;"
         "border:1px solid #e5e7eb;font-weight:600}",
         "td{padding:6px 9px;border:1px solid #eef2f7}",
         "tr:nth-child(even) td{background:#fafbfd}",
         ".lv{display:inline-block;font-size:11px;border-radius:8px;padding:1px 8px;color:#fff}"
         ".lv.ok{background:#16a34a}.lv.warn{background:#d97706}.lv.crit{background:#dc2626}"
         ".lv.gap{background:#94a3b8}",
         ".issues li{margin:4px 0 4px 18px;font-size:13px}",
         ".none{color:#9ca3af;font-size:13px}",
         ".err-box{background:#fef2f2;border:1px solid #fecaca;color:#b91c1c;"
         "border-radius:8px;padding:12px 16px;font-size:13px}",
         "footer{text-align:center;color:#9ca3af;font-size:12px;margin-top:8px}",
         "@media print{body{background:#fff;padding:0}"
         "section.host,.chart-block{page-break-inside:avoid}"
         ".rp-head{-webkit-print-color-adjust:exact;print-color-adjust:exact}}",
         "</style></head><body><div class='wrap'>"]

    h.append(
        f"<div class='rp-head'><h1>MYOPS 服务器运行分析报告</h1>"
        f"<div class='meta'>监控窗口：{_escape(window['start_label'])} ~ "
        f"{_escape(window['end_label'])}　|　主机数：{len(results)}　|　"
        f"生成时间：{_escape(now_label)}</div></div>"
    )
    h.append(
        "<div class='stat-bar'>"
        f"<div class='stat'><b>{len(ok_hosts)}</b><span>分析成功主机</span></div>"
        f"<div class='stat'><b>{total_points}</b><span>监控点总数</span></div>"
        f"<div class='stat'><b style='color:{'#dc2626' if total_anom else '#111827'}'>{total_anom}</b><span>异常点</span></div>"
        f"<div class='stat'><b style='color:{'#dc2626' if total_gaps else '#111827'}'>{total_gaps}</b><span>数据缺口</span></div>"
        "</div>"
    )

    for r in results:
        host = r.get("host") or {}
        title = host.get("name") or host.get("host") or host.get("host_id") or "-"
        h.append("<section class='host'>")
        if r.get("error"):
            h.append(
                f"<div class='host-head'><h2>{_escape(title)}</h2>"
                f"<span class='badge err'>分析失败</span></div>"
                f"<div class='err-box'>{_escape(r['error'])}</div></section>"
            )
            continue
        ov = r["overall"]
        badge = _LEVEL_CLASS.get(ov["status"], "ok")
        h.append(
            f"<div class='host-head'><h2>{_escape(title)}</h2>"
            f"<span class='ip'>{_escape(host.get('host'))} / {_escape(host.get('ip') or '-')}</span>"
            f"<span class='badge {badge}'>{_escape(_STATUS_TEXT.get(ov['status'], ov['status']))}</span></div>"
        )
        # KPI：按类别聚合
        agg: dict[str, dict[str, Any]] = {}
        for m in r["metrics"]:
            s = m["summary"]
            a = agg.setdefault(m["category"], {"max": None, "sum": 0.0, "cnt": 0, "last": None})
            if s["max"] is not None:
                a["max"] = s["max"] if a["max"] is None else max(a["max"], s["max"])
            if s["avg"] is not None and s["count"]:
                a["sum"] += s["avg"] * s["count"]
                a["cnt"] += s["count"]
            if s["last"] is not None:
                a["last"] = s["last"]
        kpis = []
        for cat, label in (("cpu", "CPU 使用率峰值 %"), ("memory", "内存使用率峰值 %"),
                           ("disk_space", "磁盘空间峰值 %"), ("process", "进程数（最新）")):
            a = agg.get(cat)
            if a is None:
                continue
            val = a["last"] if cat == "process" else a["max"]
            kpis.append(f"<div class='kpi'><span>{label}</span><b>{_num(val)}</b></div>")
        for extra in (f"监控点 {ov['total_points']}", f"异常点 {ov['total_anomalies']}",
                      f"数据缺口 {ov['total_gaps']}"):
            kpis.append(f"<div class='kpi'><span>统计</span><b>{_escape(extra.split(' ')[1])}</b>"
                        f"<span>{_escape(extra.split(' ')[0])}</span></div>")
        h.append(f"<div class='kpis'>{''.join(kpis)}</div>")

        # SVG 趋势图
        chart_series = _host_chart_series(r)
        if chart_series:
            legend = "".join(
                f"<span><i style='background:{s['color']}'></i>{_escape(s['name'])}</span>"
                for s in chart_series)
            h.append(
                "<div class='chart-block'><div class='chart-title'>使用率趋势（%）"
                f"· 来源：{_escape('、'.join(_SOURCE_TEXT.get(x, x) for x in ov['sources']))}</div>"
                f"{_svg_chart(chart_series, window['start'], window['end'])}"
                f"<div class='legend'>{legend}"
                "<span style='margin-left:auto'>— — 阈值 90%</span>"
                "<span style='color:#dc2626'>— — 阈值 95%</span></div></div>"
            )

        # 指标汇总表
        h.append("<table><tr><th>类别</th><th>指标名称</th><th>单位</th><th>点数</th>"
                 "<th>最小</th><th>平均</th><th>最大</th><th>最新</th><th>P95</th>"
                 "<th>异常</th><th>状态</th></tr>")
        for m in r["metrics"]:
            s = m["summary"]
            lv = _LEVEL_CLASS.get(m["anomalies"]["level"], "ok")
            h.append(
                f"<tr><td>{_escape(m['category_label'])}</td><td>{_escape(m['name'])}</td>"
                f"<td>{_escape(m['units'])}</td><td>{s['count']}</td>"
                f"<td>{_num(s['min'])}</td><td>{_num(s['avg'])}</td><td>{_num(s['max'])}</td>"
                f"<td>{_num(s['last'])}</td><td>{_num(s['p95'])}</td>"
                f"<td>{m['anomalies']['count']}</td>"
                f"<td><span class='lv {lv}'>{_escape(_LEVEL_TEXT.get(m['anomalies']['level'], '正常'))}</span></td></tr>"
            )
        h.append("</table>")

        # 异常归纳
        issues = r.get("issues") or []
        h.append("<h3 style='font-size:14px;margin-bottom:6px'>异常归纳与数据缺口</h3>")
        if issues:
            h.append("<ul class='issues'>")
            for i in issues:
                lv = _LEVEL_CLASS.get(i["level"], "gap")
                h.append(f"<li><span class='lv {lv}'>{_escape(_LEVEL_TEXT.get(i['level'], i['level']))}</span> "
                         f"{_escape(i['message'])}</li>")
            h.append("</ul>")
        else:
            h.append("<p class='none'>所选时间窗口内无异常</p>")
        h.append("</section>")

    h.append(f"<footer>MYOPS 运维平台 · 服务器运行分析报告 · {_escape(now_label)}</footer>")
    if auto_print:
        h.append("<script>window.addEventListener('load',function(){setTimeout(function(){"
                 "window.print()},300)})</script>")
    h.append("</div></body></html>")
    return "".join(h)


# ---------------- Excel 导出 ----------------

_EXPORT_HEAD_FILL = "1F3B5C"


def _sanitize_sheet_name(name: str, used: set[str]) -> str:
    """Excel sheet 名清洗：去非法字符、限长 31、保证唯一。"""
    import re as _re
    clean = _re.sub(r"[:\\/?*\[\]]", "-", name)[:28] or "sheet"
    base, n = clean, 2
    while clean in used:
        clean = f"{base[:26]}~{n}"
        n += 1
    used.add(clean)
    return clean


def _build_workbook(results: list[dict[str, Any]], window: dict[str, Any]) -> bytes:
    """多主机工作簿：多主机时首 Sheet 为总览，随后每主机 4 个 Sheet。"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor=_EXPORT_HEAD_FILL)

    def _head_row(ws, row: int, headers: list[tuple[str, int]]) -> None:
        for ci, (label, _w) in enumerate(headers, start=1):
            c = ws.cell(row=row, column=ci, value=label)
            c.font = head_font
            c.fill = head_fill
            c.alignment = Alignment(horizontal="center", vertical="center")

    def _widths(ws, headers: list[tuple[str, int]]) -> None:
        for ci, (_label, w) in enumerate(headers, start=1):
            ws.column_dimensions[get_column_letter(ci)].width = w

    wb = Workbook()
    used_names: set[str] = set()
    ok_results = [r for r in results if not r.get("error")]
    multi = len(results) > 1

    # 多主机：总览 Sheet（占用 wb.active）
    if multi:
        ws0 = wb.active
        ws0.title = "总览"
        ws0.append(["主机", "IP", "整体状态", "监控点数", "异常点", "数据缺口",
                    "数据来源", "备注"])
        _head_row(ws0, 1, [("主机", 26), ("IP", 16), ("整体状态", 10),
                           ("监控点数", 9), ("异常点", 8), ("数据缺口", 9),
                           ("数据来源", 16), ("备注", 40)])
        ri = 2
        for r in results:
            host = r.get("host") or {}
            if r.get("error"):
                vals = [host.get("name") or host.get("host") or host.get("host_id"),
                        "-", "-", "-", "-", "-", "-", f"分析失败：{r['error']}"]
            else:
                ov = r["overall"]
                vals = [host.get("name") or host.get("host"),
                        host.get("ip") or "-", ov["status_label"],
                        ov["total_points"], ov["total_anomalies"], ov["total_gaps"],
                        "、".join(_SOURCE_TEXT.get(s, s) for s in ov["sources"]), ""]
            for ci, v in enumerate(vals, start=1):
                ws0.cell(row=ri, column=ci, value=v)
            ri += 1
        ws0.freeze_panes = "A2"

    status_label = {"normal": "正常", "warning": "警告", "critical": "严重"}
    level_label = {"critical": "严重", "warning": "警告", "gap": "缺口"}
    sum_headers = [("类别", 10), ("指标名称", 34), ("Key", 40), ("单位", 10),
                   ("点数", 8), ("最小", 10), ("平均", 10), ("最大", 10),
                   ("最新", 10), ("P95", 10), ("峰值时间", 18),
                   ("异常点数", 10), ("状态", 8)]
    raw_headers = [("时间", 20), ("类别", 10), ("指标名称", 34), ("监控项Key", 40),
                   ("最小值", 12), ("平均值", 12), ("最大值", 12),
                   ("单位", 10), ("数据来源", 10)]
    anom_headers = [("时间", 20), ("类别", 10), ("指标名称", 34), ("值", 12),
                    ("阈值", 12), ("严重度", 8)]
    gap_headers = [("指标名称", 34), ("缺口开始", 20), ("缺口结束", 20), ("持续分钟", 12)]

    for idx, r in enumerate(results, start=1):
        host = r.get("host") or {}
        if r.get("error"):
            continue
        ov = r["overall"]
        prefix = f"{idx}-{host.get('host') or 'host'} " if multi else ""

        # Sheet 汇总分析（单主机直接占用 active；多主机一律新建，避免覆盖总览）
        if not multi:
            ws = wb.active
            ws.title = _sanitize_sheet_name(f"{prefix}汇总分析", used_names)
        else:
            ws = wb.create_sheet(_sanitize_sheet_name(f"{prefix}汇总分析", used_names))
        ws.append(["主机", f"{host.get('name') or host.get('host')}（{host.get('host')} / {host.get('ip') or '-'}）"])
        ws.append(["监控窗口", f"{window['start_label']} ~ {window['end_label']}"])
        ws.append(["数据来源", "、".join(_SOURCE_TEXT.get(s, s) for s in ov["sources"])])
        ws.append(["整体状态", ov["status_label"]])
        ws.append(["监控点总数", ov["total_points"]])
        ws.append(["异常点总数", ov["total_anomalies"]])
        ws.append(["数据缺口数", ov["total_gaps"]])
        ws.append(["生成时间", _fmt_ts(int(datetime.now(tz=timezone.utc).timestamp()))])
        ws.append([])
        start_row = ws.max_row + 1
        _head_row(ws, start_row, sum_headers)
        for ri, m in enumerate(r["metrics"], start=start_row + 1):
            s = m["summary"]
            vals = [m["category_label"], m["name"], m["key_"], m["units"],
                    s["count"], s["min"], s["avg"], s["max"], s["last"], s["p95"],
                    _fmt_ts(s["peak_ts"]), m["anomalies"]["count"],
                    status_label.get(m["anomalies"]["level"], "正常")]
            for ci, v in enumerate(vals, start=1):
                ws.cell(row=ri, column=ci, value=v)
        issue_row = ws.max_row + 2
        ws.cell(row=issue_row, column=1, value="异常归纳").font = Font(bold=True)
        issue_row += 1
        _head_row(ws, issue_row, [("级别", 8), ("类别", 10), ("指标名称", 34), ("说明", 90)])
        for ri, issue in enumerate(r["issues"], start=issue_row + 1):
            vals = [level_label.get(issue["level"], issue["level"]),
                    CATEGORY_LABEL.get(issue["category"], issue["category"]),
                    issue["metric"], issue["message"]]
            for ci, v in enumerate(vals, start=1):
                ws.cell(row=ri, column=ci, value=v)
        for ci, (_label, w) in enumerate(sum_headers, start=1):
            ws.column_dimensions[get_column_letter(ci)].width = w
        ws.column_dimensions["D"].width = 90

        # Sheet 原始指标数据
        ws2 = wb.create_sheet(_sanitize_sheet_name(f"{prefix}原始指标数据", used_names))
        _head_row(ws2, 1, raw_headers)
        ri, truncated = 2, False
        for m in r["metrics"]:
            for p in m["raw"]:
                if ri - 1 >= ROW_CAP_EXPORT:
                    truncated = True
                    break
                ts_label = datetime.fromtimestamp(p["ts"], tz=timezone(timedelta(hours=8))) \
                    .strftime("%Y-%m-%d %H:%M:%S")
                vals = [ts_label, m["category_label"], m["name"], m["key_"],
                        p.get("min"), round(p["value"], 4), p.get("max"),
                        m["units"] or "", m["source"]]
                for ci, v in enumerate(vals, start=1):
                    ws2.cell(row=ri, column=ci, value=v)
                ri += 1
            if truncated:
                break
        if truncated:
            ws2.cell(row=ri, column=1,
                     value=f"……数据超出 {ROW_CAP_EXPORT} 行上限已截断，请缩小时间范围后重新导出")
        _widths(ws2, raw_headers)
        ws2.freeze_panes = "A2"

        # Sheet 异常点明细
        ws3 = wb.create_sheet(_sanitize_sheet_name(f"{prefix}异常点明细", used_names))
        _head_row(ws3, 1, anom_headers)
        ri = 2
        for m in r["metrics"]:
            anom = m["anomalies"]
            for p in anom.get("points") or []:
                vals = [_fmt_ts(p["ts"]), m["category_label"], m["name"], p["value"],
                        anom["threshold"] if anom["threshold"] is not None else "-",
                        {"warning": "警告", "critical": "严重"}.get(p["level"], p["level"])]
                for ci, v in enumerate(vals, start=1):
                    ws3.cell(row=ri, column=ci, value=v)
                ri += 1
        _widths(ws3, anom_headers)
        ws3.freeze_panes = "A2"

        # Sheet 数据缺口
        ws4 = wb.create_sheet(_sanitize_sheet_name(f"{prefix}数据缺口", used_names))
        _head_row(ws4, 1, gap_headers)
        ri = 2
        for m in r["metrics"]:
            for g in m["gaps"]:
                vals = [m["name"], _fmt_ts(g["from"]), _fmt_ts(g["to"]),
                        round(g["duration"] / 60)]
                for ci, v in enumerate(vals, start=1):
                    ws4.cell(row=ri, column=ci, value=v)
                ri += 1
        _widths(ws4, gap_headers)
        ws4.freeze_panes = "A2"

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


async def export_xlsx(db: AsyncSession, host_id: str, start: int, end: int) -> tuple[bytes, str]:
    """单主机 Excel（兼容入口）。"""
    result = await analyze_host(db, host_id, start, end, include_raw=True)
    content = _build_workbook([result], result["window"])
    host = result["host"]
    safe_host = (host.get("host") or host.get("name") or "host").replace("/", "_")
    s_label = datetime.fromtimestamp(start, tz=timezone(timedelta(hours=8))) \
        .strftime("%Y%m%d%H%M")
    e_label = datetime.fromtimestamp(end, tz=timezone(timedelta(hours=8))) \
        .strftime("%Y%m%d%H%M")
    return content, f"runtime_{safe_host}_{s_label}-{e_label}.xlsx"


async def export_hosts_xlsx(db: AsyncSession, host_ids: list[str],
                            start: int, end: int) -> tuple[bytes, str]:
    """多主机 Excel：总览 + 每主机 4 个 Sheet。"""
    bundle = await analyze_hosts(db, host_ids, start, end, include_raw=True)
    ok = [r for r in bundle["results"] if not r.get("error")]
    if not ok:
        raise BizError("所选主机均未取得监控数据，无法导出", code="no_data")
    content = _build_workbook(bundle["results"], bundle["window"])
    host_names = "-".join(
        ((r.get("host") or {}).get("host") or "h").replace("/", "_")[:16]
        for r in ok[:3])
    if len(ok) > 3:
        host_names += f"-等{len(ok)}台"
    s_label = datetime.fromtimestamp(start, tz=timezone(timedelta(hours=8))) \
        .strftime("%Y%m%d%H%M")
    e_label = datetime.fromtimestamp(end, tz=timezone(timedelta(hours=8))) \
        .strftime("%Y%m%d%H%M")
    return content, f"runtime_{host_names}_{s_label}-{e_label}.xlsx"
