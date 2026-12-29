import asyncio
from dataclasses import replace
from datetime import date

import pytest

from ctb_stock.feed import Bar, FeedError, Listing
from ctb_stock.market_data import UnknownStock

from .conftest import CATALOG, HANA, ONE, flat, quote_of

THREE = Listing("333330", "333330", "Set Test", "KRX", "KOSPI")


def run(work):
    return asyncio.run(work)


def test_prices_are_shared_until_they_are_old(market, feed, clock):
    feed.prices[HANA.code] = quote_of(HANA, 100)
    assert run(market.quotes([HANA.symbol]))[HANA.symbol].price == 100
    clock.move(seconds=4)
    run(market.quotes([HANA.symbol]))
    assert len(feed.asked) == 1
    clock.move(seconds=1)
    run(market.quotes([HANA.symbol]))
    assert len(feed.asked) == 2


def test_prices_are_seldom_asked_for_after_hours(market, feed, clock):
    feed.prices[HANA.code] = quote_of(HANA, 100)
    clock.to("2026-12-29T20:00")
    run(market.quotes([HANA.symbol]))
    clock.move(minutes=9)
    run(market.quotes([HANA.symbol]))
    assert feed.asked.count("quotes 111110") == 1


def test_after_hours_a_korean_stock_has_the_price_of_the_closing_bell(market, feed, clock):
    feed.history[HANA.code] = [
        *flat(date(2026, 12, 1), 28, 98.0),
        Bar(date(2026, 12, 29), open=99.0, high=103.0, low=97.0, close=100.0, volume=5000.0),
    ]
    feed.prices[HANA.code] = quote_of(HANA, 104, 98, traded_at=clock())

    def seen_at(moment):
        clock.to(moment)
        return run(market.quotes([HANA.symbol]))[HANA.symbol]

    # In the first half-hour the feed still has it. Its history has not been asked for yet.
    found = seen_at("2026-12-29T15:59")
    assert (found.price, found.trading, feed.asked) == (104, False, ["quotes 111110"])
    for moment in ("2026-12-29T16:00", "2026-12-30T08:59"):
        found = seen_at(moment)
        assert (found.price, found.previous, found.trading) == (100, 98, False)
        assert (found.open, found.high, found.low, found.volume) == (99, 103, 97, 5000)
        assert found.traded_at.isoformat() == "2026-12-29T06:30:00+00:00"
    assert seen_at("2026-12-30T09:00").price == 104


def test_after_hours_without_a_history_there_is_only_the_price_of_the_feed(market, feed, clock, monkeypatch):
    async def broken(listing, first, last):
        raise FeedError("no history")

    monkeypatch.setattr(feed, "bars", broken)
    feed.prices[HANA.code] = quote_of(HANA, 104, 98)
    clock.to("2026-12-29T18:00")
    found = run(market.quotes([HANA.symbol]))[HANA.symbol]
    assert (found.price, found.trading) == (104, False)


def test_after_hours_other_prices_are_those_of_the_feed(market, feed, clock):
    index = CATALOG.indexes[0]
    feed.prices = {ONE.code: quote_of(ONE, 10), index.code: quote_of(index, 3000)}
    clock.to("2026-12-29T18:00")
    found = run(market.quotes([ONE.symbol, index.symbol]))
    assert [(quote.price, quote.trading) for quote in found.values()] == [(10, False), (3000, False)]
    assert not any(asked.startswith("bars") for asked in feed.asked)


def test_a_feed_that_never_closes_has_its_prices_at_all_hours(market, feed, clock):
    feed.always_open = True
    feed.prices[HANA.code] = quote_of(HANA, 104, 98)
    clock.to("2026-12-29T18:00")
    assert run(market.quotes([HANA.symbol])) == {HANA.symbol: feed.prices[HANA.code]}


def test_an_order_never_gets_an_older_price(market, feed, clock):
    feed.prices[HANA.code] = quote_of(HANA, 100)
    run(market.quotes([HANA.symbol]))
    clock.move(milliseconds=1)
    feed.prices[HANA.code] = quote_of(HANA, 101)
    assert run(market.quotes([HANA.symbol], fetched_after=clock()))[HANA.symbol].price == 101
    clock.move(milliseconds=1)
    feed.down = True
    with pytest.raises(FeedError):
        run(market.quotes([HANA.symbol], fetched_after=clock()))


def test_the_last_prices_stay_while_the_feed_is_down(market, feed, clock):
    feed.prices[HANA.code] = quote_of(HANA, 100)
    run(market.quotes([HANA.symbol]))
    clock.move(minutes=1)
    feed.down = True
    assert run(market.quotes([HANA.symbol, ONE.symbol])).keys() == {HANA.symbol}
    with pytest.raises(FeedError):
        run(market.quotes([ONE.symbol]))


def test_prices_are_kept_when_only_another_stock_cannot_be_looked_up(market, feed, monkeypatch):
    async def broken(text):
        raise FeedError("search is down")

    monkeypatch.setattr(feed, "search", broken)
    feed.prices[HANA.code] = quote_of(HANA, 100)
    assert run(market.quotes([HANA.symbol, ONE.symbol])).keys() == {HANA.symbol}


def test_a_stock_is_looked_up_once(market, feed):
    feed.listings.append(THREE)
    assert run(market.listing(" 333330 ")) == THREE
    assert run(market.listing("333330")) == THREE
    assert feed.asked == ["search 333330"]


