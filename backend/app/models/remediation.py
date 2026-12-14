"""自动处置执行记录（Runbook 执行计划与审计）。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class RemediationAction(Base, TimestampMixin):
    """一次「AI 分析 → Runbook 执行计划 → 人工确认执行」的完整记录。"""

    __tablename__ = "remediation_actions"

    id: Mapped[int] = mapped_column(primary_key=True)
    alert_id: Mapped[int] = mapped_column(
        ForeignKey("alerts.id", ondelete="CASCADE"), index=True
    )
    report_id: Mapped[int | None] = mapped_column(
        ForeignKey("reports.id", ondelete="SET NULL"), nullable=True, index=True
    )

    # Runbook 白名单标识与快照
    runbook_id: Mapped[str] = mapped_column(String(64), index=True)
    runbook_name: Mapped[str] = mapped_column(String(128), default="")
    risk: Mapped[str] = mapped_column(String(16), default="low")
    zabbix_script: Mapped[str] = mapped_column(String(128), default="")

    # 目标主机与参数（执行时以快照为准，避免告警后续变化影响审计）
    targets: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    precheck: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)

    # pending / executing / success / failed / cancelled
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    result: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    error: Mapped[str] = mapped_column(Text, default="")

    triggered_by: Mapped[str] = mapped_column(String(16), default="manual")  # manual / ai
    executed_by: Mapped[str] = mapped_column(String(64), default="")
    executed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
