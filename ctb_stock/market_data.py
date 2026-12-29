"""Prices for the rest of the service: fetched when asked for, kept, and shared by all users."""

from __future__ import annotations

import asyncio
import logging
import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import astuple, fields, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from statistics import median

from .catalog import Catalog
from .db import Database
from .feed import Bar, Feed, FeedError, Listing, Quote
from .markets import KRX, MARKETS, SETTLING, Market

log = logging.getLogger(__name__)

HISTORY = timedelta(days=3653)
# How long to wait before asking again for a day that should be there and is not.
RETRY = timedelta(minutes=10)
QUIET = timedelta(minutes=10)
# Past closes that all moved by more than this were restated, for a split for example.
RESTATED = 0.02

SYMBOL = re.compile(r"[0-9A-Z][0-9A-Z.\-]{0,11}")
LISTING_COLUMNS = ", ".join(f.name for f in fields(Listing))


class UnknownStock(Exception):
    """No stock goes by that symbol."""


class MarketData:
    def __init__(
        self, db: Database, feed: Feed, catalog: Catalog, now: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self.catalog = catalog
        self._db = db
        self._feed = feed
        self._now = now
        self._quotes: dict[str, Quote] = {}
        self._quoted_at: dict[str, datetime] = {}
        self._quoting = asyncio.Lock()
        # When stocks that had no price, or no history, were last looked up again.
        self._sought: dict[str, datetime] = {}
        self._refreshing: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        # Told of a stock whose old shares are each worth `factor` new ones.
        self.on_restated: Callable[[str, float], None] = lambda symbol, factor: None
        with db.transaction():
            for listing in (*catalog.indexes, *catalog.stocks):
                self._remember(listing)

    def _remember(self, listing: Listing) -> None:
        self._db.run(
            f"INSERT INTO listings ({LISTING_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (symbol) DO UPDATE SET code = excluded.code, name = excluded.name,"
            " exchange = excluded.exchange",
            *astuple(listing),
        )

    def is_open(self, market: Market) -> bool:
        return self._feed.always_open or market.is_open(self._now())

    def next_change(self, market: Market) -> datetime | None:
        """When the market next closes, if it is open, or opens."""
        return None if self._feed.always_open else market.next_change(self._now())

    def known(self, symbol: str) -> Listing | None:
        row = self._db.one(f"SELECT {LISTING_COLUMNS} FROM listings WHERE symbol = ?", symbol)
        return Listing(**row) if row else None

    async def listing(self, symbol: str) -> Listing:
        symbol = symbol.strip().upper()
        if not SYMBOL.fullmatch(symbol):
            raise UnknownStock(symbol)
        if known := self.known(symbol):
            return known
        found = await self._found(symbol)
        if not found:
            raise UnknownStock(symbol)
        listing = replace(found, name=await self._feed.english_name(found))
        self._remember(listing)
        return listing

    async def _found(self, symbol: str) -> Listing | None:
        return next((x for x in await self._feed.search(symbol) if x.symbol == symbol), None)

    async def _moved(self, listing: Listing) -> Listing | None:
        """A stock under the code it has now, if it moved to another exchange."""
        now = self._now()
        if now - self._sought.get(listing.symbol, datetime.min.replace(tzinfo=UTC)) < RETRY:
            return None
        self._sought[listing.symbol] = now
        found = await self._found(listing.symbol)
        if not found or found.market != listing.market or found.code == listing.code:
            return None
        log.info("%s is now %s on %s", listing.symbol, found.code, found.exchange)
        listing = replace(listing, code=found.code, exchange=found.exchange)
        self._remember(listing)
        return listing

    async def search(self, text: str, limit: int = 10) -> list[Listing]:
        """Matches among the stocks already known, then the feed's."""
        text = text.strip()
        if not text:
            return []
        pattern = "%" + re.sub(r"([%_\\])", r"\\\1", text) + "%"
        rows = self._db.all(
            f"SELECT {LISTING_COLUMNS} FROM listings WHERE kind = 'stock'"
            " AND (symbol LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\')"
            " ORDER BY symbol != upper(?), name LIMIT ?",
            pattern, pattern, text, limit,
        )  # fmt: skip
        found = {row["symbol"]: Listing(**row) for row in rows}
        try:
            for listing in await self._feed.search(text):
                found.setdefault(listing.symbol, self.known(listing.symbol) or listing)
        except FeedError as error:
            log.warning("Search is limited to known stocks: %s", error)
        return list(found.values())[:limit]

    async def quotes(self, symbols: Iterable[str], fetched_after: datetime | None = None) -> dict[str, Quote]:
        """The latest prices from regular hours, of the symbols that have one."""
        symbols = list(dict.fromkeys(symbols))
        async with self._quoting:
            due = [s for s in symbols if self._quote_is_due(s, fetched_after)]
            listings = [listing for s in due if (listing := self.known(s))]
            if listings:
                try:
                    await self._fetch_quotes(listings)
                except FeedError as error:
                    log.warning("No new prices: %s", error)
                    if fetched_after or not any(s in self._quotes for s in symbols):
                        raise
        return {s: await self._in_regular_hours(self._quotes[s]) for s in symbols if s in self._quotes}

    async def _in_regular_hours(self, quote: Quote) -> Quote:
        """A price without what the feed makes of it at other hours.

        Korean stocks go on trading in the evening, and all the feed has then is that price.
        """
        listing, now = self.known(quote.symbol), self._now()
        market = MARKETS[listing.market]
        if self._feed.always_open:
            return quote
        day = market.last_begun(now)
        if market.is_open(now):
            # Right after the opening bell it can still be the last close.
            return replace(quote, trading=quote.trading and quote.traded_at >= market.opens_at(day))
        quote = replace(quote, trading=False)
        # Until the day is finished, the feed still has the official close.
        if not _trades_in_the_evening(listing) or day != market.last_finished(now):
            return quote
        with suppress(FeedError):
            await self._catch_up(listing)
        bars = self.stored_bars(listing.symbol, day - timedelta(days=30))
        return _at_the_bell(quote, bars) if bars and bars[-1].day == day else quote

    async def _fetch_quotes(self, listings: list[Listing]) -> None:
        # The moment before asking, so that a price is never taken for newer than it is.
        now = self._now()
        fresh = await self._feed.quotes(listings)
        self._quotes |= fresh
        self._quoted_at |= dict.fromkeys(fresh, now)
        moved = [new for x in listings if x.symbol not in fresh and (new := await self._moved(x))]
        if moved:
            fresh = await self._feed.quotes(moved)
            self._quotes |= fresh
            self._quoted_at |= dict.fromkeys(fresh, now)

    def _quote_is_due(self, symbol: str, fetched_after: datetime | None) -> bool:
        quote, listing = self._quotes.get(symbol), self.known(symbol)
        if not quote or not listing:
            return True
        now, market, quoted_at = self._now(), MARKETS[listing.market], self._quoted_at[symbol]
        if fetched_after:
            return quoted_at < fetched_after
        moving = self.is_open(market) or market.is_open(now - SETTLING)
        return now - quoted_at >= (quote.fresh_for if moving else QUIET)

    async def bars(self, symbol: str) -> list[Bar]:
        """Every finished trading day of the last ten years, oldest first."""
        listing = await self.listing(symbol)
        await self._catch_up(listing)
        return self.stored_bars(listing.symbol)

    async def _catch_up(self, listing: Listing) -> None:
        async with self._refreshing[listing.symbol]:
            if self._history_is_due(listing):
                await self._refresh(listing)

    def stored_bars(self, symbol: str, since: date | None = None) -> list[Bar]:
        rows = self._db.all(
            "SELECT day, open, high, low, close, volume FROM bars WHERE symbol = ? AND day >= ? ORDER BY day",
            symbol, (since or date.min).isoformat(),
        )  # fmt: skip
        return [Bar(date.fromisoformat(row["day"]), *tuple(row)[1:]) for row in rows]

    def last_bar(self, symbol: str) -> Bar | None:
        row = self._db.one("SELECT * FROM bars WHERE symbol = ? ORDER BY day DESC LIMIT 1", symbol)
        return Bar(date.fromisoformat(row["day"]), *tuple(row)[2:]) if row else None

    def _history_is_due(self, listing: Listing) -> bool:
        row = self._db.one("SELECT fetched_at FROM bar_fetches WHERE symbol = ?", listing.symbol)
        if not row:
            return True
        last = self.last_bar(listing.symbol)
        behind = not last or last.day < MARKETS[listing.market].last_finished(self._now())
        return behind and self._now() - datetime.fromisoformat(row["fetched_at"]) >= RETRY

    async def _refresh(self, listing: Listing) -> None:
        now = self._now()
        last = MARKETS[listing.market].last_finished(now)
        try:
            fresh = await self._feed.bars(listing, last - HISTORY, last)
            if not fresh and (moved := await self._moved(listing)):
                fresh = await self._feed.bars(moved, last - HISTORY, last)
        except FeedError as error:
            log.warning("No new history for %s: %s", listing.symbol, error)
            if not self.last_bar(listing.symbol):
                raise
            return
        fresh = [bar for bar in fresh if bar.day <= last]
        with self._db.transaction():
            factor = self._restatement(listing.symbol, fresh)
            if factor != 1:
                log.info("%s was restated: a share is now %g", listing.symbol, factor)
                self._db.run("DELETE FROM bars WHERE symbol = ?", listing.symbol)
                self._db.run(
                    "INSERT INTO splits (symbol, noticed_at, factor) VALUES (?, ?, ?)",
                    listing.symbol, now.isoformat(), factor,
                )  # fmt: skip
                self.on_restated(listing.symbol, factor)
            # A close can still be corrected after the first time it is fetched. But a day of a Korean
            # stock stays as it is: the feed cannot tell the evening from an older day any more.
            self._db.run_many(
                f"INSERT OR {'IGNORE' if _trades_in_the_evening(listing) else 'REPLACE'} INTO bars"
                " (symbol, day, open, high, low, close, volume) VALUES (?, ?, ?, ?, ?, ?, ?)",
                [(listing.symbol, bar.day.isoformat(), *astuple(bar)[1:]) for bar in fresh],
            )
            self._db.run(
                "INSERT OR REPLACE INTO bar_fetches (symbol, fetched_at) VALUES (?, ?)",
                listing.symbol, now.isoformat(),
            )  # fmt: skip

    def _restatement(self, symbol: str, fresh: list[Bar]) -> float:
        """How many of today's shares an old share is, from closes that were marked down since."""
        closes = {bar.day: bar.close for bar in fresh}
        moved = [bar.close / closes[bar.day] for bar in self.stored_bars(symbol) if bar.day in closes]
        factor = median(moved) if moved else 1
        # Prices are rounded, so 9.9998 stands for 10.
        return float(Fraction(factor).limit_denominator(100)) if abs(factor - 1) > RESTATED else 1

    async def is_consistent(self, quote: Quote) -> bool:
        """Whether a price is for the same kind of share as the history here.

        On the day of a split the price is of the new shares at once. Holdings have to be
        converted, from the restated history, before anything is traded at it.
        """
        for refreshed in (False, True):
            last = self.last_bar(quote.symbol)
            if not last or abs(last.close / float(quote.previous) - 1) < 0.4:
                return True
            if not refreshed:
                listing = await self.listing(quote.symbol)
                async with self._refreshing[quote.symbol]:
                    await self._refresh(listing)
        return False


def _trades_in_the_evening(listing: Listing) -> bool:
    return listing.market == KRX.key and listing.kind == "stock"


def _at_the_bell(quote: Quote, bars: list[Bar]) -> Quote:
    """The price of a Korean stock when the last of its days closed."""
    *before, last = bars
    return replace(
        quote,
        price=Decimal(str(last.close)),
        previous=Decimal(str(before[-1].close)) if before else quote.previous,
        open=Decimal(str(last.open)),
        high=Decimal(str(last.high)),
        low=Decimal(str(last.low)),
        volume=int(last.volume),
        traded_at=KRX.closes_at(last.day),
    )
