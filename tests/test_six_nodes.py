"""AC1：6 条分期覆盖 6 个提醒节点，每个节点收件人断言。"""
from datetime import timedelta

from sqlalchemy import select

from app.jobs.payment_reminders import run
from app.models import OutboxNotification, ReminderLog
from tests.conftest import TODAY, make_installment

ADVISOR, MANAGER, FINANCE, OPS = "wx-adv01", "wx-mgr01", "wx-fin01", "wx-ops01"


def test_six_nodes_recipients(session, org_id, six_installments, stub_client, journal):
    res = run(session, org_id=org_id, today=TODAY, client=stub_client)
    by_node = {d["node"]: d for d in res.details if d.get("recipients")}
    expected_nodes = ["due_D7", "due_D3", "due_D0", "overdue_D1", "overdue_D7", "overdue_D15"]
    assert sorted(by_node) == sorted(expected_nodes)
    assert res.sent == 6
    assert res.considered == 6
    assert len({d["installment"] for d in by_node.values()}) == 6

    for node in ("due_D7", "due_D3", "due_D0"):
        assert set(by_node[node]["recipients"]) == {ADVISOR, MANAGER}, node
        assert by_node[node]["cc"] == [], node
    for node in ("overdue_D1", "overdue_D7"):
        assert set(by_node[node]["recipients"]) == {ADVISOR, MANAGER, FINANCE}, node
        assert by_node[node]["cc"] == [], node
    assert set(by_node["overdue_D15"]["recipients"]) == {ADVISOR, MANAGER, FINANCE}
    assert by_node["overdue_D15"]["cc"] == [OPS]

    logs = session.scalars(
        select(ReminderLog).where(ReminderLog.org_id == org_id)
    ).all()
    assert len(logs) == 6
    assert sorted(log.rule_code for log in logs) == sorted(expected_nodes)
    assert len(stub_client.calls) == 7  # 6 条主发 + 1 条抄送运营主管
    for node in expected_nodes:
        journal(event="node", node=node, recipients=sorted(by_node[node]["recipients"]),
                cc=sorted(by_node[node]["cc"]), amount_due=by_node[node]["amount_due"])


def test_member_notices_only_on_flagged_nodes(session, org_id, six_installments, stub_client):
    res = run(session, org_id=org_id, today=TODAY, client=stub_client)
    assert res.member_notices == 5
    member_rules = {
        r.rule_code
        for r in session.scalars(
            select(OutboxNotification).where(OutboxNotification.audience == "member")
        )
    }
    assert member_rules == {"due_D3", "due_D0", "overdue_D1", "overdue_D7", "overdue_D15"}


def test_non_reminder_day_sends_nothing(session, org_id, site, enterprise, stub_client):
    _, contract = enterprise
    make_installment(session, org_id, site, contract, period_no=1, amount_fen=1000,
                     due_date=TODAY + timedelta(days=5))
    res = run(session, org_id=org_id, today=TODAY, client=stub_client)
    assert res.sent == 0
    assert stub_client.calls == []


def test_null_due_date_is_skipped_with_warning(session, org_id, site, enterprise, stub_client):
    _, contract = enterprise
    make_installment(session, org_id, site, contract, period_no=1, amount_fen=1000, due_date=None)
    res = run(session, org_id=org_id, today=TODAY, client=stub_client)
    assert res.sent == 0
    assert any("due_date is null" in w for w in res.warnings)


def test_settled_waived_cancelled_are_not_reminded(session, org_id, site, enterprise, stub_client):
    _, contract = enterprise
    make_installment(session, org_id, site, contract, period_no=1, amount_fen=1000,
                     due_date=TODAY, billing_status="settled")
    make_installment(session, org_id, site, contract, period_no=2, amount_fen=1000,
                     due_date=TODAY, billing_status="waived")
    make_installment(session, org_id, site, contract, period_no=3, amount_fen=1000,
                     due_date=TODAY, billing_status="cancelled")
    make_installment(session, org_id, site, contract, period_no=4, amount_fen=1000,
                     due_date=TODAY, received_fen=1000)
    make_installment(session, org_id, site, contract, period_no=5, amount_fen=1000,
                     due_date=TODAY, item_status="cancelled")
    res = run(session, org_id=org_id, today=TODAY, client=stub_client)
    assert res.sent == 0
    assert stub_client.calls == []
    assert session.scalars(
        select(ReminderLog).where(ReminderLog.org_id == org_id)
    ).all() == []


def test_site_override_replaces_rule_row(session, org_id, site, enterprise, stub_client):
    from app.models import PaymentReminderRule
    from app.services.reminder.rules import resolve_rules

    session.add(
        PaymentReminderRule(
            org_id=org_id, site_id=site.id, rule_code="overdue_D15", day_offset=15,
            recipients=["finance"], cc_recipients=[], member_notice=False, sort_no=60,
        )
    )
    session.flush()
    rules = {r.rule_code: r for r in resolve_rules(session, org_id, site.id)}
    assert rules["overdue_D15"].recipients == ("finance",)
    assert rules["overdue_D15"].cc_recipients == ()
    assert rules["due_D7"].site_id is None  # 未覆写节点仍取全局默认


def test_migration_creates_tables_and_unique_indexes(engine, schema):
    from sqlalchemy import text

    with engine.connect() as conn:
        ddl = conn.execute(
            text(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = :s"
            ),
            {"s": schema},
        ).scalars().all()
        idx = conn.execute(
            text("SELECT indexname FROM pg_indexes WHERE schemaname = :s"),
            {"s": schema},
        ).scalars().all()
        version = conn.execute(text("SELECT version()")).scalar()
    for table in ("payment_reminder_rules", "reminder_logs", "outbox_notifications",
                  "member_payment_notices", "wecom_message_logs"):
        assert table in ddl
    assert "uq_reminder_logs_item_rule" in idx
    assert "uq_outbox_notifications_source" in idx
    assert version.startswith("PostgreSQL 16")