from __future__ import annotations

import re
from dataclasses import dataclass

from bot.models import ApartmentListing
from bot.parse_utils import is_apartment_type, is_share, is_studio
from bot.settings import ScanSettings, SearchCriteria

GAS_RE = re.compile(
    r"\b(газовая\s+плита|газ\s+в\s+квартире|центральный\s+газ|магистральный\s+газ)\b",
    re.I,
)
ELECTRIC_RE = re.compile(
    r"\b(электрическая\s+плита|электроплита|электро\s*плита|индукционная\s+плита)\b",
    re.I,
)
ELEVATOR_NO_RE = re.compile(
    r"\b(без\s+лифта|лифт\s*[:—-]?\s*нет|лифта\s+нет|лифт\s+отсутств|пассажирский\s+лифт:\s*нет)\b",
    re.I,
)
ELEVATOR_YES_RE = re.compile(
    r"\b(есть\s+лифт|лифт\s*[:—-]?\s*да|лифты?\s+есть|пассажирский\s+лифт:\s*да|пассажирский\s+лифт\s+есть)\b",
    re.I,
)
BUILD_YEAR_RE = re.compile(r"(?:год\s+постройки|сдача|построен)[^\d]{0,20}(\d{4})", re.I)
MERGED_RE = re.compile(
    r"\b("
    r"объедин[её]н\w*|"
    r"соедин[её]н\w*|"
    r"две\s+квартир|"
    r"2\s+квартир|"
    r"двух\s+квартир|"
    r"бывш\w*\s+двух|"
    r"бывш\w*\s+2\s+квартир|"
    r"смежн\w*\s+квартир|"
    r"расторгнут\w*\s+перегород|"
    r"единое\s+пространство|"
    r"два\s+входа|"
    r"2\s+входа|"
    r"двухкомнатн\w*\s+и\s+однокомнатн"
    r")\b",
    re.I,
)


@dataclass
class FilterResult:
    ok: bool
    reasons: list[str]


@dataclass
class WideFilterResult:
    ok: bool
    reasons: list[str]
    warnings: list[str]


def _text_blob(listing: ApartmentListing) -> str:
    parts = [listing.title, listing.address, listing.description]
    for k, v in listing.raw_facts.items():
        parts.append(f"{k} {v}")
    return " ".join(parts).lower()


def detect_share(text: str) -> bool:
    return is_share("", text)


def detect_apartment(text: str) -> bool:
    return is_apartment_type("", text)


def detect_studio_title(text: str) -> bool:
    return is_studio("", text)


def detect_stove(text: str) -> str | None:
    has_gas = bool(GAS_RE.search(text))
    has_electric = bool(ELECTRIC_RE.search(text))
    if has_electric and not has_gas:
        return "electric"
    if has_gas and not has_electric:
        return "gas"
    if has_electric and has_gas:
        return "mixed"
    if re.search(r"\bплита\b", text, re.I):
        if re.search(r"\bэлектр", text, re.I):
            return "electric"
        if re.search(r"\bгаз", text, re.I):
            return "gas"
    return None


def detect_elevator(text: str, amenities: list[str] | None = None) -> bool | None:
    if ELEVATOR_YES_RE.search(text):
        return True
    if ELEVATOR_NO_RE.search(text):
        return False

    for item in amenities or []:
        low = item.lower().strip()
        if low in {"лифт", "лифты", "пассажирский лифт", "грузовой лифт"}:
            return True
        if "лифт" in low and any(x in low for x in ("нет", "без", "отсутств")):
            return False

    if "лифт" in text:
        if any(x in text for x in ("без лифта", "лифт нет", "лифта нет", "лифт: нет")):
            return False
        if any(x in text for x in ("есть лифт", "лифт: да", "лифт да")):
            return True
        # Amenity-style mention without negation (common on Cian building cards).
        if re.search(r"(?<![а-яё])лифт(?![а-яё])", text, re.I):
            return True
    return None


