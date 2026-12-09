"""pytest 夹具：真 PostgreSQL 16 + 独立 schema + 外层事务回滚。

DATABASE_URL 只从环境变量读取；每个测试在嵌套事务里跑，结束后 rollback，跑完库内残留表 0。
"""
import json
import os
import uuid
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from app.models import (
    Contract, EmployeeSeat, Enterprise, FacilitySite, FinanceItem, InstallmentItem,
    OrgUser, UserRoleBinding,
)
from migrations.runner import alembic_config
from alembic import command

TODAY = date(2026, 12, 9)


def _database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is not set (PostgreSQL 16 required)")
    return url


BUSINESS_TABLES = (
    "member_payment_notices",
    "wecom_message_logs",
    "outbox_notifications",
    "reminder_logs",
    "installment_items",
    "finance_items",
    "member_contracts",
    "member_enterprises",
    "user_role_bindings",
    "employee_seats",
    "org_users",
    "facility_sites",
)


def clean_tables(conn, schema: str) -> None:
    """清空业务数据（含并发用例已提交的行）与 site 级规则覆写，保留全局规则。"""
    names = ", ".join(f'"{schema}".{t}' for t in BUSINESS_TABLES)
    conn.exec_driver_sql(f"TRUNCATE {names} RESTART IDENTITY CASCADE")
    conn.exec_driver_sql(f'DELETE FROM "{schema}".payment_reminder_rules WHERE site_id IS NOT NULL')


@pytest.fixture(scope="session")
def schema() -> str:
    name = os.environ.get("PAYMENT_REMINDER_SCHEMA", "payrem_test")
    os.environ["PAYMENT_REMINDER_SCHEMA"] = name
    return name


@pytest.fixture(scope="session", autouse=True)
def _db_gate(request):
    """纯函数用例（tests/offline/，不连库）不触发数据库夹具；其余用例要求 DATABASE_URL。

    pytest 对 session 级 autouse 夹具的解析先于用例自身的跳过判断，
    所以这里显式按用例路径放行，避免"没有 DATABASE_URL 就跑不了纯函数用例"。
    """
    if "/tests/offline/" in request.node.nodeid.replace("\\", "/"):
        return None
    return _database_url()


@pytest.fixture(scope="session", autouse=True)
def engine(schema):
    from app.db import models_loader  # noqa: F401
    from app.db.base import Base
    from app.models import (
        Contract, EmployeeSeat, Enterprise, FacilitySite, FinanceItem, InstallmentItem,
        OrgUser, UserRoleBinding,
    )

    url = _database_url()
    eng = create_engine(url, future=True)
    cfg = alembic_config(schema, url)
    command.upgrade(cfg, "head")
    with eng.begin() as conn:
        conn.execute(text(f'DELETE FROM "{schema}".payment_reminder_rules WHERE site_id IS NOT NULL'))
    # S2-IAM / 合同 / 企业 的接口桩表不在本单迁移范围内，按 metadata 就地建
    Base.metadata.create_all(
        eng,
        tables=[
            FacilitySite.__table__, Enterprise.__table__, Contract.__table__,
            FinanceItem.__table__, InstallmentItem.__table__, OrgUser.__table__,
            UserRoleBinding.__table__, EmployeeSeat.__table__,
        ],
        checkfirst=True,
    )
    yield eng
    # 会话收尾：先清并发用例真正提交的业务数据，再 clean_tables，最后 leak-check
    with eng.begin() as conn:
        clean_tables(conn, schema)
    with eng.connect() as conn:
        tables = conn.execute(
            text("SELECT table_name FROM information_schema.tables WHERE table_schema = :s"),
            {"s": schema},
        ).scalars().all()
    print(f"\n[leak-check] schema={schema} residual_tables={sorted(tables)}")
    eng.dispose()


@pytest.fixture()
def conn(engine, schema):
    """用例数据库连接 + 外层事务；用例结束整体回滚，避免并发用例互相污染。"""
    with engine.connect() as connection:
        outer = connection.begin()
        connection.exec_driver_sql(f'SET search_path TO "{schema}", public')
        try:
            yield connection
        finally:
            outer.rollback()


@pytest.fixture()
def utf8_text(session):
    """保证本用例对 Text 列的读写按 UTF8 进行（实例默认编码为 WIN936）。"""
    session.execute(text("SET LOCAL client_encoding = 'UTF8'"))
    yield


@pytest.fixture()
def session(conn, schema):
    db = Session(bind=conn, expire_on_commit=False, future=True)
    db.execute(text(f'SET search_path TO "{schema}", public'))
    yield db
    db.close()


@pytest.fixture()
def org_id() -> uuid.UUID:
    return uuid.uuid4()


@pytest.fixture()
def site(session, org_id):
    row = FacilitySite(org_id=org_id, code="BJ01", name="滨江会所（虚构）")
    session.add(row)
    session.flush()
    return row


