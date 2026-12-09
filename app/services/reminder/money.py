from decimal import ROUND_HALF_UP, Decimal


def fen_to_yuan(fen: int) -> str:
    """分 → 元，两位小数；用 Decimal 做整数缩放，避免二进制浮点误差。"""
    if isinstance(fen, bool) or not isinstance(fen, int):
        raise TypeError("fen must be int")
    value = (Decimal(fen) / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{value:.2f}"
