"""固定模板：内部提醒（企业微信应用消息 markdown）与会员付款通知（待发，需人工确认）。"""
from dataclasses import dataclass
from datetime import date

from app.services.reminder.money import fen_to_yuan
from app.services.reminder.nodes import describe

INTERNAL_TITLE = "【应收提醒】{node_label}"
MEMBER_TITLE = "【付款通知】{fee_type}"


@dataclass(frozen=True)
class ReminderContext:
    enterprise_name: str
    period_no: int
    fee_type_name: str
    amount_due_fen: int
    amount_outstanding_fen: int
    due_date: date | None
    rule_code: str
    link_url: str

    @property
    def amount_due_yuan(self) -> str:
        return fen_to_yuan(self.amount_due_fen)

    @property
    def amount_outstanding_yuan(self) -> str:
        return fen_to_yuan(self.amount_outstanding_fen)

    @property
    def node_label(self) -> str:
        return describe(self.rule_code)

    @property
    def due_date_text(self) -> str:
        return self.due_date.isoformat() if self.due_date else "未定"

    def fields(self) -> dict:
        return {
            "enterprise_name": self.enterprise_name,
            "period_no": self.period_no,
            "period_text": f"第{self.period_no}期",
            "fee_type": self.fee_type_name,
            "amount_due": self.amount_due_yuan,
            "amount_outstanding": self.amount_outstanding_yuan,
            "due_date": self.due_date_text,
            "link_url": self.link_url,
            "node_label": self.node_label,
        }


INTERNAL_BODY = """
企业：{enterprise_name}
期次：{period_text}
费用类型：{fee_type}
应收金额：{amount_due} 元
未收金额：{amount_outstanding} 元
到期日：{due_date}
"""

MEMBER_BODY = """
尊敬的企业对接人：
贵司 {enterprise_name} 的 {period_text} {fee_type} 应付 {amount_due} 元，截至本通知生成时尚余未收 {amount_outstanding} 元，到期日为 {due_date}。请按合同约定安排付款，如有疑问请联系您的会员经理。
跳转链接：{link_url}
"""


def render_internal(ctx: ReminderContext) -> tuple[str, str]:
    title = INTERNAL_TITLE.format(**ctx.fields())
    body = INTERNAL_BODY.format(**ctx.fields())
    return title, body


def render_member(ctx: ReminderContext) -> tuple[str, str]:
    title = MEMBER_TITLE.format(**ctx.fields())
    body = MEMBER_BODY.format(**ctx.fields())
    return title, body


PLACEHOLDERS = (
    "enterprise_name", "period_text", "fee_type", "amount_due",
    "amount_outstanding", "due_date", "link_url",
)


def missing_placeholders(template: str, ctx: ReminderContext) -> list[str]:
    fields = ctx.fields()
    return [
        name
        for name in PLACEHOLDERS
        if "{" + name + "}" in template and not fields.get(name)
    ]