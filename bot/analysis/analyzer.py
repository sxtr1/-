from __future__ import annotations

import logging

from bot.analysis.flip_formula import compute_flip_deal, mfi_to_flip_score
from bot.analysis.market import ListingAnalysis, build_peer_index, compute_market_stats
from bot.analysis.renovation import compute_renovation_flip
from bot.analysis.scoring import build_listing_analysis
from bot.models import ApartmentListing
from bot.modes import MODE_MAX_FLIP
from bot.settings import SearchCriteria

logger = logging.getLogger(__name__)


def _attach_flip_model(listing: ApartmentListing, market, analysis: ListingAnalysis) -> dict:
    reno = listing.raw_facts.get("renovation")
    if not reno and market.resale:
        reno = compute_renovation_flip(
            listing,
            price=listing.price,
            market_value=market.resale.market_value,
        ).to_dict()
        listing.raw_facts["renovation"] = reno

    flip_model = compute_flip_deal(listing, market, reno)
    payload = analysis.to_dict()
    if reno:
        payload["renovation"] = reno
    if flip_model:
        payload["flip_model"] = flip_model.to_dict()
        payload["flip_score"] = mfi_to_flip_score(flip_model, market)
        payload["score"] = round((payload["flip_score"] + market.deal_score) / 2, 1)
        if flip_model.mfi_grade in {"A+", "A", "B+"} and flip_model.passes_70_rule:
            if market.market_confidence in {"high", "medium"} and market.sample_size >= 5:
                if not market.needs_manual_verification and not market.is_margin_anomaly:
                    payload["is_good_deal"] = flip_model.net_profit > 0 and flip_model.net_roi_pct >= 5
                else:
                    payload["is_good_deal"] = False
            else:
                payload["is_good_deal"] = False
        else:
            payload["is_good_deal"] = False
    return payload


def attach_analysis(listing: ApartmentListing, analysis: ListingAnalysis) -> ApartmentListing:
    listing.analysis = analysis.to_dict()
    return listing


def attach_market_analysis_batch(
    listings: list[ApartmentListing],
    criteria: SearchCriteria,
    *,
    peer_listings: list[ApartmentListing] | None = None,
    search_mode: str = MODE_MAX_FLIP,
) -> list[ApartmentListing]:
    peers = list(peer_listings or []) + listings
    peer_index = build_peer_index(peers)
    for listing in listings:
        market = compute_market_stats(listing, peer_index=peer_index, peer_listings=peers)
        if market is None:
            continue
        mode = listing.raw_facts.get("search_mode") or search_mode
        analysis = build_listing_analysis(listing, market, search_mode=mode)
        listing.analysis = _attach_flip_model(listing, market, analysis)
    return listings


async def analyze_listing(
    listing: ApartmentListing,
    criteria: SearchCriteria,
    *,
    peer_listings: list[ApartmentListing] | None = None,
    search_mode: str = MODE_MAX_FLIP,
) -> ApartmentListing:
    peers = list(peer_listings or []) + [listing]
    peer_index = build_peer_index(peers)
    market = compute_market_stats(listing, peer_index=peer_index, peer_listings=peers)
    if market is None:
        logger.warning("No market stats for %s", listing.dedupe_key)
        return listing

    analysis = build_listing_analysis(listing, market, search_mode=search_mode)
    listing.analysis = _attach_flip_model(listing, market, analysis)
    return listing


async def analyze_listings(
    listings: list[ApartmentListing],
    criteria: SearchCriteria,
    *,
    peer_listings: list[ApartmentListing] | None = None,
    search_mode: str = MODE_MAX_FLIP,
) -> list[ApartmentListing]:
    if not listings:
        return []
    peers = list(peer_listings or []) + listings
    return attach_market_analysis_batch(
        listings,
        criteria,
        peer_listings=peers,
        search_mode=search_mode,
    )
