"""服务器（虚拟机）运行分析服务：分类/清洗/聚合/异常/缺口/导出。"""
from __future__ import annotations

import io
from zipfile import ZipFile

import pytest

from app.core.exceptions import BizError
from app.services import host_runtime_service as svc


class FakeClient:
    """按 itemkey 喂固定序列的假 Zabbix 客户端。"""

    def __init__(self, series: dict[str, list[tuple[int, float]]]) -> None:
        self.series = series

    async def get_host(self, host_id: str):
        return {"host_id": host_id, "host": "web01", "name": "Web-01", "ip": "10.0.0.5"}

    async def items_for_analysis(self, host_id: str, limit: int = 2000):
        items = []
        for idx, (key, _pts) in enumerate(self.series.items(), start=1):
            items.append({"item_id": str(idx), "name": key, "key_": key,
                          "value_type": 0, "units": "%" if "util" in key or "pused" in key else "Bps"})
        return items

    async def history(self, item_id: str, value_type: int, time_from: int,
                      time_till: int, limit: int = 1000):
        key = list(self.series.keys())[int(item_id) - 1]
        return [{"ts": ts, "value": v} for ts, v in self.series[key]
                if time_from <= ts <= time_till]

    async def trend(self, item_id: str, value_type: int, time_from: int,
                    time_till: int, limit: int = 1000):  # pragma: no cover
        return []


def _series(start: int, step: int, count: int, gen) -> list[tuple[int, float]]:
    return [(start + i * step, gen(i)) for i in range(count)]


@pytest.mark.asyncio
async def test_classify_and_cpu_idle_conversion(monkeypatch):
    base = 1700000000
    # cpu idle 项（60%~100% 使用率区间）、内存 pused、磁盘空间、proc.num
    series = {
        "system.cpu.util[,idle,avg1]": _series(base, 60, 20, lambda i: 70.0),  # idle=70 → 使用率30
        "vm.memory.size[pused]": _series(base, 60, 20, lambda i: 50.0),
        "vfs.fs.size[/,pused]": _series(base, 60, 20, lambda i: 60.0),
        "proc.num[]": _series(base, 60, 20, lambda i: 120.0),
    }
    client = FakeClient(series)
    monkeypatch.setattr(svc.zabbix_service, "get_zabbix_client",
                        lambda db: _async_return(client))
    result = await svc.analyze_host(None, "10084", base, base + 1200)

    cats = {m["category"] for m in result["metrics"]}
    assert cats == {"cpu", "memory", "disk_space", "process"}
    cpu = next(m for m in result["metrics"] if m["category"] == "cpu")
    assert cpu["summary"]["avg"] == pytest.approx(30.0, abs=0.01)
    assert cpu["source"] == "history"
    assert cpu["primary"] is True


@pytest.mark.asyncio
async def test_anomaly_and_threshold(monkeypatch):
    base = 1700000000
    # 12 个点：2 个超过 90（1 个超过 95）
    vals = [40, 41, 42, 43, 44, 96, 45, 91, 46, 47, 48, 49]
    series = {
        # idle 值 = 100 - 使用率，服务端转换为使用率后再判阈值
        "system.cpu.util[,idle,avg1]": _series(base, 60, 12, lambda i: 100 - vals[i]),
    }
    client = FakeClient(series)
    monkeypatch.setattr(svc.zabbix_service, "get_zabbix_client",
                        lambda db: _async_return(client))
    result = await svc.analyze_host(None, "1", base, base + 12 * 60)

    cpu = result["metrics"][0]
    assert cpu["anomalies"]["count"] == 2
    assert cpu["anomalies"]["peak"] == pytest.approx(96.0, abs=0.01)
    assert cpu["anomalies"]["level"] == "critical"
    assert result["overall"]["status"] == "critical"
    levels = {i["level"] for i in result["issues"]}
    assert "critical" in levels


@pytest.mark.asyncio
async def test_gap_detection(monkeypatch):
    base = 1700000000
    # 正常 60s 间隔，中间挖掉一个 1800s 的洞
    pts = [(base + i * 60, 30.0) for i in range(10)]
    pts += [(base + 1800 + i * 60, 31.0) for i in range(10)]
    series = {"vm.memory.size[pused]": pts}
    client = FakeClient(series)
    monkeypatch.setattr(svc.zabbix_service, "get_zabbix_client",
                        lambda db: _async_return(client))
    result = await svc.analyze_host(None, "1", base, base + 3600)

    mem = result["metrics"][0]
    assert len(mem["gaps"]) >= 1
    assert any(g["duration"] >= 1200 for g in mem["gaps"])
    assert any(i["level"] == "gap" for i in result["issues"])


@pytest.mark.asyncio
async def test_no_data_raises(monkeypatch):
    base = 1700000000
    client = FakeClient({"system.cpu.util[,idle,avg1]": []})
    monkeypatch.setattr(svc.zabbix_service, "get_zabbix_client",
                        lambda db: _async_return(client))
    with pytest.raises(BizError):
        await svc.analyze_host(None, "1", base, base + 600)


