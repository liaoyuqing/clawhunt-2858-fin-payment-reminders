"""提醒任务：按到期差命中六节点 → 解析收件人 → 唯一索引去重 → 发企业微信 / 生成待确认会员通知。

命令行：python -m app.jobs.payment_reminders --org-id <uuid> --today 2026-12-09 [--site-id <uuid>]
"""
import argparse
import logging
import sys
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.clock import today_in
from app.core.config import get_settings
from app.models.payment import Contract, Enterprise, FacilitySite, FinanceItem, InstallmentItem
from app.models.reminder import ReminderLog
from app.services.notify.wecom import build_client
from app.services.reminder.money import fen_to_yuan
from app.services.reminder.nodes import matches
from app.services.reminder.outbox import build_link, enqueue_member_notice, record_internal_send
from app.services.reminder.recipients import resolve_role_userids
from app.services.reminder.rules import resolve_rules
from app.services.reminder.templates import ReminderContext

logger = logging.getLogger("payment_reminders.job")

TERMINAL_INSTALLMENT_STATUSES = {"settled", "waived", "cancelled"}
TERMINAL_ITEM_STATUSES = {"settled", "waived", "cancelled"}


@dataclass
class RunResult:
    today: date
    considered: int = 0
    sent: int = 0
    skipped: int = 0
    member_notices: int = 0
    warnings: list[str] = field(default_factory=list)
    details: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "today": self.today.isoformat(),
            "considered": self.considered,
            "sent": self.sent,
            "skipped": self.skipped,
            "member_notices": self.member_notices,
            "warnings": self.warnings,
            "details": self.details,
        }


def outstanding_fen(inst: InstallmentItem) -> int:
    return int(inst.amount_fen) - int(inst.received_fen or 0) - int(inst.waived_fen or 0)


def is_terminal(inst: InstallmentItem, item: FinanceItem) -> bool:
    if inst.billing_status in TERMINAL_INSTALLMENT_STATUSES:
        return True
    if item.status in TERMINAL_ITEM_STATUSES:
        return True
    return outstanding_fen(inst) <= 0


def _claim(session: Session, inst: InstallmentItem, rule_code: str, row: dict) -> bool:
    """唯一索引即闸门：先占位（INSERT），冲突即本节点已发过。"""
    log = ReminderLog(
        org_id=inst.org_id,
        site_id=inst.site_id,
        item_id=inst.item_id,
        rule_code=rule_code,
        installment_id=inst.id,
        reminder_date=row["reminder_date"],
        recipients=row["recipients"],
        cc_recipients=row["cc_recipients"],
        message_preview=row["preview"],
        sent_at=row["sent_at"],
    )
    try:
        with session.begin_nested():
            session.add(log)
    except IntegrityError:
        return False
    return True


def _release(session: Session, inst: InstallmentItem, rule_code: str) -> None:
    row = session.scalars(
        select(ReminderLog).where(
            ReminderLog.item_id == inst.item_id,
            ReminderLog.rule_code == rule_code,
        )
    ).first()
    if row is not None:
        session.delete(row)
        session.flush()


