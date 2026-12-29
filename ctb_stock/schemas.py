"""What the API takes and gives. Money is in whole units of the currency: won, dollars."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

Verdict = Literal["better", "same", "worse"]


class QuoteOut(BaseModel):
    price: float
    previous: float
    change: float
    change_ratio: float
    open: float
    high: float
    low: float
    volume: int
    traded_at: datetime
    trading: bool


class BriefForecast(BaseModel):
    """A forecast of the closing price: the middle one, and a range that should hold 8 times in 10."""

    days: int
    day: date
    price: float
    low: float
    high: float
    up: float = Field(description="The chance that it closes higher than the last close, from 0 to 1.")


class StockOut(BaseModel):
    symbol: str
    name: str
    market: str
    exchange: str
    currency: str
    kind: Literal["stock", "index"]
    quote: QuoteOut | None
    closes: list[float] = Field(description="The closes of about a month, oldest first.")
    forecast: BriefForecast | None


class Match(BaseModel):
    symbol: str
    name: str
    market: str
    exchange: str


class MarketOut(BaseModel):
    key: str
    name: str
    currency: str
    timezone: str
    open: bool
    changes_at: datetime | None = Field(description="When it next closes, if it is open, or opens.")
    commission: float = Field(description="A share of the value of every trade.")
    sell_tax: float = Field(description="A share of the value of every sale, besides.")
    indexes: list[StockOut]


class BarOut(BaseModel):
    day: date
    open: float
    high: float
    low: float
    close: float
    volume: float


class PriceRecord(BaseModel):
    error: float
    unchanged: float = Field(description="The error of saying that the price will not change.")
    verdict: Verdict


class DirectionRecord(BaseModel):
    right: float
    usual: float = Field(description="How often always saying the more usual direction was right.")
    usual_is_up: bool
    verdict: Verdict


class RangeRecord(BaseModel):
    held: float
    gain: float = Field(description="How much better than a range of fixed width.")
    verdict: Verdict


class Record(BaseModel):
    """How forecasts of past days did, each made from the days before it only."""

    tests: int
    price: PriceRecord
    direction: DirectionRecord
    range: RangeRecord


class HorizonOut(BriefForecast):
    record: Record | None


class AbroadOut(BaseModel):
    symbol: str
    through: date
    move: float
    awaited: date | None = Field(description="A session abroad that will end before the next opening here.")


class PathPoint(BaseModel):
    day: date
    prices: list[float] = Field(description="At the 2.5, 10, 25, 50, 75, 90 and 97.5 percent quantiles.")


class SimulationOut(BaseModel):
    """Trading on every next-day forecast, next to holding on. Both start with 1."""

    days: list[date]
    traded: list[float]
    kept: list[float]
    trades_a_year: float
    invested: float
    traded_worst_fall: float
    kept_worst_fall: float


class LiveResult(BaseModel):
    day: date
    before: float
    actual: float
    price: float
    low: float
    high: float
    held: bool
    right: bool | None


class ForecastOut(BaseModel):
    as_of: date
    price: float
    issued_at: datetime
    abroad: AbroadOut
    horizons: list[HorizonOut]
    path: list[PathPoint]
    simulation: SimulationOut | None
    live: list[LiveResult] = Field(description="Next-day forecasts issued here before the day began, latest first.")


class Credentials(BaseModel):
    username: str = Field(max_length=200)
    password: str = Field(max_length=1000)


class UserOut(BaseModel):
    username: str


class SessionOut(BaseModel):
    user: UserOut | None
    sign_up: bool = Field(description="Whether new accounts can be made.")
    demo: bool = Field(description="Whether the prices are made up.")


class OrderIn(BaseModel):
    symbol: str = Field(max_length=20)
    side: Literal["buy", "sell"]
    kind: Literal["market", "limit", "stop"] = "market"
    quantity: int
    price: Decimal | None = Field(None, description="The limit, or the price that sets off a stop.")


class OrderOut(BaseModel):
    id: int
    symbol: str
    name: str
    currency: str
    side: Literal["buy", "sell"]
    kind: Literal["market", "limit", "stop"]
    quantity: int
    price: float | None
    status: Literal["open", "filled", "cancelled", "rejected"]
    placed_at: datetime
    closed_at: datetime | None
    fill_price: float | None
    fees: float | None
    amount: float | None = Field(description="What it changed the cash by, fees included.")
    profit: float | None = Field(description="Of a sale, after the fees of buying and selling.")
    note: str | None


class PositionOut(BaseModel):
    symbol: str
    name: str
    quantity: int
    average_cost: float = Field(description="Paid for each share, fees included.")
    price: float
    value: float
    gain: float
    gain_ratio: float
    change_ratio: float = Field(description="Of the stock's price, since the last close.")


class BooksOut(BaseModel):
    """An account's money in one currency."""

    currency: str
    market: str
    started: float
    cash: float
    spendable: float = Field(description="Cash not held back for open orders.")
    worth: float
    gain: float
    gain_ratio: float
    change_today: float
    positions: list[PositionOut]


class AccountOut(BaseModel):
    username: str
    opened_at: datetime
    books: list[BooksOut]


class WorthPoint(BaseModel):
    day: date
    worth: float


class Holding(BaseModel):
    """What an account can do with one stock."""

    quantity: int
    sellable: int
    average_cost: float | None
    spendable: float
    watched: bool
