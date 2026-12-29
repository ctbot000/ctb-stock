"""Where prices come from.

The live feed is the JSON behind Naver Pay Securities' pages. It needs no key and covers
Korea and the United States, but it is not a published API: it can change or go away, and
it grants no right to show its prices to the public. Everything that knows about it is in
this module, so that a licensed feed can take its place.

Other hosts of the same company have the same prices, but their robots.txt keeps programs
out: m.stock.naver.com, api.finance.naver.com and fchart.stock.naver.com. They are not used.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from time import monotonic
from typing import Any, Protocol
from urllib.parse import quote as url_quote

import httpx2

from .markets import KRX, US

log = logging.getLogger(__name__)


class FeedError(Exception):
    """The feed could not be reached, or answered something unexpected."""


@dataclass(frozen=True, slots=True)
class Listing:
    symbol: str  # what people type: 005930, AAPL, BRK.B
    code: str  # what the feed calls it: 005930, AAPL.O, BRKb
    name: str
    market: str
    exchange: str
    kind: str = "stock"  # or index, which cannot be traded


@dataclass(frozen=True, slots=True)
class Bar:
    """One trading day, adjusted for later splits."""

    day: date
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True, slots=True)
class Quote:
    symbol: str
    price: Decimal
    previous: Decimal  # the close before
    open: Decimal
    high: Decimal
    low: Decimal
    volume: int
    traded_at: datetime
    trading: bool  # the stock can be traded at this price
    fresh_for: timedelta  # how long until it is worth asking again


class Feed(Protocol):
    # Whether prices move at all hours, rather than those of the exchange.
    always_open: bool

    async def search(self, text: str) -> list[Listing]: ...
    async def english_name(self, listing: Listing) -> str: ...
    async def quotes(self, listings: Iterable[Listing]) -> dict[str, Quote]: ...
    async def bars(self, listing: Listing, first: date, last: date) -> list[Bar]: ...


HANGUL = re.compile(r"[ᄀ-ᇿ㄰-㆏가-힣]")


class NaverFeed:
    QUOTES = "https://polling.finance.naver.com/api/realtime"
    CHARTS = "https://api.stock.naver.com/chart"
    DETAILS = "https://api.stock.naver.com/stock"
    SEARCH = "https://ac.stock.naver.com/ac"
    # As many as fit in one request for prices.
    BATCH = 40
    # Seconds to leave a host alone after a failure. Whoever is waiting for it is told at once,
    # rather than after a timeout each.
    PAUSE = 5
    always_open = False

    def __init__(self, client: httpx2.AsyncClient) -> None:
        self._client = client
        self._paused_until: dict[str, float] = {}

    async def _json(self, url: str, **query: str) -> Any:
        host = httpx2.URL(url).host
        if monotonic() < self._paused_until.get(host, 0):
            raise FeedError(f"{host} failed a moment ago")
        try:
            response = await self._client.get(url, params=query or None)
            response.raise_for_status()
            return response.json()
        except (httpx2.HTTPError, ValueError) as error:
            status = error.response.status_code if isinstance(error, httpx2.HTTPStatusError) else 0
            # Others are about what was asked for, such as a stock there is not.
            if not 400 <= status < 500 or status == 429:
                self._paused_until[host] = monotonic() + self.PAUSE
            raise FeedError(f"{host}: {str(error) or type(error).__name__}") from error

    async def search(self, text: str) -> list[Listing]:
        # A class of shares is "BRK B" here, and BRK.B everywhere else.
        found = await self._json(self.SEARCH, q=text.replace(".", " "), target="stock")
        try:
            return [_listing(item) for item in found["items"] if item["nationCode"] in ("KOR", "USA")]
        except (KeyError, TypeError) as error:
            raise FeedError(f"unexpected search result: {error!r}") from error

    async def english_name(self, listing: Listing) -> str:
        """The feed names most things in Korean; American companies have an English name too."""
        if listing.market != US.key or not HANGUL.search(listing.name):
            return listing.name
        details = await self._json(f"{self.DETAILS}/{url_quote(listing.code)}/basic")
        return str(details.get("stockNameEng") or listing.name)

    async def quotes(self, listings: Iterable[Listing]) -> dict[str, Quote]:
        groups: dict[str, list[Listing]] = {}
        for listing in listings:
            where = "domestic" if listing.market == KRX.key else "worldstock"
            groups.setdefault(f"{where}/{listing.kind}", []).append(listing)
        quotes: dict[str, Quote] = {}
        for path, members in groups.items():
            for start in range(0, len(members), self.BATCH):
                batch = {listing.code: listing.symbol for listing in members[start : start + self.BATCH]}
                quotes |= _quotes(batch, await self._json(f"{self.QUOTES}/{path}/{','.join(map(url_quote, batch))}"))
        return quotes

    async def bars(self, listing: Listing, first: date, last: date) -> list[Bar]:
        where = "domestic" if listing.market == KRX.key else "foreign"
        kind = "index" if listing.kind == "index" else "item"
        rows = await self._json(
            f"{self.CHARTS}/{where}/{kind}/{url_quote(listing.code)}/day",
            startDateTime=f"{first:%Y%m%d}0000",
            endDateTime=f"{last:%Y%m%d}2359",
        )
        try:
            bars = {bar.day: bar for row in rows if (bar := _bar(row))}
            if listing.market == KRX.key and listing.kind == "stock":
                bars |= await self._regular_sessions(listing, bars, last)
        except (KeyError, TypeError, ValueError) as error:
            raise FeedError(f"unexpected history: {error!r}") from error
        return [bars[day] for day in sorted(bars)]

    async def _regular_sessions(self, listing: Listing, bars: dict[date, Bar], last: date) -> dict[date, Bar]:
        """Recent Korean days again, without what was traded after the closing bell.

        Since the exchange began trading in the evening, on 14 September 2026, the feed's
        daily bars end with the price at 20:00, not with the official close, which is made
        in an auction at 15:30. Its half-hour candles tell the two apart, but go back no
        more than about a week.
        """
        first = last - timedelta(days=14)
        # Not always at 15:30: on the day of the college entrance exam it is an hour later.
        auctions = {day: KRX.closes_at(day).astimezone(KRX.zone) for day in KRX.days_between(first, last)}
        candles = await self._json(
            f"{self.CHARTS}/domestic/item/{url_quote(listing.code)}/minute30",
            startDateTime=f"{first:%Y%m%d}0000",
            endDateTime=f"{last:%Y%m%d}2359",
        )
        days: dict[date, dict[datetime, dict[str, Any]]] = {}
        for candle in candles:
            moment = datetime.strptime(candle["localDateTime"], "%Y%m%d%H%M%S").replace(tzinfo=KRX.zone)
            if moment.date() in auctions and moment.date() in bars:
                days.setdefault(moment.date(), {})[moment] = candle
        sessions = ((day, _regular_session(day, traded, auctions[day])) for day, traded in days.items())
        return {day: bar for day, bar in sessions if bar}


def _listing(item: dict[str, Any]) -> Listing:
    return Listing(
        symbol=item["code"].replace(" ", "."),
        code=item["reutersCode"],
        name=item["name"],
        market=KRX.key if item["nationCode"] == "KOR" else US.key,
        exchange=item["typeCode"],
    )


def _quotes(batch: dict[str, str], answer: Any) -> dict[str, Quote]:
    """The prices in an answer to a question about a batch: the symbols by the feed's codes."""
    try:
        items, fresh_for = list(answer["datas"]), timedelta(milliseconds=answer["pollingInterval"])
    except (KeyError, TypeError) as error:
        raise FeedError(f"unexpected prices: {error!r}") from error
    quotes, odd = {}, None
    for item in items:
        try:
            symbol = batch.get(item.get("itemCode") or item["reutersCode"])
            if symbol and (quote := _quote(symbol, item, fresh_for)):
                quotes[symbol] = quote
        except (AttributeError, KeyError, TypeError, ValueError, InvalidOperation) as error:
            # One odd stock must not keep the others from their prices.
            log.warning("Unexpected price: %r in %r", error, item)
            odd = error
    if odd and not quotes:
        raise FeedError(f"unexpected prices: {odd!r}") from odd
    return quotes


