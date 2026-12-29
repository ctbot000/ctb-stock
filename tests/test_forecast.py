import asyncio
from dataclasses import replace
from datetime import date, timedelta
from functools import cache
from math import log

import numpy as np
import pytest

from ctb_stock.demo import CATALOG, DemoFeed
from ctb_stock.feed import Bar
from ctb_stock.forecast import (
    HORIZONS,
    Inputs,
    TooShort,
    Walk,
    _record,
    _simulate,
    _verdict,
    forecast,
    path,
    prepare,
    walk,
)
from ctb_stock.markets import KRX, US

LAST = date(2026, 12, 28)


@cache
def bars(symbol: str, last: date = LAST) -> list[Bar]:
    listing = next(x for x in (*CATALOG.indexes, *CATALOG.stocks) if x.symbol == symbol)
    return asyncio.run(DemoFeed().bars(listing, date(2016, 12, 28), last))


@cache
def made(symbol: str, last: date = LAST):
    """A forecast from made-up prices, where the US index moves Korean stocks and nothing moves US ones."""
    market = KRX if symbol.isdigit() else US
    return forecast(bars(symbol, last), bars("SPX" if market is KRX else "KOSPI", last), market)


@pytest.mark.parametrize("horizon", HORIZONS)
def test_forecasts_of_the_past_do_not_know_what_came_after(horizon):
    everything, abroad = bars("000001"), bars("SPX")
    then = everything[-300].day
    # What was there to know in the evening of that day in Seoul: New York's day had not begun.
    known = [bar for bar in everything if bar.day <= then]
    known_abroad = [bar for bar in abroad if bar.day < then]
    now = walk(prepare(everything, abroad, KRX), horizon)
    before = walk(prepare(known, known_abroad, KRX), horizon)
    count = len(before.centre)
    assert count > 1000
    np.testing.assert_allclose(now.centre[:count], before.centre, rtol=1e-9)
    np.testing.assert_allclose(now.spread[:count], before.spread, rtol=1e-9)


def test_the_past_is_forecast_the_way_the_latest_day_is():
    """A walk's forecast of a day is what would have been issued then, had the model been fitted that day."""
    everything, abroad = bars("000001"), bars("SPX")
    now = walk(prepare(everything, abroad, KRX), 1)
    at = now.first + 21 * 70  # where the model was fitted anew
    then = everything[at].day
    tomorrow = everything[at + 1].day
    known_abroad = [bar for bar in abroad if bar.day < tomorrow]
    issued = walk(prepare(everything[: at + 1], known_abroad, KRX), 1)
    assert issued.next_centre == pytest.approx(now.centre[at - now.first])
    assert issued.next_spread == pytest.approx(now.spread[at - now.first])
    assert then < tomorrow


def test_an_effect_is_found_where_there_is_one():
    record = made("000004")["horizons"]["1"]["record"]
    assert record["direction"]["verdict"] == record["price"]["verdict"] == "better"
    assert record["direction"]["right"] > record["direction"]["usual"] + 0.05


def test_no_effect_is_found_where_there_is_none():
    latest = made("LARK")["horizons"]["1"]
    record = latest["record"]
    assert record["direction"]["verdict"] == record["price"]["verdict"] == "same"
    assert latest["up"] == pytest.approx(0.5, abs=0.03)


def test_ranges_hold_as_often_as_they_say():
    for symbol in CATALOG.featured:
        for horizon in ("1", "5"):
            record = made(symbol)["horizons"][horizon]["record"]
            assert record["range"]["held"] == pytest.approx(0.8, abs=0.04)


def test_ranges_are_in_order_and_widen():
    horizons = made("000001")["horizons"]
    widths = []
    for horizon in horizons.values():
        assert horizon["moves"] == sorted(horizon["moves"])
        assert 0 <= horizon["up"] <= 1
        widths.append(horizon["moves"][-1] - horizon["moves"][0])
    assert widths == sorted(widths)


def test_a_wild_spell_widens_the_range():
    calm = bars("QUIL")
    wild = calm[:-10] + [replace(bar, high=bar.high * 1.08, low=bar.low * 0.92) for bar in calm[-10:]]
    abroad = bars("KOSPI")

    def width(history):
        moves = forecast(history, abroad, US)["horizons"]["1"]["moves"]
        return moves[-1] - moves[0]

    assert width(wild) > 1.5 * width(calm)


def test_a_young_stock_has_no_forecast():
    with pytest.raises(TooShort, match="500 days of trading to learn from, and there are 499"):
        forecast(bars("LARK")[-499:], bars("KOSPI"), US)


def test_halted_days_teach_nothing():
    history = bars("LARK")
    halted = replace(history[700], open=history[700].close, high=history[700].close, low=history[700].close, volume=0.0)
    with_halt = [*history[:700], halted, *history[701:]]
    without = [*history[:700], *history[701:]]
    abroad = bars("KOSPI")
    assert forecast(with_halt, abroad, US) == forecast(without, abroad, US)


@pytest.mark.filterwarnings("error")
def test_a_stock_that_never_moves_has_a_forecast_but_no_record():
    still = [replace(bar, open=50.0, high=50.0, low=50.0, close=50.0) for bar in bars("LARK")]
    latest = forecast(still, bars("KOSPI"), US)["horizons"]["1"]
    assert latest["record"] is None
    assert latest["moves"] == [0.0] * 7


