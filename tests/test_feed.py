"""The live feed, answering with made-up numbers in the shape it had in December 2026."""

import asyncio
from datetime import date, timedelta
from decimal import Decimal

import httpx2
import pytest

from ctb_stock.feed import Bar, FeedError, Listing, NaverFeed

SEOUL = Listing("111110", "111110", "Hana Test", "KRX", "KOSPI")
YORK = Listing("TWO.B", "TWOb", "Two Test", "US", "NYSE")
INDEX = Listing("KOSPI", "KOSPI", "KOSPI", "KRX", "KOSPI", "index")


def ask(answers, work):
    """Runs work on a feed that gets the answers, by the end of the path. Returns the addresses asked too."""
    asked = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        asked.append(request.url)
        body = next((body for end, body in answers.items() if request.url.path.endswith(end)), None)
        if isinstance(body, httpx2.Response):
            return body
        return httpx2.Response(200, json=body) if body is not None else httpx2.Response(404)

    async def run():
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(answer)) as client:
            return await work(NaverFeed(client))

    return asyncio.run(run()), asked


def priced(**changes):
    return {
        "itemCode": "111110", "closePriceRaw": "12300", "compareToPreviousClosePriceRaw": "-200",
        "openPriceRaw": "12400", "highPriceRaw": "12600", "lowPriceRaw": "12250",
        "accumulatedTradingVolumeRaw": "4321", "marketStatus": "OPEN",
        "localTradedAt": "2026-12-29T14:00:01+09:00", "tradeStopType": {"name": "TRADING"},
    } | changes  # fmt: skip


def quote(listing=SEOUL, **changes):
    answer = {"pollingInterval": 7000, "datas": [priced(**changes)]}
    quotes, asked = ask({listing.code: answer}, lambda feed: feed.quotes([listing]))
    return quotes.get(listing.symbol), asked


def test_a_price():
    found, asked = quote()
    assert (found.price, found.previous) == (Decimal(12300), Decimal(12500))
    assert (found.high, found.low, found.volume, found.trading) == (Decimal(12600), Decimal(12250), 4321, True)
    assert found.traded_at.isoformat() == "2026-12-29T05:00:01+00:00"
    assert found.fresh_for == timedelta(seconds=7)
    assert asked[0].path == "/api/realtime/domestic/stock/111110"


def test_an_american_price_goes_by_the_feed_s_code():
    found, asked = quote(YORK, itemCode=None, reutersCode="TWOb", closePriceRaw="12.34", tradeStopType={})
    assert (found.symbol, found.price) == ("TWO.B", Decimal("12.34"))
    assert asked[0].path == "/api/realtime/worldstock/stock/TWOb"


@pytest.mark.parametrize(
    "changes",
    [
        {"marketStatus": "CLOSE"},
        {"tradeStopType": {"name": "HALTED"}},
        # Open, but not traded yet. The price is the last close, whatever time the feed gives it.
        {"accumulatedTradingVolumeRaw": ""},
        {"openPriceRaw": "0"},
    ],
)
def test_a_stock_can_only_be_traded_when_it_is(changes):
    assert not quote(**changes)[0].trading


def test_before_the_first_trade_there_is_only_the_last_price():
    found, _ = quote(openPriceRaw=None, highPriceRaw="0", lowPriceRaw="", accumulatedTradingVolumeRaw=None)
    assert (found.open, found.high, found.low, found.volume) == (Decimal(12300), Decimal(12300), Decimal(12300), 0)


def test_a_stock_without_a_price_is_left_out():
    assert quote(closePriceRaw="0")[0] is None


def test_many_prices_take_few_requests():
    listings = [Listing(f"{i:06}", f"{i:06}", "", "KRX", "KOSPI") for i in range(90)] + [INDEX]
    answer = {"pollingInterval": 7000, "datas": []}
    _, asked = ask({"": answer}, lambda feed: feed.quotes(listings))
    assert len(asked) == 4


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(500),
        httpx2.Response(200, text="<html>"),
        {},
        {"pollingInterval": 1, "datas": [{"itemCode": "111110"}]},
    ],
)
def test_nonsense_is_an_error_of_the_feed(answer):
    with pytest.raises(FeedError):
        ask({"111110": answer}, lambda feed: feed.quotes([SEOUL]))


def test_an_odd_stock_does_not_keep_the_others_from_their_prices():
    other = Listing("222220", "222220", "Dul Test", "KRX", "KOSDAQ")
    items = [priced(closePriceRaw=None), priced(itemCode="222220")]
    answer = {"111110,222220": {"pollingInterval": 7000, "datas": items}}
    quotes, _ = ask(answer, lambda feed: feed.quotes([SEOUL, other]))
    assert quotes.keys() == {"222220"}


@pytest.mark.parametrize(("status", "requests"), [(503, 1), (429, 1), (404, 2)])
def test_a_host_in_trouble_is_left_alone_for_a_moment(status, requests):
    async def twice(feed):
        for _ in range(2):
            with pytest.raises(FeedError):
                await feed.quotes([SEOUL])
        # Others are not in trouble.
        return await feed.search("x")

    found, asked = ask({"111110": httpx2.Response(status), "/ac": {"items": []}}, twice)
    assert found == []
    assert len([url for url in asked if url.path.endswith("111110")]) == requests


