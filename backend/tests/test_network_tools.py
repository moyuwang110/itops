"""运维工具箱：地址扫描 CIDR 校验测试。"""
from __future__ import annotations

import pytest

from app.services.network_tool_service import _is_private_cidr


# ---------- CIDR 校验 ----------

def test_private_cidr_192_168():
    net = _is_private_cidr("192.168.1.0/24")
    assert net.num_addresses == 256


def test_private_cidr_10():
    net = _is_private_cidr("10.0.0.0/24")
    assert net.num_addresses == 256


def test_private_cidr_172_16():
    net = _is_private_cidr("172.16.5.0/24")
    assert net.num_addresses == 256


def test_public_cidr_rejected():
    with pytest.raises(ValueError, match="私有"):
        _is_private_cidr("8.8.8.0/24")


def test_ipv6_rejected():
    with pytest.raises(ValueError, match="IPv4"):
        _is_private_cidr("fd00::/64")


def test_too_large_cidr_rejected():
    with pytest.raises(ValueError, match="最多支持 256"):
        _is_private_cidr("10.0.0.0/16")


def test_invalid_cidr_rejected():
    with pytest.raises(ValueError, match="无效的 CIDR"):
        _is_private_cidr("not-a-cidr")


def test_dhcp_routes_removed():
    """DHCP 信息模块已下线：路由中不应再出现 dhcp。"""
    from app.api.v1 import network_tools

    paths = [getattr(route, "path", "") for route in network_tools.router.routes]
    assert paths and all("dhcp" not in path for path in paths)
