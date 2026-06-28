from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from bot.analysis.districts import extract_district_key, extract_rooms
from bot.models import ApartmentListing


class Storage:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS subscribers (
                    chat_id INTEGER PRIMARY KEY,
                    username TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS seen_listings (
                    dedupe_key TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    listing_id TEXT NOT NULL,
                    url TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS outbox (
                    dedupe_key TEXT PRIMARY KEY,
                    payload TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS candidates (
                    search_mode TEXT NOT NULL DEFAULT 'max_flip',
                    dedupe_key TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    flip_score REAL NOT NULL DEFAULT 0,
                    net_profit_pct REAL,
                    ai_score REAL NOT NULL DEFAULT 0,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (search_mode, dedupe_key)
                );
                CREATE TABLE IF NOT EXISTS market_samples (
                    dedupe_key TEXT PRIMARY KEY,
                    price_per_m2 INTEGER NOT NULL,
                    district TEXT,
                    rooms INTEGER,
                    payload TEXT NOT NULL,
                    seen_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS notified_deliveries (
                    search_mode TEXT NOT NULL,
                    dedupe_key TEXT NOT NULL,
                    price INTEGER NOT NULL,
                    flip_score REAL NOT NULL,
                    notified_at TEXT NOT NULL,
                    PRIMARY KEY (search_mode, dedupe_key)
                );
                """
            )
        self._migrate_candidates_schema()
        with self._connect() as conn:
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_candidates_mode_rank
                ON candidates (search_mode, flip_score DESC, net_profit_pct DESC)
                """
            )
        self._seed_candidates_from_seen()

    def _migrate_candidates_schema(self) -> None:
        with self._connect() as conn:
            cols = {row[1] for row in conn.execute("PRAGMA table_info(candidates)").fetchall()}
            if not cols:
                return
            if "search_mode" in cols:
                return
            conn.executescript(
                """
                CREATE TABLE candidates_new (
                    search_mode TEXT NOT NULL DEFAULT 'max_flip',
                    dedupe_key TEXT NOT NULL,
                    tier TEXT NOT NULL,
                    flip_score REAL NOT NULL DEFAULT 0,
                    net_profit_pct REAL,
                    ai_score REAL NOT NULL DEFAULT 0,
                    payload TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (search_mode, dedupe_key)
                );
                INSERT INTO candidates_new
                    (search_mode, dedupe_key, tier, flip_score, net_profit_pct, ai_score, payload, updated_at)
                SELECT 'max_flip', dedupe_key, tier, flip_score, net_profit_pct, ai_score, payload, updated_at
                FROM candidates;
                DROP TABLE candidates;
                ALTER TABLE candidates_new RENAME TO candidates;
                CREATE INDEX IF NOT EXISTS idx_candidates_mode_rank
                    ON candidates (search_mode, flip_score DESC, net_profit_pct DESC);
                """
            )

    def _seed_candidates_from_seen(self) -> None:
        with self._connect() as conn:
            if conn.execute("SELECT COUNT(*) AS c FROM candidates").fetchone()["c"]:
                return
            rows = conn.execute(
                "SELECT payload FROM seen_listings ORDER BY first_seen_at DESC LIMIT 300"
            ).fetchall()
        if not rows:
            return
        listings = [self._listing_from_row(r["payload"]) for r in rows]
        with_analysis = [x for x in listings if x.analysis]
        if with_analysis:
            self.upsert_candidates(with_analysis)

    def _listing_from_row(self, payload: str) -> ApartmentListing:
        data = json.loads(payload)
        data.setdefault("raw_facts", {})
        data.setdefault("analysis", None)
        return ApartmentListing(**data)

    def enqueue_new(self, listings: list[ApartmentListing]) -> int:
        """Legacy outbox — не используется для авто-рассылки."""
        return self.upsert_candidates(listings)

    def upsert_candidates(self, listings: list[ApartmentListing]) -> int:
        now = datetime.now(timezone.utc).isoformat()
        added = 0
        with self._connect() as conn:
            for listing in listings:
                analysis = listing.analysis or {}
                market = analysis.get("market") or {}
                resale = market.get("resale") or {}
                search_mode = listing.raw_facts.get("search_mode") or "max_flip"
                tier = listing.raw_facts.get("deal_tier") or "flip"
                flip_score = float(analysis.get("flip_score") or 0)
                ai_score = float(analysis.get("score") or 0)
                net_profit = resale.get("net_profit_pct")
                reno = analysis.get("renovation") or listing.raw_facts.get("renovation") or {}
                if reno.get("net_profit_pct_with_reno") is not None and reno.get("worth_renovating"):
                    net_profit = reno.get("net_profit_pct_with_reno")
                net_profit_pct = float(net_profit) if net_profit is not None else None

                cur = conn.execute(
                    """
                    INSERT INTO candidates
                    (search_mode, dedupe_key, tier, flip_score, net_profit_pct, ai_score, payload, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(search_mode, dedupe_key) DO UPDATE SET
                      tier=excluded.tier,
                      flip_score=excluded.flip_score,
                      net_profit_pct=excluded.net_profit_pct,
                      ai_score=excluded.ai_score,
                      payload=excluded.payload,
                      updated_at=excluded.updated_at
                    """,
                    (
                        search_mode,
                        listing.dedupe_key,
                        tier,
                        flip_score,
                        net_profit_pct,
                        ai_score,
                        json.dumps(asdict(listing), ensure_ascii=False),
                        now,
                    ),
                )
                added += cur.rowcount
        return added

    def count_candidates(self, *, search_mode: str | None = None, tier: str | None = None) -> int:
        with self._connect() as conn:
            if search_mode and tier:
                row = conn.execute(
                    "SELECT COUNT(*) AS c FROM candidates WHERE search_mode = ? AND tier = ?",
                    (search_mode, tier),
                ).fetchone()
            elif search_mode:
                row = conn.execute(
                    "SELECT COUNT(*) AS c FROM candidates WHERE search_mode = ?",
                    (search_mode,),
                ).fetchone()
            elif tier:
                row = conn.execute(
                    "SELECT COUNT(*) AS c FROM candidates WHERE tier = ?",
                    (tier,),
                ).fetchone()
            else:
                row = conn.execute("SELECT COUNT(*) AS c FROM candidates").fetchone()
        return int(row["c"]) if row else 0

    def fetch_best_deals(
        self,
        *,
        search_mode: str,
        limit: int = 5,
        min_flip_score: float = 0.0,
    ) -> list[ApartmentListing]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT payload FROM candidates
                WHERE search_mode = ? AND flip_score >= ?
                ORDER BY net_profit_pct DESC, flip_score DESC, ai_score DESC
                LIMIT ?
                """,
                (search_mode, min_flip_score, limit),
            ).fetchall()

        return [self._listing_from_row(r["payload"]) for r in rows]

    def fetch_all_candidates(self, *, search_mode: str | None = None) -> list[ApartmentListing]:
        with self._connect() as conn:
            if search_mode:
                rows = conn.execute(
                    "SELECT payload FROM candidates WHERE search_mode = ? ORDER BY flip_score DESC",
                    (search_mode,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT payload FROM candidates ORDER BY search_mode, flip_score DESC"
                ).fetchall()
        return [self._listing_from_row(r["payload"]) for r in rows]

    def fetch_notification_state(self, search_mode: str, dedupe_key: str) -> sqlite3.Row | None:
        with self._connect() as conn:
            return conn.execute(
                "SELECT price, flip_score FROM notified_deliveries WHERE search_mode = ? AND dedupe_key = ?",
                (search_mode, dedupe_key),
            ).fetchone()

    def filter_unnotified(
        self,
        listings: list[ApartmentListing],
        *,
        min_flip_delta: float = 0.4,
    ) -> list[ApartmentListing]:
        fresh: list[ApartmentListing] = []
        for listing in listings:
            search_mode = listing.raw_facts.get("search_mode") or "max_flip"
            analysis = listing.analysis or {}
            flip = float(analysis.get("flip_score") or 0)
            row = self.fetch_notification_state(search_mode, listing.dedupe_key)
            if row is None:
                fresh.append(listing)
                continue
            if abs(listing.price - int(row["price"])) >= 50_000:
                fresh.append(listing)
                continue
            if abs(flip - float(row["flip_score"])) >= min_flip_delta:
                fresh.append(listing)
        return fresh

    def mark_notified(self, listing: ApartmentListing) -> None:
        now = datetime.now(timezone.utc).isoformat()
        search_mode = listing.raw_facts.get("search_mode") or "max_flip"
        flip = float((listing.analysis or {}).get("flip_score") or 0)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO notified_deliveries (search_mode, dedupe_key, price, flip_score, notified_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(search_mode, dedupe_key) DO UPDATE SET
                  price=excluded.price,
                  flip_score=excluded.flip_score,
                  notified_at=excluded.notified_at
                """,
                (search_mode, listing.dedupe_key, listing.price, flip, now),
            )

    def count_notified(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM notified_deliveries").fetchone()
        return int(row["c"]) if row else 0

    def fetch_outbox(self) -> list[ApartmentListing]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload FROM outbox ORDER BY created_at ASC"
            ).fetchall()
        return [self._listing_from_row(r["payload"]) for r in rows]

    def remove_outbox(self, dedupe_key: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM outbox WHERE dedupe_key = ?", (dedupe_key,))

    def count_outbox(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM outbox").fetchone()
        return int(row["c"]) if row else 0

    def add_subscriber(self, chat_id: int, username: str | None) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO subscribers(chat_id, username, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET username=excluded.username
                """,
                (chat_id, username, now),
            )

    def remove_subscriber(self, chat_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM subscribers WHERE chat_id = ?", (chat_id,))

    def list_subscribers(self) -> list[int]:
        with self._connect() as conn:
            rows = conn.execute("SELECT chat_id FROM subscribers").fetchall()
        return [int(r["chat_id"]) for r in rows]

    def is_seen(self, dedupe_key: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT 1 FROM seen_listings WHERE dedupe_key = ?",
                (dedupe_key,),
            ).fetchone()
        return row is not None

    def mark_seen(self, listing: ApartmentListing) -> None:
        now = datetime.now(timezone.utc).isoformat()
        payload = json.dumps(asdict(listing), ensure_ascii=False)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO seen_listings
                (dedupe_key, source, listing_id, url, payload, first_seen_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (listing.dedupe_key, listing.source, listing.listing_id, listing.url, payload, now),
            )

    def count_seen(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM seen_listings").fetchone()
        return int(row["c"]) if row else 0

    def record_market_samples(self, listings: list[ApartmentListing]) -> int:
        now = datetime.now(timezone.utc).isoformat()
        added = 0
        with self._connect() as conn:
            for listing in listings:
                if not listing.price or not listing.area or listing.area <= 0:
                    continue
                ppm = int(round(listing.price / listing.area))
                blob = f"{listing.address} {listing.title}"
                district = extract_district_key(blob)
                rooms = extract_rooms(listing.title)
                payload = json.dumps(asdict(listing), ensure_ascii=False)
                cur = conn.execute(
                    """
                    INSERT INTO market_samples (dedupe_key, price_per_m2, district, rooms, payload, seen_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(dedupe_key) DO UPDATE SET
                      price_per_m2=excluded.price_per_m2,
                      district=excluded.district,
                      rooms=excluded.rooms,
                      payload=excluded.payload,
                      seen_at=excluded.seen_at
                    """,
                    (listing.dedupe_key, ppm, district, rooms, payload, now),
                )
                added += cur.rowcount
        self._trim_market_samples(max_rows=20_000)
        return added

    def _trim_market_samples(self, *, max_rows: int) -> None:
        with self._connect() as conn:
            count = conn.execute("SELECT COUNT(*) AS c FROM market_samples").fetchone()["c"]
            if count <= max_rows:
                return
            conn.execute(
                """
                DELETE FROM market_samples
                WHERE dedupe_key NOT IN (
                  SELECT dedupe_key FROM market_samples
                  ORDER BY seen_at DESC
                  LIMIT ?
                )
                """,
                (max_rows,),
            )

    def fetch_peer_listings(self, *, limit: int = 8000) -> list[ApartmentListing]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload FROM market_samples ORDER BY seen_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._listing_from_row(r["payload"]) for r in rows]

    def fetch_top_analyzed(self, *, search_mode: str = "max_flip", limit: int = 5) -> list[ApartmentListing]:
        return self.fetch_best_deals(search_mode=search_mode, limit=limit)

    def count_market_samples(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM market_samples").fetchone()
        return int(row["c"]) if row else 0
