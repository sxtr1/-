from __future__ import annotations

import statistics
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from bot.analysis.districts import extract_district_key, extract_rooms, reference_price_m2
from bot.models import ApartmentListing

try:
    from bot.analysis.comps import analyze_comps
except ImportError:
    analyze_comps = None  # type: ignore

# Оценка издержек круговой сделки (покупка + продажа): нотариус, комиссии, налоги (упрощённо)
DEFAULT_TRANSACTION_COST_PCT = 0.06  # ~6% на вход+выход
MIN_TRUSTED_PRICE = 2_000_000
MIN_TRUSTED_PPM = 80_000
MAX_TRUSTED_NET_PROFIT_PCT = 25.0
MIN_PEER_SAMPLES_STRONG = 5
MIN_PEER_SAMPLES_WEAK = 3
PEER_REFERENCE_MAX_DEVIATION = 0.25
MARKET_PRICE_RATIO_VERIFY = 1.35
MARGIN_ANOMALY_PCT = 30.0
LIQUIDITY_DISCOUNT = 0.03
MAX_FLIP_LOW_CONFIDENCE = 7.0
MAX_FLIP_NO_COMPS = 6.0


@dataclass
class ResaleMetrics:
    market_value: int
    gross_profit: int
    gross_profit_pct: float
    net_profit_estimate: int
    net_profit_pct: float
    transaction_cost_pct: float = DEFAULT_TRANSACTION_COST_PCT

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class MarketStats:
    price_per_m2: int
    district_key: str | None
    reference_m2: int
    peer_median_m2: int | None
    market_median_m2: int
    price_vs_market_pct: float
    market_position: str
    deal_score: float
    resale: ResaleMetrics | None = None
    rooms: int | None = None
    sample_size: int = 0
    market_confidence: str = "none"  # high | medium | low | none
    comp_source: str = "reference"  # district_rooms | district | reference
    needs_manual_verification: bool = False
    is_margin_anomaly: bool = False
    comp_analysis: dict | None = None
    arv_p25_m2: int | None = None
    arv_p75_m2: int | None = None
    comp_iqr_pct: float | None = None

    def to_dict(self) -> dict:
        d = asdict(self)
        if self.resale:
            d["resale"] = self.resale.to_dict()
        return d


@dataclass
class ListingAnalysis:
    score: float
    verdict: str
    is_good_deal: bool
    market: MarketStats
    resale_verdict: str = ""
    flip_score: float = 0.0
    pros: list[str] = field(default_factory=list)
    cons: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    summary: str = ""
    model: str = "heuristic"
    analyzed_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict:
        d = asdict(self)
        d["market"] = self.market.to_dict()
        return d

    @classmethod
    def from_dict(cls, data: dict) -> ListingAnalysis:
        market_data = dict(data["market"])
        resale_raw = market_data.pop("resale", None)
        market = MarketStats(**market_data)
        if resale_raw:
            market.resale = ResaleMetrics(**resale_raw)
        return cls(
            score=float(data["score"]),
            verdict=data["verdict"],
            is_good_deal=bool(data["is_good_deal"]),
            market=market,
            resale_verdict=data.get("resale_verdict") or "",
            flip_score=float(data.get("flip_score") or 0),
            pros=list(data.get("pros") or []),
            cons=list(data.get("cons") or []),
            risks=list(data.get("risks") or []),
            summary=data.get("summary") or "",
            model=data.get("model") or "heuristic",
            analyzed_at=data.get("analyzed_at") or datetime.now(timezone.utc).isoformat(),
        )


def _price_per_m2(listing: ApartmentListing) -> int | None:
    if listing.price > 0 and listing.area and listing.area > 0:
        return int(round(listing.price / listing.area))
    return None


def _is_trusted_listing_price(price: int, ppm: int, reference_m2: int) -> bool:
    if price < MIN_TRUSTED_PRICE:
        return False
    floor_ppm = min(reference_m2 * 0.45, MIN_TRUSTED_PPM) if reference_m2 > 0 else MIN_TRUSTED_PPM
    return ppm >= floor_ppm


def _sanitize_resale(
    price: int,
    ppm: int,
    reference_m2: int,
    resale: ResaleMetrics | None,
) -> ResaleMetrics | None:
    if resale is None:
        return None
    if not _is_trusted_listing_price(price, ppm, reference_m2):
        return None
    if abs(resale.net_profit_pct) > MAX_TRUSTED_NET_PROFIT_PCT:
        return None
    return resale


