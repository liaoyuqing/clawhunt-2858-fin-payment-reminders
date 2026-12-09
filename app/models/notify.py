import uuid
from datetime import datetime

from sqlalchemy import DateTime, Integer, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPk, schema_name

SCHEMA = schema_name()


class WecomMessageLog(UUIDPk, Base):
    """企业微信应用消息调用台账：桩与真实客户端都写，用于审计"发了几次"。"""

    __tablename__ = "wecom_message_logs"
    __table_args__ = {"schema": SCHEMA}

    org_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    outbox_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    transport: Mapped[str] = mapped_column(String(16), nullable=False)
    msg_type: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'markdown'"))
    touser: Mapped[str] = mapped_column(String(512), nullable=False)
    msgid: Mapped[str | None] = mapped_column(String(64))
    errcode: Mapped[int | None] = mapped_column(Integer)
    errmsg: Mapped[str | None] = mapped_column(String(256))
    content: Mapped[str] = mapped_column(String(4096), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
