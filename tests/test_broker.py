from contextlib import suppress
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ctb_stock.broker import Broker, OrderError
from ctb_stock.db import Database
from ctb_stock.market_data import MarketData
from ctb_stock.markets import KRW, KRX, US, USD

from .conftest import CATALOG, DUL, HANA, KOREA, ONE, Clock, StubFeed, quote_of


def order(broker, user, listing, side, quantity, price, kind="market", at=None, trading=True):
    """Places an order at a price, and tries to fill it there."""
    quote = quote_of(listing, price, trading=trading)
    number = broker.place(user, listing, side, kind, quantity, at and Decimal(at), quote)
    broker.fill(number, quote)
    return broker.order(number)


def test_buying_and_selling(broker, trader):
    bought = order(broker, trader, HANA, "buy", 10, 50_000)
    assert (bought["status"], bought["fees"], bought["amount"]) == ("filled", 75, -500_075)
    assert broker.position(trader, HANA.symbol)["cost"] == 500_075

    sold = order(broker, trader, HANA, "sell", 4, 60_000)
    # 0.015% commission and 0.20% tax of 240,000, and four tenths of the cost.
    assert (sold["fees"], sold["amount"], sold["profit"]) == (516, 239_484, 239_484 - 200_030)
    assert broker.cash(trader, KRW) == 1_000_000 - 500_075 + 239_484
    assert broker.position(trader, HANA.symbol)["quantity"] == 6


def test_dollars_are_counted_in_cents(broker, trader):
    bought = order(broker, trader, ONE, "buy", 3, "33.33")
    assert (bought["fees"], bought["amount"]) == (10, -10_009)
    assert (broker.cash(trader, USD), broker.cash(trader, KRW)) == (100_000 - 10_009, 1_000_000)


def test_the_last_share_takes_the_rest_of_the_cost(broker, trader):
    order(broker, trader, HANA, "buy", 3, 10_001)
    for _ in range(3):
        order(broker, trader, HANA, "sell", 1, 10_001)
    assert broker.position(trader, HANA.symbol) is None
    profits = sum(row["profit"] or 0 for row in broker.orders(trader))
    assert broker.cash(trader, KRW) == 1_000_000 + profits


@pytest.mark.parametrize(
    ("side", "kind", "at", "waits_at", "fills_at"),
    [
        ("buy", "limit", 9_000, 9_001, 8_990),
        ("sell", "limit", 11_000, 10_999, 11_010),
        ("buy", "stop", 11_000, 10_999, 11_010),
        ("sell", "stop", 9_000, 9_001, 8_990),
    ],
)
def test_orders_wait_for_their_price(broker, trader, side, kind, at, waits_at, fills_at):
    order(broker, trader, HANA, "buy", 5, 10_000)
    number = order(broker, trader, HANA, side, 5, 10_000, kind, at)["id"]
    broker.fill(number, quote_of(HANA, waits_at))
    assert broker.order(number)["status"] == "open"
    broker.fill(number, quote_of(HANA, fills_at))
    # At the price there is, not the one asked for.
    assert (broker.order(number)["status"], broker.order(number)["fill_price"]) == ("filled", str(fills_at))


def test_nothing_is_filled_while_the_stock_is_not_traded(broker, trader):
    waiting = order(broker, trader, HANA, "buy", 1, 10_000, trading=False)
    assert waiting["status"] == "open"
    broker.fill(waiting["id"], quote_of(HANA, 10_500))
    assert broker.order(waiting["id"])["fill_price"] == "10500"


def test_an_order_is_filled_once(broker, trader):
    number = order(broker, trader, HANA, "buy", 1, 10_000)["id"]
    broker.fill(number, quote_of(HANA, 10_000))
    assert broker.position(trader, HANA.symbol)["quantity"] == 1


