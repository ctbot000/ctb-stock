"""The web service: the API, the pages, and the work that goes on behind them."""

from __future__ import annotations

import asyncio
import logging
import pathlib
import sqlite3
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any

import httpx2
from fastapi import APIRouter, Cookie, Depends, FastAPI, HTTPException, Path, Query, Request, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from limits import RateLimitItemPerMinute
from limits.storage import MemoryStorage
from limits.strategies import MovingWindowRateLimiter
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import demo, schemas
from .accounts import SIGNED_IN_FOR, AccountError, Accounts
from .broker import Broker, OrderError
from .catalog import CATALOG, Catalog
from .config import Settings
from .db import Database
from .demo import DemoFeed
from .feed import Feed, FeedError, Listing, NaverFeed, Quote
from .forecaster import Forecaster, NoForecast
from .market_data import MarketData, UnknownStock
from .markets import MARKETS

log = logging.getLogger(__name__)

STATIC = pathlib.Path(__file__).parent / "static"
COOKIE = "ctb_stock_session"
# How often open orders are looked at while a market is open.
ORDERS_EVERY = timedelta(seconds=5)
# How often to see whether there is a newer day to forecast from.
UPKEEP_EVERY = timedelta(minutes=5)
MOST_SYMBOLS = 60


class Service:
    """Everything the requests share."""

    def __init__(
        self, settings: Settings, db: Database, feed: Feed, catalog: Catalog, now: Callable[[], datetime]
    ) -> None:
        self.settings = settings
        self.db = db
        self.now = now
        self.market = MarketData(db, feed, catalog, now)
        self.broker = Broker(db, {"KRW": settings.starting_krw, "USD": settings.starting_usd}, now)
        self.market.on_restated = self.broker.restate
        self.accounts = Accounts(db, now)
        self.forecaster = Forecaster(db, self.market, now)
        self.limiter = MovingWindowRateLimiter(MemoryStorage())

    async def fill_open_orders(self) -> None:
        orders = [order for order in self.broker.open_orders() if self.market.is_open(MARKETS[order["market"]])]
        if not orders:
            return
        quotes = await self.market.quotes({order["symbol"] for order in orders})
        for order in orders:
            if quote := quotes.get(order["symbol"]):
                # The order can be gone by now, with everything else of an account started over.
                with suppress(OrderError):
                    await self.fill(order["id"], quote)

    async def fill(self, order_id: int, quote: Quote) -> None:
        """Fills an order if it can be: in regular hours, at a price for shares as they are held here."""
        market = MARKETS[self.broker.order(order_id)["market"]]
        if quote.trading and self.market.is_open(market) and await self.market.is_consistent(quote):
            self.broker.fill(order_id, quote)

    async def forecast_followed_stocks(self) -> None:
        """Keeps forecasts ready for the stocks people look at, and on record from before each day."""
        rows = self.db.all("SELECT symbol FROM watched UNION SELECT symbol FROM positions")
        for symbol in dict.fromkeys([*self.market.catalog.featured, *(row["symbol"] for row in rows)]):
            try:
                await self.forecaster.get(symbol)
            except (NoForecast, UnknownStock) as error:
                log.debug("No forecast for %s: %s", symbol, error)
            except FeedError as error:
                log.warning("The forecast for %s has to wait: %s", symbol, error)


async def _repeat(work: Callable[[], Awaitable[None]], every: timedelta) -> None:
    while True:
        try:
            await work()
        except FeedError as error:
            log.warning("%s has to wait: %s", work.__name__, error)
        except Exception:
            log.exception("%s failed", work.__name__)
        await asyncio.sleep(every.total_seconds())