@pytest.mark.asyncio
async def test_export_xlsx_sheets(monkeypatch):
    base = 1700000000
    series = {
        "system.cpu.util[,idle,avg1]": _series(base, 60, 30, lambda i: 95 if i % 7 == 0 else 40),
        "vfs.fs.size[/,pused]": _series(base, 60, 30, lambda i: 96 if i == 10 else 55),
        "net.if.in[eth0]": _series(base, 60, 30, lambda i: 1000 + i * 10),
    }
    client = FakeClient(series)
    monkeypatch.setattr(svc.zabbix_service, "get_zabbix_client",
                        lambda db: _async_return(client))
    content, filename = await svc.export_xlsx(None, "1", base, base + 30 * 60)

    assert filename.startswith("runtime_web01_")
    assert filename.endswith(".xlsx")
    assert content[:2] == b"PK"  # xlsx 是 zip 包
    with ZipFile(io.BytesIO(content)) as zf:
        wb_xml = zf.read("xl/workbook.xml").decode("utf-8")
        assert "汇总分析" in wb_xml
        assert "原始指标数据" in wb_xml
        assert "异常点明细" in wb_xml
        assert "数据缺口" in wb_xml


@pytest.mark.asyncio
async def test_analyze_hosts_multi_and_error_isolation(monkeypatch):
    base = 1700000000

    class TwoHostClient(FakeClient):
        async def get_host(self, host_id: str):
            if host_id == "bad":
                return None  # 触发 host_not_found
            return {"host_id": host_id, "host": f"h{host_id}", "name": f"H-{host_id}",
                    "ip": "10.0.0.1"}

    client = TwoHostClient({"vm.memory.size[pused]": _series(base, 60, 20, lambda i: 50.0)})
    monkeypatch.setattr(svc.zabbix_service, "get_zabbix_client",
                        lambda db: _async_return(client))
    bundle = await svc.analyze_hosts(None, ["1", "bad"], base, base + 1200)

    assert len(bundle["results"]) == 2
    assert bundle["results"][0]["overall"]["status"] == "normal"
    assert bundle["results"][1].get("error")
    assert "未找到主机" in bundle["results"][1]["error"]


@pytest.mark.asyncio
async def test_html_report_and_pdf_print(monkeypatch):
    base = 1700000000
    series = {
        "system.cpu.util[,idle,avg1]": _series(base, 60, 30, lambda i: 92 if i == 5 else 40),
        "vm.memory.size[pused]": _series(base, 60, 30, lambda i: 60.0),
    }
    client = FakeClient(series)
    monkeypatch.setattr(svc.zabbix_service, "get_zabbix_client",
                        lambda db: _async_return(client))
    bundle = await svc.analyze_hosts(None, ["1"], base, base + 30 * 60)

    html = svc.build_html_report(bundle["window"], bundle["results"])
    assert "MYOPS 服务器运行分析报告" in html
    assert "Web-01" in html
    assert "<svg" in html and "<polyline" in html  # 内联 SVG 趋势图
    assert "90%" in html and "95%" in html  # 阈值线说明
    assert "window.print" not in html       # html 模式不含打印脚本

    pdf_html = svc.build_html_report(bundle["window"], bundle["results"], auto_print=True)
    assert "window.print()" in pdf_html


@pytest.mark.asyncio
async def test_export_hosts_xlsx_multi_sheets(monkeypatch):
    base = 1700000000
    series = {
        "vm.memory.size[pused]": _series(base, 60, 20, lambda i: 50.0),
        "proc.num[]": _series(base, 60, 20, lambda i: 100.0),
    }
    client = FakeClient(series)
    monkeypatch.setattr(svc.zabbix_service, "get_zabbix_client",
                        lambda db: _async_return(client))
    content, filename = await svc.export_hosts_xlsx(
        None, ["1", "2"], base, base + 20 * 60)

    assert "web01-web01" in filename  # FakeClient 所有主机同名 web01
    with ZipFile(io.BytesIO(content)) as zf:
        wb_xml = zf.read("xl/workbook.xml").decode("utf-8")
        assert "总览" in wb_xml          # 多主机首 Sheet 为总览
        assert "1-web01 汇总分析" in wb_xml
        assert "2-web01 汇总分析" in wb_xml


@pytest.mark.asyncio
async def test_too_many_hosts_rejected(monkeypatch):
    base = 1700000000
    client = FakeClient({"vm.memory.size[pused]": _series(base, 60, 5, lambda i: 50.0)})
    monkeypatch.setattr(svc.zabbix_service, "get_zabbix_client",
                        lambda db: _async_return(client))
    ids = [str(i) for i in range(11)]
    with pytest.raises(BizError):
        await svc.analyze_hosts(None, ids, base, base + 300)


class _Completed:
    def __init__(self, value):
        self._value = value

    def __await__(self):
        if False:
            yield
        return self._value


def _async_return(value):
    return _Completed(value)
