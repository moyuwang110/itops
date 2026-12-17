"""Zabbix 巡检报告：数据采集 + 自包含 HTML 渲染。

数据全部实时取自 Zabbix API（不依赖本地告警库），输出单文件 HTML，
排版与「Zabbix 巡检报告」模板一致：KPI 总览、巡检结论、趋势图、
严重告警明细、问题 TOP10、主机可用性、采集异常、维护窗口。
"""
from __future__ import annotations

import html as _html
import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.services import zabbix_service

CST = timezone(timedelta(hours=8))

SEVERITY_LABELS = {0: "未分类", 1: "信息", 2: "警告", 3: "一般严重", 4: "严重", 5: "灾难"}
SEVERITY_COLORS = {
    0: "#8b93a6", 1: "#2f7ce0", 2: "#e0a100", 3: "#e2681f", 4: "#d9483f", 5: "#a3282b",
}
INTERFACE_TYPES = {1: "Zabbix Agent", 2: "SNMP", 3: "IPMI", 4: "JMX"}
WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

RISK_META = {
    "high": ("高风险", "risk-high"),
    "mid": ("较高风险", "risk-mid"),
    "low": ("中等风险", "risk-low"),
    "ok": ("运行良好", "risk-ok"),
}


# ---------------- 格式化工具 ----------------

def _e(v: Any) -> str:
    return _html.escape(str(v if v is not None else ""))


def _fmt_ts(ts: int | str | None, with_sec: bool = False) -> str:
    try:
        value = int(ts or 0)
    except (TypeError, ValueError):
        return "-"
    if value <= 0:
        return "-"
    dt = datetime.fromtimestamp(value, tz=CST)
    return dt.strftime("%Y-%m-%d %H:%M:%S" if with_sec else "%Y-%m-%d %H:%M")


def _fmt_duration(seconds: int) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds} 秒"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} 分钟"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} 小时 {minutes % 60} 分"
    days = hours // 24
    return f"{days} 天 {hours % 24} 小时"


def _nice_max(value: float) -> float:
    if value <= 0:
        return 10.0
    magnitude = 10 ** math.floor(math.log10(value))
    for factor in (1, 1.5, 2, 2.5, 3, 4, 5, 7.5, 10):
        if value <= factor * magnitude:
            return factor * magnitude
    return 10 * magnitude


def _pct(part: int, total: int) -> str:
    return f"{part / total * 100:.1f}%" if total else "0%"


# ---------------- 数据采集 ----------------

async def _chunked_trigger_hosts(client, trigger_ids: list[str]) -> dict[str, dict[str, str]]:
    """triggerid -> {host, name}，按 1000 个一组查询。"""
    mapping: dict[str, dict[str, str]] = {}
    for i in range(0, len(trigger_ids), 1000):
        chunk = trigger_ids[i:i + 1000]
        try:
            rows = await client.call("trigger.get", {
                "triggerids": chunk,
                "output": ["triggerid"],
                "selectHosts": ["host", "name"],
            })
        except Exception:  # noqa: BLE001  触发器查询失败不影响报告生成
            continue
        for row in rows or []:
            hosts = row.get("hosts") or []
            if hosts:
                mapping[str(row["triggerid"])] = {
                    "host": hosts[0].get("host", ""),
                    "name": hosts[0].get("name", "") or hosts[0].get("host", ""),
                }
    return mapping


async def _collect_events(client, now: datetime, days: int = 14) -> list[dict[str, Any]]:
    """按天拉取问题事件（value=1），避免单次结果过大被截断。"""
    daily: list[dict[str, Any]] = []
    for offset in range(days - 1, -1, -1):
        day = (now - timedelta(days=offset)).date()
        day_start = datetime(day.year, day.month, day.day, tzinfo=CST)
        day_end = day_start + timedelta(days=1)
        counts = [0] * 6
        try:
            events = await client.call("event.get", {
                "output": ["eventid", "clock", "severity"],
                "source": 0,
                "object": 0,
                "value": 1,
                "time_from": int(day_start.timestamp()),
                "time_till": int(day_end.timestamp()),
                "limit": 20000,
            })
        except Exception:  # noqa: BLE001  单日失败按 0 处理
            events = []
        for event in events or []:
            severity = int(event.get("severity") or 0)
            counts[0 if severity < 0 else 5 if severity > 5 else severity] += 1
        daily.append({
            "date": day.strftime("%m-%d"),
            "weekday": WEEKDAYS[day.weekday()],
            "counts": counts,
            "total": sum(counts),
        })
    return daily


