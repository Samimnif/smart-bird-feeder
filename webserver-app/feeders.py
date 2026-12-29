"""The feeders that send photos: who they are, whether they may, and what they run."""
import hashlib
import hmac
import sqlite3
from contextlib import contextmanager

APPROVED, PENDING, BLOCKED = "approved", "pending", "blocked"
MAX_PENDING = 20

# Photos and readings from before there were several feeders belong to this one. Until its
# firmware knows how to identify itself, uploads without identification belong to it too.
FIRST = 1


class FeederDB:
    def __init__(self, db_path="battery_data.db"):
        self.db_path = db_path
        with self._connect() as conn:
            conn.execute('''
                CREATE TABLE IF NOT EXISTS feeder (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    state TEXT NOT NULL,
                    hardware TEXT UNIQUE,
                    key_hash TEXT,
                    last_seen INTEGER,
                    running TEXT,
                    version TEXT,
                    failed TEXT,
                    target TEXT
                )
            ''')
            conn.execute("INSERT OR IGNORE INTO feeder (id, name, state) VALUES (?, 'Feeder 1', ?)",
                         (FIRST, APPROVED))
            conn.execute("CREATE TABLE IF NOT EXISTS photo_feeder "
                         "(filename TEXT PRIMARY KEY, feeder INTEGER NOT NULL)")

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def all(self):
        with self._connect() as conn:
            return [dict(row) for row in conn.execute("SELECT * FROM feeder ORDER BY id")]

    def get(self, feeder_id):
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM feeder WHERE id = ?", (feeder_id,)).fetchone()
            return dict(row) if row else None

    def identify(self, hardware, key, from_home):
        """The feeder behind a request, or None if it must not send anything.

        A new feeder is added as pending. Only the very first one on the home network is
        accepted by itself, as it is the feeder that was there before.
        """
        if not hardware:
            first = self.get(FIRST)
            return first if first["hardware"] is None and first["state"] == APPROVED else None
        key_hash = hashlib.sha256(key.encode()).hexdigest()
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM feeder WHERE hardware = ?", (hardware,)).fetchone()
            if row:
                return dict(row) if hmac.compare_digest(row["key_hash"], key_hash) else None
            claimed = conn.execute("SELECT hardware FROM feeder WHERE id = ?", (FIRST,)).fetchone()[0]
            if from_home and claimed is None:
                conn.execute("UPDATE feeder SET hardware = ?, key_hash = ? WHERE id = ?",
                             (hardware, key_hash, FIRST))
            else:
                waiting = conn.execute("SELECT COUNT(*) FROM feeder WHERE state = ?",
                                       (PENDING,)).fetchone()[0]
                if waiting >= MAX_PENDING:
                    return None
                conn.execute("INSERT INTO feeder (name, state, hardware, key_hash) VALUES (?, ?, ?, ?)",
                             (f"Feeder {hardware[-4:].upper()}", PENDING, hardware, key_hash))
            return dict(conn.execute("SELECT * FROM feeder WHERE hardware = ?", (hardware,)).fetchone())

    def seen(self, feeder_id, running, version, failed):
        with self._connect() as conn:
            conn.execute("UPDATE feeder SET last_seen = CAST(strftime('%s') AS INTEGER), "
                         "running = COALESCE(?, running), version = COALESCE(?, version), failed = ? "
                         "WHERE id = ?", (running, version, failed, feeder_id))

    def rename(self, feeder_id, name):
        with self._connect() as conn:
            conn.execute("UPDATE feeder SET name = ? WHERE id = ?", (name, feeder_id))

    def set_state(self, feeder_id, state):
        with self._connect() as conn:
            conn.execute("UPDATE feeder SET state = ? WHERE id = ?", (state, feeder_id))

    def replace(self, new_id, old_id):
        """The new board takes the place of an existing feeder, with its name and photos."""
        with self._connect() as conn:
            new = conn.execute("SELECT * FROM feeder WHERE id = ? AND state = ?",
                               (new_id, PENDING)).fetchone()
            if not new or new_id == old_id:
                return
            conn.execute("DELETE FROM feeder WHERE id = ?", (new_id,))
            conn.execute("UPDATE feeder SET hardware = ?, key_hash = ?, running = ?, version = ?, "
                         "failed = ?, last_seen = ? WHERE id = ?",
                         (new["hardware"], new["key_hash"], new["running"], new["version"],
                          new["failed"], new["last_seen"], old_id))

    def set_target(self, feeder_ids, firmware_id):
        with self._connect() as conn:
            conn.executemany("UPDATE feeder SET target = ? WHERE id = ?",
                             [(firmware_id, feeder_id) for feeder_id in feeder_ids])

    def forget_firmware(self, firmware_id):
        with self._connect() as conn:
            conn.execute("UPDATE feeder SET target = NULL WHERE target = ?", (firmware_id,))

    def add_photo(self, filename, feeder_id):
        with self._connect() as conn:
            conn.execute("INSERT OR REPLACE INTO photo_feeder VALUES (?, ?)", (filename, feeder_id))

    def photo_feeders(self):
        with self._connect() as conn:
            return dict(tuple(row) for row in conn.execute("SELECT filename, feeder FROM photo_feeder"))
