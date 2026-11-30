"""SQLite helpers. Autocommit connections; use `tx(db)` for atomic multi-step changes."""
import os
import sqlite3
from contextlib import contextmanager

from flask import g

import config


def connect():
    os.makedirs(os.path.dirname(config.DB_PATH), exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=30, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    conn = connect()
    with open(os.path.join(os.path.dirname(__file__), "schema.sql"), encoding="utf-8") as f:
        conn.executescript(f.read())
    conn.close()


@contextmanager
def tx(db):
    """BEGIN IMMEDIATE ... COMMIT, rolling back on any exception."""
    db.execute("BEGIN IMMEDIATE")
    try:
        yield db
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise


def rows(db, sql, args=()):
    return [dict(r) for r in db.execute(sql, args).fetchall()]


def row(db, sql, args=()):
    r = db.execute(sql, args).fetchone()
    return dict(r) if r else None