@pytest.mark.parametrize("symbol", ["", "../etc", "A" * 13, "하이브", "A B"])
def test_what_cannot_be_a_symbol_is_not_looked_up(market, feed, symbol):
    with pytest.raises(UnknownStock):
        run(market.listing(symbol))
    assert feed.asked == []


def test_a_near_match_is_not_the_stock(market, feed):
    feed.listings.append(replace(THREE, name="4444 Holdings"))
    with pytest.raises(UnknownStock):
        run(market.listing("4444"))


def test_search_finds_known_stocks_even_without_the_feed(market, feed):
    feed.down = True
    assert run(market.search("hana")) == [HANA]
    assert run(market.search("100%")) == []
    assert run(market.search("  ")) == []


def test_history_is_fetched_once_a_day(market, feed, clock):
    feed.history[HANA.code] = flat(date(2026, 12, 1), 60, 100.0)
    assert run(market.bars(HANA.symbol))[-1].day == date(2026, 12, 28)  # not the day still going on
    clock.move(hours=1)
    run(market.bars(HANA.symbol))
    assert feed.asked == ["bars 111110"]
    clock.to("2026-12-29T16:00")
    assert run(market.bars(HANA.symbol))[-1].day == date(2026, 12, 29)


def test_a_day_still_going_on_is_not_history_even_if_the_feed_has_it(market, feed, monkeypatch):
    async def everything(listing, first, last):
        return flat(date(2026, 12, 1), 29, 100.0)

    monkeypatch.setattr(feed, "bars", everything)
    assert run(market.bars(HANA.symbol))[-1].day == date(2026, 12, 28)


def test_history_is_fetched_once_for_everyone_waiting(market, feed):
    feed.history[HANA.code] = flat(date(2026, 12, 1), 28, 100.0)

    async def both():
        return await asyncio.gather(market.bars(HANA.symbol), market.bars(HANA.symbol))

    first, second = run(both())
    assert first == second
    assert feed.asked == ["bars 111110"]


def test_a_missing_day_is_not_asked_for_all_the_time(market, feed, clock):
    feed.history[HANA.code] = flat(date(2026, 12, 1), 10, 100.0)
    for _ in range(3):
        run(market.bars(HANA.symbol))
        clock.move(minutes=4)
    assert feed.asked == ["bars 111110"]


def test_a_close_the_feed_corrects_is_corrected_here(market, feed, clock):
    feed.history[ONE.code] = flat(date(2026, 12, 1), 28, 100.0)
    run(market.bars(ONE.symbol))
    feed.history[ONE.code] = [*flat(date(2026, 12, 1), 27, 100.0), *flat(date(2026, 12, 28), 2, 100.5)]
    clock.to("2026-12-30T07:00")
    closes = [bar.close for bar in run(market.bars(ONE.symbol))]
    assert closes == [100.0] * 27 + [100.5] * 2


def test_the_close_of_a_korean_stock_stays_as_it_was_first_stored(market, feed, clock):
    feed.history[HANA.code] = flat(date(2026, 12, 1), 28, 100.0)
    run(market.bars(HANA.symbol))
    # Later the feed has the evening's price instead, which is no restatement.
    feed.history[HANA.code] = flat(date(2026, 12, 1), 29, 101.0)
    clock.to("2026-12-29T17:00")
    closes = [bar.close for bar in run(market.bars(HANA.symbol))]
    assert closes == [100.0] * 28 + [101.0]


def test_a_split_restates_history_and_holdings(market, broker, trader, feed, clock):
    feed.history[HANA.code] = flat(date(2026, 12, 1), 28, 5000.0)
    run(market.bars(HANA.symbol))
    broker.fill(broker.place(trader, HANA, "buy", "market", 7, None, quote_of(HANA, 5000)), quote_of(HANA, 5000))
    clock.to("2026-12-30T09:30")
    split = quote_of(HANA, 1010, previous=1000)
    # The feed's history lags: the new price is not to be traded on yet.
    assert not run(market.is_consistent(split))
    feed.history[HANA.code] = flat(date(2026, 12, 1), 29, 1000.0)
    assert run(market.is_consistent(split))
    assert broker.position(trader, HANA.symbol)["quantity"] == 35
    assert {bar.close for bar in run(market.bars(HANA.symbol))} == {1000.0}


def test_a_large_move_is_not_a_split(market, feed):
    feed.history[HANA.code] = flat(date(2026, 12, 1), 28, 1000.0)
    run(market.bars(HANA.symbol))
    assert run(market.is_consistent(quote_of(HANA, 500, previous=1000)))


def test_a_stock_is_followed_to_another_exchange(market, feed, clock):
    feed.listings[feed.listings.index(ONE)] = moved = replace(ONE, code="ONE.N", exchange="NYSE", name="원 테스트")
    feed.prices[moved.code] = quote_of(ONE, 10)
    feed.history[moved.code] = flat(date(2026, 12, 1), 28, 10.0)
    assert run(market.quotes([ONE.symbol]))[ONE.symbol].price == 10
    assert market.known(ONE.symbol) == replace(moved, name=ONE.name)
    assert len(run(market.bars(ONE.symbol))) == 28


def test_a_stock_that_is_gone_is_not_sought_all_the_time(market, feed, clock):
    feed.listings.remove(ONE)
    for _ in range(3):
        assert run(market.quotes([ONE.symbol])) == {}
        clock.move(seconds=30)
    assert feed.asked.count("search ONE") == 1