def day(text: str, level: float) -> Bar:
    return Bar(date.fromisoformat(text), level, level, level, level, 1.0)


@pytest.mark.parametrize(
    ("market", "expected"),
    [
        # Seoul opens after New York's session of the date before: on the 10th it knows the 9th's.
        (KRX, {"2026-12-08": log(102 / 101), "2026-12-09": log(103 / 102), "2026-12-10": log(105 / 103)}),
        # New York opens after Seoul's session of the same date.
        (US, {"2026-12-08": log(103 / 102), "2026-12-09": log(104 / 103), "2026-12-10": log(105 / 104)}),
    ],
)
def test_what_is_known_from_abroad_before_the_next_opening(market, expected):
    levels = [day("2026-12-07", 101), day("2026-12-08", 102), day("2026-12-09", 103), day("2026-12-10", 104)]
    levels.append(day("2026-12-11", 105))
    history = [b for b in bars("LARK") if b.day < date(2026, 12, 8)]
    history += [replace(history[-1], day=date.fromisoformat(d)) for d in expected]
    inputs = prepare(history, levels, market)
    known = dict(zip((d.isoformat() for d in inputs.days), inputs.abroad, strict=True))
    for of, move in expected.items():
        assert known[of] == pytest.approx(move), of


def test_a_verdict_needs_more_than_luck_and_more_than_a_trifle():
    noise = np.random.default_rng(1).standard_normal(2000)
    assert _verdict(noise, 1, 0.01) == "same"
    assert _verdict(noise + 0.2, 1, 0.01) == "better"
    assert _verdict(noise - 0.2, 1, 0.01) == "worse"
    assert _verdict(np.full(2000, 0.001) + noise / 1e6, 1, 0.01) == "same"
    assert _verdict(np.zeros(2000), 1, 0.01) == "same"
    # Overlapping periods repeat the same luck, which counts once.
    luck = np.random.default_rng(2).standard_normal(100)
    repeated = np.repeat((luck - luck.mean()) / luck.std() + 0.2, 20)
    assert _verdict(repeated, 1, 0.01) == "better"
    assert _verdict(repeated, 20, 0.01) == "same"


def test_past_ranges_do_not_know_how_wild_it_was_going_to_get():
    draws = np.random.default_rng(3).standard_normal(2000)
    errors = np.where(np.arange(2000) < 1000, draws, 5 * draws)
    ones = np.ones(2000)
    record = _record(Walk(0, errors, 0.1 * ones, ones, 0.0, 1.0), 1)
    # Had they known, they would have held 80% of the time over the whole.
    assert record["range"]["held"] < 0.75


def simulated(centre: np.ndarray, market=KRX, growth=1.01):
    """Trading a stock on forecasts of the direction only. It grows by so much from one opening to the next."""
    count = len(centre) + 1
    opens = 100 * np.cumprod(np.broadcast_to(growth, count))
    days = [date(2024, 1, 1) + timedelta(days=i) for i in range(count)]
    nothing = np.zeros(count)
    inputs = Inputs(days, opens, opens, nothing, nothing, nothing)
    return _simulate(inputs, Walk(0, nothing, centre, np.ones(count - 1), 0.0, 1.0), market)


def test_always_forecasting_a_rise_is_holding():
    result = simulated(np.ones(400))
    assert result["traded"] == result["kept"]
    assert result["traded"][-1] == pytest.approx(1.01**399 * (1 - 0.00015), rel=1e-4)
    assert (result["invested"], result["traded_worst_fall"]) == (1.0, pytest.approx(0.0, abs=1e-3))


def test_a_forecast_is_traded_on_from_the_next_opening_to_the_one_after():
    # After row i the stock goes from opening i + 1 to i + 2, which is up for every other i.
    up = np.arange(400) % 2 == 0
    growth = np.ones(401)
    growth[2:] = np.where(up[:-1], 1.05, 0.95)
    result = simulated(np.where(up, 1.0, -1.0), growth=growth)
    assert result["traded"][-1] > 1000
    assert result["kept"][-1] < 1


def test_every_change_of_mind_costs():
    result = simulated(np.tile([1.0, -1.0], 200))
    # In for one day of two, paying commission each time and tax on each sale.
    pairs = (1 - 0.00015) * 1.01 * (1 - 0.00215)
    assert result["traded"][-1] == pytest.approx(pairs**199 * (1 - 0.00015) * 1.01, rel=1e-3)
    assert result["invested"] == pytest.approx(0.5, abs=0.01)
    assert simulated(-np.ones(400))["traded"][-1] == 1.0


def test_the_path_goes_through_each_forecast():
    known = {days: [-width] * 3 + [width / 5] + [width] * 3 for days, width in ((1, 0.02), (5, 0.05), (20, 0.1))}
    days = path(known)
    assert list(days) == list(range(21))
    assert days[0] == [0.0] * 7
    for horizon, moves in known.items():
        assert days[horizon] == pytest.approx(moves)
    highest = [moves[-1] for moves in days.values()]
    assert highest == sorted(highest)


def test_made_up_prices_only_ever_get_longer():
    early = asyncio.run(DemoFeed().bars(CATALOG.stocks[0], date(2020, 1, 1), date(2025, 12, 30)))
    late = asyncio.run(DemoFeed().bars(CATALOG.stocks[0], date(2020, 1, 1), date(2027, 1, 4)))
    assert late[: len(early)] == early
    assert all(bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high for bar in late)