@pytest.mark.parametrize(
    ("listing", "side", "kind", "quantity", "at", "reason"),
    [
        (HANA, "buy", "market", 101, None, "comes to ₩1,010,152 with fees, and there is ₩1,000,000 to spend"),
        (HANA, "buy", "market", 0, None, "1 to 1,000,000 shares"),
        (HANA, "buy", "market", -5, None, "1 to 1,000,000 shares"),
        (HANA, "buy", "market", 1, 9_000, "no price of its own"),
        (HANA, "buy", "limit", 1, None, "needs a price"),
        (HANA, "buy", "limit", 1, -1, "needs a price"),
        (HANA, "buy", "limit", 1, "9000.5", "whole won"),
        (ONE, "buy", "limit", 1, "9.005", "whole cents"),
        (HANA, "buy", "stop", 1, 9_999, "above the current price"),
        (HANA, "sell", "stop", 1, 10_001, "below the current price"),
        (HANA, "sell", "market", 1, None, "no shares of it to sell"),
        (KOREA, "buy", "market", 1, None, "is an index"),
    ],
)
def test_orders_that_make_no_sense_are_refused(broker, trader, listing, side, kind, quantity, at, reason):
    with pytest.raises(OrderError, match=reason):
        order(broker, trader, listing, side, quantity, 10_000, kind, at)
    assert broker.orders(trader) == []


def test_money_and_shares_are_promised_once(broker, trader):
    order(broker, trader, HANA, "buy", 60, 10_000)
    order(broker, trader, HANA, "buy", 30, 10_000, "limit", 9_000)
    assert broker.spendable(trader, KRW) == 1_000_000 - 600_090 - 270_041
    with pytest.raises(OrderError, match="to spend"):
        order(broker, trader, DUL, "buy", 20, 10_000)
    order(broker, trader, HANA, "sell", 50, 10_000, "limit", 12_000)
    with pytest.raises(OrderError, match="Only 10 of the 60 shares are free"):
        order(broker, trader, HANA, "sell", 11, 10_000)


def test_cancelling_frees_what_was_promised(broker, trader):
    number = order(broker, trader, HANA, "buy", 50, 10_000, "limit", 9_000)["id"]
    broker.cancel(trader, number)
    assert broker.spendable(trader, KRW) == 1_000_000
    with pytest.raises(OrderError, match="not open"):
        broker.cancel(trader, number)


def test_an_order_that_became_too_expensive_is_rejected(broker, trader):
    number = order(broker, trader, HANA, "buy", 99, 10_000, trading=False)["id"]
    broker.fill(number, quote_of(HANA, 10_500))
    rejected = broker.order(number)
    assert (rejected["status"], rejected["reserved"]) == ("rejected", 0)
    assert "₩1,039,656" in rejected["note"]
    assert broker.spendable(trader, KRW) == 1_000_000


def test_starting_over(broker, trader):
    order(broker, trader, HANA, "buy", 10, 10_000)
    broker.open_account(trader)
    assert (broker.cash(trader, KRW), broker.positions(trader), broker.orders(trader)) == (1_000_000, [], [])


def test_a_split_converts_shares_and_ends_orders(broker, trader):
    order(broker, trader, HANA, "buy", 7, 10_000)
    waiting = order(broker, trader, HANA, "sell", 2, 10_000, "limit", 12_000)["id"]
    broker.restate(HANA.symbol, 2.5)
    held = broker.position(trader, HANA.symbol)
    assert (held["quantity"], held["cost"]) == (18, 70_011)  # 17.5 rounds up, and the cost stays
    assert broker.order(waiting)["status"] == "cancelled"


