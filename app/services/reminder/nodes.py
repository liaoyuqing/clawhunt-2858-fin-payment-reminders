from datetime import date

from app.models.reminder import RuleCodeNode


def offset_of(rule_code: str) -> int | None:
    return RuleCodeNode.OFFSETS.get(rule_code)


def matches(rule_code: str, due_date: date | None, today: date) -> bool:
    """到期前节点：due - today == |offset|；逾期节点：today - due == offset。"""
    if due_date is None:
        return False
    offset = offset_of(rule_code)
    if offset is None:
        return False
    delta = (today - due_date).days
    return delta == offset


def describe(rule_code: str) -> str:
    offset = RuleCodeNode.OFFSETS.get(rule_code)
    if offset is None:
        return "非提醒节点"
    if offset < 0:
        return f"到期前 {-offset} 天"
    if offset == 0:
        return "到期当天"
    return f"逾期第 {offset} 天"
