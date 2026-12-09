"""AC4：消息中的金额与分期金额一致，格式为两位小数。"""
import re
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.jobs.payment_reminders import run
from app.models import OutboxNotification, WecomMessageLog
from app.services.reminder.money import fen_to_yuan
from app.services.reminder.templates import ReminderContext, render_internal, render_member
from tests.conftest import TODAY


@pytest.mark.parametrize(
    "fen,text",
    [
        (123456, "1234.56"),
        (0, "0.00"),
        (100, "1.00"),
        (99, "0.99"),
        (6005, "60.05"),
        (5999, "59.99"),
        (100000000, "1000000.00"),
        (-12345, "-123.45"),
    ],
)
def test_fen_to_yuan(fen, text):
    assert fen_to_yuan(fen) == text


def test_no_float_drift_on_repeating_cents():
    bad = [f for f in range(1, 2000) if fen_to_yuan(f) != f"{Decimal(f) / Decimal(100):.2f}"]
    assert bad == []


def test_context_matches_installment_amounts():
    ctx = ReminderContext(
        enterprise_name="云岭贸易（虚构）", period_no=3, fee_type_name="会员费",
        amount_due_fen=123456, amount_outstanding_fen=23456,
        due_date=date(2026, 12, 9), rule_code="due_D0",
        link_url="https://portal.example.internal/x",
    )
    title, body = render_internal(ctx)
    assert "应收金额：1234.56 元" in body
    assert "未收金额：234.56 元" in body
    assert "123456" not in body and "23456" not in body
    assert "2026-12-09" in body and "到期当天" in title


def test_member_template_amounts():
    ctx = ReminderContext(
        enterprise_name="云岭贸易（虚构）", period_no=2, fee_type_name="服务费",
        amount_due_fen=100, amount_outstanding_fen=0,
        due_date=date(2026, 12, 12), rule_code="due_D3",
        link_url="https://portal.example.internal/y",
    )
    title, body = render_member(ctx)
    assert "1.00 元" in body and "0.00 元" in body
    assert title == "【付款通知】服务费"


def test_six_sends_amount_match_installments(session, org_id, six_installments, stub_client):
    res = run(session, org_id=org_id, today=TODAY, client=stub_client)
    assert res.sent == 6
    sent_details = {d["installment"]: d for d in res.details if d.get("recipients")}
    assert len(sent_details) == 6
    bodies = "\n".join(c["content"] for c in stub_client.calls)
    for _item, inst, amount_fen in six_installments:
        expected = f"{Decimal(amount_fen) / Decimal(100):.2f}"
        detail = sent_details[str(inst.id)]
        assert detail["amount_due_fen"] == amount_fen
        assert detail["amount_due"] == expected
        assert f"应收金额：{expected} 元" in bodies


@pytest.mark.usefixtures("utf8_text")
def test_persisted_message_log_keeps_two_decimals(session, org_id, six_installments, stub_client):
    run(session, org_id=org_id, today=TODAY, client=stub_client)
    logs = session.scalars(select(WecomMessageLog)).all()
    assert len(logs) == 6  # 六个节点各一条应用消息，多收件人一次发送
    rendered = "\n".join(log.content for log in logs)
    assert "应收金额：1234.56 元" in rendered
    assert "未收金额：1234.56 元" in rendered
    assert "应收金额：60.00 元" in rendered
    assert "应收金额：1.00 元" in rendered
    assert "应收金额：0.99 元" in rendered
    assert "应收金额：59.99 元" in rendered
    assert re.search(r"\d+\.\d(?!\d)", rendered) is None
    assert "e+" not in rendered


@pytest.mark.usefixtures("utf8_text")
def test_member_notice_snapshot_keeps_two_decimals(session, org_id, six_installments, stub_client):
    run(session, org_id=org_id, today=TODAY, client=stub_client)
    member_rows = session.scalars(
        select(OutboxNotification).where(OutboxNotification.audience == "member")
    ).all()
    assert len(member_rows) == 5
    joined = "\n".join(r.content for r in member_rows)
    for amount in ("60.00", "1.00", "0.99", "1000000.00", "59.99"):
        assert f"应付 {amount} 元" in joined
    assert re.search(r"\d+\.\d(?!\d)", joined) is None