async def collect(db: AsyncSession) -> dict[str, Any]:
    """采集巡检所需数据（Zabbix 为唯一数据源）。"""
    client = await zabbix_service.get_zabbix_client(db)
    now = datetime.now(tz=CST)

    try:
        version = await client.api_version()
    except Exception:  # noqa: BLE001
        version = "-"

    # 主机与接口
    hosts = await client.call("host.get", {
        "output": ["hostid", "host", "name", "status", "maintenance_status"],
        "selectInterfaces": ["interfaceid", "ip", "type", "main", "available", "error"],
    })
    host_total = len(hosts)
    host_enabled = sum(1 for h in hosts if str(h.get("status")) == "0")
    host_disabled = host_total - host_enabled
    in_maintenance = sum(1 for h in hosts if str(h.get("maintenance_status")) == "1")

    interfaces: list[dict[str, Any]] = []
    for host in hosts:
        items = [i for i in (host.get("interfaces") or []) if str(i.get("main")) == "1"]
        if not items:
            items = host.get("interfaces") or []
        for iface in items:
            interfaces.append({
                "host": host.get("name") or host.get("host") or "",
                "ip": iface.get("ip") or "",
                "type": INTERFACE_TYPES.get(int(iface.get("type") or 0), "其他"),
                "available": int(iface.get("available") or 0),
                "error": iface.get("error") or "",
            })
    iface_available = sum(1 for i in interfaces if i["available"] == 1)
    iface_unavailable = [i for i in interfaces if i["available"] == 2]
    iface_unknown = sum(1 for i in interfaces if i["available"] == 0)
    iface_unknown_sample = [i["host"] for i in interfaces if i["available"] == 0][:5]

    # 未解决问题
    problems = await client.call("problem.get", {
        "output": ["eventid", "objectid", "clock", "severity", "name", "acknowledged"],
        "selectTags": ["tag", "value"],
        "sortfield": ["eventid"],
        "sortorder": "DESC",
        "limit": 10000,
    })
    trigger_hosts = await _chunked_trigger_hosts(
        client, sorted({str(p.get("objectid")) for p in problems if p.get("objectid")}))
    sev_counts = [0] * 6
    unacked = 0
    problem_rows: list[dict[str, Any]] = []
    for problem in problems:
        severity = int(problem.get("severity") or 0)
        severity = 0 if severity < 0 else 5 if severity > 5 else severity
        sev_counts[severity] += 1
        acknowledged = str(problem.get("acknowledged")) == "1"
        if not acknowledged:
            unacked += 1
        host = trigger_hosts.get(str(problem.get("objectid")), {})
        tags = problem.get("tags") or []
        tag_text = " ".join(
            f"{t.get('tag')}:{t.get('value')}" if t.get("value") else str(t.get("tag") or "")
            for t in tags[:3]
        )
        problem_rows.append({
            "eventid": problem.get("eventid"),
            "severity": severity,
            "name": problem.get("name") or "",
            "clock": int(problem.get("clock") or 0),
            "acknowledged": acknowledged,
            "host": host.get("name") or host.get("host") or "-",
            "tags": tag_text,
        })

    severe = sorted(
        (p for p in problem_rows if p["severity"] >= 4),
        key=lambda x: (-x["severity"], -x["clock"]),
    )

    # 问题 TOP10（按名称聚合）
    grouped: dict[str, dict[str, Any]] = {}
    for p in problem_rows:
        g = grouped.setdefault(p["name"], {
            "name": p["name"], "severity": 0, "count": 0,
            "hosts": set(), "unacked": 0, "first": None, "last": 0,
        })
        g["severity"] = max(g["severity"], p["severity"])
        g["count"] += 1
        if p["host"] and p["host"] != "-":
            g["hosts"].add(p["host"])
        if not p["acknowledged"]:
            g["unacked"] += 1
        if p["clock"]:
            g["first"] = p["clock"] if g["first"] is None else min(g["first"], p["clock"])
            g["last"] = max(g["last"], p["clock"])
    top_problems = sorted(grouped.values(), key=lambda x: (-x["count"], x["name"]))[:10]
    for g in top_problems:
        g["hosts"] = len(g["hosts"])
    problem_types = len(grouped)

    # 问题集中主机 TOP10
    host_counter: dict[str, int] = defaultdict(int)
    for p in problem_rows:
        if p["host"] and p["host"] != "-":
            host_counter[p["host"]] += 1
    top_hosts = sorted(host_counter.items(), key=lambda x: -x[1])[:10]

    # 近 14 天事件趋势
    daily = await _collect_events(client, now)
    last7 = daily[-7:]
    prev7 = daily[:-7]
    last7_total = sum(d["total"] for d in last7)
    prev7_total = sum(d["total"] for d in prev7)
    last7_by_sev = [sum(d["counts"][i] for d in last7) for i in range(6)]
    prev7_by_sev = [sum(d["counts"][i] for d in prev7) for i in range(6)]
    if prev7_total:
        change_pct = (last7_total - prev7_total) / prev7_total * 100
    else:
        change_pct = None

    # 采集异常（不支持监控项）
    try:
        unsupported = await client.call("item.get", {
            "output": ["itemid", "name", "key_", "state", "lastclock", "error"],
            "selectHosts": ["host", "name"],
            "filter": {"state": 1},
            "limit": 5000,
        })
        item_total = int(await client.call("item.get", {"countOutput": True}) or 0)
    except Exception:  # noqa: BLE001
        unsupported, item_total = [], 0
    week_ago = int((now - timedelta(days=7)).timestamp())
    new_unsupported = [
        {
            "host": ((item.get("hosts") or [{}])[0].get("name")
                     or (item.get("hosts") or [{}])[0].get("host") or "-"),
            "name": item.get("name") or "",
            "lastclock": int(item.get("lastclock") or 0),
            "error": item.get("error") or "",
        }
        for item in unsupported
        if int(item.get("lastclock") or 0) >= week_ago
    ]
    new_unsupported.sort(key=lambda x: -x["lastclock"])
    unsupported_total = len(unsupported)
    long_term = max(0, unsupported_total - len(new_unsupported))

    # 维护窗口
    try:
        maintenance = await client.call("maintenance.get", {"output": "extend"})
    except Exception:  # noqa: BLE001
        maintenance = []

    # 风险等级
    if sev_counts[5] > 0:
        risk = "high"
    elif sev_counts[4] > 0 or iface_unavailable or new_unsupported:
        risk = "mid"
    elif sev_counts[3] > 0 or unsupported_total or unacked:
        risk = "low"
    else:
        risk = "ok"

    return {
        "generated_at": now,
        "version": version,
        "host_total": host_total,
        "host_enabled": host_enabled,
        "host_disabled": host_disabled,
        "in_maintenance": in_maintenance,
        "interfaces_total": len(interfaces),
        "iface_available": iface_available,
        "iface_unavailable": iface_unavailable,
        "iface_unknown": iface_unknown,
        "iface_unknown_sample": iface_unknown_sample,
        "problem_total": len(problem_rows),
        "problem_unacked": unacked,
        "sev_counts": sev_counts,
        "severe": severe,
        "top_problems": top_problems,
        "problem_types": problem_types,
        "top_hosts": top_hosts,
        "daily": daily,
        "last7_total": last7_total,
        "prev7_total": prev7_total,
        "last7_by_sev": last7_by_sev,
        "prev7_by_sev": prev7_by_sev,
        "change_pct": change_pct,
        "unsupported_total": unsupported_total,
        "item_total": item_total,
        "new_unsupported": new_unsupported,
        "long_term_unsupported": long_term,
        "maintenance": maintenance,
        "risk": risk,
    }


