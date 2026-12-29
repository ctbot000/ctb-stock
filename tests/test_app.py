import asyncio
from datetime import date

import pytest
from fastapi.testclient import TestClient

from ctb_stock import app as web
from ctb_stock.app import create_app
from ctb_stock.config import Settings
from ctb_stock.feed import FeedError

from .conftest import CATALOG, HANA, ONE, StubFeed, flat, quote_of

PASSWORD = "a long enough one"


@pytest.fixture
def feed() -> StubFeed:
    feed = StubFeed()
    feed.prices = {
        HANA.code: quote_of(HANA, 10_000, 9_800),
        ONE.code: quote_of(ONE, "25.50", trading=False),
        "KOSPI": quote_of(CATALOG.indexes[0], "3000.12"),
    }
    closes = {HANA.code: 9_800.0, ONE.code: 25.5, "KOSPI": 3000.0, ".INX": 7000.0}
    feed.history = {code: flat(date(2026, 11, 1), 58, close) for code, close in closes.items()}
    return feed


@pytest.fixture
def make(tmp_path, feed, clock):
    """Makes a client of a service of its own. Settings can be changed."""
    clients = []

    def make(**changes):
        settings = Settings(_env_file=None, data_dir=tmp_path / str(len(clients)), **changes)
        client = TestClient(create_app(settings, feed, CATALOG, clock, background=False))
        client.__enter__()
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture
def client(make):
    return make()


def sign_up(client, name="tester"):
    response = client.post("/api/users", json={"username": name, "password": PASSWORD})
    assert response.status_code == 201, response.text
    return response


def another(client) -> TestClient:
    """A second browser on the same service, which runs in a thread of its own."""
    second = TestClient(client.app)
    second.portal = client.portal
    return second


def buy(client, symbol=HANA.symbol, quantity=1, **more):
    return client.post("/api/orders", json={"symbol": symbol, "side": "buy", "quantity": quantity, **more})


def test_the_markets(client):
    korea, america = client.get("/api/markets").json()
    assert (korea["open"], korea["changes_at"]) == (True, "2026-12-29T06:30:00Z")
    assert (america["open"], america["changes_at"]) == (False, "2026-12-29T14:30:00Z")
    assert korea["indexes"][0]["quote"]["price"] == 3000.12
    assert america["indexes"][0]["quote"] is None  # the feed has no price for it


def test_stocks(client):
    first, second = client.get("/api/stocks").json()
    assert (first["symbol"], first["currency"], first["quote"]["change"]) == ("111110", "KRW", 200)
    assert first["quote"]["change_ratio"] == pytest.approx(200 / 9800)
    assert (second["quote"]["price"], second["quote"]["trading"]) == (25.5, False)
    assert client.get("/api/stocks", params={"symbols": "ONE"}).json() == [second]
    assert client.get("/api/stocks", params={"symbols": ",".join(["ONE"] * 61)}).status_code == 422
    assert client.get("/api/stocks/one").json() == second


def test_what_there_is_not(client):
    assert client.get("/api/stocks/NONE").status_code == 404
    assert client.get("/api/stocks/NONE").json()["detail"] == "There is no stock with the symbol NONE."
    assert client.get("/api/elsewhere").status_code == 404
    assert client.get(f"/api/stocks/{HANA.symbol}/forecast").status_code == 422


def test_the_feed_being_down_is_explained(client, feed):
    feed.down = True
    response = client.get("/api/stocks")
    assert response.status_code == 503
    assert "cannot be fetched right now" in response.json()["detail"]


def test_signing_up_signs_in(client):
    assert client.get("/api/session").json() == {"user": None, "sign_up": True, "demo": False}
    response = sign_up(client, "  Kim   Tester ")
    assert response.json() == {"username": "Kim Tester"}
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Secure" not in cookie
    assert client.get("/api/session").json()["user"] == {"username": "Kim Tester"}
    assert [stock["symbol"] for stock in client.get("/api/watchlist").json()] == CATALOG.featured


def test_a_cookie_can_be_kept_to_https(make):
    assert "Secure" in sign_up(make(secure_cookies=True)).headers["set-cookie"]


