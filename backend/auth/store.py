"""SQLite-backed users and expiring server-side sessions."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import stat
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


@dataclass(frozen=True)
class AuthUser:
    id: str
    email: str
    created_at_utc: str


@dataclass(frozen=True)
class AuthAccount:
    user: AuthUser
    password_hash: str


@dataclass(frozen=True)
class AuthSession:
    user: AuthUser
    csrf_token_hash: str
    expires_at: int


class DuplicateAccountError(Exception):
    """Raised when an account already exists for a normalized email address."""


class AuthStore:
    """Persistent account/session store; raw session tokens are never written to disk."""

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path
        if database_path.is_symlink() or database_path.parent.is_symlink():
            raise OSError("Authentication database path must not be a symlink.")
        database_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if stat.S_IMODE(database_path.parent.stat().st_mode) & 0o077:
            raise PermissionError("Authentication database directory must be accessible only to its owner.")
        if not database_path.exists():
            descriptor = os.open(database_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.close(descriptor)
        else:
            os.chmod(database_path, 0o600)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=5.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _connection(self) -> Generator[sqlite3.Connection, None, None]:
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    csrf_token_hash TEXT NOT NULL,
                    expires_at INTEGER NOT NULL,
                    created_at_utc TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS sessions_user_id_idx ON sessions(user_id);
                CREATE INDEX IF NOT EXISTS sessions_expires_at_idx ON sessions(expires_at);
                CREATE TABLE IF NOT EXISTS auth_rate_limits (
                    bucket_hash TEXT PRIMARY KEY,
                    window_started_at INTEGER NOT NULL,
                    request_count INTEGER NOT NULL
                );
                """
            )

    @staticmethod
    def _user_from_row(row: sqlite3.Row) -> AuthUser:
        return AuthUser(
            id=str(row["id"]),
            email=str(row["email"]),
            created_at_utc=str(row["created_at_utc"]),
        )

    def create_user(self, email: str, password_hash: str) -> AuthUser:
        user = AuthUser(
            id=uuid.uuid4().hex,
            email=email,
            created_at_utc=datetime.now(UTC).isoformat(),
        )
        try:
            with self._connection() as connection:
                connection.execute(
                    "INSERT INTO users (id, email, password_hash, created_at_utc) VALUES (?, ?, ?, ?)",
                    (user.id, user.email, password_hash, user.created_at_utc),
                )
        except sqlite3.IntegrityError as exc:
            raise DuplicateAccountError from exc
        return user

    def get_account(self, email: str) -> AuthAccount | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT id, email, password_hash, created_at_utc FROM users WHERE email = ? COLLATE NOCASE",
                (email,),
            ).fetchone()
        if row is None:
            return None
        return AuthAccount(
            user=self._user_from_row(row),
            password_hash=str(row["password_hash"]),
        )

    def create_session(
        self,
        *,
        token_hash: str,
        user_id: str,
        csrf_token_hash: str,
        expires_at: int,
    ) -> None:
        now = datetime.now(UTC).isoformat()
        with self._connection() as connection:
            connection.execute(
                "DELETE FROM sessions WHERE expires_at <= ?",
                (int(datetime.now(UTC).timestamp()),),
            )
            connection.execute(
                """
                INSERT INTO sessions (token_hash, user_id, csrf_token_hash, expires_at, created_at_utc)
                VALUES (?, ?, ?, ?, ?)
                """,
                (token_hash, user_id, csrf_token_hash, expires_at, now),
            )

    def get_session(self, token_hash: str, *, now: int) -> AuthSession | None:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT users.id, users.email, users.created_at_utc,
                       sessions.csrf_token_hash, sessions.expires_at
                FROM sessions
                JOIN users ON users.id = sessions.user_id
                WHERE sessions.token_hash = ? AND sessions.expires_at > ?
                """,
                (token_hash, now),
            ).fetchone()
        if row is None:
            return None
        return AuthSession(
            user=self._user_from_row(row),
            csrf_token_hash=str(row["csrf_token_hash"]),
            expires_at=int(row["expires_at"]),
        )

    def delete_session(self, token_hash: str) -> None:
        with self._connection() as connection:
            connection.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))

    def consume_auth_attempt(
        self,
        client_key: str,
        *,
        now: int,
        max_requests: int,
        window_seconds: int,
    ) -> bool:
        """Atomically count authentication attempts across app workers."""
        bucket_hash = hashlib.sha256(client_key.encode("utf-8")).hexdigest()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "DELETE FROM auth_rate_limits WHERE window_started_at + ? <= ?",
                (window_seconds, now),
            )
            row = connection.execute(
                "SELECT window_started_at, request_count FROM auth_rate_limits WHERE bucket_hash = ?",
                (bucket_hash,),
            ).fetchone()
            if row is None or int(row["window_started_at"]) + window_seconds <= now:
                connection.execute(
                    """
                    INSERT OR REPLACE INTO auth_rate_limits (bucket_hash, window_started_at, request_count)
                    VALUES (?, ?, 1)
                    """,
                    (bucket_hash, now),
                )
                return True
            if int(row["request_count"]) >= max_requests:
                return False
            connection.execute(
                "UPDATE auth_rate_limits SET request_count = request_count + 1 WHERE bucket_hash = ?",
                (bucket_hash,),
            )
            return True