# ---------------- 图表（内联 SVG） ----------------

def _stacked_trend_svg(daily: list[dict[str, Any]], width: int = 1080, height: int = 330) -> str:
    left, right, top, bottom = 56, 18, 26, 56
    plot_w, plot_h = width - left - right, height - top - bottom
    y_max = _nice_max(max([d["total"] for d in daily] or [0]))
    parts = [f'<svg viewBox="0 0 {width} {height}" preserveAspectRatio="xMidYMid meet" class="chart">']
    for i in range(5):
        value = y_max * (4 - i) / 4
        y = top + plot_h * i / 4
        parts.append(f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" stroke="#eef1f7"/>')
        parts.append(f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="11" '
                     f'fill="#8b93a6">{int(value)}</text>')
    if not daily:
        parts.append("</svg>")
        return "".join(parts)
    slot = plot_w / len(daily)
    bar_w = min(42.0, slot * 0.56)
    for index, day in enumerate(daily):
        cx = left + slot * index + slot / 2
        x = cx - bar_w / 2
        cumulative = 0.0
        for severity in range(6):
            count = day["counts"][severity]
            if count <= 0:
                continue
            seg_h = count / y_max * plot_h
            y = top + plot_h - (cumulative + seg_h)
            parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" '
                         f'height="{seg_h:.1f}" fill="{SEVERITY_COLORS[severity]}"/>')
            cumulative += seg_h
        if day["total"] > 0:
            label_y = top + plot_h - cumulative - 6
            parts.append(f'<text x="{cx:.1f}" y="{label_y:.1f}" text-anchor="middle" '
                         f'font-size="10.5" fill="#4a5670">{day["total"]}</text>')
        parts.append(f'<text x="{cx:.1f}" y="{height - 30}" text-anchor="middle" font-size="10.5" '
                     f'fill="#6b7488">{day["date"]}</text>')
        parts.append(f'<text x="{cx:.1f}" y="{height - 14}" text-anchor="middle" font-size="9.5" '
                     f'fill="#a3aab9">{day["weekday"]}</text>')
    parts.append("</svg>")
    return "".join(parts)