def run(session: Session, *, org_id, today: date | None = None, site_id=None,
        client=None, now: datetime | None = None) -> RunResult:
    settings = get_settings()
    today = today or today_in(settings.reminder_tz)
    now = now or datetime.now(ZoneInfo(settings.reminder_tz))
    client = client or build_client(settings)
    result = RunResult(today=today)

    stmt = (
        select(InstallmentItem, FinanceItem, Contract, Enterprise, FacilitySite)
        .join(FinanceItem, FinanceItem.id == InstallmentItem.item_id)
        .join(Contract, Contract.id == FinanceItem.contract_id)
        .join(Enterprise, Enterprise.id == Contract.enterprise_id)
        .join(FacilitySite, FacilitySite.id == InstallmentItem.site_id)
        .where(
            InstallmentItem.org_id == org_id,
            InstallmentItem.deleted_at.is_(None),
            FinanceItem.deleted_at.is_(None),
        )
        .order_by(InstallmentItem.period_no, InstallmentItem.id)
    )
    if site_id is not None:
        stmt = stmt.where(InstallmentItem.site_id == site_id)

    rules_cache: dict = {}
    for inst, item, contract, ent, site in session.execute(stmt).all():
        result.considered += 1
        if inst.due_date is None:
            result.warnings.append(f"installment {inst.id} due_date is null, skipped")
            continue
        if is_terminal(inst, item):
            result.details.append({"installment": str(inst.id), "node": None, "skipped": "terminal"})
            continue
        rules = rules_cache.get(inst.site_id)
        if rules is None:
            rules = resolve_rules(session, org_id, inst.site_id)
            rules_cache[inst.site_id] = rules
        for rule in rules:
            if not matches(rule.rule_code, inst.due_date, today):
                continue
            recipients = resolve_role_userids(session, contract, rule.recipients)
            cc = resolve_role_userids(session, contract, rule.cc_recipients)
            ctx = ReminderContext(
                enterprise_name=ent.name,
                period_no=inst.period_no,
                fee_type_name=item.fee_type_name,
                amount_due_fen=int(inst.amount_fen),
                amount_outstanding_fen=outstanding_fen(inst),
                due_date=inst.due_date,
                rule_code=rule.rule_code,
                link_url=build_link(site.code, item.id, inst.id),
            )
            preview = (
                f"{ent.name} 第{inst.period_no}期 {item.fee_type_name} 应收"
                f"{fen_to_yuan(ctx.amount_due_fen)} 未收{fen_to_yuan(ctx.amount_outstanding_fen)} 到期{ctx.due_date_text}"
            )
            claim_row = {
                "reminder_date": today,
                "recipients": recipients,
                "cc_recipients": cc,
                "preview": preview[:500],
                "sent_at": now,
            }
            if not _claim(session, inst, rule.rule_code, claim_row):
                result.skipped += 1
                result.details.append(
                    {"installment": str(inst.id), "node": rule.rule_code, "skipped": "duplicate"}
                )
                continue
            if not recipients:
                result.warnings.append(
                    f"no internal recipient resolved for {inst.id}/{rule.rule_code}"
                )
                result.details.append(
                    {"installment": str(inst.id), "node": rule.rule_code, "skipped": "no_recipient"}
                )
                continue
            try:
                sent = record_internal_send(
                    session, client,
                    org_id=org_id, site_id=inst.site_id, source_id=inst.id,
                    rule_code=rule.rule_code, recipients=recipients, ctx=ctx,
                )
                if cc:
                    cc_client_result = client.send_text_card(
                        cc, f"【抄送】{sent['title']}", sent["body"], ctx.link_url
                    )
                    logger.info("cc sent", extra={"extra_fields": {"cc": cc, "msgid": cc_client_result.msgid}})
                result.sent += 1
                detail = {
                    "installment": str(inst.id),
                    "node": rule.rule_code,
                    "recipients": recipients,
                    "cc": cc,
                    "amount_due_fen": ctx.amount_due_fen,
                    "amount_due": ctx.amount_due_yuan,
                    "amount_outstanding": ctx.amount_outstanding_yuan,
                }
                if rule.member_notice:
                    enqueue_member_notice(
                        session, ctx,
                        org_id=org_id, site_id=inst.site_id,
                        item_id=item.id, installment_id=inst.id,
                        enterprise_id=ent.id,
                        member_manager_user_id=contract.member_manager_user_id,
                    )
                    result.member_notices += 1
                    detail["member_notice"] = "pending_confirm"
                result.details.append(detail)
            except Exception as exc:  # 发送失败：释放占位，下轮重试
                session.rollback()
                _claim(session, inst, rule.rule_code, claim_row)  # 重新占位：上一步 rollback 会冲掉占位行
                _release(session, inst, rule.rule_code)
                result.warnings.append(f"send failed for {inst.id}/{rule.rule_code}: {exc}")
            finally:
                session.flush()
    session.flush()
    logger.info(
        "payment reminder run finished",
        extra={"extra_fields": {"today": today.isoformat(), "sent": result.sent, "skipped": result.skipped}},
    )
    return result


def main(argv=None) -> int:
    from app.db.session import make_engine, make_session_factory

    parser = argparse.ArgumentParser(description="payment due/overdue reminder job")
    parser.add_argument("--org-id", required=True)
    parser.add_argument("--site-id")
    parser.add_argument("--today")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    engine = make_engine()
    factory = make_session_factory(engine)
    today = date.fromisoformat(args.today) if args.today else None
    with factory() as session:
        res = run(
            session,
            org_id=uuid.UUID(args.org_id),
            today=today,
            site_id=uuid.UUID(args.site_id) if args.site_id else None,
        )
        session.commit()
    import json

    print(json.dumps(res.as_dict(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())