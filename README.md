# CTB Stock

A web service to run yourself: stock price forecasts that show how often they were right, and trading with virtual money at real prices. It covers stocks and ETFs of Korea and the United States.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/stock-dark.png">
  <img alt="A stock's page: its price chart, the forecast fanning out from the latest close, and a form to trade" src="docs/stock-light.png">
</picture>

**No order here is real.** No brokerage is connected. Forecasts are often wrong, and none of this is investment advice.

## Run it

With Docker:

```bash
git clone https://github.com/ctbot000/ctb-stock.git
cd ctb-stock
docker build -t ctb-stock .
docker run -p 127.0.0.1:8000:8000 -v ctb-stock:/data ctb-stock
```

Or with Python 3.12 or later and Node.js 22.12 or later:

```bash
git clone https://github.com/ctbot000/ctb-stock.git
cd ctb-stock
npm --prefix web ci
npm --prefix web run build
python3 -m venv .venv
.venv/bin/pip install .
.venv/bin/ctb-stock
```

Then open <http://localhost:8000>. Prices and forecasts need no account. Trading does, and asks only for a name and a password.

To look around without a network, or when the markets are closed, set `CTB_STOCK_FEED=demo` (in Docker, with `-e CTB_STOCK_FEED=demo`). It has made-up companies that trade at all hours, like the ones in the pictures.

## What it does

- **Forecasts** where a stock may close in a day, a week and a month: a likely range, the middle of it and the chance of a rise.
- **Says how far to trust them.** Each stock's page shows how the same method did on about eight years of its past, next to what takes no skill, and what trading on it would have come to. Forecasts issued while the service runs are kept as they stood and scored once the day is over.
- **Trades with virtual money**: market, limit and stop orders, with fees and taxes.
- **Keeps track**: a watchlist, positions, profits, past orders and what the account was worth each day.

Rises are red and falls are blue, as on Korean screens, and always carry a sign. Amber is for forecasts only.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/portfolio-dark.png">
  <img alt="The portfolio: what the Korean and the US account are worth, a chart of each, and the shares they hold" src="docs/portfolio-light.png">
</picture>

## Settings

Environment variables, or lines in a file called `.env` in the folder it is started from.

| Variable | Default | |
| --- | --- | --- |
| `CTB_STOCK_HOST` | `127.0.0.1` | The address to listen on. `0.0.0.0` in the Docker image. |
| `CTB_STOCK_PORT` | `8000` | |
| `CTB_STOCK_DATA_DIR` | `data` | Where the database is kept. `/data` in the Docker image. |
| `CTB_STOCK_FEED` | `naver` | `demo` for made-up prices. |
| `CTB_STOCK_STARTING_KRW` | `10000000` | Virtual money for a new account. |
| `CTB_STOCK_STARTING_USD` | `10000` | |
| `CTB_STOCK_SIGN_UP` | `true` | `false` to take no new accounts. |
| `CTB_STOCK_SECURE_COOKIES` | `false` | `true` when served over HTTPS. |
| `CTB_STOCK_LOG_LEVEL` | `INFO` | Or `DEBUG`, `WARNING`, `ERROR`. |

## How the forecasts are made

Two things about tomorrow's price can be told in advance, and the model is made of those:

- **How far it may move.** Volatility comes in spells. A regression on the stock's volatility over the last day, week, month and half a year (a [HAR model](https://doi.org/10.1093/jjfinec/nbp001)) says how wide the range should be, and the errors of past forecasts say how often such a range holds.
- **Which way it will open.** New York's session is over before Seoul opens, and the other way round. A Bayesian ridge regression learns how much of a move abroad carries over to this stock, and shrinks that towards nothing where the past does not support it.

It does not assume that a stock that rose will go on rising. Half of the days' closes are expected above the middle, and half below.

### What was tested

Ten years of prices, up to 28 December 2026, for the 54 stocks in [the catalogue](ctb_stock/catalog.py). Each day was forecast from the days before it only. `python tools/evaluate.py` repeats this with the latest prices.

| Market | Days | Stocks | Price error | Direction right | Usual direction | Range held | Range error |
| --- | --- | --- | --- | --- | --- | --- | --- |
| KRX | 1 | 45 | -1.6% (30 better, 0 worse) | 56.9% (34 better, 0 worse) | 51.1% | 79.2% | -5.1% (44 better, 0 worse) |
| KRX | 5 | 45 | -0.3% (4 better, 0 worse) | 52.7% (0 better, 0 worse) | 51.5% | 79.2% | -2.8% (25 better, 0 worse) |
| KRX | 20 | 45 | +0.0% (0 better, 0 worse) | 51.0% (0 better, 1 worse) | 53.2% | 79.0% | -2.0% (3 better, 0 worse) |
| US | 1 | 9 | -0.5% (2 better, 0 worse) | 54.4% (0 better, 0 worse) | 53.4% | 80.1% | -4.2% (9 better, 0 worse) |
| US | 5 | 9 | -0.1% (0 better, 0 worse) | 52.9% (0 better, 4 worse) | 57.2% | 78.3% | -1.1% (0 better, 0 worse) |
| US | 20 | 9 | +0.0% (0 better, 0 worse) | 51.3% (0 better, 8 worse) | 62.4% | 73.3% | +3.9% (0 better, 0 worse) |

