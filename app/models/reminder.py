import uuid
from datetime import date, datetime

from sqlalchemy import (
    BigInteger, Boolean, Date, DateTime, ForeignKey, Index, Integer, String,
    UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Audited, Base, UUIDPk, schema_name

SCHEMA = schema_name()


class RuleCodeNode:
    """六节点常量：节点码 → 相对到期日的偏移（负数为到期前）。"""

    DUE_D7 = "due_D7"
    DUE_D3 = "due_D3"
    DUE_D0 = "due_D0"
    OVERDUE_D1 = "overdue_D1"
    OVERDUE_D7 = "overdue_D7"
    OVERDUE_D15 = "overdue_D15"

    ALL = (DUE_D7, DUE_D3, DUE_D0, OVERDUE_D1, OVERDUE_D7, OVERDUE_D15)
    OFFSETS = {
        DUE_D7: -7,
        DUE_D3: -3,
        DUE_D0: 0,
        OVERDUE_D1: 1,
        OVERDUE_D7: 7,
        OVERDUE_D15: 15,
    }


class PaymentReminderRule(UUIDPk, Audited, Base):
    """提醒规则配置表；site_id 为空表示全局默认，非空表示按站点覆写。"""

    __tablename__ = "payment_reminder_rules"
    __table_args__ = (
        UniqueConstraint("site_id", "rule_code", name="uq_payment_reminder_rules_site_rule"),
        {"schema": SCHEMA},
    )

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    rule_code: Mapped[str] = mapped_column(String(32), nullable=False)
    day_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    recipients: Mapped[list[str]] = mapped_column(ARRAY(String(32)), nullable=False)
    cc_recipients: Mapped[list[str]] = mapped_column(
        ARRAY(String(32)), nullable=False, server_default=text("'{}'::varchar[]")
    )
    member_notice: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    sort_no: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))


class ReminderLog(UUIDPk, Base):
    """发送台账：(item_id, rule_code) 唯一，唯一索引即去重闸门。"""

    __tablename__ = "reminder_logs"
    __table_args__ = (
        UniqueConstraint("item_id", "rule_code", name="uq_reminder_logs_item_rule"),
        Index("ix_reminder_logs_sent_at", "sent_at"),
        {"schema": SCHEMA},
    )

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    rule_code: Mapped[str] = mapped_column(String(32), nullable=False)
    installment_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    reminder_date: Mapped[date] = mapped_column(Date, nullable=False)
    channel: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'wecom'"))
    recipients: Mapped[list[str]] = mapped_column(ARRAY(String(32)), nullable=False)
    cc_recipients: Mapped[list[str]] = mapped_column(
        ARRAY(String(32)), nullable=False, server_default=text("'{}'::varchar[]")
    )
    message_preview: Mapped[str] = mapped_column(String(512), nullable=False, server_default=text("''"))
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


class OutboxNotification(UUIDPk, Base):
    """待发通知：内部提醒直接 sent；会员付款通知必须 pending_confirm → confirmed。"""

    __tablename__ = "outbox_notifications"
    __table_args__ = (
        UniqueConstraint(
            "source_type", "source_id", "rule_code", "audience",
            name="uq_outbox_notifications_source",
        ),
        Index("ix_outbox_notifications_status", "status"),
        {"schema": SCHEMA},
    )

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    rule_code: Mapped[str] = mapped_column(String(32), nullable=False)
    audience: Mapped[str] = mapped_column(String(16), nullable=False)
    recipients: Mapped[list[str]] = mapped_column(ARRAY(String(32)), nullable=False)
    title: Mapped[str] = mapped_column(String(128), nullable=False)
    content: Mapped[str] = mapped_column(String(2048), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    send_result: Mapped[str | None] = mapped_column(String(256))


class MemberPaymentNotice(UUIDPk, Audited, Base):
    """会员付款通知单（对外单号与台账），payload 冻结生成时的金额快照。"""

    __tablename__ = "member_payment_notices"
    __table_args__ = {"schema": SCHEMA}

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    notice_no: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    installment_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    rule_code: Mapped[str] = mapped_column(String(32), nullable=False)
    enterprise_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    member_manager_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    amount_due_fen: Mapped[int] = mapped_column(BigInteger, nullable=False)
    amount_outstanding_fen: Mapped[int] = mapped_column(BigInteger, nullable=False)
    due_date: Mapped[date | None] = mapped_column(Date)
    payload_json: Mapped[str] = mapped_column(String(4096), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default=text("'pending_confirm'"))
    outbox_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))