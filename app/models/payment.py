import uuid
from datetime import date

from sqlalchemy import BigInteger, Date, ForeignKey, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Audited, Base, UUIDPk, schema_name

SCHEMA = schema_name()


class FacilitySite(UUIDPk, Audited, Base):
    """S2-IAM 接口桩：站点（会所）主数据，真实环境由 IAM/场地模块提供。"""

    __tablename__ = "facility_sites"
    __table_args__ = {"schema": SCHEMA}

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)


class Enterprise(UUIDPk, Audited, Base):
    """会员企业（虚构数据）。"""

    __tablename__ = "member_enterprises"
    __table_args__ = {"schema": SCHEMA}

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    member_no: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    site_code: Mapped[str | None] = mapped_column(String(32), nullable=True)


class Contract(UUIDPk, Audited, Base):
    """会员合同：承载招商顾问 / 会员经理 / 企业付费通知联系人。"""

    __tablename__ = "member_contracts"
    __table_args__ = {"schema": SCHEMA}

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    enterprise_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    contract_no: Mapped[str] = mapped_column(String(64), nullable=False)
    leasing_advisor_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    member_manager_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    finance_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    ops_supervisor_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    enterprise_contact_wecom: Mapped[str | None] = mapped_column(String(64))
    enterprise_contact_name: Mapped[str | None] = mapped_column(String(64))


class FinanceItem(UUIDPk, Audited, Base):
    """收费项：一期的应收计划，金额单位为分。"""

    __tablename__ = "finance_items"
    __table_args__ = {"schema": SCHEMA}

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    contract_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.member_contracts.id"), nullable=False
    )
    item_no: Mapped[str] = mapped_column(String(64), nullable=False)
    fee_type_code: Mapped[str] = mapped_column(String(32), nullable=False)
    fee_type_name: Mapped[str] = mapped_column(String(64), nullable=False)
    total_amount_fen: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'active'"))

    installments: Mapped[list["InstallmentItem"]] = relationship(back_populates="item")


class InstallmentItem(UUIDPk, Audited, Base):
    """分期：一条分期就是一个应收节点，对应一个到期日。"""

    __tablename__ = "installment_items"
    __table_args__ = {"schema": SCHEMA}

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{SCHEMA}.finance_items.id"), nullable=False
    )
    period_no: Mapped[int] = mapped_column(nullable=False)
    amount_fen: Mapped[int] = mapped_column(BigInteger, nullable=False)
    received_fen: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    waived_fen: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"))
    due_date: Mapped[date | None] = mapped_column(Date)
    billing_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'open'"))

    item: Mapped[FinanceItem] = relationship(back_populates="installments")


class OrgUser(UUIDPk, Base):
    """S2-IAM 接口桩：员工账号。"""

    __tablename__ = "org_users"
    __table_args__ = {"schema": SCHEMA}

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    account: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False)
    wecom_userid: Mapped[str | None] = mapped_column(String(64))


class UserRoleBinding(UUIDPk, Audited, Base):
    """S2-IAM 接口桩：用户-角色-站点数据范围绑定。"""

    __tablename__ = "user_role_bindings"
    __table_args__ = (
        UniqueConstraint("user_id", "role_code", "site_id", name="uq_user_role_bindings_scope"),
        {"schema": SCHEMA},
    )

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    role_code: Mapped[str] = mapped_column(String(32), nullable=False)
    site_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))


class EmployeeSeat(UUIDPk, Base):
    """S2-IAM 接口桩：业务员与站点的归属（招商顾问按站点兜底取人）。"""

    __tablename__ = "employee_seats"
    __table_args__ = {"schema": SCHEMA}

    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    seat_type: Mapped[str] = mapped_column(String(32), nullable=False)