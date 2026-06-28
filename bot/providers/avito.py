from __future__ import annotations

import asyncio
import logging
import re

from bot.browser.context import open_site_context
from bot.filters import apply_heuristics, matches_card_criteria, passes_minimal_ingest
from bot.models import ApartmentListing
from bot.parse_utils import is_studio, pick_main_price
from bot.settings import (
    AVITO_SEARCH_URL,
    AVITO_WIDE_SEARCH_URL,
    ScanSettings,
    SearchCriteria,
    avito_price_segments,
    build_avito_segment_url,
)

logger = logging.getLogger(__name__)

EXTRACT_ITEMS_JS = """
() => {
  const out = [];
  const nodes = document.querySelectorAll('[data-marker="item"], div[data-item-id]');
  for (const item of nodes) {
    const link = item.querySelector('a[data-marker="item-title"]')
      || item.querySelector('a[itemprop="url"]')
      || item.querySelector('a[href*="/kvartiry/"]');
    if (!link) continue;
    const href = link.href.split('?')[0];
    if (!href.includes('/kvartiry/')) continue;
    const title = (link.innerText || link.getAttribute('title') || '').replace(/\\s+/g, ' ').trim();
    const priceEl = item.querySelector('[data-marker="item-price"], [itemprop="price"], meta[itemprop="price"]');
    const geoEl = item.querySelector('[data-marker="item-address"], [data-marker="item-location"]');
    const text = (item.innerText || '').replace(/\\s+/g, ' ').trim();
    const img = item.querySelector('img');
    let priceText = '';
    if (priceEl) {
      priceText = priceEl.innerText?.trim() || priceEl.getAttribute('content') || '';
    }
    out.push({
      href,
      title,
      text,
      priceText,
      address: geoEl ? geoEl.innerText.replace(/\\s+/g, ' ').trim() : '',
      image: img ? img.src : null,
    });
  }
  return out;
}
"""

EXTRACT_DETAIL_JS = """
() => {
  const params = [];
  document.querySelectorAll(
    'li.params-paramsList__item, [data-marker="item-params"] li, [data-marker="item-params"] span, [data-marker="item-view/item-params"] li'
  ).forEach(el => {
    const t = (el.innerText || '').trim();
    if (t && t.length < 120) params.push(t);
  });
  const description = document.querySelector('[data-marker="item-view/item-description"]')?.innerText?.trim() || '';
  const title = document.querySelector('h1[itemprop="name"], h1')?.innerText?.trim() || '';
  const body = document.body.innerText.slice(0, 20000);
  const lines = body.split('\\n').map(x => x.trim()).filter(Boolean);
  const facts = {};
  for (const line of lines) {
    const m = line.match(/^([^:]{2,40}):\\s*(.+)$/);
    if (m) facts[m[1].trim()] = m[2].trim();
  }
  return { title, description, params: [...new Set(params)], facts, bodySnippet: body };
}
"""

AREA_RE = re.compile(r"([\d]+(?:[.,]\d+)?)\s*м²")
FLOOR_RE = re.compile(r"(\d+)/(\d+)\s*эт", re.I)
METRO_RE = re.compile(r"(\d+)\s*(?:–|-)?\s*(\d+)?\s*(?:мин\.?|минут)", re.I)
METRO_WALK_RE = re.compile(r"(\d+)\s*мин(?:\.|ут)?\s*пешком", re.I)
AVITO_MAX_PAGES = 50


def _item_id(href: str) -> str | None:
    m = re.search(r"(\d{8,})", href)
    return m.group(1) if m else None


def _parse_metro_walk(text: str) -> int | None:
    if "пешком" not in text.lower():
        return None
    walk = METRO_WALK_RE.search(text)
    if walk:
        return int(walk.group(1))
    metro = METRO_RE.search(text)
    if not metro:
        return None
    return int(metro.group(1))


