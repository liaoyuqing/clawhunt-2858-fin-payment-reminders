"""待发通知与会员付款通知台账。

内部提醒：写入 outbox(status=sent) 并调企业微信。
会员付款通知：只写入 outbox(status=pending_confirm)，必须会员经理在工作台确认后才发送。
"""
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.notify import WecomMessageLog
from app.models.reminder import MemberPaymentNotice, OutboxNotification
from app.services.notify.wecom import render_markdown
from app.services.reminder.templates import ReminderContext, render_internal, render_member

AUDIENCE_INTERNAL = "internal"
AUDIENCE_MEMBER = "member"

STATUS_PENDING = "pending_confirm"
STATUS_SENT = "sent"
STATUS_EXPIRED = "expired"
STATUS_FAILED = "failed"


class OutboxError(RuntimeError):
    def __init__(self, code: str, message: str, http_status: int = 400):
        super().__init__(message)
        self.code = code
        self.http_status = http_status


def build_link(site_code: str, item_id, installment_id) -> str:
    base = get_settings().member_portal_base_url.rstrip("/")
    return f"{base}/finance/receivables/{site_code}/{item_id}/{installment_id}"


def enqueue_member_notice(session: Session, ctx: ReminderContext, *, org_id, site_id,
                          item_id, installment_id, enterprise_id, member_manager_user_id,
                          expires_at: datetime | None = None) -> MemberPaymentNotice:
    """生成会员付款通知（待确认），不发送。"""
    title, body = render_member(ctx)
    notice = MemberPaymentNotice(
        org_id=org_id,
        site_id=site_id,
        notice_no="MPN-" + uuid.uuid4().hex[:16].upper(),
        item_id=item_id,
        installment_id=installment_id,
        rule_code=ctx.rule_code,
        enterprise_id=enterprise_id,
        member_manager_user_id=member_manager_user_id,
        amount_due_fen=ctx.amount_due_fen,
        amount_outstanding_fen=ctx.amount_outstanding_fen,
        due_date=ctx.due_date,
        payload_json=(title + "\n" + body),
        status=STATUS_PENDING,
    )
    session.add(notice)
    session.flush()
    default_expiry = datetime.now(timezone.utc) + timedelta(
        days=int(get_settings().outbox_expire_days)
    )
    row = OutboxNotification(
        org_id=org_id,
        site_id=site_id,
        source_type="member_payment_notice",
        source_id=notice.id,
        rule_code=ctx.rule_code,
        audience=AUDIENCE_MEMBER,
        recipients=[],
        title=title,
        content=body,
        status=STATUS_PENDING,
        expires_at=expires_at or default_expiry,
    )
    session.add(row)
    session.flush()
    notice.outbox_id = row.id
    return notice


def record_internal_send(session: Session, client, *, org_id, site_id, source_id,
                         rule_code: str, recipients: list[str], ctx: ReminderContext,
                         preview_limit: int = 500) -> dict:
    """内部提醒：发一条企业微信应用消息（多收件人一次调用）+ 写 outbox(sent) + 写调用台账。"""
    title, body = render_internal(ctx)
    result = client.send_text_card(recipients, title, body, ctx.link_url)
    markdown = render_markdown(title, body, ctx.link_url)
    row = OutboxNotification(
        org_id=org_id,
        site_id=site_id,
        source_type="installment",
        source_id=source_id,
        rule_code=rule_code,
        audience=AUDIENCE_INTERNAL,
        recipients=list(recipients),
        title=title,
        content=body[:2000],
        status=STATUS_SENT if result.ok else STATUS_FAILED,
        sent_at=datetime.now(timezone.utc),
        send_result=f"{result.transport}:{result.msgid or ''}:{result.errcode}",
    )
    session.add(row)
    session.flush()
    session.add(
        WecomMessageLog(
            org_id=org_id,
            outbox_id=row.id,
            transport=result.transport,
            touser="|".join(recipients),
            msgid=result.msgid,
            errcode=result.errcode,
            errmsg=result.errmsg,
            content=markdown[:4000],
        )
    )
    return {"title": title, "body": body, "msgid": result.msgid, "ok": result.ok}