@pytest.mark.parametrize("name", ["tester", "TESTER", " tester ", "ｔｅｓｔｅｒ"])
def test_names_that_look_alike_are_one(client, name):
    sign_up(client)
    response = another(client).post("/api/users", json={"username": name, "password": PASSWORD})
    assert (response.status_code, response.json()["detail"]) == (422, "That name is taken.")
    assert another(client).post("/api/session", json={"username": name, "password": PASSWORD}).status_code == 200


@pytest.mark.parametrize(
    ("name", "password", "reason"),
    [
        ("", PASSWORD, "1 to 30"),
        ("   ", PASSWORD, "1 to 30"),
        ("x" * 31, PASSWORD, "1 to 30"),
        ("a\u200bb", PASSWORD, "invisible"),
        ("fine", "short", "8 to 200"),
        ("fine", "x" * 201, "8 to 200"),
    ],
)
def test_names_and_passwords_have_limits(client, name, password, reason):
    response = client.post("/api/users", json={"username": name, "password": password})
    assert response.status_code == 422
    assert reason in response.json()["detail"]


def test_a_wrong_name_and_a_wrong_password_look_the_same(client):
    sign_up(client)
    wrong = [
        another(client).post("/api/session", json={"username": name, "password": "not the right one"})
        for name in ("tester", "nobody")
    ]
    assert [response.status_code for response in wrong] == [401, 401]
    assert wrong[0].json() == wrong[1].json()
    assert "set-cookie" not in wrong[0].headers


def test_signing_out_ends_the_session_for_good(client):
    sign_up(client)
    token = client.cookies["ctb_stock_session"]
    assert client.delete("/api/session").status_code == 204
    client.cookies.set("ctb_stock_session", token)
    assert client.get("/api/account").status_code == 401


def test_a_session_ends_after_a_month(client, clock):
    sign_up(client)
    clock.move(days=30)
    assert client.get("/api/account").status_code == 200
    clock.move(seconds=1)
    assert client.get("/api/account").status_code == 401


def test_tokens_and_passwords_are_not_stored(client):
    sign_up(client)
    db = client.app.state.service.db
    # The database belongs to the thread that the service runs in.
    rows = client.portal.call(lambda: [*db.all("SELECT * FROM users"), *db.all("SELECT * FROM sessions")])
    stored = str([tuple(row) for row in rows])
    assert "tester" in stored
    assert PASSWORD not in stored and client.cookies["ctb_stock_session"] not in stored


def test_new_accounts_can_be_turned_off(make):
    client = make(sign_up=False)
    assert client.get("/api/session").json()["sign_up"] is False
    assert client.post("/api/users", json={"username": "a", "password": PASSWORD}).status_code == 403


def test_guessing_is_slowed_down(client):
    tries = [client.post("/api/session", json={"username": "x", "password": "wrong"}).status_code for _ in range(11)]
    assert tries == [401] * 10 + [429]


@pytest.mark.parametrize(
    ("site", "status"), [("cross-site", 403), ("same-site", 403), ("same-origin", 201), ("none", 201)]
)
def test_other_sites_cannot_trade(client, site, status):
    sign_up(client)
    order = {"symbol": HANA.symbol, "side": "buy", "quantity": 1}
    assert client.post("/api/orders", json=order, headers={"Sec-Fetch-Site": site}).status_code == status


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/account"), ("GET", "/api/account/history"), ("POST", "/api/account/restart"),
        ("GET", "/api/orders"), ("POST", "/api/orders"), ("DELETE", "/api/orders/1"),
        ("GET", "/api/watchlist"), ("PUT", "/api/watchlist/ONE"), ("DELETE", "/api/watchlist/ONE"),
        ("GET", "/api/holdings/ONE"),
    ],
)  # fmt: skip
def test_an_account_is_for_who_is_signed_in(client, method, path):
    body = {"symbol": "ONE", "side": "buy", "quantity": 1} if (method, path) == ("POST", "/api/orders") else None
    assert client.request(method, path, json=body).status_code == 401