def _donut_svg(sev_counts: list[int], total: int) -> str:
    radius = 70
    circumference = 2 * math.pi * radius
    parts = [
        '<svg viewBox="0 0 180 180" width="180" height="180">',
        f'<circle cx="90" cy="90" r="{radius}" fill="none" stroke="#eef1f7" stroke-width="26"/>',
    ]
    offset = 0.0
    for severity in (5, 4, 3, 2, 1, 0):
        count = sev_counts[severity]
        if count <= 0:
            continue
        length = count / total * circumference
        parts.append(
            f'<circle cx="90" cy="90" r="{radius}" fill="none" '
            f'stroke="{SEVERITY_COLORS[severity]}" stroke-width="26" '
            f'stroke-dasharray="{length:.1f} {circumference - length:.1f}" '
            f'stroke-dashoffset="{-offset:.1f}" transform="rotate(-90 90 90)"/>')
        offset += length
    parts.append(f'<text x="90" y="86" text-anchor="middle" font-size="26" font-weight="700" '
                 f'fill="#1c2333">{total}</text>')
    parts.append('<text x="90" y="106" text-anchor="middle" font-size="11.5" '
                 'fill="#6b7488">未解决问题</text>')
    parts.append("</svg>")
    return "".join(parts)


def _week_compare_svg(last7: list[int], prev7: list[int], width: int = 520,
                      height: int = 240) -> str:
    left, right, top, bottom = 42, 12, 18, 44
    plot_w, plot_h = width - left - right, height - top - bottom
    y_max = _nice_max(max(last7 + prev7 + [1]))
    parts = [f'<svg viewBox="0 0 {width} {height}" preserveAspectRatio="xMidYMid meet" class="chart">']
    for i in range(5):
        value = y_max * (4 - i) / 4
        y = top + plot_h * i / 4
        parts.append(f'<line x1="{left}" y1="{y:.1f}" x2="{width - right}" y2="{y:.1f}" stroke="#eef1f7"/>')
        parts.append(f'<text x="{left - 6}" y="{y + 4:.1f}" text-anchor="end" font-size="10" '
                     f'fill="#8b93a6">{int(value)}</text>')
    slot = plot_w / 6
    bar_w = 23
    for severity in range(6):
        cx = left + slot * severity + slot / 2
        for idx, (values, color) in enumerate(((prev7, "#b9c4d8"), (last7, SEVERITY_COLORS[severity]))):
            count = values[severity]
            bar_h = count / y_max * plot_h
            x = cx - bar_w - 2 + idx * (bar_w + 4)
            y = top + plot_h - bar_h
            parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w}" '
                         f'height="{max(bar_h, 0.5):.1f}" fill="{color}"/>')
            if count > 0:
                parts.append(f'<text x="{x + bar_w / 2:.1f}" y="{y - 4:.1f}" text-anchor="middle" '
                             f'font-size="9.5" fill="{"#4a5670" if idx else "#8b93a6"}">{count}</text>')
        parts.append(f'<text x="{cx:.1f}" y="{height - 12}" text-anchor="middle" font-size="10.5" '
                     f'fill="#6b7488">{SEVERITY_LABELS[severity]}</text>')
    parts.append("</svg>")
    return "".join(parts)


def _hbar_rows(top_problems: list[dict[str, Any]]) -> str:
    if not top_problems:
        return '<div class="empty">当前没有未解决问题。</div>'
    peak = max(p["count"] for p in top_problems) or 1
    rows = []
    for problem in top_problems:
        width = problem["count"] / peak * 100
        rows.append(
            f'<div class="hbar"><div class="nm" title="{_e(problem["name"])}">'
            f'{_e(problem["name"])}</div><div class="tk"><div class="fl" '
            f'style="width:{width:.1f}%;background:{SEVERITY_COLORS[problem["severity"]]}"></div>'
            f'</div><div class="vl">{problem["count"]}</div></div>')
    return "".join(rows)


def _severity_tag(severity: int) -> str:
    return f'<span class="tag t{severity}">{SEVERITY_LABELS[severity]}</span>'


# ---------------- HTML 渲染 ----------------

