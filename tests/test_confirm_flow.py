"""AC3：会员付款通知在员工确认前不发送（outbox 为空），确认后发送 1 条。"""
from datetime import timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from app.api.crm.payment_notices import send_notice
from app.jobs.payment_reminders import run
from app.models import MemberPaymentNotice, OutboxNotification, UserRoleBinding
from app.services.authz import load_principal
from tests.conftest import TODAY


def _count_member_sent(session):
    return session.scalar(
        select(func.count()).select_from(OutboxNotification).where(
            OutboxNotification.audience == "member",
            OutboxNotification.status == "sent",
        )
    )


def _pending(session):
    return session.scalars(
        select(MemberPaymentNotice).where(MemberPaymentNotice.status == "pending_confirm")
        .order_by(MemberPaymentNotice.created_at)
    ).first()


def test_member_outbox_empty_before_confirm(session, org_id, six_installments, stub_client):
    res = run(session, org_id=org_id, today=TODAY, client=stub_client)
    assert res.member_notices == 5
    member_rows = session.scalars(
        select(OutboxNotification).where(OutboxNotification.audience == "member")
    ).all()
    assert len(member_rows) == 5
    assert all(r.status == "pending_confirm" for r in member_rows)
    assert _count_member_sent(session) == 0
    assert len(stub_client.calls) == 7  # 只有内部提醒与抄送，会员侧一条未发
    print(f"after job: member_outbox_sent={_count_member_sent(session)} ",
          f"pending={len(member_rows)} wecom_calls={len(stub_client.calls)}")


def test_confirm_sends_exactly_once(session, staff, six_installments, org_id, stub_client, monkeypatch):
    run(session, org_id=org_id, today=TODAY, client=stub_client)
    notice = _pending(session)
    calls_before = len(stub_client.calls)
    principal = load_principal(session, staff["manager"].id)
    monkeypatch.setattr("app.api.crm.payment_notices.build_client", lambda: stub_client)

    payload = send_notice(notice.id, principal=principal, session=session)
    session.flush()
    assert payload.status == "sent"
    assert len(stub_client.calls) == calls_before + 1
    assert stub_client.calls[-1]["touser"] == "ext-contact-0001"

    row = session.get(OutboxNotification, notice.outbox_id)
    assert row.status == "sent"
    assert row.confirmed_by == staff["manager"].id
    assert row.confirmed_at is not None
    assert _count_member_sent(session) == 1

    with pytest.raises(HTTPException) as exc:
        send_notice(notice.id, principal=principal, session=session)
    assert exc.value.status_code == 409
    assert exc.value.detail["code"] == "ALREADY_SENT"
    assert len(stub_client.calls) == calls_before + 1
    print(f"confirm: member_outbox_sent={_count_member_sent(session)} ",
          f"wecom_calls={len(stub_client.calls) - calls_before} second_confirm=409")


def test_confirm_forbidden_for_non_member_manager(session, staff, six_installments, org_id, stub_client, monkeypatch):
    run(session, org_id=org_id, today=TODAY, client=stub_client)
    notice = _pending(session)
    monkeypatch.setattr("app.api.crm.payment_notices.build_client", lambda: stub_client)
    calls_before = len(stub_client.calls)
    for key in ("advisor", "finance", "ops"):
        principal = load_principal(session, staff[key].id)
        with pytest.raises(HTTPException) as exc:
            send_notice(notice.id, principal=principal, session=session)
        assert exc.value.status_code == 403
    assert len(stub_client.calls) == calls_before
    assert _count_member_sent(session) == 0


def test_confirm_out_of_site_scope_forbidden(session, staff, six_installments, org_id, site, stub_client, monkeypatch):
    run(session, org_id=org_id, today=TODAY, client=stub_client)
    notice = _pending(session)
    notice_id = notice.id
    other_site = __import__("uuid").uuid4()
    binding = session.scalars(
        select(UserRoleBinding).where(UserRoleBinding.user_id == staff["manager"].id)
    ).first()
    binding.site_id = other_site
    session.flush()
    session.expire_all()
    principal = load_principal(session, staff["manager"].id)
    assert other_site in principal.site_ids
    monkeypatch.setattr("app.api.crm.payment_notices.build_client", lambda: stub_client)
    with pytest.raises(HTTPException) as exc:
        send_notice(notice_id, principal=principal, session=session)
    assert exc.value.status_code == 403
    assert exc.value.detail["code"] == "FORBIDDEN_SITE_SCOPE"


def test_expired_notice_cannot_be_confirmed(session, staff, six_installments, org_id, stub_client,
                                            monkeypatch, now):
    run(session, org_id=org_id, today=TODAY, client=stub_client)
    notice = _pending(session)
    row = session.get(OutboxNotification, notice.outbox_id)
    row.expires_at = now - timedelta(seconds=1)
    session.flush()
    principal = load_principal(session, staff["manager"].id)
    monkeypatch.setattr("app.api.crm.payment_notices.build_client", lambda: stub_client)
    calls_before = len(stub_client.calls)
    with pytest.raises(HTTPException) as exc:
        send_notice(notice.id, principal=principal, session=session)
    assert exc.value.status_code == 410
    assert len(stub_client.calls) == calls_before
    assert session.get(OutboxNotification, notice.outbox_id).status == "expired"