"""Tiền tệ: Decimal thuần, KHÔNG bao giờ dùng float trong tính toán.

Lý do (xem architecture.md muc 4, check #7): residue IEEE-754 kiểu
115.34999999999999 lật ranh giới tolerance 0.10 của valid_split_payment và
làm sai serialize. Parse chuỗi CSV đúng một lần, làm tròn duy nhất tại serialize.
"""
from decimal import Decimal, ROUND_HALF_UP

ZERO = Decimal("0")


def parse(s):
    """Parse giá trị tiền từ chuỗi CSV sang Decimal. Rỗng/None -> 0."""
    if s is None:
        return ZERO
    s = str(s).strip()
    if not s:
        return ZERO
    return Decimal(s)


def total(values):
    """Cộng dồn Decimal (không dùng sum() với float)."""
    acc = ZERO
    for v in values:
        acc += v
    return acc


def to_brl(d):
    """Serialize sang float 2 chữ số, ROUND_HALF_UP — làm tròn DUY NHẤT tại đây."""
    q = Decimal(d).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return float(q)