def compute_resale_metrics(
    price: int,
    area: float,
    market_median_m2: int,
    *,
    transaction_cost_pct: float = DEFAULT_TRANSACTION_COST_PCT,
    liquidity_discount: float = 0.0,
) -> ResaleMetrics:
    effective_m2 = int(round(market_median_m2 * (1.0 - liquidity_discount)))
    market_value = int(round(effective_m2 * area))
    gross_profit = market_value - price
    gross_profit_pct = round(gross_profit / price * 100, 1) if price > 0 else 0.0
    costs = int(round(price * transaction_cost_pct / 2 + market_value * transaction_cost_pct / 2))
    net_profit = market_value - price - costs
    net_profit_pct = round(net_profit / price * 100, 1) if price > 0 else 0.0
    return ResaleMetrics(
        market_value=market_value,
        gross_profit=gross_profit,
        gross_profit_pct=gross_profit_pct,
        net_profit_estimate=net_profit,
        net_profit_pct=net_profit_pct,
        transaction_cost_pct=transaction_cost_pct,
    )


def _position_from_delta(delta_pct: float) -> str:
    if delta_pct <= -8:
        return "below_market"
    if delta_pct >= 8:
        return "above_market"
    return "at_market"


def _deal_score_from_delta(delta_pct: float) -> float:
    score = 6.5 - (delta_pct / 25.0) * 3.0
    return max(1.0, min(10.0, round(score, 1)))


def _flip_score_from_resale(resale: ResaleMetrics) -> float:
    """0-10: потенциал заработка на перепродаже (консервативная шкала)."""
    net = resale.net_profit_pct
    if net >= 12:
        return 9.0
    if net >= 8:
        return 8.0
    if net >= 5:
        return 7.0
    if net >= 3:
        return 6.0
    if net >= 0:
        return 5.0
    if net >= -5:
        return 4.0
    return max(1.0, 3.0 + net / 5.0)


def _peer_deviation(peer: int, reference: int) -> float:
    if reference <= 0:
        return 0.0
    return abs(peer - reference) / reference


def _confidence_from(sample_size: int, deviation: float, has_peer: bool) -> str:
    if not has_peer:
        return "none"
    if sample_size >= MIN_PEER_SAMPLES_STRONG and deviation <= 0.15:
        return "high"
    if sample_size >= MIN_PEER_SAMPLES_WEAK and deviation <= PEER_REFERENCE_MAX_DEVIATION:
        return "medium"
    return "low"


def _conservative_market_m2(
    peer_median: int | None,
    reference: int,
    sample_size: int,
) -> tuple[int, str, str]:
    """Смешиваем компы с ориентиром района, не доверяем широкому рынку Москвы."""
    if peer_median is None:
        return reference, "none", "reference"

    deviation = _peer_deviation(peer_median, reference)
    confidence = _confidence_from(sample_size, deviation, True)

    if deviation <= PEER_REFERENCE_MAX_DEVIATION and sample_size >= MIN_PEER_SAMPLES_STRONG:
        return peer_median, confidence, "district_rooms" if sample_size else "district"

    ref_weight = 0.35
    if sample_size < MIN_PEER_SAMPLES_STRONG:
        ref_weight = max(ref_weight, 1.0 - sample_size / (MIN_PEER_SAMPLES_STRONG * 2))
    if deviation > PEER_REFERENCE_MAX_DEVIATION:
        ref_weight = max(ref_weight, 0.65)

    capped_peer = peer_median
    if deviation > PEER_REFERENCE_MAX_DEVIATION:
        if peer_median > reference:
            capped_peer = min(peer_median, int(reference * 1.12))
        else:
            capped_peer = max(peer_median, int(reference * 0.88))

    peer_weight = 1.0 - ref_weight
    blended = int(round(capped_peer * peer_weight + reference * ref_weight))
    return blended, confidence, "district"


def apply_confidence_caps(flip_score: float, market: MarketStats) -> float:
    """Ограничиваем flip_score при слабых компах и аномальной марже."""
    capped = flip_score
    conf = market.market_confidence
    if conf != "high":
        capped = min(capped, MAX_FLIP_LOW_CONFIDENCE)
    if market.sample_size < MIN_PEER_SAMPLES_STRONG:
        capped = min(capped, MAX_FLIP_LOW_CONFIDENCE)
    if market.sample_size < MIN_PEER_SAMPLES_WEAK:
        capped = min(capped, MAX_FLIP_NO_COMPS)
    if market.needs_manual_verification:
        capped = min(capped, MAX_FLIP_LOW_CONFIDENCE)
    if market.is_margin_anomaly:
        capped = min(capped, MAX_FLIP_LOW_CONFIDENCE)
    resale = market.resale
    if resale and resale.net_profit_pct < 0:
        capped = min(capped, 4.0)
    elif resale and resale.net_profit_pct < 3:
        capped = min(capped, 5.5)
    return max(1.0, round(capped, 1))


