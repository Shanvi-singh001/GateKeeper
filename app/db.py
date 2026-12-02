import sqlite3
from pathlib import Path
from datetime import datetime, timezone

DB_PATH = Path(__file__).resolve().parent.parent / "gatekeeper.db"

def connect():
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con

def init_db():
    with connect() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS requests (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          vendor TEXT NOT NULL, asset_id TEXT NOT NULL, reason TEXT NOT NULL,
          start_at TEXT NOT NULL, end_at TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'pending',
          created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS approvals (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          request_id INTEGER NOT NULL REFERENCES requests(id),
          supervisor TEXT NOT NULL, decision TEXT NOT NULL,
          decided_at TEXT NOT NULL,
          UNIQUE(request_id, supervisor)
        );
        CREATE TABLE IF NOT EXISTS grants (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          request_id INTEGER NOT NULL UNIQUE REFERENCES requests(id),
          vendor TEXT NOT NULL, asset_id TEXT NOT NULL,
          start_at TEXT NOT NULL, end_at TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'scheduled',
          revoked_at TEXT, revoked_by TEXT
        );
        CREATE TABLE IF NOT EXISTS audit (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          actor TEXT NOT NULL, action TEXT NOT NULL,
          entity_type TEXT NOT NULL, entity_id INTEGER,
          detail TEXT NOT NULL, occurred_at TEXT NOT NULL
        );
        """)
