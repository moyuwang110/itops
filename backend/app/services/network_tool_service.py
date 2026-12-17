"""运维工具箱：地址扫描。

安全约束：
- 仅允许扫描私有 IP 段（RFC 1918），避免被用作外网探测跳板；
- 单次扫描最多 256 个地址（/24），防止资源耗尽；
- 每个地址探测有超时上限，并发数受控。
"""
from __future__ import annotations

import asyncio
import io
import ipaddress
import logging
import re
import socket
import subprocess
from datetime import datetime, timedelta
from typing import Optional

logger = logging.getLogger(__name__)

# 允许扫描的私网网段（RFC 1918 + 环回 + 链路本地）
_PRIVATE_NETWORKS = [
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
]

# 单次扫描最大地址数
MAX_SCAN_HOSTS = 256
# 单主机 ping 超时（秒）
PING_TIMEOUT = 1.0
# TCP 连接超时（秒）
TCP_TIMEOUT = 0.8
# 并发探测数
SCAN_CONCURRENCY = 32
# 常用 TCP 端口：用于在 ICMP 被禁时仍能探测主机存活
DEFAULT_TCP_PORTS = [80, 443, 22, 3389, 445, 8080]


def _is_private_cidr(cidr: str) -> ipaddress.IPv4Network | ipaddress.IPv6Network:
    """校验 CIDR 合法性且属于私网，返回 network 对象；否则抛 ValueError。"""
    try:
        net = ipaddress.ip_network(cidr, strict=False)
    except ValueError as exc:
        raise ValueError(f"无效的 CIDR 地址：{cidr}") from exc
    if net.version != 4:
        raise ValueError("仅支持 IPv4 地址扫描")
    for priv in _PRIVATE_NETWORKS:
        if net.subnet_of(priv):
            if net.num_addresses > MAX_SCAN_HOSTS:
                raise ValueError(f"扫描范围过大，最多支持 {MAX_SCAN_HOSTS} 个地址（/24）")
            return net
    raise ValueError("仅允许扫描私有 IP 段（10.x / 172.16-31.x / 192.168.x）")


async def _ping_host(ip: str) -> tuple[bool, float | None]:
    """使用系统 ping 探测主机是否存活，返回 (是否存活, 响应毫秒数)。"""
    try:
        proc = await asyncio.create_subprocess_exec(
            "ping", "-c", "1", "-W", str(int(PING_TIMEOUT)), ip,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await proc.communicate()
        if proc.returncode != 0:
            return False, None
        # 解析 ping 输出中的 time=X ms
        m = re.search(rb"time=([\d.]+)\s*ms", stdout)
        ms = float(m.group(1)) if m else None
        return True, ms
    except (FileNotFoundError, OSError, ValueError):
        return False, None


async def _tcp_probe(ip: str, port: int) -> tuple[bool, float]:
    """尝试 TCP 连接指定端口，返回 (是否连通, 响应毫秒数)。"""
    start = datetime.now()
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(ip, port), timeout=TCP_TIMEOUT
        )
        writer.close()
        await writer.wait_closed()
        elapsed = (datetime.now() - start).total_seconds() * 1000
        return True, round(elapsed, 1)
    except (asyncio.TimeoutError, OSError, ConnectionRefusedError):
        return False, 0.0


async def _probe_host(ip: str) -> dict:
    """综合探测主机：ping + TCP 多端口探测。

    存活主机返回 open_ports（开放端口列表）和 response_ms（响应毫秒数），
    以便前端 tooltip 展示端口开放情况与响应延迟。
    """
    # 1) ping 探测
    ping_ok, ping_ms = await _ping_host(ip)

    # 2) 无论 ping 是否成功，都尝试 TCP 常用端口（收集开放端口）
    open_ports: list[int] = []
    tcp_response_ms: float | None = None
    for port in DEFAULT_TCP_PORTS:
        ok, ms = await _tcp_probe(ip, port)
        if ok:
            open_ports.append(port)
            if tcp_response_ms is None:
                tcp_response_ms = ms

    if ping_ok or open_ports:
        # 优先使用 ping 的响应时间，回退到 TCP 响应时间
        response_ms = ping_ms if ping_ms is not None else tcp_response_ms
        source = "icmp" if ping_ok else f"tcp/{open_ports[0]}"
        return {
            "alive": True,
            "source": source,
            "response_ms": response_ms,
            "open_ports": sorted(open_ports),
        }
    return {"alive": False, "source": "", "response_ms": None, "open_ports": []}


def _resolve_hostname(ip: str) -> str:
    """反向解析主机名，失败返回空串。"""
    try:
        return socket.gethostbyaddr(ip)[0]
    except (socket.herror, socket.gaierror, OSError):
        return ""


