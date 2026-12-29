"""Where a stock may close in a day, a week and a month.

Two things about tomorrow's price can be told in advance, and the model is made of those:

* How far it may move. Volatility comes in spells, so the range is set by how much the
  stock has moved lately, over a day, a week, a month and half a year (a HAR model).
* Which way it will open. The session on the other side of the world ends before this
  market opens, and its move tends to carry over (a Bayesian ridge regression, which
  shrinks the effect towards none where the past does not support it).

Trend, momentum, volume and the like were tried and left out: they made forecasts of days
they had not seen no better. Nor is a stock that rose in the past assumed to go on rising.
See "What was tested" in the README.

How wide the ranges are, and how often they and the direction were right, comes from
walking through the past: each day is forecast from the days before it only.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from math import sqrt
from typing import Any

import numpy as np
from sklearn.linear_model import BayesianRidge, LinearRegression

from .feed import Bar
from .markets import KRX, Market

# Raised when the model changes, so that forecasts made by another one are not reused.
VERSION = 1

# A day, a week and a month, in trading days.
HORIZONS = (1, 5, 20)
QUANTILES = np.array([0.025, 0.1, 0.25, 0.5, 0.75, 0.9, 0.975])
LOW80, MIDDLE, HIGH80 = 1, 3, 5

# Days over which past volatility is averaged.
SPELLS = (1, 5, 22, 120)
# A day's variance is taken to be no less than this, a move of 0.1%. Without any, its
# logarithm would be minus infinity.
STILLEST = 0.001**2
TRAINING = 250
REFIT_EVERY = 21
SHORTEST_HISTORY = 500
# Forecasts of the past needed before their errors say how wide a range should be, and
# before a record of them means something.
CALIBRATION = 100
RECORD = 250


class TooShort(Exception):
    """The stock has not been traded for long enough to forecast."""


@dataclass(frozen=True)
class Inputs:
    """What is known before each trading day's opening bell, a row for each day before it."""

    days: list[date]
    opens: np.ndarray
    closes: np.ndarray
    # The logarithm of the average daily variance over each of SPELLS.
    volatility: np.ndarray
    variance: np.ndarray
    # The move of the index abroad since the row's day, up to the next opening here.
    abroad: np.ndarray


def prepare(bars: Sequence[Bar], abroad: Sequence[Bar], market: Market) -> Inputs:
    # On a halted day nothing is traded, and there is nothing to learn from it.
    bars = [bar for bar in bars if bar.volume > 0]
    if len(bars) < SHORTEST_HISTORY:
        raise TooShort(f"A forecast needs {SHORTEST_HISTORY} days of trading to learn from, and there are {len(bars)}.")
    opens, highs, lows, closes = np.array([(b.open, b.high, b.low, b.close) for b in bars]).T
    # The Garman-Klass estimate for the session, and the jump from the close before it.
    session = 0.5 * np.log(highs / lows) ** 2 - (2 * np.log(2) - 1) * np.log(closes / opens) ** 2
    jump = np.log(opens / np.insert(closes[:-1], 0, opens[0])) ** 2
    variance = np.maximum(session, 0) + jump
    variance = np.maximum(variance, STILLEST)
    days = [bar.day for bar in bars]
    return Inputs(
        days=days,
        opens=opens,
        closes=closes,
        volatility=np.column_stack([np.log(_average(variance, spell)) for spell in SPELLS]),
        variance=variance,
        abroad=_moves_abroad(days, abroad, market),
    )


def _average(values: np.ndarray, count: int) -> np.ndarray:
    """The mean of each value and the ones before it. The first few have none."""
    sums = np.cumsum(np.insert(values, 0, 0.0))
    return np.concatenate([np.full(count - 1, np.nan), (sums[count:] - sums[:-count]) / count])


def _moves_abroad(days: list[date], abroad: Sequence[Bar], market: Market) -> np.ndarray:
    """How far the index abroad moved between the opening of each day and of the next.

    New York closes in the early morning of the next day in Seoul, so Seoul opens knowing
    New York's sessions of earlier dates. Seoul closes before New York opens on the same
    date, so New York opens knowing that date's session too.
    """
    ordinals = np.array([bar.day.toordinal() for bar in abroad])
    levels = np.log([bar.close for bar in abroad])
    side = "left" if market.key == KRX.key else "right"
    known = np.searchsorted(ordinals, [day.toordinal() for day in days], side=side) - 1
    # The next opening after the last day is yet to come: everything so far is known by then.
    known = np.append(known, len(levels) - 1)
    return np.diff(levels[np.maximum(known, 0)])


