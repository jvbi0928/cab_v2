"""Durable repair admission and publication, owned by the execution harness.

SQLite transactions reserve budget BEFORE semantic validation. flock serializes
workspace mutation across processes and is released by the kernel after a crash.
These mechanisms do not substitute for an OS-level agent access boundary.
"""
import contextlib
import json
import os
from pathlib import Path
import sqlite3
import time
import threading
from functools import wraps

from ..contracts.strict_io import canonical, content_hash


class LedgerBudgetExhausted(RuntimeError):
    pass


class RepairLedger:
    def __init__(self, path, identity, limit=3):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.is_symlink() or type(limit) is not int or limit != 3:
            raise ValueError("regular authority ledger and exactly three attempts required")
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS attempts (number INTEGER PRIMARY KEY, request_key TEXT UNIQUE NOT NULL, request_hash TEXT NOT NULL, base TEXT, status TEXT NOT NULL, receipt TEXT, journal TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS permits (stage TEXT PRIMARY KEY, candidate TEXT NOT NULL, value TEXT NOT NULL)")
            db.execute("INSERT OR IGNORE INTO meta VALUES ('identity', ?)", (content_hash(identity),))
            if db.execute("SELECT value FROM meta WHERE key='identity'").fetchone()[0] != content_hash(identity):
                raise ValueError("ledger belongs to another task/treatment/lineage")
        self.limit = limit
        self._mutex = threading.RLock()
        self._depth = 0

    @contextlib.contextmanager
    def connect(self):
        db = sqlite3.connect(str(self.path), timeout=5)
        db.execute("PRAGMA synchronous=FULL")
        try:
            with db:
                yield db
        finally:
            db.close()

    @contextlib.contextmanager
    def writer(self, timeout=5):
        with self._mutex:
            if self._depth:
                yield
                return
            with self._writer_lock(timeout):
                self._depth += 1
                try:
                    yield
                finally:
                    self._depth -= 1

    @contextlib.contextmanager
    def _writer_lock(self, timeout):
        import fcntl
        lock = self.path.with_suffix(".lock")
        if lock.is_symlink():
            raise ValueError("symlink writer lock")
        with lock.open("a+b") as stream:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise RuntimeError("another harness writer owns this lineage")
                    time.sleep(.02)
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)

    def permit(self, stage, candidate, value):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT value FROM meta WHERE key='head'").fetchone()
            if not row or row[0] != candidate:
                raise ValueError("cannot grant permit to stale candidate")
            db.execute("INSERT OR REPLACE INTO permits VALUES (?,?,?)", (stage, candidate, canonical(value).decode()))

    def has_permit(self, stage, candidate, value):
        with self.connect() as db:
            row = db.execute("SELECT value FROM permits WHERE stage=? AND candidate=?", (stage, candidate)).fetchone()
            return bool(row and json.loads(row[0]) == value)

    @property
    def count(self):
        with self.connect() as db:
            return db.execute("SELECT count(*) FROM attempts").fetchone()[0]

    def reserve(self, key, request, base):
        if not isinstance(key, str) or not key or len(key) > 256:
            raise ValueError("bounded nonempty idempotency key required")
        request_hash = content_hash(request)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT number,request_hash,status,receipt FROM attempts WHERE request_key=?", (key,)).fetchone()
            if old:
                if old[1] != request_hash:
                    raise ValueError("idempotency key reused with different request")
                return {"number": old[0], "replayed": True, "status": old[2], "receipt": json.loads(old[3]) if old[3] else None}
            count = db.execute("SELECT count(*) FROM attempts").fetchone()[0]
            if count >= self.limit:
                raise LedgerBudgetExhausted("fourth repair attempt rejected before application")
            db.execute("INSERT INTO attempts VALUES (?,?,?,?,?,?,?)", (count+1, key, request_hash, base, "RESERVED", None, None))
            return {"number": count+1, "replayed": False, "status": "RESERVED", "receipt": None}

    def head(self):
        with self.connect() as db:
            row = db.execute("SELECT value FROM meta WHERE key='head'").fetchone()
            return row[0] if row else None

    def publish(self, candidate, expected):
        """CAS publication and permit invalidation are one durable transaction."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT value FROM meta WHERE key='head'").fetchone()
            if (row[0] if row else None) != expected:
                raise ValueError("stale candidate base at publication")
            db.execute("INSERT OR REPLACE INTO meta VALUES ('head', ?)", (candidate,))
            db.execute("DELETE FROM permits")

    def journal(self, number, changes):
        with self.connect() as db:
            db.execute("UPDATE attempts SET journal=? WHERE number=? AND status='RESERVED'", (canonical(changes).decode(), number))

    def finish(self, number, status, details):
        receipt = dict(details, number=number, status=status)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT receipt FROM attempts WHERE number=?", (number,)).fetchone()
            if not old:
                raise ValueError("unreserved attempt")
            if old[0] is not None:
                if json.loads(old[0]) != receipt:
                    raise ValueError("attempt already has an immutable receipt")
            else:
                db.execute("UPDATE attempts SET status=?, receipt=? WHERE number=?", (status, canonical(receipt).decode(), number))
        return receipt

    def unfinished(self):
        with self.connect() as db:
            return [{"number": row[0], "base": row[1], "changes": json.loads(row[2]) if row[2] else []}
                    for row in db.execute("SELECT number,base,journal FROM attempts WHERE receipt IS NULL ORDER BY number")]

    def save_checkpoint(self, state):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES ('checkpoint', ?)", (canonical(state).decode(),))

    def checkpoint(self):
        with self.connect() as db:
            row = db.execute("SELECT value FROM meta WHERE key='checkpoint'").fetchone()
            return json.loads(row[0]) if row else None


def atomic_projection(path, text):
    """Replace one working projection atomically; the multi-file intent is journaled."""
    import tempfile
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("projection target must be an existing regular file")
    fd, temporary = tempfile.mkstemp(prefix=".cba-projection-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, path.stat().st_mode & 0o777)
        os.replace(temporary, str(path))
        directory = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def serialized(method):
    @wraps(method)
    def call(self, *args, **kwargs):
        with self.ledger.writer():
            return method(self, *args, **kwargs)
    return call
