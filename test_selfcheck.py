"""离线自检：不连数据库、不发网络，验证两个核心纯函数（提醒节点判定 / 金额格式）。

用法：
    python selfcheck.py          # 直接跑，逐条打印 PASS/FAIL，退出码 0/1
    python -m pytest -q test_selfcheck.py   # 也能被 pytest 直接收集（同样不需要数据库）

只依赖 Python 标准库与仓库内的 app 包，不需要 DATABASE_URL、不需要 PostgreSQL。
"""
from datetime import date, timedelta
from decimal import Decimal

from app.services.reminder.money import fen_to_yuan
from app.services.reminder.nodes import matches

TODAY = date(2026, 12, 9)

NODE_CASES = [
    ("due_D7", 7, True), ("due_D7", 8, False),
    ("due_D3", 3, True), ("due_D3", 4, False),
    ("due_D0", 0, True), ("due_D0", 1, False),
    ("overdue_D1", -1, True), ("overdue_D1", 0, False),
    ("overdue_D7", -7, True), ("overdue_D7", -6, False),
    ("overdue_D15", -15, True), ("overdue_D15", -14, False),
    ("not_a_node", 0, False),
]

MONEY_CASES = [
    (123456, "1234.56"), (6000, "60.00"), (100, "1.00"), (99, "0.99"),
    (100000000, "1000000.00"), (5999, "59.99"), (0, "0.00"), (-12345, "-123.45"),
]


def _node_cases():
    for code, offset, expected in NODE_CASES:
        yield code, offset, expected, matches(code, TODAY + timedelta(days=offset), TODAY)


def _money_cases():
    for fen, text in MONEY_CASES:
        yield fen, text, fen_to_yuan(fen)


def test_six_nodes_are_exact():
    for code, offset, expected, got in _node_cases():
        assert got is expected, f"{code} due={offset:+d}d -> {got}, expected {expected}"
    assert matches("due_D0", None, TODAY) is False


def test_money_two_decimals():
    for fen, expected, got in _money_cases():
        assert got == expected, f"{fen} -> {got}, expected {expected}"


def test_money_no_float_drift():
    for fen in range(1, 2000):
        assert fen_to_yuan(fen) == f"{Decimal(fen) / Decimal(100):.2f}"


def main() -> int:
    failed = 0
    for code, offset, expected, got in _node_cases():
        ok = got is expected
        failed += 0 if ok else 1
        print(f"[{'PASS' if ok else 'FAIL'}] node {code} due={offset:+d}d -> {got}")
    for fen, expected, got in _money_cases():
        ok = got == expected
        failed += 0 if ok else 1
        print(f"[{'PASS' if ok else 'FAIL'}] money {fen} -> {got} (expected {expected})")
    drift = [f for f in range(1, 2000) if fen_to_yuan(f) != f"{Decimal(f) / Decimal(100):.2f}"]
    print(f"[{'PASS' if not drift else 'FAIL'}] money drift 1..1999 fen: {len(drift)} deviations")
    failed += 0 if not drift else 1
    print(f"\n{len(NODE_CASES) + len(MONEY_CASES) + 1} checks, {failed} failed")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())