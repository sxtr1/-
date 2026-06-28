from __future__ import annotations

import re

STUDIO_RE = re.compile(r"\bстуди", re.I)
SHARE_RE = re.compile(r"\b(дол[яи]|доля|1\s*/\s*[23456789]|паев)\b", re.I)
APARTMENT_RE = re.compile(r"\bапартамент", re.I)


def parse_prices_rub(text: str) -> list[int]:
    text = text.replace("\u00a0", " ")
    prices: list[int] = []
    for m in re.finditer(r"([\d\s]{3,})\s*₽", text):
        val = int(re.sub(r"\D", "", m.group(1)) or "0")
        if val >= 100_000:
            prices.append(val)
    return prices


def pick_main_price(text: str, *, max_price: int | None = None) -> int:
    """Pick the most likely total apartment price from card text."""
    prices = parse_prices_rub(text)
    if not prices:
        return 0

    ceiling = max_price or 500_000_000
    reasonable = [p for p in prices if 1_000_000 <= p <= ceiling]
    if not reasonable:
        reasonable = [p for p in prices if p <= ceiling]

    if not reasonable:
        return 0

    # Main price is usually the largest value below ceiling (not ₽/m²).
    return max(reasonable)


def is_studio(title: str, text: str = "") -> bool:
    blob = f"{title} {text}".lower()
    return bool(STUDIO_RE.search(blob))


def is_share(title: str, text: str = "") -> bool:
    return bool(SHARE_RE.search(f"{title} {text}"))


def is_apartment_type(title: str, text: str = "") -> bool:
    return bool(APARTMENT_RE.search(f"{title} {text}"))
