from __future__ import annotations

import asyncio
import logging
import re

from bot.browser.context import open_site_context
from bot.filters import apply_heuristics, matches_card_criteria, passes_minimal_ingest
from bot.models import ApartmentListing
from bot.parse_utils import is_studio, pick_main_price
from bot.settings import (
    CIAN_MAX_PAGES_PER_QUERY,
    CIAN_SEARCH_URL,
    CIAN_WIDE_SEARCH_URL,
    ScanSettings,
    SearchCriteria,
    cian_scan_plan,
)

logger = logging.getLogger(__name__)

EXTRACT_CARDS_JS = """
() => {
  const cards = [];
  for (const card of document.querySelectorAll('[data-name="CardComponent"]')) {
    const linkEl = card.querySelector('a[href*="/sale/flat/"]');
    if (!linkEl) continue;
    const href = linkEl.href.split('?')[0];
    const priceEl = card.querySelector('[data-mark="MainPrice"], [data-testid="price-amount"]');
    const titleEl = card.querySelector('[data-mark="OfferTitle"], [data-name="TitleComponent"]');
    const geoEl = card.querySelector('[data-name="GeoLabel"], [data-name="SpecialGeo"]');
    const text = (card.innerText || '').replace(/\\s+/g, ' ').trim();
    const img = card.querySelector('img');
    cards.push({
      href,
      text,
      priceText: priceEl ? priceEl.innerText.trim() : '',
      title: titleEl ? titleEl.innerText.trim() : '',
      address: geoEl ? geoEl.innerText.replace(/\\s+/g, ' ').trim() : '',
      image: img ? img.src : null,
    });
  }
  return cards;
}
"""

EXTRACT_DETAIL_JS = """
() => {
  const facts = {};
  const amenities = [];
  const body = (document.body.innerText || '');
  const title = document.querySelector('h1')?.innerText?.trim() || '';
  const descEl = document.querySelector('[data-name="Description"]')
    || document.querySelector('[data-name="OfferDescription"]');
  const description = descEl ? descEl.innerText.trim() : '';

  document.querySelectorAll(
    '[data-name="ObjectFactItem"], [data-name="OfferFactItem"], [data-name="OfferSummaryInfoItem"]'
  ).forEach(el => {
    const t = (el.innerText || '').trim();
    const parts = t.split('\\n').map(x => x.trim()).filter(Boolean);
    if (parts.length >= 2) facts[parts[0]] = parts.slice(1).join(' ');
    else if (t) facts[t] = true;
  });

  document.querySelectorAll(
    '[data-name="ObjectInfrastructureItem"], [data-name="InfrastructureItem"], [data-name="FeaturesItem"]'
  ).forEach(el => {
    const t = (el.innerText || '').trim();
    if (t && t.length < 80) amenities.push(t);
  });

  const metroMatch = body.match(/(\\d+)\\s*мин(?:ут)?\\s*пешком/i);
  const offerType = body.includes('Первичная продажа') ? 'primary' : 'secondary';
  return {
    title,
    description,
    facts,
    amenities,
    offerType,
    bodySnippet: body.slice(0, 16000),
    metroMatch: metroMatch ? metroMatch[1] : null,
  };
}
"""

AREA_RE = re.compile(r"([\d]+(?:[.,]\d+)?)\s*м²")
FLOOR_RE = re.compile(r"(\d+)\s*/\s*(\d+)\s*этаж", re.I)
METRO_WALK_RE = re.compile(r"(\d+)\s*мин(?:ут)?\s*пешком", re.I)
OFFER_ID_RE = re.compile(r"/sale/flat/(\d+)")


