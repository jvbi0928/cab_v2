"""Owner-side durable reservations. Unknown/crashed work is never refunded."""
import contextlib
import fcntl
import json
from pathlib import Path
import sqlite3

from .contracts.strict_io import canonical, content_hash
from .contracts.scene_package import number


class WorkflowBudgetExceeded(RuntimeError):
    pass


class WorkflowJournal:
    def __init__(self, root, identity, limits, observed_fields=()):
        self.root = Path(root).absolute()
        if any(p.is_symlink() for p in (self.root,) + tuple(self.root.parents)):
            raise ValueError('redirected journal root')
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root/'budget.sqlite'
        if self.path.is_symlink() or (self.root/'writer.lock').is_symlink():
            raise ValueError('redirected journal')
        if not limits or any(number(v) < 0 for v in limits.values()):
            raise ValueError('finite nonnegative budgets required')
        self.limits = dict(limits)
        self.observed_fields = frozenset(observed_fields)
        if not self.observed_fields.issubset(self.limits):
            raise ValueError('unknown observation-only budget field')
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS work (id INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, request TEXT NOT NULL, reserved TEXT NOT NULL, charged TEXT, status TEXT NOT NULL, receipt TEXT)')
            definition = {'identity': identity, 'limits': limits}
            if self.observed_fields:
                definition['observed_fields'] = sorted(self.observed_fields)
            binding = content_hash(definition)
            db.execute("INSERT OR IGNORE INTO meta VALUES ('identity', ?)", (binding,))
            if db.execute("SELECT value FROM meta WHERE key='identity'").fetchone()[0] != binding:
                raise ValueError('journal identity or budget changed')

    @contextlib.contextmanager
    def connect(self):
        db = sqlite3.connect(str(self.path), timeout=10)
        try:
            db.execute('PRAGMA synchronous=FULL')
            with db:
                yield db
        finally:
            db.close()

    @contextlib.contextmanager
    def writer(self):
        with (self.root/'writer.lock').open('a+b') as lock:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError('workflow already has an active writer')
            try:
                yield
            finally:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)

    def rows(self):
        with self.connect() as db:
            return [{'id': r[0], 'key': r[1], 'request': r[2], 'reserved': json.loads(r[3]),
                     'charged': json.loads(r[4]) if r[4] else None, 'status': r[5],
                     'receipt': json.loads(r[6]) if r[6] else None}
                    for r in db.execute('SELECT * FROM work ORDER BY id')]

    def totals(self):
        result = {k: 0 for k in self.limits}
        for row in self.rows():
            for k, v in (row['charged'] if row['charged'] is not None else row['reserved']).items():
                result[k] += v
        return result

    def reserve(self, key, request, allocation):
        if not isinstance(key, str) or not key or len(key) > 256:
            raise ValueError('bounded nonempty idempotency key required')
        if set(allocation) != set(self.limits) or any(number(v) < 0 for v in allocation.values()):
            raise ValueError('complete finite allocation required')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            old = db.execute('SELECT id, request, status FROM work WHERE key=?', (key,)).fetchone()
            if old:
                if old[1] != content_hash(request):
                    raise ValueError('idempotency key reused with different work')
                return old[0], True
            total = {k: 0 for k in self.limits}
            for reserved, charged, status in db.execute('SELECT reserved, charged, status FROM work'):
                if status == 'RESERVED':
                    raise RuntimeError('unreconciled work exists; no automatic retry')
                for k, v in json.loads(charged or reserved).items():
                    total[k] += v
            if any(total[k] + allocation[k] > self.limits[k] for k in total if k not in self.observed_fields):
                raise WorkflowBudgetExceeded('workflow budget exhausted before work starts')
            cursor = db.execute('INSERT INTO work (key, request, reserved, status) VALUES (?, ?, ?, ?)',
                                (key, content_hash(request), canonical(allocation).decode(), 'RESERVED'))
            return cursor.lastrowid, False

    def finish(self, ident, status, charged, receipt):
        if status == 'RESERVED' or not status or set(charged) != set(self.limits) or any(number(v) < 0 for v in charged.values()):
            raise ValueError('complete finite settlement required')
        # Actual usage exceeding a reservation is retained, never clipped to
        # manufacture budget compliance. It blocks subsequent reservations.
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT status, charged, receipt FROM work WHERE id=?', (ident,)).fetchone()
            if row is None:
                raise ValueError('unknown reservation')
            values = (status, canonical(charged).decode(), canonical(receipt).decode())
            if row[0] != 'RESERVED':
                if tuple(row) != values:
                    raise ValueError('completed settlement cannot be rewritten')
                return
            db.execute('UPDATE work SET status=?, charged=?, receipt=? WHERE id=?', values + (ident,))


def process_identity(pid):
    """Linux boot + start ticks guard against PID reuse during reconciliation."""
    path = Path('/proc')/str(pid)/'stat'
    try:
        fields = path.read_text().rsplit(')', 1)[1].split()
        return {'pid': pid, 'boot_id': Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                'start_ticks': fields[19]}
    except (FileNotFoundError, ProcessLookupError):
        return None


def reconcile_stopped(journal, ident, process_record):
    """Explicit recovery only after the exact recorded child is gone."""
    from .contracts.strict_io import load
    identity = load(process_record)
    if identity.get('exited_before_identity') is not True:
        if set(identity) != {'pid', 'boot_id', 'start_ticks'} or type(identity['pid']) is not int:
            raise ValueError('recovery needs a recorded child identity')
        if process_identity(identity['pid']) == identity:
            raise RuntimeError('recorded child is still alive; no recovery/retry permitted')
    row = next(r for r in journal.rows() if r['id'] == ident)
    if row['status'] != 'RESERVED':
        raise ValueError('only interrupted reservations may be reconciled')
    journal.finish(ident, 'INTERRUPTED', row['reserved'],
                   {'reason': 'child exit established; full reservation retained, no refund', 'process_identity': identity})