def create_app(
    settings: Settings | None = None,
    feed: Feed | None = None,
    catalog: Catalog | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    background: bool = True,
) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # For no one else on the machine to look into.
        settings.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Made-up prices are kept apart from real ones.
        db = Database(settings.data_dir / ("demo.sqlite3" if settings.feed == "demo" else "ctb-stock.sqlite3"))
        async with httpx2.AsyncClient(timeout=10) as client:
            source = (feed, catalog) if feed and catalog else _source(settings, client, now)
            service = app.state.service = Service(settings, db, *source, now)
            tasks = []
            if background:
                tasks = [
                    asyncio.create_task(_repeat(service.fill_open_orders, ORDERS_EVERY)),
                    asyncio.create_task(_repeat(service.forecast_followed_stocks, UPKEEP_EVERY)),
                ]
            yield
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        db.close()

    app = FastAPI(
        title="CTB Stock",
        description="Stock price forecasts with their track record, and trading with virtual money.",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.add_middleware(Guard)
    app.include_router(api)
    for error, status in ERRORS.items():
        app.add_exception_handler(error, _explain(status))
    if STATIC.is_dir():
        app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")
        app.add_api_route("/{path:path}", _page, include_in_schema=False)
    return app


def _source(settings: Settings, client: httpx2.AsyncClient, now: Callable[[], datetime]) -> tuple[Feed, Catalog]:
    if settings.feed == "demo":
        return DemoFeed(now), demo.CATALOG
    return NaverFeed(client), CATALOG


# Errors

ERRORS: dict[type[Exception], int] = {
    UnknownStock: 404,
    NoForecast: 422,
    OrderError: 422,
    AccountError: 422,
    FeedError: 503,
}


def _explain(status: int) -> Callable[[Request, Exception], Awaitable[Response]]:
    async def explain(request: Request, error: Exception) -> Response:
        detail = str(error)
        if isinstance(error, UnknownStock):
            detail = f"There is no stock with the symbol {error}."
        elif isinstance(error, FeedError):
            log.warning("%s: %s", request.url.path, error)
            detail = "Prices cannot be fetched right now. Try again in a minute."
        return JSONResponse({"detail": detail}, status)

    return explain


# Safety

HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:;"
        " font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}
# FastAPI's own pages of documentation load their scripts from elsewhere.
DOCUMENTATION = ("/docs", "/redoc")


class Guard:
    """Keeps other sites from changing anything here, and tells browsers to be careful.

    Not one of FastAPI's simpler kind of middleware: that logs an error whenever a browser
    goes elsewhere before its answer is ready.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # A browser says where a request comes from.
        origin = Headers(scope=scope).get("sec-fetch-site", "none")
        if scope["method"] not in ("GET", "HEAD") and origin not in ("same-origin", "none"):
            refusal = JSONResponse({"detail": "Requests from other sites are refused."}, 403)
            await refusal(scope, receive, send)
            return

        async def send_carefully(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                if not scope["path"].startswith(DOCUMENTATION):
                    headers.update(HEADERS)
                if scope["path"].startswith("/api/"):
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_carefully)


# Async, although they wait for nothing: others are run in another thread, where the
# database refuses to work.
async def _service(request: Request) -> Service:
    return request.app.state.service


Shared = Annotated[Service, Depends(_service)]


async def _user(service: Shared, session: Annotated[str | None, Cookie(alias=COOKIE)] = None) -> sqlite3.Row | None:
    return service.accounts.signed_in(session) if session else None


async def _trader(user: Annotated[sqlite3.Row | None, Depends(_user)]) -> sqlite3.Row:
    if not user:
        raise HTTPException(401, "Sign in first.")
    return user


Visitor = Annotated[sqlite3.Row | None, Depends(_user)]
Trader = Annotated[sqlite3.Row, Depends(_trader)]


def _limit(service: Service, request: Request, what: str, a_minute: int) -> None:
    who = request.client.host if request.client else ""
    if not service.limiter.hit(RateLimitItemPerMinute(a_minute), what, who):
        raise HTTPException(429, "That was too many tries. Wait a minute.")


api = APIRouter(prefix="/api")


# Prices and forecasts


@api.get("/markets")
async def markets(service: Shared) -> list[schemas.MarketOut]:
    """The markets, whether they are open, and their indexes."""
    stocks = await _stocks(service, [index.symbol for index in service.market.catalog.indexes])
    return [
        schemas.MarketOut(
            key=m.key,
            name=m.name,
            currency=m.currency.code,
            timezone=m.zone.key,
            open=service.market.is_open(m),
            changes_at=service.market.next_change(m),
            commission=float(m.commission),
            sell_tax=float(m.sell_tax),
            indexes=[stock for stock in stocks if stock.market == m.key],
        )
        for m in MARKETS.values()
    ]


@api.get("/search")
async def search(service: Shared, q: Annotated[str, Query(max_length=60)]) -> list[schemas.Match]:
    """Stocks by name or symbol."""
    return [
        schemas.Match(symbol=x.symbol, name=x.name, market=x.market, exchange=x.exchange)
        for x in await service.market.search(q)
    ]


@api.get("/stocks")
async def stocks(
    service: Shared,
    symbols: Annotated[str | None, Query(max_length=600, description="Separated by commas. A few if left out.")] = None,
) -> list[schemas.StockOut]:
    """Prices of several stocks, each with its next forecast if there is one."""
    wanted = [s for s in symbols.split(",") if s] if symbols else service.market.catalog.featured
    if len(wanted) > MOST_SYMBOLS:
        raise HTTPException(422, f"Ask for no more than {MOST_SYMBOLS} stocks at a time.")
    return await _stocks(service, wanted)


@api.get("/stocks/{symbol}")
async def stock(service: Shared, symbol: str) -> schemas.StockOut:
    return (await _stocks(service, [symbol]))[0]


@api.get("/stocks/{symbol}/bars")
async def bars(service: Shared, symbol: str) -> list[schemas.BarOut]:
    """Ten years of finished trading days, oldest first, adjusted for splits."""
    return [
        schemas.BarOut(day=b.day, open=b.open, high=b.high, low=b.low, close=b.close, volume=b.volume)
        for b in await service.market.bars(symbol)
    ]


@api.get("/stocks/{symbol}/forecast")
async def forecast(service: Shared, symbol: str) -> schemas.ForecastOut:
    """Where the stock may close in a day, a week and a month, and how well such forecasts did."""
    return schemas.ForecastOut.model_validate(await service.forecaster.get(symbol))


async def _stocks(service: Service, symbols: list[str]) -> list[schemas.StockOut]:
    listings = [await service.market.listing(symbol) for symbol in symbols]
    quotes = await service.market.quotes([listing.symbol for listing in listings])
    since = service.now().date() - timedelta(days=45)
    return [_stock(service, listing, quotes.get(listing.symbol), since) for listing in listings]


def _stock(service: Service, listing: Listing, quote: Quote | None, since: date) -> schemas.StockOut:
    brief = service.forecaster.brief(listing.symbol)
    return schemas.StockOut(
        symbol=listing.symbol,
        name=listing.name,
        market=listing.market,
        exchange=listing.exchange,
        currency=MARKETS[listing.market].currency.code,
        kind=listing.kind,
        quote=_quote(quote) if quote else None,
        closes=[bar.close for bar in service.market.stored_bars(listing.symbol, since)],
        forecast=schemas.BriefForecast(**brief) if brief else None,
    )


def _quote(quote: Quote) -> schemas.QuoteOut:
    change = quote.price - quote.previous
    return schemas.QuoteOut(
        price=float(quote.price),
        previous=float(quote.previous),
        change=float(change),
        change_ratio=float(change / quote.previous) if quote.previous else 0,
        open=float(quote.open),
        high=float(quote.high),
        low=float(quote.low),
        volume=quote.volume,
        traded_at=quote.traded_at,
        trading=quote.trading,
    )


# Accounts


@api.get("/session")
async def session(service: Shared, user: Visitor) -> schemas.SessionOut:
    """Who is signed in."""
    return schemas.SessionOut(
        user=schemas.UserOut(username=user["username"]) if user else None,
        sign_up=service.settings.sign_up,
        demo=service.settings.feed == "demo",
    )


@api.post("/users", status_code=201)
async def sign_up(service: Shared, request: Request, response: Response, who: schemas.Credentials) -> schemas.UserOut:
    """Makes an account, with virtual money in it, and signs in."""
    if not service.settings.sign_up:
        raise HTTPException(403, "New accounts are not being made here.")
    _limit(service, request, "sign up", 10)
    password_hash = await asyncio.to_thread(service.accounts.hash_password, who.password)
    user = service.accounts.add(who.username, password_hash)
    service.broker.open_account(user["id"])
    for symbol in service.market.catalog.featured:
        _watch(service, user["id"], symbol)
    _sign_in(service, response, user["id"])
    return schemas.UserOut(username=user["username"])


@api.post("/session")
async def sign_in(service: Shared, request: Request, response: Response, who: schemas.Credentials) -> schemas.UserOut:
    _limit(service, request, "sign in", 10)
    user = service.accounts.find(who.username)
    if not await asyncio.to_thread(service.accounts.verify_password, user, who.password) or not user:
        raise HTTPException(401, "The name or the password is wrong.")
    _sign_in(service, response, user["id"])
    return schemas.UserOut(username=user["username"])


@api.delete("/session", status_code=204)
async def sign_out(
    service: Shared, response: Response, session: Annotated[str | None, Cookie(alias=COOKIE)] = None
) -> None:
    if session:
        service.accounts.sign_out(session)
    response.delete_cookie(COOKIE)


def _sign_in(service: Service, response: Response, user_id: int) -> None:
    response.set_cookie(
        COOKIE,
        service.accounts.sign_in(user_id),
        max_age=int(SIGNED_IN_FOR.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=service.settings.secure_cookies,
    )


# The watchlist


@api.get("/watchlist")
async def watchlist(service: Shared, user: Trader) -> list[schemas.StockOut]:
    rows = service.db.all("SELECT symbol FROM watched WHERE user_id = ? ORDER BY added_at, rowid", user["id"])
    return await _stocks(service, [row["symbol"] for row in rows])


@api.put("/watchlist/{symbol}", status_code=204)
async def watch(service: Shared, user: Trader, symbol: str) -> None:
    listing = await service.market.listing(symbol)
    count = service.db.one("SELECT count(*) AS n FROM watched WHERE user_id = ?", user["id"])
    if count and count["n"] >= MOST_SYMBOLS:
        raise HTTPException(422, f"A watchlist holds up to {MOST_SYMBOLS} stocks.")
    _watch(service, user["id"], listing.symbol)


@api.delete("/watchlist/{symbol}", status_code=204)
async def unwatch(service: Shared, user: Trader, symbol: str) -> None:
    service.db.run("DELETE FROM watched WHERE user_id = ? AND symbol = ?", user["id"], symbol)


def _watch(service: Service, user_id: int, symbol: str) -> None:
    service.db.run(
        "INSERT OR IGNORE INTO watched (user_id, symbol, added_at) VALUES (?, ?, ?)",
        user_id, symbol, service.now().isoformat(),
    )  # fmt: skip


# Trading


@api.post("/orders", status_code=201)
async def place_order(service: Shared, user: Trader, order: schemas.OrderIn) -> schemas.OrderOut:
    """Places an order. It is filled at once if the market is open and the price is right."""
    listing = await service.market.listing(order.symbol)
    # Never at a price from before the order.
    quotes = await service.market.quotes([listing.symbol], fetched_after=service.now())
    if not (quote := quotes.get(listing.symbol)):
        raise HTTPException(422, f"{listing.name} has no price to trade at.")
    order_id = service.broker.place(user["id"], listing, order.side, order.kind, order.quantity, order.price, quote)
    await service.fill(order_id, quote)
    # Its past prices are needed to follow what the account is worth.
    with suppress(FeedError):
        await service.market.bars(listing.symbol)
    return _order(service.broker.order(order_id))


@api.get("/orders")
async def orders(service: Shared, user: Trader) -> list[schemas.OrderOut]:
    """The latest orders first."""
    return [_order(row) for row in service.broker.orders(user["id"])]


@api.delete("/orders/{order_id}", status_code=204)
async def cancel_order(service: Shared, user: Trader, order_id: Annotated[int, Path(ge=1, lt=2**63)]) -> None:
    service.broker.cancel(user["id"], order_id)


@api.get("/holdings/{symbol}")
async def holding(service: Shared, user: Trader, symbol: str) -> schemas.Holding:
    listing = await service.market.listing(symbol)
    currency, held = MARKETS[listing.market].currency, service.broker.position(user["id"], listing.symbol)
    return schemas.Holding(
        quantity=held["quantity"] if held else 0,
        sellable=service.broker.sellable(user["id"], listing.symbol),
        average_cost=float(currency.to_major(held["cost"])) / held["quantity"] if held else None,
        spendable=float(currency.to_major(service.broker.spendable(user["id"], currency))),
        watched=bool(
            service.db.one("SELECT 1 FROM watched WHERE user_id = ? AND symbol = ?", user["id"], listing.symbol)
        ),
    )


@api.get("/account")
async def account(service: Shared, user: Trader) -> schemas.AccountOut:
    """What the account has, at the latest prices."""
    held = service.broker.positions(user["id"])
    quotes = await service.market.quotes([row["symbol"] for row in held])
    books = []
    for m in MARKETS.values():
        currency = m.currency
        positions = [_position(service, row, quotes.get(row["symbol"])) for row in held if row["market"] == m.key]
        started, cash = (
            float(currency.to_major(amount))
            for amount in (service.broker.started_with(user["id"], currency), service.broker.cash(user["id"], currency))
        )
        worth = cash + sum(p.value for p in positions)
        # What it was worth when the trading day before the latest one closed.
        history = service.broker.history(user["id"], m, m.last_begun(service.now()) - timedelta(days=1))
        before = float(currency.to_major(history[-1][1])) if history else started
        books.append(
            schemas.BooksOut(
                currency=currency.code,
                market=m.name,
                started=started,
                cash=cash,
                spendable=float(currency.to_major(service.broker.spendable(user["id"], currency))),
                worth=worth,
                gain=worth - started,
                gain_ratio=worth / started - 1 if started else 0,
                change_today=worth - before,
                positions=positions,
            )
        )
    return schemas.AccountOut(username=user["username"], opened_at=user["opened_at"], books=books)


@api.get("/account/history")
async def account_history(service: Shared, user: Trader) -> dict[str, list[schemas.WorthPoint]]:
    """What the account was worth at each close, by currency."""
    history = {}
    for m in MARKETS.values():
        points = service.broker.history(user["id"], m, m.last_finished(service.now()))
        history[m.currency.code] = [
            schemas.WorthPoint(day=day, worth=float(m.currency.to_major(worth))) for day, worth in points
        ]
    return history


@api.post("/account/restart", status_code=204)
async def restart_account(service: Shared, user: Trader) -> None:
    """Starts over: everything is sold off and forgotten, and the starting money is back."""
    service.broker.open_account(user["id"])


def _position(service: Service, row: sqlite3.Row, quote: Quote | None) -> schemas.PositionOut:
    currency, quantity = MARKETS[row["market"]].currency, row["quantity"]
    cost = float(currency.to_major(row["cost"]))
    last = service.market.last_bar(row["symbol"])
    price = float(quote.price) if quote else last.close if last else cost / quantity
    value = price * quantity
    return schemas.PositionOut(
        symbol=row["symbol"],
        name=row["name"],
        quantity=quantity,
        average_cost=cost / quantity,
        price=price,
        value=value,
        gain=value - cost,
        gain_ratio=value / cost - 1 if cost else 0,
        change_ratio=_quote(quote).change_ratio if quote else 0,
    )


def _order(row: sqlite3.Row) -> schemas.OrderOut:
    currency = MARKETS[row["market"]].currency

    def money(amount: int | None) -> float | None:
        return None if amount is None else float(currency.to_major(amount))

    fields: dict[str, Any] = {key: value for key, value in dict(row).items() if key in schemas.OrderOut.model_fields}
    return schemas.OrderOut(
        **fields
        | {
            "currency": currency.code,
            "price": float(Decimal(row["price"])) if row["price"] else None,
            "fill_price": float(Decimal(row["fill_price"])) if row["fill_price"] else None,
            "fees": money(row["fees"]),
            "amount": money(row["amount"]),
            "profit": money(row["profit"]),
        }
    )


@api.get("/{path:path}", include_in_schema=False)
async def nothing_here(path: str) -> None:
    raise HTTPException(404, "There is nothing here.")


# Pages


async def _page(path: str) -> FileResponse:
    """A file of the web interface, or the interface itself, which shows the page asked for."""
    file = (STATIC / path).resolve()
    if path and file.is_file() and file.is_relative_to(STATIC.resolve()):
        return FileResponse(file)
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})
