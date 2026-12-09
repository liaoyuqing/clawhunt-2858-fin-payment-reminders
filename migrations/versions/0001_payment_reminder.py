"""payment reminder rules / reminder logs / outbox + member notices

Revision ID: 0001_payment_reminder
Revises:
"""
import os

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = '0001_payment_reminder'
down_revision = None
branch_labels = None
depends_on = None


def _schema() -> str:
    from alembic import context

    return context.config.get_main_option("version_table_schema") or "public"


def upgrade() -> None:
    op.create_table(
        "payment_reminder_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True)),
        sa.Column("rule_code", sa.String(32), nullable=False),
        sa.Column("day_offset", sa.Integer(), nullable=False),
        sa.Column("recipients", postgresql.ARRAY(sa.String(32)), nullable=False),
        sa.Column("cc_recipients", postgresql.ARRAY(sa.String(32)), nullable=False, server_default=sa.text("'{}'::varchar[]")),
        sa.Column("member_notice", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("sort_no", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", postgresql.UUID(as_uuid=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True)),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("rule_code IN ('due_D7','due_D3','due_D0','overdue_D1','overdue_D7','overdue_D15')", name="ck_payment_reminder_rules_code"),
        sa.UniqueConstraint("site_id", "rule_code", name="uq_payment_reminder_rules_site_rule"),
        schema=_schema(),
    )
    op.create_index("ix_payment_reminder_rules_scope", "payment_reminder_rules", ["org_id", "site_id", "rule_code"], schema=_schema())

    op.create_table(
        "reminder_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("rule_code", sa.String(32), nullable=False),
        sa.Column("installment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("reminder_date", sa.Date(), nullable=False),
        sa.Column("channel", sa.String(16), nullable=False, server_default=sa.text("'wecom'")),
        sa.Column("recipients", postgresql.ARRAY(sa.String(32)), nullable=False),
        sa.Column("cc_recipients", postgresql.ARRAY(sa.String(32)), nullable=False, server_default=sa.text("'{}'::varchar[]")),
        sa.Column("message_preview", sa.String(512), nullable=False, server_default=sa.text("''")),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("item_id", "rule_code", name="uq_reminder_logs_item_rule"),
        schema=_schema(),
    )
    op.create_index("ix_reminder_logs_sent_at", "reminder_logs", ["sent_at"], schema=_schema())

    op.create_table(
        "outbox_notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("source_type", sa.String(32), nullable=False),
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("rule_code", sa.String(32), nullable=False),
        sa.Column("audience", sa.String(16), nullable=False),
        sa.Column("recipients", postgresql.ARRAY(sa.String(32)), nullable=False),
        sa.Column("title", sa.String(128), nullable=False),
        sa.Column("content", sa.String(2048), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("confirmed_by", postgresql.UUID(as_uuid=True)),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
        sa.Column("sent_at", sa.DateTime(timezone=True)),
        sa.Column("send_result", sa.String(256)),
        sa.CheckConstraint("audience IN ('internal','member')", name="ck_outbox_notifications_audience"),
        sa.CheckConstraint("status IN ('pending_confirm','sent','expired','failed')", name="ck_outbox_notifications_status"),
        sa.CheckConstraint("status <> 'sent' OR audience = 'internal' OR confirmed_by IS NOT NULL", name="ck_outbox_member_requires_confirm"),
        sa.UniqueConstraint("source_type", "source_id", "rule_code", "audience", name="uq_outbox_notifications_source"),
        schema=_schema(),
    )
    op.create_index("ix_outbox_notifications_status", "outbox_notifications", ["status"], schema=_schema())

    op.create_table(
        "member_payment_notices",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("notice_no", sa.String(40), nullable=False, unique=True),
        sa.Column("item_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("installment_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("rule_code", sa.String(32), nullable=False),
        sa.Column("enterprise_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("member_manager_user_id", postgresql.UUID(as_uuid=True)),
        sa.Column("amount_due_fen", sa.BigInteger(), nullable=False),
        sa.Column("amount_outstanding_fen", sa.BigInteger(), nullable=False),
        sa.Column("due_date", sa.Date()),
        sa.Column("payload_json", sa.String(4096), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default=sa.text("'pending_confirm'")),
        sa.Column("outbox_id", postgresql.UUID(as_uuid=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_by", postgresql.UUID(as_uuid=True)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True)),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        schema=_schema(),
    )

    op.create_table(
        "wecom_message_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id", postgresql.UUID(as_uuid=True)),
        sa.Column("outbox_id", postgresql.UUID(as_uuid=True)),
        sa.Column("transport", sa.String(16), nullable=False),
        sa.Column("msg_type", sa.String(16), nullable=False, server_default=sa.text("'markdown'")),
        sa.Column("touser", sa.String(512), nullable=False),
        sa.Column("msgid", sa.String(64)),
        sa.Column("errcode", sa.Integer()),
        sa.Column("errmsg", sa.String(256)),
        sa.Column("content", sa.String(4096), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        schema=_schema(),
    )

    _seed_global_rules()

# 全局默认规则（site_id 为空）在 upgrade 末尾落库：ORG_ID 环境变量有值时归属该租户，
# 否则写平台默认行（org_id 为空）。站点级覆写由业务侧按需插入，整行替换同 rule_code。
GLOBAL_RULES = (
    ("due_D7", -7, ["leasing_advisor", "member_manager"], [], False, 10),
    ("due_D3", -3, ["leasing_advisor", "member_manager"], [], True, 20),
    ("due_D0", 0, ["leasing_advisor", "member_manager"], [], True, 30),
    ("overdue_D1", 1, ["leasing_advisor", "member_manager", "finance"], [], True, 40),
    ("overdue_D7", 7, ["leasing_advisor", "member_manager", "finance"], [], True, 50),
    ("overdue_D15", 15, ["leasing_advisor", "member_manager", "finance"], ["ops_supervisor"], True, 60),
)


def _seed_global_rules() -> None:
    # 租户号只从环境变量注入（迁移不读配置文件）；缺省则写平台默认行，org_id 为空
    org_uuid = os.environ.get("ORG_ID") or None
    stmt = sa.text(
        'INSERT INTO "%s".payment_reminder_rules '
        "(org_id, site_id, rule_code, day_offset, recipients, cc_recipients, member_notice, sort_no) "
        "SELECT CAST(:org AS uuid), NULL, :code, :offset, :rcpt, :cc, :mn, :sn "
        "WHERE NOT EXISTS (SELECT 1 FROM \"%s\".payment_reminder_rules "
        "WHERE rule_code = :code AND site_id IS NULL AND org_id IS NOT DISTINCT FROM CAST(:org AS uuid))"
        % (_schema(), _schema())
    )
    for code, offset, recipients, cc, member_notice, sort_no in GLOBAL_RULES:
        op.execute(
            stmt.bindparams(
                org=org_uuid,
                code=code,
                offset=offset,
                rcpt=recipients,
                cc=cc,
                mn=member_notice,
                sn=sort_no,
            )
        )

def downgrade() -> None:
    for table in (
        "wecom_message_logs",
        "member_payment_notices",
        "outbox_notifications",
        "reminder_logs",
        "payment_reminder_rules",
    ):
    # 全局默认规则不属于任何租户：只在 org_id 未设置时落库（单租户库），多租户由各行自行建规则

        op.drop_table(table, schema=_schema())