def test_trading(client):
    sign_up(client)
    bought = buy(client, quantity=10).json()
    assert (bought["status"], bought["fill_price"]) == ("filled", 10_000)
    assert (bought["fees"], bought["amount"]) == (15, -100_015)
    sold = client.post("/api/orders", json={"symbol": HANA.symbol, "side": "sell", "quantity": 4}).json()
    assert (sold["status"], sold["fees"], sold["profit"]) == ("filled", 86, 39_914 - 40_006)
    assert [order["id"] for order in client.get("/api/orders").json()] == [sold["id"], bought["id"]]

    korea, america = client.get("/api/account").json()["books"]
    assert korea["worth"] == korea["cash"] + 60_000 == korea["started"] + korea["gain"]
    assert korea["gain"] == korea["change_today"] == -101
    [position] = korea["positions"]
    assert (position["quantity"], position["average_cost"], position["value"]) == (6, 10_001.5, 60_000)
    assert america["worth"] == america["started"] == 10_000
    holding = client.get(f"/api/holdings/{HANA.symbol}").json()
    assert (holding["quantity"], holding["sellable"], holding["watched"]) == (6, 6, True)


def test_an_order_is_filled_at_the_price_of_its_moment_not_the_one_last_shown(client, feed, clock):
    sign_up(client)
    assert client.get("/api/stocks/111110").json()["quote"]["price"] == 10_000
    clock.move(seconds=1)
    feed.prices[HANA.code] = quote_of(HANA, 10_050, 9_800)
    assert client.get("/api/stocks/111110").json()["quote"]["price"] == 10_000  # fresh enough to look at
    assert buy(client).json()["fill_price"] == 10_050


def test_what_is_wrong_with_an_order_is_explained(client):
    sign_up(client)
    assert buy(client, quantity=10**6).json()["detail"].startswith("This comes to ₩10,001,500,000 with fees")
    assert buy(client, quantity=0).status_code == 422
    assert buy(client, quantity=1, kind="limit", price="0.5").json()["detail"] == "The price has to be in whole won."
    assert buy(client, kind="limit", price="1e40").json()["detail"] == "A price can be ₩1,000,000,000 at most."
    assert buy(client, symbol="KOSPI").json()["detail"] == "Korea is an index, which cannot be traded."
    assert buy(client, symbol="NONE").status_code == 404
    for nonsense in ({"quantity": 1.5}, {"quantity": None}, {"side": "steal"}, {"kind": "limit", "price": "NaN"}):
        assert buy(client, **nonsense).status_code == 422
    assert client.get("/api/orders").json() == []


def test_an_order_after_hours_waits_for_the_opening(client, feed, clock):
    sign_up(client)
    order = buy(client, ONE.symbol, 2).json()
    assert order["status"] == "open"
    service = client.app.state.service
    client.portal.call(service.fill_open_orders)
    assert client.get("/api/orders").json()[0]["status"] == "open"
    clock.to("2026-12-29T23:30")
    feed.prices[ONE.code] = quote_of(ONE, "25.50")  # still the last close
    client.portal.call(service.fill_open_orders)
    assert client.get("/api/orders").json()[0]["status"] == "open"
    clock.move(seconds=5)
    feed.prices[ONE.code] = quote_of(ONE, "26.00", traded_at=clock())
    client.portal.call(service.fill_open_orders)
    filled = client.get("/api/orders").json()[0]
    assert (filled["status"], filled["fill_price"]) == ("filled", 26)


def test_nothing_is_filled_in_the_evening_whatever_the_feed_says(client, clock):
    sign_up(client)
    assert buy(client).json()["status"] == "filled"
    clock.to("2026-12-29T18:00")
    assert buy(client).json()["status"] == "open"


def test_orders_are_cancelled_by_who_placed_them(client):
    sign_up(client)
    order = buy(client, kind="limit", price=9_000).json()
    assert client.get(f"/api/holdings/{HANA.symbol}").json()["spendable"] == 10_000_000 - 9_001
    stranger = another(client)
    sign_up(stranger, "stranger")
    assert stranger.delete(f"/api/orders/{order['id']}").status_code == 422
    assert stranger.get("/api/orders").json() == []
    assert client.delete(f"/api/orders/{order['id']}").status_code == 204
    assert client.get("/api/orders").json()[0]["status"] == "cancelled"
    assert client.delete(f"/api/orders/{order['id']}").json()["detail"] == "That order is not open any more."
    assert client.delete(f"/api/orders/{10**30}").status_code == 422


def test_the_watchlist(client):
    sign_up(client)
    assert client.put("/api/watchlist/222220").status_code == 204
    assert client.put("/api/watchlist/222220").status_code == 204
    assert client.delete("/api/watchlist/ONE").status_code == 204
    assert [stock["symbol"] for stock in client.get("/api/watchlist").json()] == ["111110", "222220"]
    assert client.put("/api/watchlist/NONE").status_code == 404