@dataclass(frozen=True)
class Walk:
    """Forecasts of past days for one horizon, each made from the days before it only."""

    first: int  # the row of the first forecast
    moves: np.ndarray  # what happened: the change in the logarithm of the price
    centre: np.ndarray
    spread: np.ndarray
    # The latest forecast's.
    next_centre: float
    next_spread: float

    @property
    def errors(self) -> np.ndarray:
        """In units of the spread."""
        return (self.moves - self.centre) / self.spread


def walk(inputs: Inputs, horizon: int) -> Walk:
    prices, count = np.log(inputs.closes), len(inputs.closes)
    finished = count - horizon
    moves = prices[horizon:] - prices[:finished]
    ahead = np.log(_average(inputs.variance, horizon)[horizon:])
    start = max(SPELLS) - 1
    first = start + TRAINING + horizon
    centre, spread = np.full(count, np.nan), np.full(count, np.nan)
    for at in range(first, count, REFIT_EVERY):
        # Only days whose outcome was known by then.
        past = slice(start, at - horizon + 1)
        now = slice(at, min(at + REFIT_EVERY, count))
        centre[now], spread[now] = _fit(inputs, past, moves, ahead, horizon, now)
    # And the latest, from everything.
    last = slice(count - 1, count)
    next_centre, next_spread = _fit(inputs, slice(start, finished), moves, ahead, horizon, last)
    return Walk(first, moves[first:], centre[first:finished], spread[first:finished], next_centre[0], next_spread[0])


def _fit(
    inputs: Inputs, past: slice, moves: np.ndarray, ahead: np.ndarray, horizon: int, now: slice
) -> tuple[np.ndarray, np.ndarray]:
    calm = LinearRegression().fit(inputs.volatility[past], ahead[past])

    def spread_of(rows: slice) -> np.ndarray:
        return np.exp(calm.predict(inputs.volatility[rows]) / 2) * sqrt(horizon)

    def carried(rows: slice) -> np.ndarray:
        return np.clip(inputs.abroad[rows] / spread_of(rows), -5, 5)[:, None]

    # Forecasts of `horizon` days made on consecutive days overlap, so each counts for less.
    weights = np.full(past.stop - past.start, 1 / horizon)
    follows = BayesianRidge(fit_intercept=False).fit(
        carried(past), moves[past] / spread_of(past), sample_weight=weights
    )
    spread = spread_of(now)
    return follows.predict(carried(now)) * spread, spread


def forecast(bars: Sequence[Bar], abroad: Sequence[Bar], market: Market) -> dict[str, Any]:
    """Forecasts from the last of the days given, and how such forecasts did before.

    Prices are given as moves, the change in the logarithm of the price, so that they stay
    right when a split changes what a share is.
    """
    inputs = prepare(bars, abroad, market)
    walks = {horizon: walk(inputs, horizon) for horizon in HORIZONS}
    return {
        "abroad": float(inputs.abroad[-1]),
        "horizons": {str(horizon): _latest(w) | {"record": _record(w, horizon)} for horizon, w in walks.items()},
        "simulation": _simulate(inputs, walks[1], market),
    }


def _latest(w: Walk) -> dict[str, Any]:
    errors = w.errors - np.median(w.errors)
    return {
        "moves": [float(x) for x in w.next_centre + w.next_spread * np.quantile(errors, QUANTILES)],
        "up": float(np.mean(w.next_centre + w.next_spread * errors > 0)),
    }


def _record(w: Walk, horizon: int) -> dict[str, Any] | None:
    """How forecasts of the past did, each next to what takes no skill at all."""
    count, errors = len(w.moves), w.errors
    ranges, fixed = np.full((count, len(QUANTILES)), np.nan), np.full((count, len(QUANTILES)), np.nan)
    first = CALIBRATION + horizon
    for at in range(first, count, REFIT_EVERY):
        now = slice(at, at + REFIT_EVERY)
        known = slice(0, at - horizon + 1)
        ranges[now] = np.quantile(errors[known] - np.median(errors[known]), QUANTILES)
        fixed[now] = np.quantile(w.moves[known], QUANTILES)
    moves, centre = w.moves[first:], w.centre[first:]
    # No call when nothing happened abroad, and no right answer when the price did not move.
    called = (centre != 0) & (moves != 0)
    if called.sum() < RECORD:
        return None
    ranges, fixed = centre[:, None] + w.spread[first:, None] * ranges[first:], fixed[first:]

    error, unchanged = np.abs(moves - centre), np.abs(moves)
    right = np.sign(centre[called]) == np.sign(moves[called])
    rose = moves[called] > 0
    usual = rose if rose.mean() >= 0.5 else ~rose
    missed, missed_by_fixed = _misses(moves, ranges), _misses(moves, fixed)
    return {
        "tests": len(moves),
        "price": {
            "error": float(error.mean()),
            "unchanged": float(unchanged.mean()),
            "verdict": _verdict(unchanged - error, horizon, unchanged.mean() / 200),
        },
        "direction": {
            "right": float(right.mean()),
            "usual": float(usual.mean()),
            "usual_is_up": bool(rose.mean() >= 0.5),
            "verdict": _verdict(right.astype(float) - usual, horizon, 0.01),
        },
        "range": {
            "held": float(np.mean((moves >= ranges[:, LOW80]) & (moves <= ranges[:, HIGH80]))),
            "gain": float(1 - missed.mean() / missed_by_fixed.mean()),
            "verdict": _verdict(missed_by_fixed - missed, horizon, missed_by_fixed.mean() / 200),
        },
    }


