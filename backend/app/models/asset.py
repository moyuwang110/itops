"""内置 CMDB（资产中心）模型：CI 类型、属性定义、CI 实例、关系、变更记录。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class CIType(Base, TimestampMixin):
    """CI 类型定义（内置 6 类 + 自定义类型）。"""

    __tablename__ = "ci_types"
    __table_args__ = (UniqueConstraint("code", name="uq_ci_type_code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), index=True)
    name: Mapped[str] = mapped_column(String(64), default="")
    icon: Mapped[str] = mapped_column(String(32), default="Box")
    # 身份字段名，用于生成 identity_key
    identity_attr: Mapped[str] = mapped_column(String(32), default="name")
    is_builtin: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    remark: Mapped[str] = mapped_column(String(512), default="")


class CIAttribute(Base, TimestampMixin):
    """CI 属性定义（字段名、中文别名、类型、所有权）。"""

    __tablename__ = "ci_attributes"
    __table_args__ = (
        UniqueConstraint("type_id", "name", name="uq_ci_attr_type_name"),
        Index("ix_ci_attr_type_sort", "type_id", "sort_order"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    type_id: Mapped[int] = mapped_column(Integer, index=True)
    name: Mapped[str] = mapped_column(String(64))
    alias: Mapped[str] = mapped_column(String(64), default="")
    # string / number / bool / date / enum / json
    data_type: Mapped[str] = mapped_column(String(16), default="string")
    # discovered / manual / both
    owner: Mapped[str] = mapped_column(String(16), default="manual")
    required: Mapped[bool] = mapped_column(Boolean, default=False)
    unique_flag: Mapped[bool] = mapped_column(Boolean, default=False)
    enum_options: Mapped[list[Any]] = mapped_column(JSON, default=list)
    searchable: Mapped[bool] = mapped_column(Boolean, default=False)
    show_in_list: Mapped[bool] = mapped_column(Boolean, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


class CIInstance(Base, TimestampMixin):
    """CI 实例：单一表 + JSON 属性，不按类型分表。"""

    __tablename__ = "ci_instances"
    __table_args__ = (
        UniqueConstraint("type_id", "identity_key", name="uq_ci_inst_type_identity"),
        Index("ix_ci_inst_type_status", "type_id", "status"),
        Index("ix_ci_inst_owner", "owner"),
        Index("ix_ci_inst_biz", "business_system"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    type_id: Mapped[int] = mapped_column(Integer, index=True)
    # 展示名（冗余，便于关键字搜索）
    name: Mapped[str] = mapped_column(String(255), index=True, default="")
    # 身份键：同类型内唯一，来源侧稳定标识（Zabbix host / vCenter mor）
    identity_key: Mapped[str] = mapped_column(String(255), default="")
    # in_use / idle / maintenance / missing / retired
    status: Mapped[str] = mapped_column(String(16), default="in_use", index=True)
    # manual / zabbix / vcenter / import
    source: Mapped[str] = mapped_column(String(16), default="manual", index=True)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    tags: Mapped[list[Any]] = mapped_column(JSON, default=list)
    business_system: Mapped[str] = mapped_column(String(128), default="", index=True)
    owner: Mapped[str] = mapped_column(String(64), default="", index=True)
    environment: Mapped[str] = mapped_column(String(32), default="", index=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    sync_source: Mapped[str] = mapped_column(String(16), default="")
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False)


class CIRelation(Base, TimestampMixin):
    """CI 之间的关系。"""

    __tablename__ = "ci_relations"
    __table_args__ = (
        UniqueConstraint("src_id", "dst_id", "relation_type", name="uq_ci_rel"),
        Index("ix_ci_rel_src", "src_id"),
        Index("ix_ci_rel_dst", "dst_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    src_id: Mapped[int] = mapped_column(Integer, index=True)
    dst_id: Mapped[int] = mapped_column(Integer, index=True)
    relation_type: Mapped[str] = mapped_column(String(32), default="", index=True)
    # 1.0 人工确认 / 0.7 IP 匹配 / 0.5 主机名匹配
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    # manual / inferred
    source: Mapped[str] = mapped_column(String(16), default="manual")
    remark: Mapped[str] = mapped_column(String(255), default="")


class CIChangeLog(Base, TimestampMixin):
    """CI 变更历史（字段级 diff）。"""

    __tablename__ = "ci_change_logs"
    __table_args__ = (
        Index("ix_ci_log_ci_created", "ci_id", "created_at"),
        Index("ix_ci_log_action", "action"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ci_id: Mapped[int] = mapped_column(Integer, index=True)
    ci_name: Mapped[str] = mapped_column(String(255), default="")
    ci_type: Mapped[str] = mapped_column(String(32), default="")
    # create / update / delete / restore / sync / import
    action: Mapped[str] = mapped_column(String(32), default="", index=True)
    field: Mapped[str] = mapped_column(String(64), default="")
    old_value: Mapped[str] = mapped_column(Text, default="")
    new_value: Mapped[str] = mapped_column(Text, default="")
    operator: Mapped[str] = mapped_column(String(64), default="system", index=True)
    detail: Mapped[str] = mapped_column(Text, default="")
