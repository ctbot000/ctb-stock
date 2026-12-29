"""A clock and a feed of prices that tests can set."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from ctb_stock.broker import Broker
from ctb_stock.catalog import Catalog
from ctb_stock.db import Database
from ctb_stock.feed import Bar, FeedError, Listing, Quote
from ctb_stock.market_data import MarketData

HANA = Listing("111110", "111110", "Hana Test", "KRX", "KOSPI")
DUL = Listing("222220", "222220", "Dul Test", "KRX", "KOSDAQ")
ONE = Listing("ONE", "ONE.O", "One Test", "US", "NASDAQ")
KOREA = Listing("KOSPI", "KOSPI", "Korea", "KRX", "KOSPI", "index")
AMERICA = Listing("SPX", ".INX", "America", "US", "NYSE", "index")
CATALOG = Catalog([KOREA, AMERICA], [HANA, DUL, ONE], [HANA.symbol, ONE.symbol], {"KRX": "KOSPI", "US": "SPX"})


class Clock:
    """Stands still until told otherwise. It is a Tuesday, and Seoul is open."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 29, 10, 0, tzinfo=timezone_of_seoul).astimezone(UTC)

    def __call__(self) -> datetime:
        return self.now

    def move(self, **by: float) -> None:
        self.now += timedelta(**by)

    def to(self, seoul_time: str) -> None:
        self.now = datetime.fromisoformat(f"{seoul_time}+09:00").astimezone(UTC)


timezone_of_seoul = datetime.fromisoformat("2026-01-01T00:00+09:00").tzinfo


def quote_of(listing: Listing, price: str | int, previous: str | int | None = None, **changes: Any) -> Quote:
    price = Decimal(price)
    quote = Quote(
        symbol=listing.symbol,
        price=price,
        previous=price if previous is None else Decimal(previous),
        open=price,
        high=price,
        low=price,
        volume=1000,
        traded_at=datetime(2026, 12, 29, 1, 0, tzinfo=UTC),
        trading=True,
        fresh_for=timedelta(seconds=5),
    )
    return replace(quote, **changes)


def flat(first: date, count: int, close: float) -> list[Bar]:
    """Bars of consecutive calendar days, all at one price."""
    return [Bar(first + timedelta(days=i), close, close, close, close, 1000.0) for i in range(count)]


class StubFeed:
    always_open = False

    def __init__(self) -> None:
        self.listings: list[Listing] = [HANA, DUL, ONE]
        self.prices: dict[str, Quote] = {}  # by code, as the feed knows them
        self.history: dict[str, list[Bar]] = {}
        self.asked: list[str] = []
        self.down = False

    def _ask(self, what: str) -> None:
        self.asked.append(what)
        if self.down:
            raise FeedError("the feed is down")

    async def search(self, text: str) -> list[Listing]:
        self._ask(f"search {text}")
        return [x for x in self.listings if text.casefold() in f"{x.symbol} {x.name}".casefold()]

    async def english_name(self, listing: Listing) -> str:
        return listing.name

    async def quotes(self, listings: Iterable[Listing]) -> dict[str, Quote]:
        listings = list(listings)
        self._ask("quotes " + ",".join(x.code for x in listings))
        return {x.symbol: self.prices[x.code] for x in listings if x.code in self.prices}

    async def bars(self, listing: Listing, first: date, last: date) -> list[Bar]:
        self._ask(f"bars {listing.code}")
        return [bar for bar in self.history.get(listing.code, []) if first <= bar.day <= last]


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def db() -> Iterable[Database]:
    database = Database(":memory:")
    yield database
    database.close()


@pytest.fixture
def feed() -> StubFeed:
    return StubFeed()


@pytest.fixture
def market(db: Database, feed: StubFeed, clock: Clock) -> MarketData:
    return MarketData(db, feed, CATALOG, clock)


@pytest.fixture
def broker(db: Database, market: MarketData, clock: Clock) -> Broker:
    broker = Broker(db, {"KRW": Decimal(1_000_000), "USD": Decimal(1_000)}, clock)
    market.on_restated = broker.restate
    return broker


@pytest.fixture
def trader(db: Database, broker: Broker, clock: Clock) -> int:
    cursor = db.run(
        "INSERT INTO users (username, username_key, password_hash, created_at, opened_at) VALUES ('t', 't', '', ?, ?)",
        clock().isoformat(), clock().isoformat(),
    )  # fmt: skip
    broker.open_account(cursor.lastrowid)
    return cursor.lastrowid
