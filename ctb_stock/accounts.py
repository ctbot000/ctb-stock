"""Who is who: usernames, passwords and signed-in browsers."""

from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
import unicodedata
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from .db import Database

SIGNED_IN_FOR = timedelta(days=30)
SHORTEST_PASSWORD, LONGEST_PASSWORD = 8, 200
LONGEST_NAME = 30


class AccountError(Exception):
    """Something wrong with a name or a password, in words for whoever typed it."""


class Accounts:
    def __init__(self, db: Database, now: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._db = db
        self._now = now
        self._hasher = PasswordHasher()
        # Checked when there is no such user, so that both answers take as long.
        self._nobody = self._hasher.hash(secrets.token_urlsafe())

    def hash_password(self, password: str) -> str:
        """Slow on purpose: run it off the event loop."""
        password = unicodedata.normalize("NFC", password)
        if not SHORTEST_PASSWORD <= len(password) <= LONGEST_PASSWORD:
            raise AccountError(f"A password has {SHORTEST_PASSWORD} to {LONGEST_PASSWORD} characters.")
        return self._hasher.hash(password)

    def verify_password(self, user: sqlite3.Row | None, password: str) -> bool:
        """Slow on purpose: run it off the event loop."""
        try:
            self._hasher.verify(user["password_hash"] if user else self._nobody, unicodedata.normalize("NFC", password))
        except VerifyMismatchError:
            return False
        return user is not None

    def add(self, username: str, password_hash: str) -> sqlite3.Row:
        name = check_username(username)
        now = self._now().isoformat()
        try:
            self._db.run(
                "INSERT INTO users (username, username_key, password_hash, created_at, opened_at)"
                " VALUES (?, ?, ?, ?, ?)",
                name, username_key(name), password_hash, now, now,
            )  # fmt: skip
        except sqlite3.IntegrityError as error:
            raise AccountError("That name is taken.") from error
        user = self.find(name)
        assert user
        return user

    def find(self, username: str) -> sqlite3.Row | None:
        return self._db.one("SELECT * FROM users WHERE username_key = ?", username_key(username))

    def sign_in(self, user_id: int) -> str:
        """A token for the browser to keep. Only its hash is stored here."""
        token, now = secrets.token_urlsafe(32), self._now()
        self._db.run("DELETE FROM sessions WHERE expires_at < ?", now.isoformat())
        self._db.run(
            "INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
            _digest(token), user_id, (now + SIGNED_IN_FOR).isoformat(),
        )  # fmt: skip
        return token

    def signed_in(self, token: str) -> sqlite3.Row | None:
        return self._db.one(
            "SELECT u.* FROM users u JOIN sessions s ON s.user_id = u.id WHERE s.token_hash = ? AND s.expires_at >= ?",
            _digest(token), self._now().isoformat(),
        )  # fmt: skip

    def sign_out(self, token: str) -> None:
        self._db.run("DELETE FROM sessions WHERE token_hash = ?", _digest(token))


def check_username(username: str) -> str:
    name = " ".join(unicodedata.normalize("NFC", username).split())
    if not 1 <= len(name) <= LONGEST_NAME:
        raise AccountError(f"A name has 1 to {LONGEST_NAME} characters.")
    if any(unicodedata.category(c).startswith("C") for c in name):
        raise AccountError("A name cannot have invisible characters in it.")
    return name


def username_key(username: str) -> str:
    """The same for names that look the same but for case or width."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", username)).strip().casefold()


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
