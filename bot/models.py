from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ApartmentListing:
    listing_id: str
    source: str
    url: str
    title: str
    price: int
    area: float | None
    floor: int | None
    floors_total: int | None
    metro_walk_min: int | None
    address: str
    description: str = ""
    has_elevator: bool | None = None
    stove_type: str | None = None  # electric / gas / unknown
    is_apartment: bool | None = None
    is_share: bool | None = None
    image_url: str | None = None
    raw_facts: dict = field(default_factory=dict)
    analysis: dict | None = None

    @property
    def dedupe_key(self) -> str:
        return f"{self.source}:{self.listing_id}"
