"""Made-up prices of made-up companies, for trying the service without a network and for tests.

Always the same for the same moment. They move at all hours, and share with real prices
what the forecasts go by: calm and wild spells, and a move abroad carrying over.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from functools import lru_cache
from math import exp, log, pi, sin
from zlib import crc32

import numpy as np

from .catalog import Catalog
from .feed import Bar, Listing, Quote
from .markets import MARKETS, SETTLING

CATALOG = Catalog(
    indexes=[
        Listing("KOSPI", "KOSPI", "Korea index", "KRX", "DEMO", "index"),
        Listing("SPX", "SPX", "US index", "US", "DEMO", "index"),
    ],
    stocks=[
        Listing("000001", "000001", "Byeolbit Semiconductor", "KRX", "DEMO"),
        Listing("000002", "000002", "Gureum Motors", "KRX", "DEMO"),
        Listing("000003", "000003", "Dolgorae Shipbuilding", "KRX", "DEMO"),
        Listing("000004", "000004", "Haenim Foods", "KRX", "DEMO"),
        Listing("LARK", "LARK", "Larkspur Robotics", "US", "DEMO"),
        Listing("MARI", "MARI", "Marigold Airways", "US", "DEMO"),
        Listing("QUIL", "QUIL", "Quillfeather Media", "US", "DEMO"),
        Listing("UMBR", "UMBR", "Umbermoor Energy", "US", "DEMO"),
    ],
    featured=["000001", "000002", "000003", "000004", "LARK", "MARI", "QUIL", "UMBR"],
    benchmarks={"KRX": "KOSPI", "US": "SPX"},
)

# Where each price starts, how much it moves in a day, and its drift over a year.
CHARACTERS = {
    "KOSPI": (900.0, 0.009, 0.06), "SPX": (1200.0, 0.008, 0.08),
    "000001": (24_000.0, 0.018, 0.10), "000002": (61_000.0, 0.016, 0.03),
    "000003": (18_500.0, 0.022, 0.01), "000004": (112_000.0, 0.012, 0.02),
    "LARK": (21.0, 0.024, 0.12), "MARI": (48.0, 0.019, 0.00),
    "QUIL": (95.0, 0.014, 0.04), "UMBR": (33.0, 0.017, 0.03),
}  # fmt: skip
FIRST_DAY = date(2012, 1, 2)


class DemoFeed:
    always_open = True

    def __init__(self, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._now = now

    async def search(self, text: str) -> list[Listing]:
        wanted = text.casefold()
        return [x for x in CATALOG.stocks if wanted in x.name.casefold() or wanted in x.symbol.casefold()]

    async def english_name(self, listing: Listing) -> str:
        return listing.name

    async def bars(self, listing: Listing, first: date, last: date) -> list[Bar]:
        days = _history(listing.symbol, last.year + 1)
        return [bar for day, bar in days.items() if first <= day <= last]

    async def quotes(self, listings: Iterable[Listing]) -> dict[str, Quote]:
        return {listing.symbol: self._quote(listing) for listing in listings}

    def _quote(self, listing: Listing) -> Quote:
        now, market = self._now(), MARKETS[listing.market]
        last = market.last_finished(now)
        coming = market.days_after(last, 1)[0]
        days = _history(listing.symbol, coming.year + 1)
        previous, following = days[last].close, days[coming].close
        begin, end = (market.closes_at(day) + SETTLING for day in (last, coming))
        # From one close to the next, not quite in a straight line.
        gone = (now - begin) / (end - begin)
        sway = (
            CHARACTERS[listing.symbol][1]
            * sin(pi * gone)
            * (0.5 * sin(now.timestamp() / 47) + sin(now.timestamp() / 613))
            / 4
        )
        price = _rounded(previous * exp(gone * log(following / previous) + sway), listing.market)
        before = _rounded(previous, listing.market)
        return Quote(
            symbol=listing.symbol,
            price=price,
            previous=before,
            open=before,
            high=max(price, before),
            low=min(price, before),
            volume=int(days[coming].volume * gone),
            traded_at=now,
            trading=True,
            fresh_for=timedelta(seconds=2),
        )


def _rounded(price: float, market: str) -> Decimal:
    return Decimal(price).quantize(Decimal(1) if market == "KRX" else Decimal("0.01"))


@lru_cache(maxsize=32)
def _history(symbol: str, year: int) -> dict[date, Bar]:
    """Every trading day up to the end of a year. Another year only adds to it."""
    listing = next(x for x in (*CATALOG.indexes, *CATALOG.stocks) if x.symbol == symbol)
    start, daily, drift = CHARACTERS[symbol]
    market = MARKETS[listing.market]
    days = market.days_between(FIRST_DAY, date(year, 12, 31))
    draws = np.random.default_rng(crc32(symbol.encode())).standard_normal((len(days), 6))
    carried = _carried(days, listing.market)
    bars, spell, close = {}, 0.0, start
    for day, abroad, (calm, night, session, up, down, traded) in zip(days, carried, draws, strict=True):
        spell = 0.97 * spell + 0.12 * calm
        today = daily * exp(spell)
        opened = close * exp(0.45 * today * night + 0.5 * abroad)
        ended = opened * exp(0.85 * today * session + drift / 250)
        bars[day] = Bar(
            day=day,
            open=float(_rounded(opened, listing.market)),
            high=float(_rounded(max(opened, ended) * exp(0.3 * today * abs(up)), listing.market)),
            low=float(_rounded(min(opened, ended) * exp(-0.3 * today * abs(down)), listing.market)),
            close=float(_rounded(ended, listing.market)),
            volume=float(round(2e10 / start * exp(0.5 * spell + 0.3 * traded))),
        )
        close = ended
    return bars


def _carried(days: list[date], market: str) -> np.ndarray:
    """The move of the index abroad in its last session before each day's opening."""
    if market == "US":
        return np.zeros(len(days))
    abroad = _history("SPX", days[-1].year)
    levels = np.log([bar.close for bar in abroad.values()])
    known = np.searchsorted([day.toordinal() for day in abroad], [day.toordinal() for day in days], side="left") - 1
    return np.insert(np.diff(levels[np.maximum(known, 0)]), 0, 0.0)