def test_the_worth_of_an_account_over_time(broker, trader, db, clock):
    prices = {28: 9_000, 29: 11_000, 30: 12_000}
    rows = [(HANA.symbol, f"2026-12-{day}", *[float(price)] * 4, 1.0) for day, price in prices.items()]
    db.run_many("INSERT INTO bars VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    order(broker, trader, HANA, "buy", 10, 10_000)
    clock.to("2026-12-30T10:00")
    order(broker, trader, HANA, "sell", 4, 11_500)
    after_buying = 1_000_000 - 100_015
    after_selling = after_buying + 46_000 - 99
    assert broker.history(trader, KRX, date(2027, 1, 4)) == [
        (date(2026, 12, 29), after_buying + 110_000),
        (date(2026, 12, 30), after_selling + 72_000),
        # No price yet for the first day of the year, so the last one stands.
        (date(2027, 1, 4), after_selling + 72_000),
    ]
    # It was still the evening before in New York.
    assert broker.history(trader, US, date(2026, 12, 28)) == [(date(2026, 12, 28), 100_000)]
    assert broker.history(trader, US, date(2026, 12, 27)) == []


def test_worth_over_time_survives_a_split(broker, trader, db, clock):
    order(broker, trader, HANA, "buy", 10, 10_000)
    clock.to("2026-12-30T10:00")
    db.run("INSERT INTO splits VALUES (?, ?, ?)", HANA.symbol, clock().isoformat(), 5.0)
    broker.restate(HANA.symbol, 5.0)
    # The history was restated in new shares, five to an old one.
    db.run("INSERT INTO bars VALUES (?, '2026-12-29', 2200, 2200, 2200, 2200, 1)", HANA.symbol)
    assert broker.history(trader, KRX, date(2026, 12, 29)) == [(date(2026, 12, 29), 1_000_000 - 100_015 + 110_000)]
    assert broker.position(trader, HANA.symbol)["quantity"] == 50


steps = st.lists(
    st.tuples(
        st.sampled_from([HANA, DUL, ONE]),
        st.sampled_from(["buy", "sell"]),
        st.sampled_from(["market", "limit", "stop"]),
        st.integers(1, 40),
        st.integers(1, 60_000),  # the price now, in the smallest unit
        st.integers(1, 60_000),  # the price asked for
        st.sampled_from(["", "", "", "cancel", "split"]),
    ),
    max_size=25,
)


@settings(max_examples=150, deadline=None)
@given(steps)
def test_the_books_always_balance(taken):
    db, clock = Database(":memory:"), Clock()
    market = MarketData(db, StubFeed(), CATALOG, clock)
    broker = Broker(db, {"KRW": Decimal(1_000_000), "USD": Decimal(10_000)}, clock)
    market.on_restated = broker.restate
    user = db.run(
        "INSERT INTO users (username, username_key, password_hash, created_at, opened_at) VALUES ('t', 't', '', '', ?)",
        clock().isoformat(),
    ).lastrowid
    broker.open_account(user)
    for listing, side, kind, quantity, now, asked, then in taken:
        currency = KRW if listing.market == "KRX" else USD
        price, at = currency.to_major(now), currency.to_major(asked)
        with suppress(OrderError):
            wanted = None if kind == "market" else at
            broker.place(user, listing, side, kind, quantity, wanted, quote_of(listing, price))
        for row in broker.open_orders(user):
            if row["symbol"] == listing.symbol:
                broker.fill(row["id"], quote_of(listing, price))
        if then == "split":
            broker.restate(listing.symbol, 2.5)
        elif then == "cancel" and (left := broker.open_orders(user)):
            broker.cancel(user, left[0]["id"])

        for money in (KRW, USD):
            mine = [r for r in broker.orders(user) if (r["market"] == "KRX") == (money is KRW)]
            held = [p for p in broker.positions(user) if (p["market"] == "KRX") == (money is KRW)]
            cash, started = broker.cash(user, money), broker.started_with(user, money)
            assert cash == started + sum(r["amount"] or 0 for r in mine)
            assert cash + sum(p["cost"] for p in held) == started + sum(r["profit"] or 0 for r in mine)
            assert 0 <= broker.spendable(user, money) <= cash
            assert all(p["quantity"] > 0 and p["cost"] >= 0 for p in held)
            assert all(broker.sellable(user, p["symbol"]) >= 0 for p in held)
    db.close()
