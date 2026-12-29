"""Tests the forecast model on the past of every stock in the catalogue.

Prints the tables under "What was tested" in the README. The first run fetches ten years
of prices into the data folder, which takes about a minute.

    python tools/evaluate.py
"""

from __future__ import annotations

import asyncio
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from statistics import mean, median
from typing import Any

import httpx2

from ctb_stock.catalog import CATALOG
from ctb_stock.config import Settings
from ctb_stock.db import Database
from ctb_stock.feed import Bar, NaverFeed
from ctb_stock.forecast import HORIZONS, TooShort, forecast
from ctb_stock.market_data import MarketData
from ctb_stock.markets import MARKETS


async def fetch() -> dict[str, list[Bar]]:
    folder = Settings().data_dir
    folder.mkdir(parents=True, exist_ok=True)
    db = Database(folder / "ctb-stock.sqlite3")
    async with httpx2.AsyncClient(timeout=10) as client:
        market = MarketData(db, NaverFeed(client), CATALOG)
        return {x.symbol: await market.bars(x.symbol) for x in (*CATALOG.indexes, *CATALOG.stocks)}


def test(job: tuple[str, list[Bar], list[Bar]]) -> dict[str, Any] | None:
    market, bars, abroad = job
    try:
        return forecast(bars, abroad, MARKETS[market])
    except TooShort:
        return None


def main() -> None:
    bars = asyncio.run(fetch())
    abroad = {"KRX": CATALOG.benchmarks["US"], "US": CATALOG.benchmarks["KRX"]}
    jobs = [(x.market, bars[x.symbol], bars[abroad[x.market]]) for x in CATALOG.stocks]
    with ProcessPoolExecutor() as pool:
        results = [(job[0], result) for job, result in zip(jobs, pool.map(test, jobs), strict=True) if result]

    print("How many stocks it was better and worse for is at 99% confidence.\n")
    print("| Market | Days | Stocks | Price error | Direction right | Usual direction | Range held | Range error |")
    print("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for market in MARKETS:
        for horizon in HORIZONS:
            records = [r["horizons"][str(horizon)]["record"] for m, r in results if m == market]
            print(f"| {market} | {horizon} |", *_cells([record for record in records if record]))
    print()
    for market in MARKETS:
        runs = [r["simulation"] for m, r in results if m == market and r["simulation"]]
        ahead = sum(run["traded"][-1] > run["kept"][-1] for run in runs)
        traded, kept = (median(run[key][-1] for run in runs) for key in ("traded", "kept"))
        trades = mean(run["trades_a_year"] for run in runs)
        print(
            f"{market}: trading beat holding for {ahead} of {len(runs)} stocks. For the median stock, 1 became"
            f" {traded:.2f} by trading {trades:.0f} times a year and {kept:.2f} by holding."
        )


def _cells(records: list[Any]) -> list[str]:
    def average(part: str, key: str) -> float:
        return mean(record[part][key] for record in records)

    def verdicts(part: str) -> str:
        count = Counter(record[part]["verdict"] for record in records)
        return f"({count['better']} better, {count['worse']} worse)"

    price = mean(record["price"]["error"] / record["price"]["unchanged"] - 1 for record in records)
    price = round(price, 3) + 0.0  # rather than -0.0%
    return [
        f"{len(records)} |",
        f"{price:+.1%} {verdicts('price')} |",
        f"{average('direction', 'right'):.1%} {verdicts('direction')} |",
        f"{average('direction', 'usual'):.1%} |",
        f"{average('range', 'held'):.1%} |",
        f"{-average('range', 'gain'):+.1%} {verdicts('range')} |",
    ]


if __name__ == "__main__":
    main()