- *Price error* is next to saying that the price will not change, so less than zero is better.
- *Direction right* is next to always calling the stock's more usual direction.
- *Range held* has a goal of 80%. *Range error* is the pinball loss next to a range that never widens or narrows.
- In brackets: for how many stocks the difference is more than luck, at 99% confidence, and large enough to matter.

What that comes to:

- **The range for the next day is worth something**: better than a fixed one for 53 of the 54 stocks. A month ahead it is hardly better, and for US stocks it held only 73% of the time.
- **So is the next day's direction in Korea**, right 57% of the time. For US stocks it is no better than always calling the usual direction.
- **Beyond a day the direction cannot be told** any better than by always calling the usual one.
- **None of it makes money.** By the time a market opens, the news from abroad is in the price. Buying and selling on every forecast at the opening, after fees and taxes, turned 1 into 0.19 for the median Korean stock, and holding it turned 1 into 2.13. In the US it was 0.42 against 4.67. Trading did better than holding for 1 stock of the 54.

Holding looks better here than it was for anyone choosing at the time, because the catalogue is made of companies that are large today. Stocks also move together, so 45 of them are far fewer than 45 separate tests.

These were tried on 36 of the stocks and left out, because they made forecasts of the price worse than saying that it will not change:

| Instead | 1 day | 5 days | 20 days |
| --- | --- | --- | --- |
| The stock's average return so far | +0.04% | +0.03% | +0.32% |
| Ridge regression on 11 indicators, such as trend, momentum and volume | +0.09% | +0.12% | +0.50% |
| The same with indicators of the index | +0.14% | +0.12% | +0.46% |
| Gradient boosting on the same | +0.59% | +1.66% | +3.16% |

## How trading is simulated

- A new account gets ₩10,000,000 for Korea and $10,000 for the US. The two are kept apart and nothing is exchanged.
- Orders are for whole shares, without credit or short selling.
- They are filled during regular hours only (09:00–15:30 in Seoul, 09:30–16:00 in New York), in full, at the latest price, once the stock has been traded that day. **A real order would pay the spread, and a large one would move the price.**
- Waiting orders are looked at every 5 seconds, until they are filled or cancelled. Those placed while a market is closed wait for it to open.
- Korea: 0.015% commission, and 0.20% tax when selling (the rate of 2026, here charged on ETFs too, which are exempt). US: 0.10% commission.
- Dividends are not paid.
- When a stock is split or merged, shares are converted, a fraction is rounded up, and waiting orders for it are cancelled.

Closing prices and forecasts are those of the regular session. What is traded in Korea in the evening, until 20:00, is left out.

## Where prices come from

The live feed is the JSON behind the pages of Naver Pay Securities. It needs no key, but it is **not a published API**: it can change or go away without notice, and it gives no right to show its prices to the public. Prices are fetched when someone looks or an order is waiting, kept, and shared by all users.

Everything that knows about it is in [`feed.py`](ctb_stock/feed.py). Another provider takes a class with the four methods of `Feed`.

Trading days come from [exchange_calendars](https://github.com/gerrymanoim/exchange_calendars). It learns of newly declared holidays and changed hours only when it is updated.

## Before others can use it

- Use a feed that allows it. See above.
- Put it behind a proxy with HTTPS and set `CTB_STOCK_SECURE_COOKIES=true`.
- If the proxy is not on the same machine, or the service is in Docker, set `FORWARDED_ALLOW_IPS` to the address the proxy connects from. Otherwise the limits on signing in count all visitors as one.
- Set `CTB_STOCK_SIGN_UP=false` once everyone has an account.
- Run one process. The limits and the latest prices are kept in its memory.
- There is no way to reset a password, since nobody is asked for an email address.

## Development

The service is Python with FastAPI, scikit-learn and SQLite. The pages are React and TypeScript, drawn with [Lightweight Charts™](https://www.tradingview.com/lightweight-charts/) by TradingView. The API is described at <http://localhost:8000/docs>.

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
pytest
ruff check
ruff format

cd web
npm ci
npm run types     # after changing the API
npm test
npm run build
npm run test:e2e  # in the installed Chrome, on made-up prices
npm run dev       # pages that reload as they change, with the service running beside it
```

| | |
| --- | --- |
| [`feed.py`](ctb_stock/feed.py), [`demo.py`](ctb_stock/demo.py) | Real and made-up prices |
| [`market_data.py`](ctb_stock/market_data.py) | Keeps prices, and notices splits |
| [`markets.py`](ctb_stock/markets.py) | Hours, currencies and fees |
| [`forecast.py`](ctb_stock/forecast.py) | The model, and its tests on the past |
| [`forecaster.py`](ctb_stock/forecaster.py) | Issues forecasts, keeps them and scores them |
| [`broker.py`](ctb_stock/broker.py) | Orders, positions and money |
| [`app.py`](ctb_stock/app.py) | The API |
| [`web/`](web/src) | The pages |

## Licence

[MIT](LICENSE). The font, [Atkinson Hyperlegible Next](https://github.com/googlefonts/atkinson-hyperlegible-next), is under the SIL Open Font License.
