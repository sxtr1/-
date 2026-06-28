from __future__ import annotations

import logging

from bot.models import ApartmentListing
from bot.mode_deals import enrich_priority_for_mode, rank_listings_for_mode
from bot.modes import SearchMode, criteria_for_mode, scan_for_mode, unified_criteria, unified_scan_settings
from bot.providers.avito import fetch_avito_listings
from bot.providers.cian import fetch_cian_listings
from bot.settings import ScanSettings, SearchCriteria

logger = logging.getLogger(__name__)


async def fetch_all_listings(
    criteria: SearchCriteria,
    scan: ScanSettings,
    *,
    sources: list[str] | None = None,
    max_pages: int = 15,
    enrich_details: bool = True,
    peer_listings: list[ApartmentListing] | None = None,
    cian_segmented: bool = True,
    cian_max_pages_per_query: int | None = None,
) -> list[ApartmentListing]:
    sources = sources or ["cian", "avito"]
    all_listings: list[ApartmentListing] = []
    peers = list(peer_listings or [])

    if "cian" in sources:
        try:
            all_listings.extend(
                await fetch_cian_listings(
                    criteria,
                    scan=scan,
                    max_pages=max_pages,
                    enrich_details=enrich_details,
                    wide=True,
                    max_enrich=scan.max_enrich_per_source,
                    peer_listings=peers,
                    segmented=cian_segmented,
                    max_pages_per_query=cian_max_pages_per_query,
                )
            )
        except Exception as exc:
            logger.exception("Cian collector failed: %s", exc)

    if "avito" in sources:
        try:
            all_listings.extend(
                await fetch_avito_listings(
                    criteria,
                    scan=scan,
                    max_pages=max_pages,
                    enrich_details=enrich_details,
                    wide=True,
                    max_enrich=scan.max_enrich_per_source,
                    peer_listings=peers + all_listings,
                    segmented=cian_segmented,
                    max_pages_per_query=cian_max_pages_per_query,
                )
            )
        except Exception as exc:
            logger.exception("Avito collector failed: %s", exc)

    logger.info("Fetch all: parsed=%s sources=%s", len(all_listings), sources)
    return all_listings


async def pick_deals_for_mode(
    all_listings: list[ApartmentListing],
    mode: SearchMode,
    base_scan: ScanSettings,
    *,
    peer_listings: list[ApartmentListing] | None = None,
) -> list[ApartmentListing]:
    criteria = criteria_for_mode(mode)
    scan = scan_for_mode(mode, base_scan)
    peers = list(peer_listings or []) + all_listings

    picks = rank_listings_for_mode(
        all_listings,
        mode,
        criteria,
        scan,
        peer_listings=peers,
    )
    notify: list[ApartmentListing] = []
    for pick in picks:
        pick.listing.raw_facts["search_mode"] = mode.id
        pick.listing.raw_facts["deal_tier"] = pick.tier
        pick.listing.raw_facts["deal_reasons"] = pick.reasons
        notify.append(pick.listing)

    logger.info("Mode %s: picks=%s from %s", mode.id, len(notify), len(all_listings))
    return notify


async def collect_and_pick_deals(
    criteria: SearchCriteria,
    scan: ScanSettings,
    *,
    sources: list[str] | None = None,
    max_pages: int = 15,
    enrich_details: bool = True,
    peer_listings: list[ApartmentListing] | None = None,
    mode: SearchMode | None = None,
) -> tuple[list[ApartmentListing], list[ApartmentListing]]:
    from bot.modes import MODES, get_mode
    from bot.modes import MODE_MAX_FLIP

    if mode is None:
        mode = get_mode(MODE_MAX_FLIP)

    mode_criteria = criteria_for_mode(mode)
    mode_scan = scan_for_mode(mode, scan)

    all_listings = await fetch_all_listings(
        criteria,
        scan,
        sources=sources,
        max_pages=max_pages,
        enrich_details=enrich_details,
        peer_listings=peer_listings,
    )
    notify = await pick_deals_for_mode(all_listings, mode, scan, peer_listings=peer_listings)
    return notify, all_listings