def _parse_item(raw: dict, *, max_price: int) -> ApartmentListing | None:
    href = raw.get("href") or ""
    listing_id = _item_id(href)
    if not listing_id:
        return None

    text = raw.get("text") or ""
    title = (raw.get("title") or text[:120]).strip()
    if title.lower().startswith("ещё") or "фото" in title.lower()[:20]:
        title = text.split("\n")[0][:120] if text else title

    price_text = raw.get("priceText") or text
    price = pick_main_price(price_text, max_price=max_price) or pick_main_price(text, max_price=max_price)

    area_m = AREA_RE.search(text) or AREA_RE.search(title)
    floor_m = FLOOR_RE.search(text) or FLOOR_RE.search(title)

    listing = ApartmentListing(
        listing_id=listing_id,
        source="avito",
        url=href if href.startswith("http") else f"https://www.avito.ru{href}",
        title=title,
        price=price,
        area=float(area_m.group(1).replace(",", ".")) if area_m else None,
        floor=int(floor_m.group(1)) if floor_m else None,
        floors_total=int(floor_m.group(2)) if floor_m else None,
        metro_walk_min=_parse_metro_walk(text) or _parse_metro_walk(raw.get("address") or ""),
        address=(raw.get("address") or "").strip(),
        description=text,
        image_url=raw.get("image"),
    )
    return apply_heuristics(listing)


def _apply_detail(listing: ApartmentListing, detail: dict) -> ApartmentListing:
    listing.title = detail.get("title") or listing.title
    listing.description = detail.get("description") or listing.description
    params = detail.get("params") or []
    facts = detail.get("facts") or {}
    listing.raw_facts["params"] = params
    listing.raw_facts.update(facts)
    if any("дду" in p.lower() or "долев" in p.lower() or "новострой" in p.lower() for p in params):
        listing.raw_facts["offer_type"] = "primary"

    blob = " ".join(
        [
            listing.description,
            listing.title,
            " ".join(params),
            " ".join(f"{k}: {v}" for k, v in facts.items()),
            detail.get("bodySnippet") or "",
        ]
    ).lower()

    for key, val in facts.items():
        low_key = key.lower()
        low_val = val.lower()
        if "лифт" in low_key:
            if re.search(r"\b0\b", low_val) or any(x in low_val for x in ("нет", "отсутств", "—")):
                listing.has_elevator = False
            elif re.search(r"[1-9]", low_val) or any(x in low_val for x in ("да", "есть")):
                listing.has_elevator = True
        if "плит" in low_key or "кухн" in low_key:
            if "электр" in low_val:
                listing.stove_type = "electric"
            elif "газ" in low_val:
                listing.stove_type = "gas"

    if "лифт" in blob:
        if any(x in blob for x in ("пассажирский лифт: нет", "грузовой лифт: нет", "без лифта", "лифт нет", "лифта нет")):
            listing.has_elevator = False
        elif any(x in blob for x in ("пассажирский лифт: да", "лифт: да", "есть лифт")):
            listing.has_elevator = True

    for param in params:
        low = param.lower()
        if "лифт" in low:
            if re.search(r":\s*0\b", low) or "нет" in low:
                listing.has_elevator = False
            elif re.search(r":\s*[1-9]", low) or "да" in low or "есть" in low:
                listing.has_elevator = True
        if "электрич" in low and "плит" in low:
            listing.stove_type = "electric"
        elif "газ" in low and "плит" in low:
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
        await page.wait_for_timeout(2500)
        detail = await page.evaluate(EXTRACT_DETAIL_JS)
    except Exception as exc:
        logger.warning("Avito detail failed %s: %s", listing.listing_id, exc)
        listing.raw_facts["detail_error"] = str(exc)
        return listing

    return _apply_detail(listing, detail)


