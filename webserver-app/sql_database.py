import sqlite3
from contextlib import contextmanager
from typing import List, Tuple

class VoltageDB:
    def __init__(self, db_path="battery_data.db"):
        self.db_path = db_path
        self._create_table()

    def _connect(self):
        return sqlite3.connect(self.db_path)

    def _create_table(self):
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS battery_voltage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    voltage REAL NOT NULL,
                    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS camera_firmware (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    running TEXT NOT NULL
                )
            ''')
            conn.commit()

    def set_camera_firmware(self, running: str):
        with self._connect() as conn:
            conn.execute("INSERT OR REPLACE INTO camera_firmware VALUES (1, ?)", (running,))

    def get_camera_firmware(self) -> str:
        """Identity of the firmware the camera last reported, or None."""
        with self._connect() as conn:
            row = conn.execute("SELECT running FROM camera_firmware").fetchone()
            return row[0] if row else None

    def insert_voltage(self, voltage: float):
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute("INSERT INTO battery_voltage (voltage) VALUES (?)", (voltage,))
            conn.commit()

    def get_latest(self) -> Tuple[float, int]:
        """(voltage, unix time) of the newest reading, or None."""
        with self._connect() as conn:
            return conn.execute(
                "SELECT voltage, CAST(strftime('%s', timestamp) AS INTEGER) FROM battery_voltage "
                "WHERE voltage < 5 ORDER BY timestamp DESC, id DESC LIMIT 1").fetchone()

    def get_history(self, days: int = None) -> List[Tuple[int, float]]:
        """Average voltage per time slot as (unix time, voltage), oldest first."""
        slot = 86400
        if days:
            slot = {1: 900, 7: 3600}.get(days, 6 * 3600)
        with self._connect() as conn:
            return conn.execute("""
                SELECT CAST(strftime('%s', timestamp) AS INTEGER) / ? * ? AS slot,
                       ROUND(AVG(voltage), 3)
                FROM battery_voltage
                WHERE voltage < 5 AND timestamp >= datetime('now', ?)
                GROUP BY slot
                ORDER BY slot
            """, (slot, slot, f"-{days or 36500} days")).fetchall()


class DetectionDB:
    """Stores what was found in each photo and every bird seen in it."""

    def __init__(self, db_path="battery_data.db"):
        self.db_path = db_path
        with self._connect() as conn:
            conn.execute('''
                CREATE TABLE IF NOT EXISTS photo_result (
                    filename TEXT PRIMARY KEY,
                    captured_at DATETIME NOT NULL,
                    result TEXT NOT NULL,
                    version TEXT NOT NULL
                )
            ''')
            conn.execute('''
                CREATE TABLE IF NOT EXISTS sighting (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    filename TEXT NOT NULL,
                    species TEXT NOT NULL,
                    scientific_name TEXT NOT NULL,
                    confidence REAL NOT NULL
                )
            ''')
            # What a person said is in the photo; an empty species means no bird.
            conn.execute('''
                CREATE TABLE IF NOT EXISTS correction (
                    filename TEXT PRIMARY KEY,
                    species TEXT NOT NULL,
                    scientific_name TEXT NOT NULL
                )
            ''')
            conn.execute("CREATE TABLE IF NOT EXISTS favourite (filename TEXT PRIMARY KEY)")
            conn.execute("CREATE INDEX IF NOT EXISTS sighting_filename ON sighting (filename)")

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path, timeout=10)
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def analyzed_filenames(self, version: str) -> set:
        with self._connect() as conn:
            rows = conn.execute("SELECT filename FROM photo_result WHERE version = ?", (version,))
            return {row[0] for row in rows}

    def save_result(self, filename: str, captured_at: str, result: str, version: str,
                    sightings: List[dict]):
        with self._connect() as conn:
            conn.execute("DELETE FROM sighting WHERE filename = ?", (filename,))
            conn.execute("INSERT OR REPLACE INTO photo_result VALUES (?, ?, ?, ?)",
                         (filename, captured_at, result, version))
            conn.executemany(
                "INSERT INTO sighting (filename, species, scientific_name, confidence) "
                "VALUES (?, ?, ?, ?)",
                [(filename, s["species"], s["scientific_name"], s["confidence"])
                 for s in sightings])

    def delete_results(self, filenames: List[str]):
        rows = [(name,) for name in filenames]
        with self._connect() as conn:
            for table in ("sighting", "photo_result", "correction", "favourite"):
                conn.executemany(f"DELETE FROM {table} WHERE filename = ?", rows)

    def get_favourites(self) -> set:
        with self._connect() as conn:
            return {row[0] for row in conn.execute("SELECT filename FROM favourite")}

    def set_favourite(self, filename: str, on: bool):
        with self._connect() as conn:
            conn.execute("INSERT OR IGNORE INTO favourite VALUES (?)" if on
                         else "DELETE FROM favourite WHERE filename = ?", (filename,))

    def save_correction(self, filename: str, species: str, scientific_name: str):
        with self._connect() as conn:
            conn.execute("INSERT OR REPLACE INTO correction VALUES (?, ?, ?)",
                         (filename, species, scientific_name))

    def delete_correction(self, filename: str):
        with self._connect() as conn:
            conn.execute("DELETE FROM correction WHERE filename = ?", (filename,))

    def get_results(self) -> dict:
        """filename -> {'result': ..., 'sightings': [{'species', 'confidence'}, ...]}

        Corrections made by a person replace what the models found."""
        with self._connect() as conn:
            results = {
                filename: {"result": result, "sightings": []}
                for filename, result in conn.execute("SELECT filename, result FROM photo_result")}
            for filename, species, scientific_name, confidence in conn.execute(
                    "SELECT filename, species, scientific_name, confidence FROM sighting "
                    "ORDER BY confidence DESC"):
                results[filename]["sightings"].append({
                    "species": species, "scientific_name": scientific_name,
                    "confidence": confidence})
            for filename, species, scientific_name in conn.execute(
                    "SELECT filename, species, scientific_name FROM correction"):
                results[filename] = {
                    "result": "bird" if species else "no_bird",
                    "confirmed": True,
                    "sightings": [{"species": species, "scientific_name": scientific_name,
                                   "confidence": 1.0}] if species else []}
            return results