def _parse_card(raw: dict, *, max_price: int) -> ApartmentListing | None:
    href = raw.get("href") or ""
    m = OFFER_ID_RE.search(href)
    if not m:
        return None

    text = raw.get("text") or ""
    price_text = raw.get("priceText") or text
    price = pick_main_price(price_text, max_price=max_price) or pick_main_price(text, max_price=max_price)

    area_m = AREA_RE.search(text)
    floor_m = FLOOR_RE.search(text)
    metro_m = METRO_WALK_RE.search(text)

    title = (raw.get("title") or "").strip()
    if not title:
        lines = [x.strip() for x in text.split("\n") if x.strip()]
        title = next(
            (x for x in lines if ("м²" in x or "м2" in x) and "этаж" in x.lower()),
            next((x for x in lines if "квар" in x.lower() or "комн" in x.lower()), lines[0] if lines else ""),
        )

    address = (raw.get("address") or "").strip()
    if not address:
        for line in text.split("\n"):
            line = line.strip()
            if "Москва" in line or "м." in line:
                address = line
                break

    listing = ApartmentListing(
        listing_id=m.group(1),
        source="cian",
        url=href,
        title=title,
        price=price,
        area=float(area_m.group(1).replace(",", ".")) if area_m else None,
        floor=int(floor_m.group(1)) if floor_m else None,
        floors_total=int(floor_m.group(2)) if floor_m else None,
        metro_walk_min=int(metro_m.group(1)) if metro_m else None,
        address=address,
        description=text,
        image_url=raw.get("image"),
    )
    return apply_heuristics(listing)


def _apply_detail(listing: ApartmentListing, detail: dict) -> ApartmentListing:
    listing.title = detail.get("title") or listing.title
    listing.description = detail.get("description") or listing.description
    facts = detail.get("facts") or {}
    listing.raw_facts.update(facts)
    if detail.get("offerType"):
        listing.raw_facts["offer_type"] = detail["offerType"]
    if detail.get("amenities"):
        listing.raw_facts["amenities"] = detail["amenities"]

    if listing.metro_walk_min is None and detail.get("metroMatch"):
        listing.metro_walk_min = int(detail["metroMatch"])

    blob_parts = [
        listing.description,
        listing.title,
        " ".join(f"{k} {v}" for k, v in facts.items()),
        " ".join(detail.get("amenities") or []),
        detail.get("bodySnippet") or "",
    ]
    blob = " ".join(blob_parts).lower()

    amenities = detail.get("amenities") or []
    if any(a.strip().lower() == "лифт" for a in amenities):
        listing.has_elevator = True
    elif "лифт" in blob:
        listing.has_elevator = not any(x in blob for x in ("без лифта", "лифт нет", "лифта нет"))

    for key, val in facts.items():
        low_key = str(key).lower()
        low_val = str(val).lower()
        if "плит" in low_key or "плит" in low_val:
            if "электр" in low_val:
                listing.stove_type = "electric"
            elif "газ" in low_val:
                listing.stove_type = "gas"

    if listing.stove_type is None:
        if "электрич" in blob or "электроплит" in blob or "индукцион" in blob:
            listing.stove_type = "electric"
        elif re.search(r"газов\w*\s+плит", blob) or "газ в квартире" in blob:
            listing.stove_type = "gas"

    return apply_heuristics(listing)


async def _enrich_listing(page, listing: ApartmentListing) -> ApartmentListing:
    try:
        await page.goto(listing.url, wait_until="domcontentloaded", timeout=90_000)
        await page.wait_for_timeout(2000)
        detail = await page.evaluate(EXTRACT_DETAIL_JS)
    except Exception as exc:
        logger.warning("Cian detail failed %s: %s", listing.listing_id, exc)
        listing.raw_facts["detail_error"] = str(exc)
        return listing

    return _apply_detail(listing, detail)


async def _wait_for_cards(page) -> bool:
    for attempt in range(3):
        try:
            await page.wait_for_selector(
                '[data-name="CardComponent"]',
                timeout=20_000,
            )
            await page.wait_for_timeout(1500)
            count = await page.locator('[data-name="CardComponent"]').count()
            if count > 0:
                return True
        except Exception:
            logger.warning("Cian cards wait attempt %s/3", attempt + 1)
            await page.wait_for_timeout(2000)
    return False


async def _load_cian_page(page, page_url: str) -> list[dict]:
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            await page.goto(page_url, wait_until="domcontentloaded", timeout=120_000)
            if await _wait_for_cards(page):
                return await page.evaluate(EXTRACT_CARDS_JS)
            logger.warning("Cian: no cards on %s, retry reload", page_url)
            await page.reload(wait_until="domcontentloaded", timeout=120_000)
            if await _wait_for_cards(page):
                return await page.evaluate(EXTRACT_CARDS_JS)
        except Exception as exc:
            last_exc = exc
            logger.warning("Cian load attempt %s/3 failed: %s", attempt + 1, exc)
            await page.wait_for_timeout(3000)
    if last_exc:
        raise last_exc
    return []


