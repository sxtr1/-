from __future__ import annotations

import statistics
from dataclasses import asdict, dataclass

from bot.analysis.districts import extract_district_key, extract_rooms, reference_price_m2
from bot.analysis.renovation import detect_renovation_state
from bot.models import ApartmentListing

MIN_COMP_SAMPLES = 3
IDEAL_COMP_SAMPLES = 7
AREA_TOLERANCE = 0.22  # ±22% площади
RENO_ADJ = {"ready": 0.04, "cosmetic": 0.0, "full": -0.05, "unknown": -0.02}


@dataclass
class AdjustedComp:
    dedupe_key: str
    raw_ppm: int
    adjusted_ppm: int
    area: float
    weight: float
    district: str | None


@dataclass
class CompAnalysis:
    adjusted_median_m2: int
    adjusted_p25_m2: int
    adjusted_p75_m2: int
    sample_size: int
    confidence: str
    comp_source: str
    iqr_pct: float
    comps: list[AdjustedComp]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["comps"] = [asdict(c) for c in self.comps[:8]]
        return d


def _ppm(listing: ApartmentListing) -> int | None:
    if listing.price > 0 and listing.area and listing.area > 0:
        return int(round(listing.price / listing.area))
    return None


def _similarity_weight(subject: ApartmentListing, comp: ApartmentListing) -> float:
    if not subject.area or not comp.area:
        return 0.3
    area_delta = abs(subject.area - comp.area) / subject.area
    if area_delta > AREA_TOLERANCE:
        return 0.0
    w = 1.0 - area_delta / AREA_TOLERANCE * 0.5

    s_rooms = extract_rooms(subject.title)
    c_rooms = extract_rooms(comp.title)
    if s_rooms and c_rooms:
        if s_rooms == c_rooms:
            w += 0.25
        elif abs(s_rooms - c_rooms) == 1:
            w += 0.08
        else:
            w -= 0.15

    s_metro = subject.metro_walk_min or 12
    c_metro = comp.metro_walk_min or 12
    w -= abs(s_metro - c_metro) * 0.015

    s_floor = subject.floor or 5
    c_floor = comp.floor or 5
    if s_floor == 1 or c_floor == 1:
        w -= 0.08
    return max(0.05, min(1.5, w))


def _hedonic_adjust_ppm(subject: ApartmentListing, comp: ApartmentListing, raw_ppm: int) -> int:
    """Приводим аналог к характеристикам объекта (sales comparison approach)."""
    factor = 1.0

    if subject.area and comp.area:
        delta = comp.area - subject.area
        factor += delta / max(subject.area, 1) * 0.12

    s_metro = subject.metro_walk_min or 12
    c_metro = comp.metro_walk_min or 12
    factor += (c_metro - s_metro) * 0.004

    s_floor = subject.floor or 5
    c_floor = comp.floor or 5
    if c_floor == 1 and s_floor > 1:
        factor -= 0.03
    elif s_floor == 1 and c_floor > 1:
        factor += 0.03

    s_reno = detect_renovation_state(subject)
    c_reno = detect_renovation_state(comp)
    factor += RENO_ADJ.get(s_reno, 0) - RENO_ADJ.get(c_reno, 0)

    return int(round(raw_ppm * factor))


def _weighted_percentile(values: list[tuple[int, float]], pct: float) -> int:
    if not values:
        return 0
    ordered = sorted(values, key=lambda x: x[0])
    total_w = sum(w for _, w in ordered)
    if total_w <= 0:
        return int(statistics.median([v for v, _ in ordered]))
    target = total_w * pct
    acc = 0.0
    for val, w in ordered:
        acc += w
        if acc >= target:
            return val
    return ordered[-1][0]


def _weighted_median(values: list[tuple[int, float]]) -> int:
    return _weighted_percentile(values, 0.5)


def _confidence(sample_size: int, iqr_pct: float, has_district: bool) -> str:
    if not has_district or sample_size < MIN_COMP_SAMPLES:
        return "none"
    if sample_size >= IDEAL_COMP_SAMPLES and iqr_pct <= 12:
        return "high"
    if sample_size >= 5 and iqr_pct <= 18:
        return "medium"
    if sample_size >= MIN_COMP_SAMPLES:
        return "low"
    return "none"


def analyze_comps(
    listing: ApartmentListing,
    peer_listings: list[ApartmentListing] | None,
) -> CompAnalysis | None:
    if not peer_listings or not listing.area:
        return None

    blob = f"{listing.address} {listing.title} {listing.description}"
    district = extract_district_key(blob)
    rooms = extract_rooms(listing.title)
    reference = reference_price_m2(district)

    adjusted: list[AdjustedComp] = []
    for comp in peer_listings:
        if comp.dedupe_key == listing.dedupe_key:
            continue
        raw = _ppm(comp)
        if raw is None or not comp.area:
            continue
        comp_district = extract_district_key(f"{comp.address} {comp.title}")
        if district and comp_district != district:
            continue
        reference = reference_price_m2(district)
        if reference > 0 and abs(raw - reference) / reference > 0.40:
            continue
        weight = _similarity_weight(listing, comp)
        if weight <= 0:
            continue
        adj_ppm = _hedonic_adjust_ppm(listing, comp, raw)
        adjusted.append(
            AdjustedComp(
                dedupe_key=comp.dedupe_key,
                raw_ppm=raw,
                adjusted_ppm=adj_ppm,
                area=comp.area,
                weight=weight,
                district=comp_district,
            )
        )

    if len(adjusted) < MIN_COMP_SAMPLES and district and rooms is not None:
        for comp in peer_listings:
            if comp.dedupe_key == listing.dedupe_key:
                continue
            raw = _ppm(comp)
            if raw is None:
                continue
            comp_district = extract_district_key(f"{comp.address} {comp.title}")
            if comp_district != district:
                continue
            if any(c.dedupe_key == comp.dedupe_key for c in adjusted):
                continue
            weight = _similarity_weight(listing, comp) * 0.7
            if weight <= 0:
                weight = 0.2
            adj_ppm = _hedonic_adjust_ppm(listing, comp, raw)
            adjusted.append(
                AdjustedComp(
                    dedupe_key=comp.dedupe_key,
                    raw_ppm=raw,
                    adjusted_ppm=adj_ppm,
                    area=comp.area or 0,
                    weight=weight,
                    district=comp_district,
                )
            )

    if len(adjusted) < MIN_COMP_SAMPLES:
        return None

    weighted = [(c.adjusted_ppm, c.weight) for c in adjusted]
    median = _weighted_median(weighted)
    p25 = _weighted_percentile(weighted, 0.25)
    p75 = _weighted_percentile(weighted, 0.75)
    iqr_pct = round((p75 - p25) / median * 100, 1) if median > 0 else 99.0

    source = "district_rooms" if rooms else "district"
    conf = _confidence(len(adjusted), iqr_pct, bool(district))

    if _peer_deviation(median, reference) > 0.35:
        conf = "low" if conf != "none" else "none"

    return CompAnalysis(
        adjusted_median_m2=median,
        adjusted_p25_m2=p25,
        adjusted_p75_m2=p75,
        sample_size=len(adjusted),
        confidence=conf,
        comp_source=source,
        iqr_pct=iqr_pct,
        comps=sorted(adjusted, key=lambda c: c.weight, reverse=True)[:12],
    )


def _peer_deviation(peer: int, reference: int) -> float:
    if reference <= 0:
        return 0.0
    return abs(peer - reference) / reference