def _misses(moves: np.ndarray, ranges: np.ndarray) -> np.ndarray:
    """The pinball loss: small for ranges that are narrow and still hold."""
    beyond = moves[:, None] - ranges
    return np.maximum(QUANTILES * beyond, (QUANTILES - 1) * beyond).mean(axis=1)


def _verdict(gains: np.ndarray, horizon: int, least: float) -> str:
    """Whether gains are more than luck, at 99% confidence, and on average large enough to matter.

    Forecasts of overlapping periods are right and wrong together, which the Newey-West
    variance allows for.
    """
    if abs(gains.mean()) < least:
        return "same"
    lags = max(horizon - 1, 5)
    around = gains - gains.mean()
    variance = around @ around
    for lag in range(1, lags + 1):
        variance += 2 * (1 - lag / (lags + 1)) * (around[lag:] @ around[:-lag])
    if variance <= 0:
        return "same"
    score = gains.sum() / sqrt(variance)
    return "better" if score > 2.576 else "worse" if score < -2.576 else "same"


def _simulate(inputs: Inputs, w: Walk, market: Market) -> dict[str, Any] | None:
    """What trading on the next-day forecasts would have come to, next to just holding on.

    Before each opening: hold the stock if it is forecast to close higher than the day
    before, and cash if lower. Everything is bought and sold at the opening price, as the
    forecast can only be acted on from then.
    """
    # A forecast made after row i is acted on at the opening of row i + 1, and kept to that of i + 2.
    rows = np.arange(w.first, len(inputs.closes) - 2)
    if len(rows) < RECORD:
        return None
    opens = inputs.opens
    grew = opens[rows + 2] / opens[rows + 1]
    buying = 1 - float(market.commission)
    selling = 1 - float(market.commission + market.sell_tax)
    worth, held, trades = 1.0, False, 0
    traded, invested = np.empty(len(rows)), 0
    for i, centre in enumerate(w.centre[: len(rows)]):
        wanted = held if centre == 0 else centre > 0
        if wanted != held:
            worth *= buying if wanted else selling
            held = bool(wanted)
            trades += 1
        if held:
            worth *= grew[i]
            invested += 1
        traded[i] = worth
    kept = buying * np.cumprod(grew)
    days = [inputs.days[row + 2] for row in rows]
    # About a point a week is plenty for a chart.
    points = sorted({*range(0, len(rows), 5), len(rows) - 1})
    years = (days[-1] - days[0]).days / 365.25
    return {
        "days": [days[i].isoformat() for i in points],
        "traded": [round(float(traded[i]), 4) for i in points],
        "kept": [round(float(kept[i]), 4) for i in points],
        "trades_a_year": trades / years,
        "invested": invested / len(rows),
        "traded_worst_fall": _worst_fall(traded),
        "kept_worst_fall": _worst_fall(kept),
    }


def _worst_fall(worth: np.ndarray) -> float:
    peaks = np.maximum.accumulate(np.insert(worth, 0, 1.0))
    return float(np.max(1 - np.insert(worth, 0, 1.0) / peaks))


def path(horizons: dict[int, Sequence[float]]) -> dict[int, list[float]]:
    """The moves for each day up to the longest horizon, between those that were forecast.

    What happens over some days adds up like a random walk, so ranges widen with the
    square root of time.
    """
    known = {0: [0.0] * len(QUANTILES), **horizons}
    ends = sorted(known)
    days = {}
    for day in range(ends[-1] + 1):
        after = next(end for end in ends if end >= day)
        before = max((end for end in ends if end < after), default=0)
        part = (sqrt(day) - sqrt(before)) / (sqrt(after) - sqrt(before)) if after > before else 0
        days[day] = [a + (b - a) * part for a, b in zip(known[before], known[after], strict=True)]
    return days