def test_worth_over_time(client, clock):
    sign_up(client)
    buy(client, quantity=10)
    assert client.get("/api/account/history").json() == {"KRW": [], "USD": [{"day": "2026-12-28", "worth": 10_000}]}
    clock.to("2026-12-30T09:30")
    first, *rest = client.get("/api/account/history").json()["KRW"]
    assert (first["day"], rest) == ("2026-12-29", [])


def test_starting_over(client):
    sign_up(client)
    buy(client, quantity=10)
    assert client.post("/api/account/restart").status_code == 204
    assert client.get("/api/orders").json() == []
    assert client.get("/api/account").json()["books"][0]["cash"] == 10_000_000


def test_starting_over_while_orders_are_being_filled(client, clock, monkeypatch):
    sign_up(client)
    other = another(client)
    sign_up(other, "other")
    clock.to("2026-12-29T08:00")
    buy(client)
    waiting = buy(other).json()["id"]
    clock.to("2026-12-29T09:00")
    service = client.app.state.service
    quotes = service.market.quotes

    async def restarted_meanwhile(symbols):
        service.broker.open_account(1)
        return await quotes(symbols)

    monkeypatch.setattr(service.market, "quotes", restarted_meanwhile)
    client.portal.call(service.fill_open_orders)
    assert client.portal.call(service.broker.order, waiting)["status"] == "filled"


def test_one_stock_without_a_forecast_does_not_keep_the_others_from_theirs(client, monkeypatch):
    service, asked = client.app.state.service, []

    async def fail(symbol):
        asked.append(symbol)
        raise FeedError("down")

    monkeypatch.setattr(service.forecaster, "get", fail)
    client.portal.call(service.forecast_followed_stocks)
    assert asked == CATALOG.featured


def test_answers_about_an_account_are_not_kept_by_the_browser(client):
    assert client.get("/api/session").headers["cache-control"] == "no-store"


@pytest.fixture
def pages(tmp_path, monkeypatch):
    folder = tmp_path / "static"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text("the interface")
    (folder / "icon.svg").write_text("an icon")
    (tmp_path / "secret.txt").write_text("a secret")
    monkeypatch.setattr(web, "STATIC", folder)


def test_pages(pages, client):
    for path in ("/", "/stocks/ONE", "/portfolio"):
        response = client.get(path)
        assert (response.text, response.headers["cache-control"]) == ("the interface", "no-cache")
        assert "script-src 'self'" in response.headers["content-security-policy"]
    assert client.get("/icon.svg").text == "an icon"
    assert client.get("/api/nothing").status_code == 404
    # FastAPI's documentation takes its scripts from elsewhere, and has nothing to protect.
    assert "content-security-policy" not in client.get("/docs").headers


@pytest.mark.parametrize(
    "path", ["/../secret.txt", "/..%2fsecret.txt", "/%2e%2e/secret.txt", "/assets/..%2f..%2fsecret.txt"]
)
def test_only_the_interface_s_files_are_served(pages, client, path):
    assert "secret" not in client.get(path).text


def test_made_up_prices_are_said_to_be(tmp_path, clock):
    settings = Settings(_env_file=None, data_dir=tmp_path, feed="demo")
    with TestClient(create_app(settings, now=clock, background=False)) as client:
        assert client.get("/api/session").json()["demo"] is True
        assert {market["open"] for market in client.get("/api/markets").json()} == {True}
        sign_up(client)
        assert buy(client, "LARK", 3).json()["status"] == "filled"
        forecast = client.get("/api/stocks/000001/forecast").json()
        assert [horizon["days"] for horizon in forecast["horizons"]] == [1, 5, 20]
        assert client.get("/api/stocks").json()[0]["forecast"]["day"] == "2026-12-29"
    # Apart from real ones, so that the two are never mixed up.
    assert [file.name for file in tmp_path.glob("*.sqlite3")] == ["demo.sqlite3"]


def test_the_work_behind_the_pages_goes_on_after_a_failure(monkeypatch):
    done = []

    async def work():
        done.append(len(done))
        if len(done) < 3:
            raise RuntimeError("once in a while")
        raise asyncio.CancelledError

    async def at_once(_):
        return None

    monkeypatch.setattr(asyncio, "sleep", at_once)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(web._repeat(work, web.ORDERS_EVERY))
    assert done == [0, 1, 2]