def test_search_covers_korea_and_america():
    items = [
        {"code": "111110", "reutersCode": "111110", "name": "하나", "typeCode": "KOSPI", "nationCode": "KOR"},
        {"code": "TWO B", "reutersCode": "TWOb", "name": "투", "typeCode": "NYSE", "nationCode": "USA"},
        {"code": "7777", "reutersCode": "7777.T", "name": "東京", "typeCode": "TOKYO", "nationCode": "JPN"},
    ]
    found, asked = ask({"/ac": {"items": items}}, lambda feed: feed.search("two.b"))
    assert [(x.symbol, x.code, x.market) for x in found] == [("111110", "111110", "KRX"), ("TWO.B", "TWOb", "US")]
    assert asked[0].params["q"] == "two b"


def test_american_companies_get_their_english_name():
    details = {"/basic": {"stockNameEng": "Two Test Inc"}}
    korean = Listing("TWO.B", "TWOb", "투 테스트", "US", "NYSE")
    assert ask(details, lambda feed: feed.english_name(korean))[0] == "Two Test Inc"
    assert ask(details, lambda feed: feed.english_name(YORK)) == ("Two Test", [])
    assert ask(details, lambda feed: feed.english_name(SEOUL)) == ("Hana Test", [])


def day(text, *prices, volume=10):
    names = ("openPrice", "highPrice", "lowPrice", "closePrice")
    return {"localDate": text, "accumulatedTradingVolume": volume} | dict(zip(names, prices, strict=True))


def half_hour(text, *prices, volume=10):
    names = ("openPrice", "highPrice", "lowPrice", "currentPrice")
    return {"localDateTime": text, "accumulatedTradingVolume": volume} | dict(zip(names, prices, strict=True))


def test_history_without_the_evening():
    answers = {
        # The 29th ends with the price at 20:00.
        "/day": [day("20261228", 100, 110, 90, 105), day("20261229", 105, 140, 104, 135, volume=99)],
        "/minute30": [
            half_hour("20261229090000", 105, 112, 104, 108),
            half_hour("20261229150000", 108, 109, 107, 108),
            half_hour("20261229153000", 111, 130, 111, 130),  # starts with the closing auction
            half_hour("20261229193000", 130, 140, 130, 135),
        ],
    }
    first, last = date(2026, 12, 1), date(2026, 12, 29)
    bars, asked = ask(answers, lambda feed: feed.bars(SEOUL, first, last))
    assert bars == [
        Bar(date(2026, 12, 28), 100.0, 110.0, 90.0, 105.0, 10.0),
        Bar(date(2026, 12, 29), 105.0, 112.0, 104.0, 111.0, 30.0),
    ]
    assert asked[0].params["startDateTime"] == "202612010000"


def test_on_the_day_of_the_entrance_exam_the_close_is_an_hour_later():
    answers = {
        "/day": [day("20251113", 100, 140, 99, 135)],
        "/minute30": [
            half_hour("20251113100000", 100, 105, 99, 104),
            half_hour("20251113153000", 104, 107, 103, 106),
            half_hour("20251113160000", 106, 109, 105, 108),
            half_hour("20251113163000", 110, 130, 110, 135),
        ],
    }
    bars, _ = ask(answers, lambda feed: feed.bars(SEOUL, date(2025, 11, 1), date(2025, 11, 13)))
    assert (bars[0].high, bars[0].close) == (110.0, 110.0)


MORNING = half_hour("20261229090000", 105, 112, 104, 108)
AUCTION = half_hour("20261229153000", 111, 130, 111, 130)
EVENING = half_hour("20261229193000", 130, 140, 130, 135)


@pytest.mark.parametrize(
    ("candles", "bar"),
    [
        # Nobody traded in the closing auction: the last price before it is the close.
        ([MORNING, EVENING], (105.0, 112.0, 104.0, 108.0, 10.0)),
        # Nobody traded before it.
        ([AUCTION, EVENING], (111.0, 111.0, 111.0, 111.0, 10.0)),
        # Nobody traded after the last of these, or the auction is not in yet: the daily bar has it.
        ([MORNING], (105.0, 140.0, 104.0, 135.0, 10.0)),
        # There was no regular trading to go by.
        ([EVENING], (105.0, 140.0, 104.0, 135.0, 10.0)),
    ],
)
def test_the_close_of_a_stock_that_is_hardly_traded(candles, bar):
    answers = {"/day": [day("20261229", 105, 140, 104, 135)], "/minute30": candles}
    bars, _ = ask(answers, lambda feed: feed.bars(SEOUL, date(2026, 12, 1), date(2026, 12, 29)))
    assert bars == [Bar(date(2026, 12, 29), *bar)]


def test_other_histories_need_no_correction():
    halted = day("20261229", 0, 0, 0, 50, volume=0)
    empty = day("20261228", 0, 0, 0, 0, volume=0)
    for listing, path in ((YORK, "/chart/foreign/item/TWOb/day"), (INDEX, "/chart/domestic/index/KOSPI/day")):
        bars, asked = ask(
            {"/day": [empty, halted]}, lambda feed, x=listing: feed.bars(x, date(2026, 1, 1), date(2026, 12, 29))
        )
        assert bars == [Bar(date(2026, 12, 29), 50.0, 50.0, 50.0, 50.0, 0.0)]
        assert [url.path for url in asked] == [path]