def _building_year(blob: str, facts: dict) -> int | None:
    for key in ("Год постройки", "Год сдачи", "Сдача", "Срок сдачи"):
        val = facts.get(key)
        if val:
            m = re.search(r"(20\d{2})", str(val))
            if m:
                return int(m.group(1))
    m = BUILD_YEAR_RE.search(blob)
    if m:
        return int(m.group(1))
    m = re.search(r"(20\d{2})", blob)
    return int(m.group(1)) if m else None


def infer_stove_if_new_building(listing: ApartmentListing, blob: str) -> str | None:
    """New Moscow buildings are usually all-electric unless gas is mentioned."""
    if listing.stove_type in ("gas", "mixed"):
        return listing.stove_type
    if listing.stove_type == "electric":
        return "electric"

    year = _building_year(blob, listing.raw_facts)
    is_primary = (
        listing.raw_facts.get("offer_type") == "primary"
        or "первич" in blob
        or "новострой" in blob
        or "дду" in blob
        or "долев" in blob
    )
    if is_primary and not GAS_RE.search(blob):
        if year is None or year >= 2015:
            return "electric"
    return listing.stove_type


def apply_heuristics(listing: ApartmentListing) -> ApartmentListing:
    blob = _text_blob(listing)
    amenities = listing.raw_facts.get("amenities")
    amenity_list = amenities if isinstance(amenities, list) else []

    if listing.is_share is None:
        listing.is_share = detect_share(blob)
    if listing.is_apartment is None:
        listing.is_apartment = detect_apartment(blob)
    if listing.stove_type is None:
        listing.stove_type = detect_stove(blob)
    if listing.has_elevator is None:
        listing.has_elevator = detect_elevator(blob, amenity_list)

    listing.stove_type = infer_stove_if_new_building(listing, blob)
    return listing


def infer_elevator_for_tall_building(listing: ApartmentListing) -> ApartmentListing:
    """High-rise without explicit 'no elevator' → likely has one."""
    if listing.has_elevator is not None:
        return listing
    if listing.floors_total and listing.floors_total >= 6:
        blob = _text_blob(listing)
        if not ELEVATOR_NO_RE.search(blob):
            listing.has_elevator = True
    return listing


def detect_merged_apartment(
    listing: ApartmentListing,
    *,
    market_median_m2: int | None = None,
) -> tuple[bool, float, list[str]]:
    """Квартира из двух объединённых — часто дешевле ₽/м²."""
    blob = _text_blob(listing)
    signals: list[str] = []
    score = 0.0

    if MERGED_RE.search(blob):
        score += 0.55
        signals.append("упоминание объединения")

    area = listing.area or 0
    if area >= 70:
        score += 0.1
    if area >= 90:
        score += 0.1

    if listing.price > 0 and area > 0 and market_median_m2:
        ppm = listing.price / area
        discount = (market_median_m2 - ppm) / market_median_m2 * 100
        if discount >= 12:
            score += 0.25
            signals.append(f"₽/м² ниже рынка на {discount:.0f}%")
        elif discount >= 8:
            score += 0.15
            signals.append(f"₽/м² ниже рынка на {discount:.0f}%")

    if re.search(r"\b(2\s+санузл|два\s+санузл|2\s+кухн|две\s+кухн)\b", blob, re.I):
        score += 0.15
        signals.append("дублированная планировка")

    rooms_match = re.search(r"(\d+)\s*[-–]?\s*комн", listing.title or "", re.I)
    if area >= 80 and rooms_match and int(rooms_match.group(1)) >= 4:
        score += 0.1
        signals.append("много комнат для площади")

    return score >= 0.45, min(1.0, score), signals


