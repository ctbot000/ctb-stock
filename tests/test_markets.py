from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from ctb_stock.markets import KRW, KRX, US, USD


def seoul(text: str) -> datetime:
    return datetime.fromisoformat(f"{text}+09:00").astimezone(UTC)


@pytest.mark.parametrize(
    ("moment", "is_open"),
    [
        ("2026-12-29T08:59:59", False),
        ("2026-12-29T09:00", True),
        ("2026-12-29T15:29", True),
        ("2026-12-29T15:30", False),
        ("2026-12-29T18:00", False),  # evening trading is left out
        ("2026-12-26T10:00", False),  # a Saturday
        ("2026-12-31T10:00", False),  # Seoul's year ends a day early
    ],
)
def test_seoul_opens_and_closes(moment, is_open):
    assert KRX.is_open(seoul(moment)) is is_open


def test_new_york_opens_an_hour_earlier_in_seoul_in_summer():
    assert US.next_change(seoul("2026-07-01T12:00")) == seoul("2026-07-01T22:30")
    assert US.next_change(seoul("2026-12-29T12:00")) == seoul("2026-12-29T23:30")
    assert US.next_change(seoul("2026-12-29T23:45")) == seoul("2026-12-30T06:00")


def test_a_day_is_finished_once_its_close_has_settled():
    assert KRX.last_finished(seoul("2026-12-29T15:59")) == date(2026, 12, 28)
    assert KRX.last_finished(seoul("2026-12-29T16:00")) == date(2026, 12, 29)
    assert KRX.last_finished(seoul("2026-12-27T12:00")) == date(2026, 12, 24)


def test_a_day_has_begun_once_it_opens():
    assert KRX.last_begun(seoul("2026-12-29T08:59")) == date(2026, 12, 28)
    assert KRX.last_begun(seoul("2026-12-29T09:00")) == date(2026, 12, 29)


def test_trading_days_skip_holidays_and_cross_years():
    assert KRX.days_after(date(2026, 12, 29), 3) == [date(2026, 12, 30), date(2027, 1, 4), date(2027, 1, 5)]
    assert US.days_after(date(2026, 12, 30), 2) == [date(2026, 12, 31), date(2027, 1, 4)]
    assert KRX.days_between(date(2026, 12, 24), date(2026, 12, 28)) == [date(2026, 12, 24), date(2026, 12, 28)]
    assert KRX.days_between(date(2026, 12, 29), date(2026, 12, 28)) == []


def test_the_first_day_of_the_year_opens_late():
    assert KRX.opens_at(date(2027, 1, 4)) == seoul("2027-01-04T10:00")


def test_a_day_is_the_exchange_s_own():
    late = datetime(2026, 12, 29, 20, 0, tzinfo=UTC)
    assert (KRX.local_day(late), US.local_day(late)) == (date(2026, 12, 30), date(2026, 12, 29))


def test_money_is_counted_in_its_smallest_unit():
    assert (KRW.to_minor(Decimal("1234.5")), USD.to_minor(Decimal("12.345"))) == (1235, 1235)
    assert (KRW.text(-1234567), USD.text(1234567)) == ("-₩1,234,567", "$12,345.67")