def _read_arp_table() -> dict[str, str]:
    """读取 /proc/net/arp，返回 ip -> mac 映射。"""
    table: dict[str, str] = {}
    try:
        with open("/proc/net/arp", "r", encoding="utf-8") as f:
            next(f, None)  # 跳过表头
            for line in f:
                parts = line.split()
                if len(parts) >= 4:
                    ip, _, _, mac = parts[0], parts[1], parts[2], parts[3]
                    if mac != "00:00:00:00:00:00":
                        table[ip] = mac
    except OSError:
        pass
    return table


async def scan_addresses(cidr: str) -> dict:
    """扫描指定私网 CIDR，返回全部地址的状态网格与统计。

    地址状态：used（已用/存活）、free（空闲）、unknown（未知）、conflict（冲突）
    返回结构：{"cidr", "gateway", "netmask", "total", "used", "free", "unknown",
              "conflict", "utilization", "last_scan", "addresses": [...]}
    """
    net = _is_private_cidr(cidr)
    all_ips = [str(h) for h in net.hosts()]
    if not all_ips:
        return {"cidr": cidr, "gateway": "", "netmask": str(net.netmask),
                "total": 0, "used": 0, "free": 0, "unknown": 0,
                "conflict": 0, "utilization": 0.0, "last_scan": "", "addresses": []}

    # 网关约定为网段第一个主机地址
    gateway = all_ips[0]
    scanned_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    logger.info("开始地址扫描：%s（%d 个地址）", cidr, len(all_ips))

    sem = asyncio.Semaphore(SCAN_CONCURRENCY)

    async def _probe(ip: str) -> tuple[str, dict]:
        async with sem:
            return ip, await _probe_host(ip)

    results = await asyncio.gather(*[_probe(ip) for ip in all_ips])
    probe_map: dict[str, dict] = dict(results)

    # 扫描后从 ARP 表补充 MAC
    arp = _read_arp_table()

    addresses: list[dict] = []
    for ip in all_ips:
        probe = probe_map[ip]
        mac = arp.get(ip, "")
        hostname = _resolve_hostname(ip) if probe["alive"] else ""
        addresses.append({
            "ip": ip,
            "status": "used" if probe["alive"] else "free",
            "mac": mac,
            "hostname": hostname,
            "response_ms": probe["response_ms"],
            "open_ports": probe["open_ports"],
            "source": probe["source"],
            "discovered_at": scanned_at if probe["alive"] else "",
            "note": "" if probe["alive"] else "no-response",
        })

    # 冲突检测：IP 对应多 MAC 或 MAC 对应多 IP 均标记为 conflict
    addresses = _detect_conflicts(addresses)

    total = len(addresses)
    used = sum(1 for a in addresses if a["status"] == "used")
    free = sum(1 for a in addresses if a["status"] == "free")
    unknown = sum(1 for a in addresses if a["status"] == "unknown")
    conflict = sum(1 for a in addresses if a["status"] == "conflict")
    utilization = round(used / total * 100, 1) if total else 0.0

    logger.info("地址扫描完成：%s，已用 %d/%d，利用率 %.1f%%", cidr, used, total, utilization)
    return {
        "cidr": cidr,
        "gateway": gateway,
        "netmask": str(net.netmask),
        "total": total,
        "used": used,
        "free": free,
        "unknown": unknown,
        "conflict": conflict,
        "utilization": utilization,
        "last_scan": scanned_at,
        "addresses": addresses,
    }


def _detect_conflicts(addresses: list[dict]) -> list[dict]:
    """双向冲突检测：
    - 同一 IP 对应多个 MAC（ARP 漂移）→ conflict
    - 同一 MAC 对应多个 IP → conflict
    """
    ip_to_macs: dict[str, set[str]] = {}
    mac_to_ips: dict[str, set[str]] = {}

    for a in addresses:
        if a["status"] != "used" or not a["mac"]:
            continue
        mac = a["mac"].lower()
        ip_to_macs.setdefault(a["ip"], set()).add(mac)
        mac_to_ips.setdefault(mac, set()).add(a["ip"])

    for a in addresses:
        if a["status"] != "used":
            continue
        macs = ip_to_macs.get(a["ip"])
        if macs and len(macs) > 1:
            a["status"] = "conflict"
            a["note"] = f"IP {a['ip']} 对应多个 MAC: {', '.join(sorted(macs))}"
            continue
        if a["mac"]:
            ips = mac_to_ips.get(a["mac"].lower())
            if ips and len(ips) > 1:
                a["status"] = "conflict"
                a["note"] = f"MAC {a['mac']} 出现在多个 IP: {', '.join(sorted(ips))}"
    return addresses
