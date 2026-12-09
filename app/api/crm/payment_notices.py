"""会员经理工作台：待发会员付款通知的查询与确认发送。

POST /api/crm/payment-notices/{notice_id}/send —— 只有会员经理确认后才真正发出，且只发一条。
"""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.models.reminder import MemberPaymentNotice, OutboxNotification
from app.services.authz import Principal, principal_dep, scope_of, session_dep
from app.services.notify.wecom import build_client
from app.services.reminder.outbox import AUDIENCE_MEMBER, STATUS_PENDING, STATUS_SENT, OutboxError, confirm_and_send, expire_overdue

router = APIRouter(prefix="/api/crm/payment-notices", tags=["crm-payment-notices"])

MEMBER_MANAGER_ROLE = "member_manager"


class SendResponse(BaseModel):
    notice_no: str
    status: str
    sent_at: str
    confirmed_by: str
    msgid: str | None = None


def _scoped(principal: Principal):
    scope = scope_of(principal)
    cond = MemberPaymentNotice.org_id == principal.org_id
    if scope:
        cond = and_(cond, MemberPaymentNotice.site_id.in_(scope))
    return cond


@router.get("", summary="待发会员付款通知（会员经理工作台）")
def list_notices(
    status: str = STATUS_PENDING,
    principal: Principal = Depends(principal_dep),
    session: Session = Depends(session_dep),
):
    rows = session.scalars(
        select(MemberPaymentNotice)
        .where(_scoped(principal), MemberPaymentNotice.status == status)
        .order_by(MemberPaymentNotice.created_at)
    ).all()
    return {
        "total": len(rows),
        "items": [
            {
                "notice_no": r.notice_no,
                "rule_code": r.rule_code,
                "amount_due_fen": r.amount_due_fen,
                "amount_outstanding_fen": r.amount_outstanding_fen,
                "due_date": r.due_date.isoformat() if r.due_date else None,
                "status": r.status,
            }
            for r in rows
        ],
    }


@router.post("/{notice_id}/send", response_model=SendResponse, summary="会员经理确认发送")
def send_notice(
    notice_id: uuid.UUID,
    principal: Principal = Depends(principal_dep),
    session: Session = Depends(session_dep),
):
    if MEMBER_MANAGER_ROLE not in principal.roles:
        raise HTTPException(
            status_code=403,
            detail={"code": "FORBIDDEN_ROLE", "message": "only member manager may confirm member notice"},
        )
    scope = scope_of(principal)
    try:
        payload = confirm_and_send(
            session, build_client(), notice_id,
            operator=principal.user_id, site_ids=scope if scope else None,
        )
    except OutboxError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    return SendResponse(**payload)


@router.post("/expire-sweep", summary="过期待发通知置 expired")
def expire_sweep(
    principal: Principal = Depends(principal_dep),
    session: Session = Depends(session_dep),
):
    return {"expired": expire_overdue(session, now=datetime.now(timezone.utc))}


@router.get("/outbox-summary", summary="outbox 计数（内部/会员、待确认/已发）")
def outbox_summary(
    principal: Principal = Depends(principal_dep),
    session: Session = Depends(session_dep),
):
    rows = session.execute(
        select(OutboxNotification.audience, OutboxNotification.status, func.count())
        .where(OutboxNotification.org_id == principal.org_id)
        .group_by(OutboxNotification.audience, OutboxNotification.status)
    ).all()
    data: dict[str, dict[str, int]] = {}
    for audience, status, count in rows:
        data.setdefault(audience, {})[status] = int(count)
    sent_member = data.get(AUDIENCE_MEMBER, {}).get(STATUS_SENT, 0)
    return {"by_audience": data, "member_sent": sent_member}