async def _fetch_cian_pages(
    page,
    *,
    base_url: str,
    max_pages: int,
    max_price: int,
    seen: set[str],
    listings: list[ApartmentListing],
    wide: bool,
    criteria: SearchCriteria,
    scan: ScanSettings,
    segment_label: str = "",
) -> int:
    """Пагинация одного сегмента. Возвращает число новых карточек."""
    segment_added = 0
    for page_num in range(1, max_pages + 1):
        page_url = base_url if page_num == 1 else f"{base_url}&p={page_num}"
        try:
            raw_cards = await _load_cian_page(page, page_url)
        except Exception as exc:
            logger.warning("Cian %s page %s failed: %s", segment_label, page_num, exc)
            if page_num == 1:
                break
            continue

        if not raw_cards:
            logger.info("Cian %s page %s empty — end of segment", segment_label, page_num)
            break

        page_added = 0
        page_skipped = 0
        for raw in raw_cards:
            listing = _parse_card(raw, max_price=max_price)
            if listing is None or listing.listing_id in seen:
                page_skipped += 1
                continue

            if is_studio(listing.title, listing.description):
                page_skipped += 1
                continue

            if wide or segment_label.startswith("flip-"):
                if not passes_minimal_ingest(listing, max_price=max_price):
                    page_skipped += 1
                    continue
            elif not matches_card_criteria(listing, criteria).ok:
                page_skipped += 1
                continue

            seen.add(listing.listing_id)
            listings.append(listing)
            page_added += 1
            segment_added += 1

        logger.info(
            "Cian %s p%s: raw=%s new=%s skip=%s total=%s",
            segment_label or "all",
            page_num,
            len(raw_cards),
            page_added,
            page_skipped,
            len(listings),
        )
        await asyncio.sleep(0.6)

    return segment_added


async def fetch_cian_listings(
    criteria: SearchCriteria,
    *,
    scan: ScanSettings | None = None,
    max_pages: int = 3,
    enrich_details: bool = True,
    max_enrich: int = 60,
    wide: bool = False,
    peer_listings: list[ApartmentListing] | None = None,
    segmented: bool = True,
    max_pages_per_query: int | None = None,
) -> list[ApartmentListing]:
    from bot.deals import enrich_priority
    from bot.settings import ScanSettings as SS

    scan = scan or SS()
    wide = wide or scan.wide_scan
    pages_cap = max_pages_per_query or min(max_pages, CIAN_MAX_PAGES_PER_QUERY)

    listings: list[ApartmentListing] = []
    seen: set[str] = set()

    async with open_site_context("cian", headless=True) as (ctx, _site):
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()

        if wide and segmented:
            for seg_url, label, seg_wide in cian_scan_plan(criteria):
                added = await _fetch_cian_pages(
                    page,
                    base_url=seg_url,
                    max_pages=pages_cap,
                    max_price=criteria.max_price,
                    seen=seen,
                    listings=listings,
                    wide=seg_wide,
                    criteria=criteria,
                    scan=scan,
                    segment_label=label,
                )
                logger.info("Cian %s done: +%s (total %s)", label, added, len(listings))
        else:
            if wide:
                url = CIAN_WIDE_SEARCH_URL.format(max_price=criteria.max_price)
            else:
                url = CIAN_SEARCH_URL.format(
                    max_price=criteria.max_price,
                    min_area=int(criteria.min_area),
                    metro_min=criteria.max_metro_walk_min,
                    min_floor=criteria.min_floor,
                )
            await _fetch_cian_pages(
                page,
                base_url=url,
                max_pages=pages_cap,
                max_price=criteria.max_price,
                seen=seen,
                listings=listings,
                wide=wide,
                criteria=criteria,
                scan=scan,
            )

        if enrich_details and listings:
            enrich_queue = enrich_priority(
                listings, criteria, scan, peer_listings=peer_listings or listings
            )[:max_enrich]
            enrich_keys = {x.dedupe_key for x in enrich_queue}
            detail_page = await ctx.new_page()
            logger.info("Cian enriching %s/%s", len(enrich_keys), len(listings))
            for listing in listings:
                if listing.dedupe_key not in enrich_keys:
                    continue
                await _enrich_listing(detail_page, listing)
                await asyncio.sleep(0.5)

    logger.info("Cian total parsed: %s", len(listings))
    return listings