def _quote(symbol: str, item: dict[str, Any], fresh_for: timedelta) -> Quote | None:
    price = Decimal(item["closePriceRaw"])
    if price <= 0:
        return None
    halted = item.get("tradeStopType", {}).get("name", "TRADING") != "TRADING"
    volume = int(item.get("accumulatedTradingVolumeRaw") or 0)

    # Either can be empty or zero until the first trade of the day. The price is the last close then.
    traded = volume > 0 and Decimal(item.get("openPriceRaw") or 0) > 0

    def or_price(value: str | None) -> Decimal:
        number = Decimal(value or 0)
        return number if number > 0 else price

    return Quote(
        symbol=symbol,
        price=price,
        previous=price - Decimal(item["compareToPreviousClosePriceRaw"] or 0),
        open=or_price(item.get("openPriceRaw")),
        high=or_price(item.get("highPriceRaw")),
        low=or_price(item.get("lowPriceRaw")),
        volume=volume,
        traded_at=datetime.fromisoformat(item["localTradedAt"]).astimezone(UTC),
        trading=item["marketStatus"] == "OPEN" and traded and not halted,
        fresh_for=fresh_for,
    )


def _bar(row: dict[str, Any]) -> Bar | None:
    close = float(row["closePrice"])
    if close <= 0:
        return None
    # A halted day can come with no open, high or low.
    opened, high, low = (float(row[key] or 0) or close for key in ("openPrice", "highPrice", "lowPrice"))
    return Bar(
        day=datetime.strptime(row["localDate"], "%Y%m%d").date(),
        open=opened,
        high=max(high, opened, close),
        low=min(low, opened, close),
        close=close,
        volume=float(row["accumulatedTradingVolume"] or 0),
    )


def _regular_session(day: date, traded: dict[datetime, dict[str, Any]], auction: datetime) -> Bar | None:
    """A day up to its closing auction, or None if the daily bar has nothing more than that."""
    before = [candle for moment, candle in traded.items() if moment < auction]
    if auction in traded:
        # This candle starts with the auction, and goes on past it.
        last, close = [traded[auction]], float(traded[auction]["openPrice"])
    elif before and len(before) < len(traded):
        # Nobody traded in the auction, but some did in the evening.
        last, close = [], float(before[-1]["currentPrice"])
    else:
        return None
    opened = float((before or last)[0]["openPrice"])
    return Bar(
        day=day,
        open=opened,
        high=max(opened, close, *(float(candle["highPrice"]) for candle in before)),
        low=min(opened, close, *(float(candle["lowPrice"]) for candle in before)),
        close=close,
        volume=float(sum(candle["accumulatedTradingVolume"] for candle in before + last)),
    )