_CSS = """
:root{--bg:#f4f6fa;--card:#ffffff;--ink:#1c2333;--muted:#6b7488;--line:#e4e8f0;
--ok:#12a05c;--info:#2f7ce0;--warn:#e0a100;--avg:#e2681f;--high:#d9483f;--dis:#a3282b;--unk:#8b93a6;}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;font-size:14px;line-height:1.6}
.wrap{max-width:1180px;margin:0 auto;padding:28px 22px 60px}
header{background:linear-gradient(120deg,#1f3a6e,#2f6ad0);color:#fff;border-radius:14px;padding:24px 26px;margin-bottom:18px}
header h1{margin:0 0 8px;font-size:22px;letter-spacing:.5px}
header .meta{font-size:12.5px;opacity:.9;line-height:1.9}
header .meta b{font-weight:600}
.badge{display:inline-block;padding:2px 10px;border-radius:999px;font-size:12px;font-weight:600;margin-left:6px;vertical-align:middle}
.risk-high{background:#ffe3e1;color:var(--dis)}.risk-mid{background:#ffeada;color:var(--avg)}
.risk-low{background:#fff5d6;color:#8a6400}.risk-ok{background:#dff5e8;color:var(--ok)}
h2{font-size:16px;margin:26px 0 10px;padding-left:10px;border-left:4px solid #2f6ad0}
h2 .cnt{color:var(--muted);font-weight:400;font-size:13px;margin-left:6px}
.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.kpi .lab{font-size:12.5px;color:var(--muted)}
.kpi .val{font-size:25px;font-weight:700;margin-top:4px;letter-spacing:-.5px}
.kpi .sub{font-size:11.5px;color:var(--muted);margin-top:2px}
.v-ok{color:var(--ok)}.v-info{color:var(--info)}.v-warn{color:var(--warn)}.v-avg{color:var(--avg)}
.v-high{color:var(--high)}.v-dis{color:var(--dis)}.v-unk{color:var(--unk)}.v-ink{color:var(--ink)}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden;font-size:13px}
th,td{padding:9px 11px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}
th{background:#f7f9fd;color:#4a5670;font-weight:600;font-size:12.5px;white-space:nowrap}
tr:last-child td{border-bottom:none}
tbody tr:hover{background:#fafbfe}
.tag{display:inline-block;padding:1px 8px;border-radius:6px;font-size:12px;font-weight:600;white-space:nowrap}
.t5{background:#ffe3e1;color:var(--dis)}.t4{background:#ffe8e2;color:var(--high)}
.t3{background:#fff0de;color:var(--avg)}.t2{background:#fff8dc;color:#8a6400}
.t1{background:#e8f1fd;color:var(--info)}.t0{background:#eef0f4;color:var(--muted)}
.muted{color:var(--muted)}
.mono{font-family:"Cascadia Mono",Consolas,monospace;font-size:12.5px}
.empty{padding:18px;text-align:center;color:var(--muted);background:var(--card);border:1px dashed var(--line);border-radius:12px}
.note{background:#fffdf3;border:1px solid #f0e3b8;border-radius:12px;padding:14px 18px;font-size:13px}
.note li{margin:4px 0}
.legend span{margin-right:14px;font-size:12px;color:var(--muted)}
.legend i{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:5px}
.panel{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin:12px 0}
.panel h3{margin:0 0 10px;font-size:13.5px;color:#4a5670;font-weight:600}
.chart{width:100%;height:auto;display:block}
.two{display:grid;grid-template-columns:1fr 1fr;gap:14px;align-items:start}
.donutwrap{display:flex;gap:16px;align-items:center;flex-wrap:wrap}
.dl{font-size:12.5px;line-height:2}
.dl i{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:6px}
.hbar{display:flex;align-items:center;gap:10px;margin:7px 0;font-size:12.5px}
.hbar .nm{flex:0 0 320px;max-width:320px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#39445c}
.hbar .tk{flex:1;height:14px;background:#f1f4fa;border-radius:7px;overflow:hidden}
.hbar .fl{height:100%;border-radius:7px}
.hbar .vl{flex:0 0 54px;text-align:right;font-weight:600;font-variant-numeric:tabular-nums}
.stack{display:flex;height:26px;border-radius:8px;overflow:hidden;background:#f1f4fa}
.stack div{height:100%}
footer{margin-top:34px;text-align:center;color:var(--muted);font-size:12px;line-height:1.9}
@media(max-width:820px){.two{grid-template-columns:1fr}.grid{grid-template-columns:repeat(2,minmax(0,1fr))}.hbar .nm{flex:0 0 150px;max-width:150px}}
@media print{body{background:#fff}.wrap{max-width:none;padding:0}header{background:#1f3a6e !important;-webkit-print-color-adjust:exact;print-color-adjust:exact}tbody tr:hover{background:none}}
"""


