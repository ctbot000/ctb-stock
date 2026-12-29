import asyncio
from datetime import date

import pytest

from ctb_stock import demo, forecaster
from ctb_stock.forecaster import Forecaster, NoForecast
from ctb_stock.market_data import MarketData

from .conftest import HANA, KOREA, flat, quote_of

STOCK = demo.CATALOG.stocks[0].symbol


@pytest.fixture
def made_up(db, clock):
    return MarketData(db, demo.DemoFeed(clock), demo.CATALOG, clock)


@pytest.fixture
def service(db, made_up, clock):
    return Forecaster(db, made_up, clock)


def get(service, symbol=STOCK):
    return asyncio.run(service.get(symbol))


def test_a_forecast_is_in_prices_and_days(service):
    result = get(service)
    assert result["as_of"] == "2026-12-28"
    assert [(h["days"], h["day"]) for h in result["horizons"]] == [
        (1, "2026-12-29"),
        (5, "2027-01-06"),
        (20, "2027-01-27"),
    ]
    for horizon in result["horizons"]:
        assert horizon["low"] < horizon["price"] < horizon["high"]
    assert [point["day"] for point in result["path"]][:3] == ["2026-12-28", "2026-12-29", "2026-12-30"]
    assert result["path"][0]["prices"] == [result["price"]] * 7
    # The path goes through the forecasts.
    assert result["path"][5]["prices"][3] == pytest.approx(result["horizons"][1]["price"])


def test_the_session_abroad_that_is_still_to_come(service, clock):
    # In the afternoon New York has not opened yet. It will have closed before Seoul's next day.
    clock.to("2026-12-29T16:30")
    abroad = get(service)["abroad"]
    assert (abroad["symbol"], abroad["through"], abroad["awaited"]) == ("SPX", "2026-12-28", "2026-12-29")
    clock.to("2026-12-30T07:00")
    abroad = get(service)["abroad"]
    assert (abroad["through"], abroad["awaited"]) == ("2026-12-29", None)


def test_a_forecast_is_made_once_for_what_there_is_to_know(service, monkeypatch, clock):
    made = []
    real = forecaster.forecast
    monkeypatch.setattr(forecaster, "forecast", lambda *args: made.append(1) or real(*args))
    first = get(service)
    clock.move(hours=1)
    assert get(service) == first
    assert len(made) == 1
    clock.to("2026-12-29T16:30")
    assert get(service)["as_of"] == "2026-12-29"
    assert len(made) == 2


def test_only_the_latest_simulation_is_kept(service, clock, db):
    first = get(service)["simulation"]
    clock.to("2026-12-30T16:30")
    latest = get(service)["simulation"]
    assert latest["days"][-1] > first["days"][-1]
    assert get(service)["simulation"] == latest
    assert db.one("SELECT count(*) FROM forecasts")[0] == 2
    assert db.one("SELECT count(*) FROM simulations")[0] == 1


def test_forecasts_are_scored_once_their_day_is_over(service, clock):
    clock.to("2026-12-29T08:00")
    issued = get(service)["horizons"][0]
    assert get(service)["live"] == []
    clock.to("2026-12-29T16:30")
    [result] = get(service)["live"]
    assert (result["day"], result["low"], result["high"]) == ("2026-12-29", issued["low"], issued["high"])
    actual, before = get(service)["price"], issued["price"]
    assert result["actual"] == actual
    assert result["held"] == (issued["low"] <= actual <= issued["high"])
    assert result["right"] == ((actual > result["before"]) == (issued["up"] > 0.5))
    assert before != actual


def test_a_forecast_from_after_the_opening_does_not_count(service, clock):
    clock.to("2026-12-29T09:00")
    get(service)
    clock.to("2026-12-29T16:30")
    assert get(service)["live"] == []


def test_the_last_forecast_before_the_opening_counts(service, clock):
    clock.to("2026-12-29T16:30")
    evening = get(service)["horizons"][0]
    clock.to("2026-12-30T07:00")
    morning = get(service)["horizons"][0]
    assert morning["price"] != evening["price"]
    clock.to("2026-12-30T16:30")
    [result] = get(service)["live"]
    assert result["price"] == pytest.approx(morning["price"])


def test_a_brief_forecast_is_for_a_day_to_come(service, clock):
    assert service.brief(STOCK) is None
    full = get(service)["horizons"][0]
    assert service.brief(STOCK) == {key: full[key] for key in ("days", "day", "price", "low", "high", "up")}
    clock.to("2026-12-29T16:30")
    asyncio.run(service._market.bars(STOCK))
    assert service.brief(STOCK) is None  # until there is one from the new close


def test_why_there_is_no_forecast(db, market, feed, clock):
    service = Forecaster(db, market, clock)
    with pytest.raises(NoForecast, match="no past prices"):
        get(service, HANA.symbol)
    clock.move(hours=1)
    feed.history[HANA.code] = flat(date(2026, 11, 1), 58, 100.0)
    feed.history[".INX"] = feed.history[KOREA.code] = flat(date(2026, 11, 1), 58, 100.0)
    with pytest.raises(NoForecast, match="needs 500 days"):
        get(service, HANA.symbol)
    assert quote_of(HANA, 100).trading


def test_a_stock_not_traded_any_more_has_no_forecast(db, market, feed, clock):
    feed.history[HANA.code] = flat(date(2026, 11, 1), 30, 100.0)
    feed.history[".INX"] = flat(date(2026, 11, 1), 58, 100.0)
    with pytest.raises(NoForecast, match="not been traded since 2026-11-30"):
        get(Forecaster(db, market, clock), HANA.symbol)
