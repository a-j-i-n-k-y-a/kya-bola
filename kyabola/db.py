"""SQLite tables, and a made-up family to start with."""
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS people (id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('child','parent')),
  phone TEXT UNIQUE, language TEXT NOT NULL DEFAULT 'Marathi');
CREATE TABLE IF NOT EXISTS contacts (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, trade TEXT, phone TEXT,
  trusted INTEGER NOT NULL DEFAULT 0, last_price INTEGER);
CREATE TABLE IF NOT EXISTS errands (id INTEGER PRIMARY KEY, type TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'draft',
  problem TEXT, person TEXT, contact TEXT, destination TEXT, day TEXT, time TEXT, target INTEGER, price_limit INTEGER,
  asked_by INTEGER REFERENCES people(id), offer_price INTEGER, offer_day TEXT, offer_time TEXT, tries INTEGER NOT NULL DEFAULT 0,
  price_approved INTEGER NOT NULL DEFAULT 0, missed INTEGER NOT NULL DEFAULT 0, read_back INTEGER NOT NULL DEFAULT 0,
  tell_by TEXT, told_by TEXT, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, from_id INTEGER REFERENCES people(id), to_role TEXT NOT NULL,
  text TEXT NOT NULL, heard_in TEXT, heard INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS calls (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, person_id INTEGER REFERENCES people(id),
  contact_id INTEGER REFERENCES contacts(id), errand_id INTEGER REFERENCES errands(id), due TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'waiting', tries INTEGER NOT NULL DEFAULT 0, picked_up INTEGER NOT NULL DEFAULT 0,
  placed TEXT, call_id TEXT, token TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS news (id INTEGER PRIMARY KEY, child_id INTEGER NOT NULL REFERENCES people(id), text TEXT NOT NULL,
  created TEXT NOT NULL, heard_in TEXT, told INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS talks (call_id TEXT PRIMARY KEY, started TEXT NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL, kind TEXT NOT NULL,
  errand_id INTEGER, ended INTEGER NOT NULL DEFAULT 0, tries INTEGER NOT NULL DEFAULT 0, lines TEXT);
CREATE TABLE IF NOT EXISTS unconfirmed (person_id INTEGER PRIMARY KEY REFERENCES people(id), name TEXT NOT NULL, trade TEXT, phone TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS changes (id INTEGER PRIMARY KEY, at TEXT NOT NULL, call_id TEXT, who TEXT, action TEXT NOT NULL, detail TEXT);
"""
# Columns added after the first version, so an existing database keeps its data.
ADDED = {"errands": {"outcome": "TEXT", "note": "TEXT", "vendor_ok": "INTEGER NOT NULL DEFAULT 0", "last_price": "INTEGER"},
         "calls": {"again": "INTEGER NOT NULL DEFAULT 0"}}


def path():
    return os.environ.get("KYABOLA_DB") or str(Path(__file__).parent.parent / "data" / "kyabola.db")


@contextmanager
def connect():
    """One request, one transaction: everything saves, or nothing does."""
    Path(path()).parent.mkdir(exist_ok=True)
    con = sqlite3.connect(path(), timeout=10, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("BEGIN IMMEDIATE")
    try:
        yield con
        con.execute("COMMIT")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    finally:
        con.close()


def setup():
    Path(path()).parent.mkdir(exist_ok=True)
    con = sqlite3.connect(path())
    old = [r[1] for r in con.execute("PRAGMA table_info(calls)")]
    if old and "contact_id" not in old:  # The first version could only ring family.
        con.execute("ALTER TABLE calls RENAME TO calls_v1")
    con.executescript(SCHEMA)
    if old and "contact_id" not in old:
        con.execute(f"INSERT INTO calls ({', '.join(old)}) SELECT {', '.join(old)} FROM calls_v1")
        con.execute("DROP TABLE calls_v1")
    for table, columns in ADDED.items():
        have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
        for name, kind in columns.items():
            if name not in have:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
    if not con.execute("SELECT 1 FROM people").fetchone():
        con.executemany("INSERT INTO people (name, role, language) VALUES (?,?,?)",
                        [("Rohan", "child", "Marathi"), ("Baba", "parent", "Marathi"), ("Aai", "parent", "Marathi")])
        con.executemany("INSERT INTO contacts (name, trade, trusted) VALUES (?,?,1)",
                        [("Ramesh", "electrician"), ("Dr. Kulkarni", "doctor")])
    con.commit()
    con.close()