def build_peer_index(listings: list[ApartmentListing]) -> dict[tuple[str | None, int | None], list[int]]:
    index: dict[tuple[str | None, int | None], list[int]] = {}
    for listing in listings:
        ppm = _price_per_m2(listing)
        if ppm is None:
            continue
        district = extract_district_key(f"{listing.address} {listing.title} {listing.description}")
        reference = reference_price_m2(district)
        if not _is_trusted_listing_price(listing.price, ppm, reference):
            continue
        rooms = extract_rooms(listing.title)
        # Только локальные компы: район+комнаты или район. Без (None, rooms) — это «вся Москва».
        for key in ((district, rooms), (district, None)):
            if key[0] is None:
                continue
            index.setdefault(key, []).append(ppm)
    return index


def _pick_peer_samples(
    peer_index: dict[tuple[str | None, int | None], list[int]],
    district: str | None,
    rooms: int | None,
) -> tuple[list[int], str]:
    if not peer_index or not district:
        return [], "reference"
    for key, label in (((district, rooms), "district_rooms"), ((district, None), "district")):
        samples = peer_index.get(key) or []
        if len(samples) >= MIN_PEER_SAMPLES_WEAK:
            return samples, label
    return [], "reference"


def compute_market_stats(
    listing: ApartmentListing,
    *,
    peer_index: dict[tuple[str | None, int | None], list[int]] | None = None,
    peer_listings: list[ApartmentListing] | None = None,
) -> MarketStats | None:
    ppm = _price_per_m2(listing)
    if ppm is None or not listing.area:
        return None

    blob = f"{listing.address} {listing.title} {listing.description}"
    district = extract_district_key(blob)
    rooms = extract_rooms(listing.title)
    reference = reference_price_m2(district)

    peer_median: int | None = None
    sample_size = 0
    comp_source = "reference"
    comp_analysis_dict: dict | None = None
    arv_p25: int | None = None
    arv_p75: int | None = None
    comp_iqr: float | None = None

    if analyze_comps and peer_listings:
        comp_result = analyze_comps(listing, peer_listings)
        if comp_result:
            peer_median = comp_result.adjusted_median_m2
            sample_size = comp_result.sample_size
            comp_source = comp_result.comp_source
            comp_analysis_dict = comp_result.to_dict()
            arv_p25 = comp_result.adjusted_p25_m2
            arv_p75 = comp_result.adjusted_p75_m2
            comp_iqr = comp_result.iqr_pct

    if peer_median is None and peer_index:
        samples, comp_source = _pick_peer_samples(peer_index, district, rooms)
        if samples:
            peer_median = int(statistics.median(samples))
            sample_size = len(samples)

    market_median, market_confidence, comp_source = _conservative_market_m2(
        peer_median,
        reference,
        sample_size,
    )
    if peer_median is None:
        comp_source = "reference"

    liquidity = LIQUIDITY_DISCOUNT if market_confidence != "high" else 0.0
    resale_raw = compute_resale_metrics(
        listing.price,
        listing.area,
        market_median,
        liquidity_discount=liquidity,
    )
    resale = _sanitize_resale(listing.price, ppm, reference, resale_raw)

    needs_manual_verification = bool(
        resale and listing.price > 0 and resale.market_value / listing.price > MARKET_PRICE_RATIO_VERIFY
    )
    is_margin_anomaly = bool(resale and resale.net_profit_pct >= MARGIN_ANOMALY_PCT)

    delta_pct = round((ppm - market_median) / market_median * 100, 1) if market_median > 0 else 0.0

    return MarketStats(
        price_per_m2=ppm,
        district_key=district,
        reference_m2=reference,
        peer_median_m2=peer_median,
        market_median_m2=market_median,
        price_vs_market_pct=delta_pct,
        market_position=_position_from_delta(delta_pct),
        deal_score=_deal_score_from_delta(delta_pct),
        resale=resale,
        rooms=rooms,
        sample_size=sample_size,
        market_confidence=market_confidence,
        comp_source=comp_source,
        needs_manual_verification=needs_manual_verification,
        is_margin_anomaly=is_margin_anomaly,
        comp_analysis=comp_analysis_dict,
        arv_p25_m2=arv_p25,
        arv_p75_m2=arv_p75,
        comp_iqr_pct=comp_iqr,
    )
