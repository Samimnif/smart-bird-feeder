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
            conn.commit()

    def insert_voltage(self, voltage: float):
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute("INSERT INTO battery_voltage (voltage) VALUES (?)", (voltage,))
            conn.commit()

    def get_voltages_last_24_hours(self) -> List[Tuple[float, str]]:
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT voltage, timestamp FROM battery_voltage WHERE timestamp >= datetime('now', '-1 day') AND voltage < 5")
            return cursor.fetchall()

    def get_voltages_last_7_days(self) -> List[Tuple[float, str]]:
        with self._connect() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT AVG(voltage) as avg_voltage, DATE(timestamp) as day
            FROM battery_voltage
            WHERE timestamp >= datetime('now', '-7 days')
            GROUP BY day
            ORDER BY day
            """)
            return cursor.fetchall()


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

    def delete_result(self, filename: str):
        with self._connect() as conn:
            conn.execute("DELETE FROM sighting WHERE filename = ?", (filename,))
            conn.execute("DELETE FROM photo_result WHERE filename = ?", (filename,))

    def get_results(self) -> dict:
        """filename -> {'result': ..., 'sightings': [{'species', 'confidence'}, ...]}"""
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
            return results

    def get_species_counts(self) -> List[Tuple[str, int]]:
        """Number of photos per identified species, most common first."""
        with self._connect() as conn:
            return conn.execute("""
                SELECT species, COUNT(DISTINCT filename) AS photos
                FROM sighting JOIN photo_result USING (filename)
                WHERE result = 'bird'
                GROUP BY species
                ORDER BY photos DESC, species
            """).fetchall()

    def get_result_counts(self) -> dict:
        with self._connect() as conn:
            return dict(conn.execute("SELECT result, COUNT(*) FROM photo_result GROUP BY result"))