def confirm_and_send(session: Session, client, notice_id, *, operator, site_ids,
                     now: datetime | None = None) -> dict:
    """会员经理确认：校验角色/数据范围/状态/有效期后发送一条，留痕。"""
    now = now or datetime.now(timezone.utc)
    notice = session.get(MemberPaymentNotice, notice_id)
    if notice is None or notice.deleted_at is not None:
        raise OutboxError("NOTICE_NOT_FOUND", "notice not found", 404)
    if site_ids is not None and str(notice.site_id) not in {str(s) for s in site_ids}:
        raise OutboxError("FORBIDDEN_SITE_SCOPE", "site out of data scope", 403)
    is_manager = notice.member_manager_user_id is not None and str(notice.member_manager_user_id) == str(operator)
    if not is_manager:
        raise OutboxError("FORBIDDEN_NOT_MEMBER_MANAGER", "only member manager may confirm", 403)
    row = session.get(OutboxNotification, notice.outbox_id)
    if row is None:
        raise OutboxError("NOTICE_NOT_FOUND", "outbox row missing", 404)
    if row.status == STATUS_SENT:
        raise OutboxError("ALREADY_SENT", "notice already sent", 409)
    if row.status == STATUS_EXPIRED:
        raise OutboxError("NOTICE_EXPIRED", "notice expired, regenerate required", 410)
    if row.status != STATUS_PENDING:
        raise OutboxError("NOTICE_STATE_INVALID", f"status={row.status}", 409)
    if row.expires_at is not None and row.expires_at < now:
        row.status = STATUS_EXPIRED
        session.flush()
        raise OutboxError("NOTICE_EXPIRED", "notice expired, regenerate required", 410)
    # 并发保护：状态检查全部通过后，用带条件的原子 UPDATE 抢占该 outbox 行
    # （pending_confirm -> sent）。只有影响行数 = 1 的一方继续发送；另一方条件不再成立，
    # 抛 409，因此在任何并发下同一条通知最多发出一封。
    claimed = session.execute(
        update(OutboxNotification)
        .where(
            OutboxNotification.id == notice.outbox_id,
            OutboxNotification.status == STATUS_PENDING,
        )
        .values(status=STATUS_SENT, sent_at=now, confirmed_by=operator, confirmed_at=now)
        .returning(OutboxNotification.id)
    ).first()
    if claimed is None:
        raise OutboxError("ALREADY_SENT", "notice already sent by another request", 409)
    session.expire(row)

    from app.models.payment import Contract, Enterprise, FinanceItem, InstallmentItem

    ent_id = notice.enterprise_id
    period_no = session.get(InstallmentItem, notice.installment_id)
    period_no = period_no.period_no if period_no is not None else None
    contract_id = session.get(FinanceItem, notice.item_id)
    contract_id = contract_id.contract_id if contract_id is not None else None
    contract = session.get(Contract, contract_id) if contract_id is not None else None
    ent = session.get(Enterprise, ent_id) if ent_id is not None else None

    recipient = (contract.enterprise_contact_wecom if contract is not None else None) or ""
    target = [recipient] if recipient else []
    title = row.title
    body = row.content
    result = client.send_text_card(target, title, body, None)
    row.status = STATUS_SENT if result.ok else STATUS_FAILED
    row.recipients = target
    row.confirmed_by = operator
    row.confirmed_at = now
    row.sent_at = now
    row.send_result = f"{result.transport}:{result.msgid or ''}:{result.errcode}"
    notice.status = STATUS_SENT if result.ok else STATUS_FAILED
    session.add(
        WecomMessageLog(
            org_id=notice.org_id,
            outbox_id=row.id,
            transport=result.transport,
            touser=recipient,
            msgid=result.msgid,
            errcode=result.errcode,
            errmsg=result.errmsg,
            content=render_markdown(title, body, None)[:4000],
        )
    )
    session.flush()
    return {
        "notice_no": notice.notice_no,
        "status": row.status,
        "sent_at": now.isoformat(),
        "confirmed_by": str(operator),
        "msgid": result.msgid,
        "enterprise": ent.name if ent is not None else None,
        "installment_period": period_no,
    }


def expire_overdue(session: Session, *, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    rows = list(
        session.scalars(
            select(OutboxNotification).where(
                OutboxNotification.status == STATUS_PENDING,
                OutboxNotification.audience == AUDIENCE_MEMBER,
                OutboxNotification.expires_at.is_not(None),
                OutboxNotification.expires_at < now,
            )
        )
    )
    for row in rows:
        row.status = STATUS_EXPIRED
        notice = session.get(MemberPaymentNotice, row.source_id)
        if notice is not None:
            notice.status = STATUS_EXPIRED
    session.flush()
    return len(rows)