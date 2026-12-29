"""A simulated broker: real prices, virtual money.

Amounts of money are whole numbers of the currency's smallest unit, so the books balance
exactly: cash plus the cost of what is held is always the money an account started with
plus the profits it took.
"""

from __future__ import annotations

import sqlite3
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_FLOOR, Decimal
from math import ceil, prod
from typing import Literal

from .db import Database
from .feed import Listing, Quote
from .markets import CURRENCIES, MARKETS, Currency, Market

Side = Literal["buy", "sell"]
Kind = Literal["market", "limit", "stop"]

MOST_SHARES = 1_000_000
HIGHEST_PRICE = 1_000_000_000


class OrderError(Exception):
    """An order that cannot be taken, with the reason in words for whoever placed it."""


@dataclass(frozen=True)
class Trade:
    """What buying or selling a number of shares comes to."""

    value: int
    fees: int

    @classmethod
    def of(cls, market: Market, side: Side, quantity: int, price: Decimal) -> Trade:
        value = price * quantity
        rate = market.commission + (market.sell_tax if side == "sell" else 0)
        return cls(market.currency.to_minor(value), market.currency.to_minor(value * rate))


class Broker:
    def __init__(
        self,
        db: Database,
        starting_cash: dict[str, Decimal],
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._db = db
        self._starting_cash = {code: CURRENCIES[code].to_minor(amount) for code, amount in starting_cash.items()}
        self._now = now

    def open_account(self, user_id: int) -> None:
        """Hands out the money to start with, taking back everything there was."""
        with self._db.transaction():
            for table in ("orders", "positions", "cash"):
                self._db.run(f"DELETE FROM {table} WHERE user_id = ?", user_id)
            for code, amount in self._starting_cash.items():
                self._db.run(
                    "INSERT INTO cash (user_id, currency, started, amount) VALUES (?, ?, ?, ?)",
                    user_id, code, amount, amount,
                )  # fmt: skip
            self._db.run("UPDATE users SET opened_at = ? WHERE id = ?", self._now().isoformat(), user_id)

    # What an account has

    def cash(self, user_id: int, currency: Currency) -> int:
        row = self._db.one("SELECT amount FROM cash WHERE user_id = ? AND currency = ?", user_id, currency.code)
        return row["amount"] if row else 0

    def started_with(self, user_id: int, currency: Currency) -> int:
        row = self._db.one("SELECT started FROM cash WHERE user_id = ? AND currency = ?", user_id, currency.code)
        return row["started"] if row else 0

    def spendable(self, user_id: int, currency: Currency, besides: int = 0) -> int:
        """Cash not held back for open orders, other than the order `besides`."""
        held_back = sum(
            row["reserved"]
            for row in self.open_orders(user_id)
            if row["id"] != besides and MARKETS[row["market"]].currency == currency
        )
        return self.cash(user_id, currency) - held_back

    def position(self, user_id: int, symbol: str) -> sqlite3.Row | None:
        return self._db.one("SELECT * FROM positions WHERE user_id = ? AND symbol = ?", user_id, symbol)

    def positions(self, user_id: int) -> list[sqlite3.Row]:
        return self._db.all(
            "SELECT p.*, l.name, l.market FROM positions p JOIN listings l USING (symbol)"
            " WHERE user_id = ? ORDER BY l.market, l.name",
            user_id,
        )

    def sellable(self, user_id: int, symbol: str) -> int:
        """Shares not already offered in an open order."""
        held = self.position(user_id, symbol)
        offered = self._db.one(
            "SELECT coalesce(sum(quantity), 0) AS shares FROM orders"
            " WHERE user_id = ? AND symbol = ? AND side = 'sell' AND status = 'open'",
            user_id, symbol,
        )  # fmt: skip
        return (held["quantity"] if held else 0) - (offered["shares"] if offered else 0)

    # Orders

    ORDERS = "SELECT o.*, l.name, l.market FROM orders o JOIN listings l USING (symbol)"

    def order(self, order_id: int) -> sqlite3.Row:
        row = self._db.one(f"{self.ORDERS} WHERE o.id = ?", order_id)
        if not row:
            raise OrderError("That order is gone: the account was started over.")
        return row

    def orders(self, user_id: int, limit: int = 200) -> list[sqlite3.Row]:
        return self._db.all(f"{self.ORDERS} WHERE user_id = ? ORDER BY o.id DESC LIMIT ?", user_id, limit)

    def open_orders(self, user_id: int | None = None) -> list[sqlite3.Row]:
        if user_id is None:
            return self._db.all(f"{self.ORDERS} WHERE status = 'open' ORDER BY o.id")
        return self._db.all(f"{self.ORDERS} WHERE status = 'open' AND user_id = ? ORDER BY o.id", user_id)

    def place(
        self,
        user_id: int,
        listing: Listing,
        side: Side,
        kind: Kind,
        quantity: int,
        price: Decimal | None,
        quote: Quote,
    ) -> int:
        """Takes an order in, to be filled by `fill`. Returns its number."""
        market = MARKETS[listing.market]
        self._check(listing, side, kind, quantity, price, quote)
        with self._db.transaction():
            reserved = 0
            if side == "buy":
                trade = Trade.of(market, side, quantity, price or quote.price)
                reserved = trade.value + trade.fees
                self._check_affordable(user_id, market.currency, reserved)
            elif quantity > (sellable := self.sellable(user_id, listing.symbol)):
                raise OrderError(_too_few_shares(sellable, self.position(user_id, listing.symbol)))
            cursor = self._db.run(
                "INSERT INTO orders (user_id, symbol, side, kind, quantity, price, reserved, status, placed_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?)",
                user_id, listing.symbol, side, kind, quantity,
                None if price is None else str(price), reserved, self._now().isoformat(),
            )  # fmt: skip
        assert cursor.lastrowid
        return cursor.lastrowid

    def _check(
        self, listing: Listing, side: Side, kind: Kind, quantity: int, price: Decimal | None, quote: Quote
    ) -> None:
        currency = MARKETS[listing.market].currency
        if listing.kind != "stock":
            raise OrderError(f"{listing.name} is an index, which cannot be traded.")
        if not 1 <= quantity <= MOST_SHARES:
            raise OrderError(f"An order is for 1 to {MOST_SHARES:,} shares.")
        if kind == "market":
            if price is not None:
                raise OrderError("A market order has no price of its own.")
            return
        if price is None or price <= 0:
            raise OrderError(f"A {kind} order needs a price.")
        if price > HIGHEST_PRICE:
            raise OrderError(f"A price can be {currency.text(currency.to_minor(Decimal(HIGHEST_PRICE)))} at most.")
        if price != round(price, currency.decimals):
            unit = "whole won" if currency.decimals == 0 else "whole cents"
            raise OrderError(f"The price has to be in {unit}.")
        if kind == "stop":
            if side == "sell" and price >= quote.price:
                raise OrderError("A stop to sell has to be below the current price.")
            if side == "buy" and price <= quote.price:
                raise OrderError("A stop to buy has to be above the current price.")

    def _check_affordable(self, user_id: int, currency: Currency, cost: int, besides: int = 0) -> None:
        spendable = self.spendable(user_id, currency, besides)
        if cost > spendable:
            raise OrderError(
                f"This comes to {currency.text(cost)} with fees, and there is {currency.text(spendable)} to spend."
            )

    def cancel(self, user_id: int, order_id: int) -> None:
        with self._db.transaction():
            cancelled = self._db.run(
                "UPDATE orders SET status = 'cancelled', closed_at = ?, reserved = 0"
                " WHERE id = ? AND user_id = ? AND status = 'open'",
                self._now().isoformat(), order_id, user_id,
            )  # fmt: skip
            if not cancelled.rowcount:
                raise OrderError("That order is not open any more.")

    def fill(self, order_id: int, quote: Quote) -> None:
        """Carries out an open order if the market is trading and the price is right for it."""
        with self._db.transaction():
            order = self.order(order_id)
            if order["status"] != "open" or not quote.trading or not _is_due(order, quote.price):
                return
            market = MARKETS[order["market"]]
            trade = Trade.of(market, order["side"], order["quantity"], quote.price)
            try:
                if order["side"] == "buy":
                    self._buy(order, market.currency, trade)
                else:
                    self._sell(order, market.currency, trade)
            except OrderError as error:
                self._db.run(
                    "UPDATE orders SET status = 'rejected', closed_at = ?, reserved = 0, note = ? WHERE id = ?",
                    self._now().isoformat(), str(error), order_id,
                )  # fmt: skip
                return
            self._db.run(
                "UPDATE orders SET status = 'filled', closed_at = ?, reserved = 0, fill_price = ?, fees = ?"
                " WHERE id = ?",
                self._now().isoformat(), str(quote.price), trade.fees, order_id,
            )  # fmt: skip

    def _buy(self, order: sqlite3.Row, currency: Currency, trade: Trade) -> None:
        cost = trade.value + trade.fees
        # The price can have moved since the order was placed.
        self._check_affordable(order["user_id"], currency, cost, besides=order["id"])
        self._db.run(
            "INSERT INTO positions (user_id, symbol, quantity, cost) VALUES (?, ?, ?, ?)"
            " ON CONFLICT (user_id, symbol) DO UPDATE"
            " SET quantity = quantity + excluded.quantity, cost = cost + excluded.cost",
            order["user_id"], order["symbol"], order["quantity"], cost,
        )  # fmt: skip
        self._settle(order, currency, -cost, None)

    def _sell(self, order: sqlite3.Row, currency: Currency, trade: Trade) -> None:
        user_id, symbol, quantity = order["user_id"], order["symbol"], order["quantity"]
        held = self.position(user_id, symbol)
        if not held or held["quantity"] < quantity:
            raise OrderError(_too_few_shares(held["quantity"] if held else 0, held))
        cost = _part(held["cost"], quantity, held["quantity"])
        self._take_shares(held, quantity, cost)
        self._settle(order, currency, trade.value - trade.fees, trade.value - trade.fees - cost)

    def _take_shares(self, held: sqlite3.Row, quantity: int, cost: int) -> None:
        where = (held["user_id"], held["symbol"])
        if quantity == held["quantity"]:
            self._db.run("DELETE FROM positions WHERE user_id = ? AND symbol = ?", *where)
        else:
            self._db.run(
                "UPDATE positions SET quantity = quantity - ?, cost = cost - ? WHERE user_id = ? AND symbol = ?",
                quantity, cost, *where,
            )  # fmt: skip

    def _settle(self, order: sqlite3.Row, currency: Currency, amount: int, profit: int | None) -> None:
        self._db.run(
            "UPDATE cash SET amount = amount + ? WHERE user_id = ? AND currency = ?",
            amount, order["user_id"], currency.code,
        )  # fmt: skip
        self._db.run("UPDATE orders SET amount = ?, profit = ? WHERE id = ?", amount, profit, order["id"])

    def restate(self, symbol: str, factor: float) -> None:
        """Converts holdings of a stock whose old shares are each worth `factor` new ones.

        A fraction of a share is rounded up to a whole one, as many companies do. Runs
        within the transaction that replaces the stock's history.
        """
        for held in self._db.all("SELECT * FROM positions WHERE symbol = ?", symbol):
            self._db.run(
                "UPDATE positions SET quantity = ? WHERE user_id = ? AND symbol = ?",
                ceil(round(held["quantity"] * factor, 6)), held["user_id"], symbol,
            )  # fmt: skip
        self._db.run(
            "UPDATE orders SET status = 'cancelled', closed_at = ?, reserved = 0, note = ?"
            " WHERE symbol = ? AND status = 'open'",
            self._now().isoformat(), "The shares were split or merged.", symbol,
        )  # fmt: skip

    # How it went

    def history(self, user_id: int, market: Market, until: date) -> list[tuple[date, int]]:
        """What the account was worth in a market at the close of each trading day.

        Worked out from the filled orders and the prices then, so there is nothing to keep
        up to date. Closes are adjusted for splits, and so are the shares here.
        """
        user = self._db.one("SELECT opened_at FROM users WHERE id = ?", user_id)
        assert user, f"no user {user_id}"
        fills = self._db.all(
            f"{self.ORDERS} WHERE user_id = ? AND status = 'filled' AND market = ? ORDER BY closed_at, o.id",
            user_id, market.key,
        )  # fmt: skip
        first = market.local_day(datetime.fromisoformat(user["opened_at"]))
        closes = {symbol: self._closes(symbol) for symbol in {fill["symbol"] for fill in fills}}
        cash, shares, worth, done = self.started_with(user_id, market.currency), defaultdict(float), [], 0
        for day in market.days_between(first, until):
            while done < len(fills) and market.local_day(datetime.fromisoformat(fills[done]["closed_at"])) <= day:
                fill = fills[done]
                signed = fill["quantity"] if fill["side"] == "buy" else -fill["quantity"]
                shares[fill["symbol"]] += signed * self._factor_since(fill["symbol"], fill["closed_at"])
                cash += fill["amount"]
                done += 1
            held = sum(count * _close_on(closes[symbol], day) for symbol, count in shares.items() if count > 1e-6)
            worth.append((day, cash + market.currency.to_minor(Decimal(held))))
        return worth

    def _closes(self, symbol: str) -> list[tuple[date, float]]:
        rows = self._db.all("SELECT day, close FROM bars WHERE symbol = ? ORDER BY day", symbol)
        return [(date.fromisoformat(row["day"]), row["close"]) for row in rows]

    def _factor_since(self, symbol: str, moment: str) -> float:
        rows = self._db.all("SELECT factor FROM splits WHERE symbol = ? AND noticed_at > ?", symbol, moment)
        return prod(row["factor"] for row in rows)


def _close_on(closes: list[tuple[date, float]], day: date) -> float:
    """The close of a day, or of the last one before it."""
    at = bisect_right(closes, day, key=lambda close: close[0])
    return closes[at - 1][1] if at else 0.0


def _is_due(order: sqlite3.Row, price: Decimal) -> bool:
    if order["kind"] == "market":
        return True
    wanted = Decimal(order["price"])
    # A limit waits for a price at least as good; a stop for one at least as bad.
    good = price <= wanted if order["side"] == "buy" else price >= wanted
    return good if order["kind"] == "limit" else (price == wanted or not good)


def _part(amount: int, count: int, of: int) -> int:
    """The share of an amount that goes with `count` of `of` things, rounded down."""
    return int((Decimal(amount) * count / of).to_integral_value(ROUND_FLOOR))


def _too_few_shares(sellable: int, held: sqlite3.Row | None) -> str:
    if not held:
        return "There are no shares of it to sell."
    if sellable < held["quantity"]:
        return f"Only {sellable:,} of the {held['quantity']:,} shares are free to sell; open orders have the rest."
    return f"There are only {sellable:,} shares to sell."
