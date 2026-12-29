"""Storage: one SQLite file, used from the event loop's thread only.

Nothing awaits inside a transaction, so each one runs alone within a process, and
BEGIN IMMEDIATE keeps two processes on the same file apart.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
  symbol   TEXT PRIMARY KEY,
  code     TEXT NOT NULL,          -- what the feed calls it
  name     TEXT NOT NULL,
  market   TEXT NOT NULL,
  exchange TEXT NOT NULL,
  kind     TEXT NOT NULL           -- stock or index
) STRICT;

-- Finished trading days only, adjusted for splits as the feed gives them.
CREATE TABLE IF NOT EXISTS bars (
  symbol TEXT NOT NULL,
  day    TEXT NOT NULL,
  open   REAL NOT NULL,
  high   REAL NOT NULL,
  low    REAL NOT NULL,
  close  REAL NOT NULL,
  volume REAL NOT NULL,
  PRIMARY KEY (symbol, day)
) STRICT, WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS bar_fetches (
  symbol     TEXT PRIMARY KEY,
  fetched_at TEXT NOT NULL
) STRICT;

-- A share held before that moment is worth `factor` shares after it.
CREATE TABLE IF NOT EXISTS splits (
  symbol     TEXT NOT NULL,
  noticed_at TEXT NOT NULL,
  factor     REAL NOT NULL,
  PRIMARY KEY (symbol, noticed_at)
) STRICT;

-- Forecasts as they were issued. Never rewritten, so that they can be scored later.
CREATE TABLE IF NOT EXISTS forecasts (
  symbol    TEXT NOT NULL,
  as_of     TEXT NOT NULL,         -- the last trading day it goes by
  through   TEXT NOT NULL,         -- and the last one abroad
  version   INTEGER NOT NULL,
  issued_at TEXT NOT NULL,
  body      TEXT NOT NULL,
  PRIMARY KEY (symbol, as_of, through, version)
) STRICT;

-- What trading on each stock's forecasts would have come to. Much larger than a forecast,
-- and never looked back at, so only the latest is kept.
CREATE TABLE IF NOT EXISTS simulations (
  symbol TEXT PRIMARY KEY,
  body   TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS users (
  id            INTEGER PRIMARY KEY,
  username      TEXT NOT NULL,
  username_key  TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  created_at    TEXT NOT NULL,
  opened_at     TEXT NOT NULL      -- when trading started, or was last started over
) STRICT;

CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id    INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
  expires_at TEXT NOT NULL
) STRICT;

CREATE TABLE IF NOT EXISTS watched (
  user_id  INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
  symbol   TEXT NOT NULL REFERENCES listings,
  added_at TEXT NOT NULL,
  PRIMARY KEY (user_id, symbol)
) STRICT;

-- Money is in whole won or cents, everywhere.
CREATE TABLE IF NOT EXISTS cash (
  user_id  INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
  currency TEXT NOT NULL,
  started  INTEGER NOT NULL,
  amount   INTEGER NOT NULL CHECK (amount >= 0),
  PRIMARY KEY (user_id, currency)
) STRICT;

CREATE TABLE IF NOT EXISTS positions (
  user_id  INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
  symbol   TEXT NOT NULL REFERENCES listings,
  quantity INTEGER NOT NULL CHECK (quantity > 0),
  cost     INTEGER NOT NULL,       -- paid for the shares still held, fees included
  PRIMARY KEY (user_id, symbol)
) STRICT;

CREATE TABLE IF NOT EXISTS orders (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id    INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
  symbol     TEXT NOT NULL REFERENCES listings,
  side       TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
  kind       TEXT NOT NULL CHECK (kind IN ('market', 'limit', 'stop')),
  quantity   INTEGER NOT NULL CHECK (quantity > 0),
  price      TEXT,                 -- the limit, or the price that sets off a stop
  reserved   INTEGER NOT NULL,     -- cash held back while a buy order is open
  status     TEXT NOT NULL CHECK (status IN ('open', 'filled', 'cancelled', 'rejected')),
  placed_at  TEXT NOT NULL,
  closed_at  TEXT,
  fill_price TEXT,
  fees       INTEGER,              -- commission and tax
  amount     INTEGER,              -- change in cash, fees included
  profit     INTEGER,              -- of a sale, after all fees
  note       TEXT
) STRICT;

CREATE INDEX IF NOT EXISTS orders_by_user ON orders (user_id, id);
CREATE INDEX IF NOT EXISTS open_orders ON orders (symbol) WHERE status = 'open';
"""


class Database:
    def __init__(self, path: Path | str) -> None:
        self._connection = sqlite3.connect(path, isolation_level=None)
        self._connection.row_factory = sqlite3.Row
        for pragma in ("journal_mode = WAL", "synchronous = NORMAL", "foreign_keys = ON", "busy_timeout = 5000"):
            self._connection.execute(f"PRAGMA {pragma}")
        self._connection.executescript(SCHEMA)

    def close(self) -> None:
        self._connection.close()

    def run(self, sql: str, *values: object) -> sqlite3.Cursor:
        return self._connection.execute(sql, values)

    def run_many(self, sql: str, rows: Iterator[tuple] | list[tuple]) -> None:
        self._connection.executemany(sql, rows)

    def one(self, sql: str, *values: object) -> sqlite3.Row | None:
        return self._connection.execute(sql, values).fetchone()

    def all(self, sql: str, *values: object) -> list[sqlite3.Row]:
        return self._connection.execute(sql, values).fetchall()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        self._connection.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self._connection.execute("ROLLBACK")
            raise
        self._connection.execute("COMMIT")
