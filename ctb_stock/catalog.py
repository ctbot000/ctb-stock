"""Stocks and indexes the service knows from the start.

The feed only finds Korean companies by their Korean names, so the larger ones are listed
here to be found in English as well. Everything else is looked up in the feed when asked for.
"""

from __future__ import annotations

from dataclasses import dataclass

from .feed import Listing


@dataclass(frozen=True)
class Catalog:
    indexes: list[Listing]
    stocks: list[Listing]
    # On the front page, and the watchlist an account starts with.
    featured: list[str]
    # The index each market is measured against.
    benchmarks: dict[str, str]


_INDEXES = [
    Listing("KOSPI", "KOSPI", "KOSPI", "KRX", "KOSPI", "index"),
    Listing("KOSDAQ", "KOSDAQ", "KOSDAQ", "KRX", "KOSDAQ", "index"),
    Listing("SPX", ".INX", "S&P 500", "US", "NYSE", "index"),
    Listing("IXIC", ".IXIC", "Nasdaq Composite", "US", "NASDAQ", "index"),
]

_KOSPI = {
    "005930": "Samsung Electronics",
    "000660": "SK hynix",
    "373220": "LG Energy Solution",
    "207940": "Samsung Biologics",
    "005380": "Hyundai Motor",
    "000270": "Kia",
    "068270": "Celltrion",
    "105560": "KB Financial Group",
    "055550": "Shinhan Financial Group",
    "035420": "NAVER",
    "035720": "Kakao",
    "005490": "POSCO Holdings",
    "051910": "LG Chem",
    "006400": "Samsung SDI",
    "028260": "Samsung C&T",
    "012330": "Hyundai Mobis",
    "032830": "Samsung Life Insurance",
    "009150": "Samsung Electro-Mechanics",
    "018260": "Samsung SDS",
    "066570": "LG Electronics",
    "003550": "LG Corp",
    "034730": "SK Inc",
    "017670": "SK Telecom",
    "030200": "KT",
    "015760": "Korea Electric Power (KEPCO)",
    "012450": "Hanwha Aerospace",
    "329180": "HD Hyundai Heavy Industries",
    "034020": "Doosan Enerbility",
    "259960": "KRAFTON",
    "352820": "HYBE",
    "003670": "POSCO Future M",
    "011200": "HMM",
    "086790": "Hana Financial Group",
    "316140": "Woori Financial Group",
    "323410": "KakaoBank",
    "033780": "KT&G",
    "003490": "Korean Air",
    "090430": "Amorepacific",
    "010130": "Korea Zinc",
    "096770": "SK Innovation",
}
_KOSDAQ = {
    "247540": "EcoPro BM",
    "086520": "EcoPro",
    "196170": "Alteogen",
    "041510": "SM Entertainment",
    "035900": "JYP Entertainment",
}
_AMERICAN = [
    Listing("AAPL", "AAPL.O", "Apple", "US", "NASDAQ"),
    Listing("MSFT", "MSFT.O", "Microsoft", "US", "NASDAQ"),
    Listing("NVDA", "NVDA.O", "NVIDIA", "US", "NASDAQ"),
    Listing("GOOGL", "GOOGL.O", "Alphabet", "US", "NASDAQ"),
    Listing("AMZN", "AMZN.O", "Amazon", "US", "NASDAQ"),
    Listing("META", "META.O", "Meta Platforms", "US", "NASDAQ"),
    Listing("TSLA", "TSLA.O", "Tesla", "US", "NASDAQ"),
    Listing("SPY", "SPY", "SPDR S&P 500 ETF", "US", "AMEX"),
    Listing("QQQ", "QQQ.O", "Invesco QQQ Trust", "US", "NASDAQ"),
]

CATALOG = Catalog(
    indexes=_INDEXES,
    stocks=[
        *(Listing(code, code, name, "KRX", "KOSPI") for code, name in _KOSPI.items()),
        *(Listing(code, code, name, "KRX", "KOSDAQ") for code, name in _KOSDAQ.items()),
        *_AMERICAN,
    ],
    featured=["005930", "000660", "005380", "035420", "AAPL", "NVDA", "MSFT", "TSLA"],
    benchmarks={"KRX": "KOSPI", "US": "SPX"},
)