def render_html(data: dict[str, Any], zabbix_url: str = "") -> str:
    """渲染自包含巡检报告 HTML。"""
    now: datetime = data["generated_at"]
    risk_label, risk_class = RISK_META[data["risk"]]
    sev = data["sev_counts"]
    total = data["problem_total"]
    change = data["change_pct"]
    if change is None:
        change_text = "前 7 天无告警"
    else:
        change_text = f"前 7 天 {data['prev7_total']} 个，{'上升' if change >= 0 else '下降'} {abs(change):.1f}%"

    html_parts: list[str] = [
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>Zabbix 巡检报告 · {now:%Y-%m-%d}</title>",
        f"<style>{_CSS}</style></head><body><div class=\"wrap\">",
        "<header>",
        f'<h1>Zabbix 监控巡检报告<span class="badge {risk_class}">{risk_label}</span></h1>',
        '<div class="meta">',
        f"巡检时间：<b>{now:%Y-%m-%d %H:%M}</b>（{WEEKDAYS[now.weekday()]}）&nbsp;|&nbsp; "
        f"统计窗口：最近 7 天与实时状态<br>",
        f"监控平台：<b>{_e(zabbix_url or '-')}</b>&nbsp;|&nbsp; Zabbix 版本：<b>{_e(data['version'])}</b><br>",
        f"数据来源：Zabbix API（api_jsonrpc.php），报告生成时间 {now:%Y-%m-%d %H:%M:%S}",
        "</div></header>",
    ]

    # 一、KPI
    html_parts.append('<h2>一、核心指标总览</h2><div class="grid">')
    kpis = [
        ("主机总数", data["host_total"], "v-ink",
         f"监控中 {data['host_enabled']} / 停用 {data['host_disabled']}"),
        ("当前未解决问题", total, "v-avg" if total else "v-ok", f"未确认 {data['problem_unacked']} 个"),
        ("灾难级告警", sev[5], "v-ok" if sev[5] == 0 else "v-dis", "Disaster · 需立即处理"),
        ("严重级告警", sev[4], "v-ok" if sev[4] == 0 else "v-high", "High"),
        ("Agent 接口不可用", len(data["iface_unavailable"]),
         "v-ok" if not data["iface_unavailable"] else "v-high", "采集可能中断"),
        ("近 7 天告警事件", data["last7_total"], "v-info", change_text),
        ("本周新增采集异常", len(data["new_unsupported"]),
         "v-ok" if not data["new_unsupported"] else "v-warn",
         f"累计不支持 {data['unsupported_total']} 个"),
        ("维护中主机", data["in_maintenance"], "v-info", f"维护窗口 {len(data['maintenance'])} 个"),
    ]
    for label, value, cls, sub in kpis:
        html_parts.append(
            f'<div class="kpi"><div class="lab">{_e(label)}</div>'
            f'<div class="val {cls}">{_e(value)}</div><div class="sub">{_e(sub)}</div></div>')
    html_parts.append("</div>")

    # 二、巡检结论
    conclusions = [
        f"总体风险等级：<b>{risk_label}</b>。当前共有 <b>{total}</b> 个未解决问题，其中灾难级 {sev[5]} 个、"
        f"严重级 {sev[4]} 个、一般严重 {sev[3]} 个、警告 {sev[2]} 个、信息 {sev[1]} 个、未分类 {sev[0]} 个。",
        f"有 <b>{len(data['iface_unavailable'])}</b> 个主机接口处于不可用状态（采集中断），"
        "建议优先排查网络、Agent 服务与防火墙策略。",
        f"本周新增 <b>{len(data['new_unsupported'])}</b> 个采集异常监控项（上周正常、本周变为不支持），"
        f"另有 {data['long_term_unsupported']} 个为长期不支持状态，建议核对模板与监控项 key。",
        f"有 <b>{data['problem_unacked']}</b> 个问题尚未确认（未 Ack），建议值班人确认并跟踪处理进度。",
    ]
    if change is not None:
        trend_word = "上升" if change >= 0 else "下降"
        advice = "建议关注反复告警的触发器。" if change >= 0 else "环境稳定性有所改善，建议保持观察。"
        conclusions.append(
            f"近 7 天告警事件 <b>{data['last7_total']}</b> 个，前 7 天 {data['prev7_total']} 个，"
            f"环比{trend_word} {abs(change):.1f}%。{advice}")
    else:
        conclusions.append(f"近 7 天告警事件 <b>{data['last7_total']}</b> 个，前 7 天无告警记录。")
    html_parts.append('<h2>二、巡检结论</h2><div class="note"><ul>')
    html_parts.extend(f"<li>{c}</li>" for c in conclusions)
    html_parts.append("</ul></div>")

    # 三、趋势
    html_parts.append('<h2>三、告警与问题趋势<span class="cnt">图表概览</span></h2>')
    legend = "".join(
        f'<span><i style="background:{SEVERITY_COLORS[s]}"></i>{SEVERITY_LABELS[s]}</span>'
        for s in range(6))
    html_parts.append(
        '<div class="panel"><h3>图 1｜近 14 天告警事件趋势（按严重级别堆叠，柱顶为当日合计）</h3>'
        f'<p class="legend">{legend}</p>{_stacked_trend_svg(data["daily"])}</div>')

    donut_legend = "".join(
        f'<div><i style="background:{SEVERITY_COLORS[s]}"></i>{SEVERITY_LABELS[s]}：'
        f'<b>{sev[s]}</b> <span class="muted">({_pct(sev[s], total)})</span></div>'
        for s in range(5, -1, -1))
    html_parts.append(
        '<div class="two">'
        '<div class="panel"><h3>图 2｜当前未解决问题级别分布</h3><div class="donutwrap">'
        f'{_donut_svg(sev, total)}<div class="dl">{donut_legend}</div></div></div>'
        '<div class="panel"><h3>图 3｜本周与前一周告警数量对比（按级别）</h3>'
        f'<p class="legend"><span><i style="background:#b9c4d8"></i>上周（前 7 天）'
        f'{data["prev7_total"]} 个</span><span><i style="background:#e2681f"></i>'
        f'本周（近 7 天）{data["last7_total"]} 个</span></p>'
        f'{_week_compare_svg(data["last7_by_sev"], data["prev7_by_sev"])}</div>'
        "</div>")

    # 四、严重及以上明细
    severe = data["severe"]
    html_parts.append(
        f'<h2>四、严重及以上告警明细<span class="cnt">灾难 / 严重，共 {len(severe)} 个</span></h2>')
    if severe:
        html_parts.append(
            "<table><thead><tr><th>级别</th><th>发生时间</th><th>持续</th><th>主机</th>"
            "<th>问题描述</th><th>确认</th><th>标签</th></tr></thead><tbody>")
        for problem in severe[:100]:
            duration = _fmt_duration(int(now.timestamp()) - problem["clock"])
            ack = '<span class="muted">未确认</span>' if not problem["acknowledged"] else "已确认"
            html_parts.append(
                f'<tr><td>{_severity_tag(problem["severity"])}</td>'
                f'<td class="mono">{_fmt_ts(problem["clock"])}</td><td>{_e(duration)}</td>'
                f'<td>{_e(problem["host"])}</td><td>{_e(problem["name"])}</td>'
                f'<td>{ack}</td><td class="muted">{_e(problem["tags"])}</td></tr>')
        html_parts.append("</tbody></table>")
    else:
        html_parts.append('<div class="empty">当前没有灾难级或严重级未解决问题。</div>')

    # 五、问题 TOP10
    top = data["top_problems"]
    covered = sum(p["count"] for p in top)
    html_parts.append(
        f'<h2>五、未解决问题分布 TOP10<span class="cnt">共 {total} 个问题、'
        f'{data["problem_types"]} 类，按数量取前 {len(top)} 类</span></h2>')
    html_parts.append(f'<div class="panel"><h3>图 4｜问题类型 TOP10（按问题数量）</h3>'
                      f'{_hbar_rows(top)}</div>')
    if top:
        html_parts.append(
            "<table><thead><tr><th>#</th><th>级别</th><th>问题描述</th><th>数量</th>"
            "<th>涉及主机</th><th>未确认</th><th>首次发生</th><th>最近发生</th></tr></thead><tbody>")
        for index, problem in enumerate(top, start=1):
            html_parts.append(
                f'<tr><td>{index}</td><td>{_severity_tag(problem["severity"])}</td>'
                f'<td>{_e(problem["name"])}</td><td><b>{problem["count"]}</b></td>'
                f'<td>{problem["hosts"]}</td><td>{problem["unacked"]}</td>'
                f'<td class="mono">{_fmt_ts(problem["first"])}</td>'
                f'<td class="mono">{_fmt_ts(problem["last"])}</td></tr>')
        html_parts.append("</tbody></table>")
        html_parts.append(
            f'<p class="muted">TOP10 覆盖 {covered} 个问题，占全部问题的 '
            f'{_pct(covered, total)}；完整清单请登录 Zabbix 平台查看（监控 → 问题）。</p>')

    # 六、主机可用性
    iface_total = data["interfaces_total"]
    available = data["iface_available"]
    unavailable = len(data["iface_unavailable"])
    html_parts.append(
        f'<h2>六、主机可用性与采集状态</h2>'
        f'<div class="panel"><h3>图 5｜监控主机接口可用性（共 {iface_total} 个接口）</h3>'
        f'<div class="stack">'
        f'<div style="width:{available / iface_total * 100 if iface_total else 0:.1f}%;'
        f'background:#12a05c" title="正常 {available}"></div>'
        f'<div style="width:{unavailable / iface_total * 100 if iface_total else 0:.1f}%;'
        f'background:#d9483f" title="不可用 {unavailable}"></div>'
        f'<div style="width:{data["iface_unknown"] / iface_total * 100 if iface_total else 0:.1f}%;'
        f'background:#8b93a6" title="未知 {data["iface_unknown"]}"></div></div>'
        f'<p class="legend" style="margin:8px 0 0">'
        f'<span><i style="background:#12a05c"></i>正常采集 {available} 个'
        f'（{_pct(available, iface_total)}）</span>'
        f'<span><i style="background:#d9483f"></i>不可用 {unavailable} 个'
        f'（{_pct(unavailable, iface_total)}）</span>'
        f'<span><i style="background:#8b93a6"></i>未知 {data["iface_unknown"]} 个'
        f'（{_pct(data["iface_unknown"], iface_total)}）</span></p></div>')
    if data["iface_unavailable"]:
        html_parts.append(
            "<table><thead><tr><th>主机</th><th>地址</th><th>接口类型</th><th>状态</th>"
            "<th>错误信息</th></tr></thead><tbody>")
        for iface in data["iface_unavailable"]:
            html_parts.append(
                f'<tr><td>{_e(iface["host"])}</td><td class="mono">{_e(iface["ip"])}</td>'
                f'<td>{_e(iface["type"])}</td><td><span class="tag t4">不可用</span></td>'
                f'<td class="muted">{_e(iface["error"])}</td></tr>')
        html_parts.append("</tbody></table>")
    else:
        html_parts.append('<div class="empty">所有主机接口采集正常。</div>')
    if data["iface_unknown"]:
        sample = "、".join(data["iface_unknown_sample"])
        html_parts.append(
            f'<p class="muted">另有 {data["iface_unknown"]} 个接口处于「未知」状态'
            f'（从未采集成功或刚添加），例如：{_e(sample)}。</p>')

    # 七、近 7 天告警明细
    html_parts.append('<h2>七、近 7 天告警明细<span class="cnt">按天 × 级别</span></h2>')
    html_parts.append(
        "<table><thead><tr><th>日期</th>"
        + "".join(f"<th>{SEVERITY_LABELS[s]}</th>" for s in range(6))
        + "<th>合计</th></tr></thead><tbody>")
    for day in data["daily"][-7:]:
        cells = "".join(f"<td>{c}</td>" for c in day["counts"])
        html_parts.append(
            f'<tr><td>{day["date"]} {day["weekday"]}</td>{cells}'
            f'<td><b>{day["total"]}</b></td></tr>')
    html_parts.append(
        "<tr><td><b>7 天合计</b></td>"
        + "".join(f"<td><b>{c}</b></td>" for c in data["last7_by_sev"])
        + f"<td><b>{data['last7_total']}</b></td></tr>")
    html_parts.append(
        "<tr><td><b>前 7 天合计</b></td>"
        + "".join(f"<td><b>{c}</b></td>" for c in data["prev7_by_sev"])
        + f"<td><b>{data['prev7_total']}</b></td></tr>")
    html_parts.append("</tbody></table>")

    # 八、问题集中主机
    html_parts.append("<h2>八、问题集中的主机 TOP10</h2>")
    if data["top_hosts"]:
        html_parts.append(
            "<table><thead><tr><th>#</th><th>主机</th><th>未解决问题数</th></tr></thead><tbody>")
        for index, (host, count) in enumerate(data["top_hosts"], start=1):
            html_parts.append(f'<tr><td>{index}</td><td>{_e(host)}</td><td><b>{count}</b></td></tr>')
        html_parts.append("</tbody></table>")
    else:
        html_parts.append('<div class="empty">当前没有未解决问题。</div>')

    # 九、采集异常
    new_items = data["new_unsupported"]
    html_parts.append(
        f'<h2>九、采集异常监控项 · 本周新增<span class="cnt">上周正常、本周变为不支持，'
        f'共 {len(new_items)} 个</span></h2>')
    if new_items:
        html_parts.append(
            "<table><thead><tr><th>主机</th><th>监控项</th><th>上次成功采集</th>"
            "<th>错误信息</th></tr></thead><tbody>")
        for item in new_items[:200]:
            html_parts.append(
                f'<tr><td>{_e(item["host"])}</td><td>{_e(item["name"])}</td>'
                f'<td class="mono">{_fmt_ts(item["lastclock"])}</td>'
                f'<td class="muted">{_e(item["error"])}</td></tr>')
        html_parts.append("</tbody></table>")
    else:
        html_parts.append('<div class="empty">本周没有新增采集异常。</div>')
    html_parts.append(
        f'<p class="muted">判定方式：按「上次成功采集时间在近 7 天内」判定本周新增。'
        f'累计不支持监控项 {data["unsupported_total"]} 个（监控项总数 {data["item_total"]}），'
        f'其中 {data["long_term_unsupported"]} 个为长期存量（本周无变化）。</p>')

    # 十、维护窗口
    html_parts.append("<h2>十、维护窗口</h2>")
    if data["maintenance"]:
        html_parts.append(
            "<table><thead><tr><th>名称</th><th>开始</th><th>结束</th><th>类型</th></tr></thead><tbody>")
        for window in data["maintenance"]:
            html_parts.append(
                f'<tr><td>{_e(window.get("name"))}</td>'
                f'<td class="mono">{_fmt_ts(window.get("active_since"))}</td>'
                f'<td class="mono">{_fmt_ts(window.get("active_till"))}</td>'
                f'<td>{_e(window.get("maintenance_type"))}</td></tr>')
        html_parts.append("</tbody></table>")
    else:
        html_parts.append('<div class="empty">当前没有配置维护窗口。</div>')

    html_parts.append(
        f"<footer>本报告由 MYOPS 运维平台生成 · 数据实时取自 Zabbix API<br>"
        f"平台地址：{_e(zabbix_url or '-')} · 生成时间：{now:%Y-%m-%d %H:%M:%S}</footer>")
    html_parts.append("</div></body></html>")
    return "".join(html_parts)


async def build(db: AsyncSession) -> tuple[str, str]:
    """采集并渲染巡检报告，返回 (html, zabbix_url)。"""
    data = await collect(db)
    try:
        client = await zabbix_service.get_zabbix_client(db)
        zabbix_url = client.base_url.replace("/api_jsonrpc.php", "")
    except Exception:  # noqa: BLE001
        zabbix_url = ""
    return render_html(data, zabbix_url), zabbix_url
