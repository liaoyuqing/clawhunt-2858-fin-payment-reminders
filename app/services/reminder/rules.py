"""规则解析：全局默认 + 站点覆写，站点覆写整行替换同 rule_code。"""
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.reminder import PaymentReminderRule


@dataclass(frozen=True)
class ResolvedRule:
    rule_code: str
    day_offset: int
    recipients: tuple[str, ...]
    cc_recipients: tuple[str, ...]
    member_notice: bool
    site_id: str | None


DEFAULT_RULES = (
    ("due_D7", -7, ("leasing_advisor", "member_manager"), (), False, 10),
    ("due_D3", -3, ("leasing_advisor", "member_manager"), (), True, 20),
    ("due_D0", 0, ("leasing_advisor", "member_manager"), (), True, 30),
    ("overdue_D1", 1, ("leasing_advisor", "member_manager", "finance"), (), True, 40),
    ("overdue_D7", 7, ("leasing_advisor", "member_manager", "finance"), (), True, 50),
    (
        "overdue_D15", 15,
        ("leasing_advisor", "member_manager", "finance"),
        ("ops_supervisor",),
        True,
        60,
    ),
)


def seed_default_rules(session: Session, org_id, site_id=None) -> int:
    existing = {
        r for r in session.scalars(
            select(PaymentReminderRule.rule_code).where(
                PaymentReminderRule.org_id == org_id,
                PaymentReminderRule.site_id.is_(None) if site_id is None else PaymentReminderRule.site_id == site_id,
            )
        )
    }
    created = 0
    for code, offset, recipients, cc, member_notice, sort_no in DEFAULT_RULES:
        if code in existing:
            continue
        session.add(
            PaymentReminderRule(
                org_id=org_id,
                site_id=site_id,
                rule_code=code,
                day_offset=offset,
                recipients=list(recipients),
                cc_recipients=list(cc),
                member_notice=member_notice,
                sort_no=sort_no,
            )
        )
        created += 1
    session.flush()
    return created


def resolve_rules(session: Session, org_id, site_id) -> list[ResolvedRule]:
    conds = [
        PaymentReminderRule.deleted_at.is_(None),
        PaymentReminderRule.enabled.is_(True),
        PaymentReminderRule.site_id.is_(None),
    ]
    if site_id is not None:
        conds.append(PaymentReminderRule.site_id == site_id)
    rows = list(
        session.scalars(
            select(PaymentReminderRule)
            .where(or_(*conds))
            .order_by(PaymentReminderRule.sort_no, PaymentReminderRule.rule_code)
        )
    )
    merged: dict[str, ResolvedRule] = {}
    for row in rows:
        item = ResolvedRule(
            rule_code=row.rule_code,
            day_offset=row.day_offset,
            recipients=tuple(row.recipients or ()),
            cc_recipients=tuple(row.cc_recipients or ()),
            member_notice=row.member_notice,
            site_id=str(row.site_id) if row.site_id else None,
        )
        current = merged.get(row.rule_code)
        if current is None or (item.site_id is not None and current.site_id is None):
            merged[row.rule_code] = item
    return sorted(merged.values(), key=lambda r: (r.day_offset, r.rule_code))