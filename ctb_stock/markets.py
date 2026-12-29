"""The exchanges the service covers: their money, their fees and their trading days."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from zoneinfo import ZoneInfo

import exchange_calendars
import pandas as pd

# A closing price can still be corrected for a while after the bell.
SETTLING = timedelta(minutes=30)


@dataclass(frozen=True)
class Currency:
    code: str
    symbol: str
    decimals: int

    def to_minor(self, amount: Decimal) -> int:
        """An amount as a whole number of the smallest unit: won, or cents."""
        return int(amount.scaleb(self.decimals).quantize(Decimal(1), ROUND_HALF_UP))

    def to_major(self, minor: int) -> Decimal:
        return Decimal(minor).scaleb(-self.decimals)

    def text(self, minor: int) -> str:
        sign = "-" if minor < 0 else ""
        return f"{sign}{self.symbol}{self.to_major(abs(minor)):,.{self.decimals}f}"


KRW = Currency("KRW", "₩", 0)
USD = Currency("USD", "$", 2)
CURRENCIES = {c.code: c for c in (KRW, USD)}


@dataclass(frozen=True)
class Market:
    key: str
    name: str
    currency: Currency
    zone: ZoneInfo
    calendar: str
    # What the simulated broker charges, as a share of the value traded.
    commission: Decimal
    sell_tax: Decimal

    def _calendar(self, now: datetime) -> exchange_calendars.ExchangeCalendar:
        return _load_calendar(self.calendar, now.year)

    def is_open(self, now: datetime) -> bool:
        return self._calendar(now).is_open_on_minute(pd.Timestamp(now).floor("min"), ignore_breaks=True)

    def next_change(self, now: datetime) -> datetime:
        """When it next opens, or closes if it is open."""
        calendar, minute = self._calendar(now), pd.Timestamp(now).floor("min")
        change = calendar.next_close(minute) if self.is_open(now) else calendar.next_open(minute)
        return change.to_pydatetime()

    def opens_at(self, day: date) -> datetime:
        midnight = datetime(day.year, day.month, day.day, tzinfo=UTC)
        return self._calendar(midnight).session_open(pd.Timestamp(day)).to_pydatetime()

    def closes_at(self, day: date) -> datetime:
        midnight = datetime(day.year, day.month, day.day, tzinfo=UTC)
        return self._calendar(midnight).session_close(pd.Timestamp(day)).to_pydatetime()

    def last_finished(self, now: datetime) -> date:
        """The latest trading day whose closing price is settled."""
        closes = self._calendar(now).closes
        count = closes.searchsorted(pd.Timestamp(now - SETTLING), side="right")
        return closes.index[count - 1].date()

    def last_begun(self, now: datetime) -> date:
        """The latest trading day that has opened."""
        opens = self._calendar(now).opens
        return opens.index[opens.searchsorted(pd.Timestamp(now), side="right") - 1].date()

    def days_after(self, day: date, count: int) -> list[date]:
        """The next trading days after a day."""
        sessions = self._calendar(datetime(day.year, day.month, day.day, tzinfo=UTC)).sessions
        start = sessions.searchsorted(pd.Timestamp(day), side="right")
        return [s.date() for s in sessions[start : start + count]]

    def days_between(self, first: date, last: date) -> list[date]:
        sessions = self._calendar(datetime(last.year, last.month, last.day, tzinfo=UTC)).sessions
        return [s.date() for s in sessions[sessions.slice_indexer(pd.Timestamp(first), pd.Timestamp(last))]]

    def local_day(self, moment: datetime) -> date:
        return moment.astimezone(self.zone).date()


@lru_cache(maxsize=8)
def _load_calendar(name: str, year: int) -> exchange_calendars.ExchangeCalendar:
    # Keyed by year, so that a server left running does not run out of trading days.
    return exchange_calendars.get_calendar(name, start="2005-01-01", end=f"{year + 1}-12-31")


KRX = Market(
    key="KRX",
    name="Korea",
    currency=KRW,
    zone=ZoneInfo("Asia/Seoul"),
    calendar="XKRX",
    commission=Decimal("0.00015"),
    # Securities transaction tax plus the special tax for rural development, 2026.
    sell_tax=Decimal("0.0020"),
)
US = Market(
    key="US",
    name="United States",
    currency=USD,
    zone=ZoneInfo("America/New_York"),
    calendar="XNYS",
    commission=Decimal("0.0010"),
    sell_tax=Decimal(0),
)
MARKETS = {m.key: m for m in (KRX, US)}