@pytest.fixture()
def staff(session, org_id, site):
    """S2-IAM 接口桩：4 个员工 + 角色绑定（全部落在同一个站点）。"""
    people = {}
    for key, role, account, name in (
        ("advisor", "leasing_advisor", "adv01", "招商 周其（虚构）"),
        ("manager", "member_manager", "mgr01", "会员经理 林禾（虚构）"),
        ("finance", "finance", "fin01", "财务 何澈（虚构）"),
        ("ops", "ops_supervisor", "ops01", "运营 邵远（虚构）"),
    ):
        user = OrgUser(
            org_id=org_id, account=account, display_name=name,
            wecom_userid=f"wx-{account}",
        )
        session.add(user)
        session.flush()
        session.add(UserRoleBinding(org_id=org_id, user_id=user.id, role_code=role, site_id=site.id))
        people[key] = user
    session.flush()
    return people


@pytest.fixture()
def enterprise(session, org_id, site, staff):
    ent = Enterprise(org_id=org_id, site_id=site.id, member_no="M-0001", name="云岭贸易（虚构）", site_code=site.code)
    session.add(ent)
    session.flush()
    contract = Contract(
        org_id=org_id, site_id=site.id, enterprise_id=ent.id, contract_no="C-2026-0001",
        leasing_advisor_user_id=staff["advisor"].id,
        member_manager_user_id=staff["manager"].id,
        finance_user_id=staff["finance"].id,
        ops_supervisor_user_id=staff["ops"].id,
        enterprise_contact_wecom="ext-contact-0001",
        enterprise_contact_name="企业对接人（虚构）",
    )
    session.add(contract)
    session.flush()
    return ent, contract


@pytest.fixture()
def journal(tmp_path, monkeypatch):
    """任务与确认接口的逐步台账（jsonl），供 `pytest -m evidence -s` 打印真实计数。"""
    path = tmp_path / "journal.jsonl"

    def write(**event):
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")

    def read():
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]

    write.read = read
    write.path = path
    return write


def make_installment(session, org_id, site, contract, *, period_no, amount_fen, due_date,
                     received_fen=0, waived_fen=0, billing_status="open", fee_type="会员费",
                     item_status="active"):
    item = FinanceItem(
        org_id=org_id, site_id=site.id, contract_id=contract.id,
        item_no=f"FI-{period_no:04d}", fee_type_code="MEMBERSHIP", fee_type_name=fee_type,
        total_amount_fen=amount_fen, status=item_status,
    )
    session.add(item)
    session.flush()
    inst = InstallmentItem(
        org_id=org_id, site_id=site.id, item_id=item.id, period_no=period_no,
        amount_fen=amount_fen, received_fen=received_fen, waived_fen=waived_fen,
        due_date=due_date, billing_status=billing_status,
    )
    session.add(inst)
    session.flush()
    return item, inst


@pytest.fixture()
def six_installments(session, org_id, site, enterprise):
    """6 条分期各命中一个提醒节点（今天 2026-12-09，Asia/Shanghai）。"""
    _, contract = enterprise
    plan = (
        (1, 123456, TODAY + timedelta(days=7)),
        (2, 6000, TODAY + timedelta(days=3)),
        (3, 100, TODAY),
        (4, 99, TODAY - timedelta(days=1)),
        (5, 100000000, TODAY - timedelta(days=7)),
        (6, 5999, TODAY - timedelta(days=15)),
    )
    out = []
    for period_no, amount_fen, due in plan:
        item, inst = make_installment(
            session, org_id, site, contract,
            period_no=period_no, amount_fen=amount_fen, due_date=due,
        )
        out.append((item, inst, amount_fen))
    return out


@pytest.fixture()
def stub_client():
    from app.services.notify.wecom import StubWecomClient

    return StubWecomClient()


@pytest.fixture()
def tz():
    return ZoneInfo("Asia/Shanghai")


@pytest.fixture()
def now(tz):
    return datetime(2026, 12, 9, 9, 30, tzinfo=tz)


@pytest.fixture(scope="session", autouse=True)
def global_rules(engine, schema):
    """迁移在全局规则（site_id IS NULL）上落种子；本单每个用例自造租户，这里补齐一套全局规则。"""
    from app.models import PaymentReminderRule
    from app.services.reminder.rules import DEFAULT_RULES

    with Session(bind=engine, expire_on_commit=False, future=True) as seed_session:
        seed_session.execute(text(f'SET search_path TO "{schema}", public'))
        existing = set(
            seed_session.scalars(
                text(f'SELECT rule_code FROM "{schema}".payment_reminder_rules WHERE site_id IS NULL').columns(rule_code=__import__("sqlalchemy").String)
            )
        )
        for code, offset, recipients, cc, member_notice, sort_no in DEFAULT_RULES:
            if code in existing:
                continue
            seed_session.add(
                PaymentReminderRule(
                    org_id=uuid.uuid4(), site_id=None, rule_code=code, day_offset=offset,
                    recipients=list(recipients), cc_recipients=list(cc),
                    member_notice=member_notice, sort_no=sort_no,
                )
            )
        seed_session.commit()
    yield