async def _wait_for_items(page) -> bool:
    for attempt in range(3):
        try:
            await page.wait_for_selector(
                '[data-marker="item"], div[data-item-id]',
                timeout=20_000,
            )
            await page.wait_for_timeout(1500)
            count = await page.locator('[data-marker="item"], div[data-item-id]').count()
            if count > 0:
                return True
        except Exception:
            logger.warning("Avito items wait attempt %s/3", attempt + 1)
            await page.wait_for_timeout(2000)
    return False


async def _load_avito_page(page, page_url: str) -> list[dict]:
    await page.goto(page_url, wait_until="domcontentloaded", timeout=120_000)
    if not await _wait_for_items(page):
        logger.warning("Avito: no items on %s, retry reload", page_url)
        await page.reload(wait_until="domcontentloaded", timeout=120_000)
        if not await _wait_for_items(page):
            return []
    return await page.evaluate(EXTRACT_ITEMS_JS)


async def _fetch_avito_pages(
    page,
    *,
    base_url: str,
    max_pages: int,
    max_price: int,
    seen: set[str],
    listings: list[ApartmentListing],
    wide: bool,
    criteria: SearchCriteria,
    segment_label: str = "",
) -> int:
    segment_added = 0
    for page_num in range(1, max_pages + 1):
        page_url = base_url if page_num == 1 else f"{base_url}&p={page_num}"
        try:
            raw_items = await _load_avito_page(page, page_url)
        except Exception as exc:
            logger.warning("Avito %s page %s failed: %s", segment_label, page_num, exc)
            if page_num == 1:
                break
            continue

        if not raw_items:
            logger.info("Avito %s page %s empty — end of segment", segment_label, page_num)
            break

        page_added = 0
        page_skipped = 0
        for raw in raw_items:
            listing = _parse_item(raw, max_price=max_price)
            if listing is None or listing.listing_id in seen:
                page_skipped += 1
                continue

            if is_studio(listing.title, listing.description):
                page_skipped += 1
                continue

            if wide:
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
            "Avito %s p%s: raw=%s new=%s skip=%s total=%s",
            segment_label or "all",
            page_num,
            len(raw_items),
            page_added,
            page_skipped,
            len(listings),
        )
        await asyncio.sleep(0.8)

    return segment_added


async def fetch_avito_listings(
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
    pages_cap = max_pages_per_query or min(max_pages, AVITO_MAX_PAGES)

    listings: list[ApartmentListing] = []
    seen: set[str] = set()

    async with open_site_context("avito", headless=True) as (ctx, _site):
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()

        if wide and segmented:
            for min_p, max_p, label in avito_price_segments(criteria.max_price):
                seg_url = build_avito_segment_url(min_p, max_p)
                added = await _fetch_avito_pages(
                    page,
                    base_url=seg_url,
                    max_pages=pages_cap,
                    max_price=criteria.max_price,
                    seen=seen,
                    listings=listings,
                    wide=True,
                    criteria=criteria,
                    segment_label=label,
                )
                logger.info("Avito segment %s done: +%s (total %s)", label, added, len(listings))
        else:
            base_url = (
                AVITO_WIDE_SEARCH_URL.format(max_price=criteria.max_price)
                if wide
                else AVITO_SEARCH_URL.format(max_price=criteria.max_price)
            )
            await _fetch_avito_pages(
                page,
                base_url=base_url,
                max_pages=pages_cap,
                max_price=criteria.max_price,
                seen=seen,
                listings=listings,
                wide=wide,
                criteria=criteria,
            )

        if enrich_details and listings:
            enrich_queue = enrich_priority(
                listings, criteria, scan, peer_listings=peer_listings or listings
            )[:max_enrich]
            enrich_keys = {x.dedupe_key for x in enrich_queue}
            detail_page = await ctx.new_page()
            logger.info("Avito enriching %s/%s", len(enrich_keys), len(listings))
            for listing in listings:
                if listing.dedupe_key not in enrich_keys:
                    continue
                await _enrich_listing(detail_page, listing)
                await asyncio.sleep(0.6)

    logger.info("Avito total parsed: %s", len(listings))
    return listings