def matches_mode_wide(
    listing: ApartmentListing,
    scan: ScanSettings,
    *,
    max_price: int,
    min_area: float,
) -> WideFilterResult:
    """Мягкий фильтр под конкретный режим поиска."""
    listing = apply_heuristics(listing)
    infer_elevator_for_tall_building(listing)
    reasons: list[str] = []
    warnings: list[str] = []
    blob = _text_blob(listing)

    if listing.price <= 0:
        reasons.append("нет цены")
    if listing.price > max_price:
        reasons.append("дорого")
    if listing.area is not None and listing.area < min_area:
        reasons.append(f"мало метров ({listing.area} м²)")
    if detect_studio_title(f"{listing.title} {blob}"):
        reasons.append("студия")
    if listing.is_share:
        reasons.append("доля")
    if listing.is_apartment:
        reasons.append("апартаменты")

    if listing.stove_type == "gas":
        warnings.append("газовая плита")
    elif listing.stove_type != "electric":
        warnings.append("плита не подтверждена")
    if listing.has_elevator is False:
        warnings.append("нет лифта")
    elif listing.has_elevator is None:
        warnings.append("лифт не подтверждён")
    if listing.metro_walk_min and listing.metro_walk_min > 12:
        warnings.append(f"метро {listing.metro_walk_min} мин")
    if listing.floor is not None and listing.floor < 2:
        warnings.append(f"этаж {listing.floor}")

    return WideFilterResult(ok=not reasons, reasons=reasons, warnings=warnings)


def passes_minimal_ingest(listing: ApartmentListing, *, max_price: int) -> bool:
    """Только мусор отсекаем при сборе. Flip-фильтры — позже, на этапе picks."""
    listing = apply_heuristics(listing)
    if listing.price <= 0 or listing.price > max_price:
        return False
    if listing.is_share or listing.is_apartment:
        return False
    if detect_studio_title(f"{listing.title} {listing.description}"):
        return False
    return True


def matches_wide_criteria(
    listing: ApartmentListing,
    scan: ScanSettings,
    *,
    max_price: int = 19_700_000,
) -> WideFilterResult:
    """Soft filter for wide Moscow scan — keep almost everything except junk."""
    return matches_mode_wide(
        listing,
        scan,
        max_price=max_price,
        min_area=scan.wide_min_area,
    )


def matches_card_criteria(listing: ApartmentListing, criteria: SearchCriteria) -> FilterResult:
    """Cheap card-level filter before opening detail pages."""
    listing = apply_heuristics(listing)
    reasons: list[str] = []
    blob = _text_blob(listing)

    if listing.price <= 0 or listing.price > criteria.max_price:
        reasons.append(f"цена {listing.price:,} ₽".replace(",", " "))
    if listing.area is not None and listing.area < criteria.min_area:
        reasons.append(f"площадь {listing.area} м²")
    elif listing.area is None and detect_studio_title(blob):
        reasons.append("студия")
    if listing.floor is not None and listing.floor < criteria.min_floor:
        reasons.append(f"этаж {listing.floor}")
    if listing.metro_walk_min is not None and listing.metro_walk_min > criteria.max_metro_walk_min:
        reasons.append(f"до метро {listing.metro_walk_min} мин")
    if criteria.exclude_shares and listing.is_share:
        reasons.append("доля")
    if criteria.exclude_apartments and listing.is_apartment:
        reasons.append("апартаменты")
    if detect_studio_title(f"{listing.title} {blob}"):
        reasons.append("студия")

    return FilterResult(ok=not reasons, reasons=reasons)


def matches_criteria(listing: ApartmentListing, criteria: SearchCriteria) -> FilterResult:
    listing = apply_heuristics(listing)
    card = matches_card_criteria(listing, criteria)
    reasons = list(card.reasons)

    if criteria.require_elevator:
        if listing.has_elevator is not True:
            reasons.append("нет лифта" if listing.has_elevator is False else "лифт не подтверждён")
    if criteria.require_electric_stove:
        if listing.stove_type != "electric":
            reasons.append("газовая плита" if listing.stove_type == "gas" else "плита не подтверждена")

    # Deduplicate while preserving order.
    seen: set[str] = set()
    unique: list[str] = []
    for r in reasons:
        if r not in seen:
            seen.add(r)
            unique.append(r)

    return FilterResult(ok=not unique, reasons=unique)
