"""Forecasts for the rest of the service: made when there is something new to go by, and kept."""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, date, datetime
from math import exp
from typing import Any

from .db import Database
from .feed import Bar
from .forecast import HIGH80, HORIZONS, LOW80, MIDDLE, VERSION, TooShort, forecast, path
from .market_data import MarketData
from .markets import MARKETS, Market

# A stock without a price for this many trading days is not being traded any more.
GONE = 10


class NoForecast(Exception):
    """Why there is no forecast for a stock, in words for whoever asked."""


class Forecaster:
    def __init__(
        self, db: Database, market: MarketData, now: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._db = db
        self._market = market
        self._now = now
        self._making: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        # One at a time, so that forecasting leaves room for everything else.
        self._turn = asyncio.Semaphore(1)

    async def get(self, symbol: str) -> dict[str, Any]:
        """The latest forecast for a stock, made now if there is a newer day to go by."""
        listing = await self._market.listing(symbol)
        home, away = MARKETS[listing.market], _other(MARKETS[listing.market])
        async with self._making[listing.symbol]:
            bars = await self._market.bars(listing.symbol)
            abroad = await self._market.bars(self._market.catalog.benchmarks[away.key])
            if not bars or not abroad:
                raise NoForecast("There are no past prices to go by.")
            if len(home.days_between(bars[-1].day, home.last_finished(self._now()))) > GONE:
                raise NoForecast(f"It has not been traded since {bars[-1].day}.")
            as_of, through = bars[-1].day, abroad[-1].day
            if not self._row(listing.symbol, as_of, through):
                async with self._turn:
                    try:
                        body = await asyncio.to_thread(forecast, bars, abroad, home)
                    except TooShort as error:
                        raise NoForecast(str(error)) from error
                self._keep(listing.symbol, as_of, through, body)
        row = self._row(listing.symbol, as_of, through)
        assert row
        return self._in_prices(row, bars, home, away) | {"live": self._live(listing.symbol, bars, home)}

    def _keep(self, symbol: str, as_of: date, through: date, body: dict[str, Any]) -> None:
        simulation = body.pop("simulation")
        with self._db.transaction():
            self._db.run(
                "INSERT INTO forecasts (symbol, as_of, through, version, issued_at, body) VALUES (?, ?, ?, ?, ?, ?)",
                symbol, as_of.isoformat(), through.isoformat(), VERSION, self._now().isoformat(), json.dumps(body),
            )  # fmt: skip
            self._db.run(
                "INSERT OR REPLACE INTO simulations (symbol, body) VALUES (?, ?)", symbol, json.dumps(simulation)
            )

    def _row(self, symbol: str, as_of: date, through: date) -> Any:
        return self._db.one(
            "SELECT f.*, s.body AS simulation FROM forecasts f JOIN simulations s USING (symbol)"
            " WHERE symbol = ? AND as_of = ? AND through = ? AND version = ?",
            symbol, as_of.isoformat(), through.isoformat(), VERSION,
        )  # fmt: skip

    def brief(self, symbol: str) -> dict[str, Any] | None:
        """The next trading day's forecast, if one has been made and is for a day not over yet."""
        listing, last = self._market.known(symbol), self._market.last_bar(symbol)
        row = self._db.one(
            "SELECT as_of, body FROM forecasts WHERE symbol = ? AND version = ?"
            " ORDER BY as_of DESC, through DESC LIMIT 1",
            symbol, VERSION,
        )  # fmt: skip
        if not listing or not last or not row or row["as_of"] != last.day.isoformat():
            return None
        return _horizon(json.loads(row["body"]), 1, last, MARKETS[listing.market].days_after(last.day, 1))

    def _in_prices(self, row: Any, bars: list[Bar], home: Market, away: Market) -> dict[str, Any]:
        body, last, through = json.loads(row["body"]), bars[-1], date.fromisoformat(row["through"])
        days = home.days_after(last.day, max(HORIZONS))
        # The session abroad that will be over by the time this market opens next.
        awaited = away.last_finished(home.opens_at(days[0]))
        moves = path({horizon: body["horizons"][str(horizon)]["moves"] for horizon in HORIZONS})
        return {
            "as_of": last.day.isoformat(),
            "price": last.close,
            "issued_at": row["issued_at"],
            "abroad": {
                "symbol": self._market.catalog.benchmarks[away.key],
                "through": through.isoformat(),
                "move": exp(body["abroad"]) - 1,
                "awaited": awaited.isoformat() if awaited > through else None,
            },
            "horizons": [
                _horizon(body, horizon, last, days) | {"record": body["horizons"][str(horizon)]["record"]}
                for horizon in HORIZONS
            ],
            "path": [
                {"day": day.isoformat(), "prices": [last.close * exp(move) for move in moves[ahead]]}
                for ahead, day in enumerate([last.day, *days])
            ],
            "simulation": json.loads(row["simulation"]),
        }

    def _live(self, symbol: str, bars: list[Bar], home: Market) -> list[dict[str, Any]]:
        """How the next-day forecasts issued here turned out, the latest first.

        Only those issued before the day they were for had begun.
        """
        closes = {bar.day: bar.close for bar in bars}
        issued: dict[date, Any] = {}
        for row in self._db.all(
            "SELECT as_of, issued_at, body FROM forecasts WHERE symbol = ? ORDER BY as_of, through, version", symbol
        ):
            as_of = date.fromisoformat(row["as_of"])
            target = home.days_after(as_of, 1)[0]
            if (
                as_of in closes
                and target in closes
                and datetime.fromisoformat(row["issued_at"]) < home.opens_at(target)
            ):
                issued[as_of] = (target, json.loads(row["body"])["horizons"]["1"])
        results = []
        for as_of, (target, body) in issued.items():
            before, actual = closes[as_of], closes[target]
            low, middle, high = (before * exp(body["moves"][q]) for q in (LOW80, MIDDLE, HIGH80))
            results.append(
                {
                    "day": target.isoformat(), "before": before, "actual": actual,
                    "price": middle, "low": low, "high": high,
                    "held": low <= actual <= high,
                    "right": None if actual == before or body["up"] == 0.5 else (actual > before) == (body["up"] > 0.5),
                }
            )  # fmt: skip
        return results[::-1]


def _horizon(body: dict[str, Any], horizon: int, last: Bar, days: list[date]) -> dict[str, Any]:
    forecast = body["horizons"][str(horizon)]
    prices = [last.close * exp(move) for move in forecast["moves"]]
    return {
        "days": horizon,
        "day": days[horizon - 1].isoformat(),
        "price": prices[MIDDLE],
        "low": prices[LOW80],
        "high": prices[HIGH80],
        "up": forecast["up"],
    }


def _other(market: Market) -> Market:
    return next(m for m in MARKETS.values() if m is not market)
