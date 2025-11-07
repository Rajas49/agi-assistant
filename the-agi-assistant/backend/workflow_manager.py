import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


@dataclass
class WorkflowStorageConfig:
    db_path: Path


class WorkflowPersistence:
    """
    Thin SQLite wrapper to persist observations, insights, and derived automation workflows.
    """

    def __init__(self, config: WorkflowStorageConfig):
        self.config = config
        self.config.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialise()

    def _initialise(self) -> None:
        with self._connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS observations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    summary TEXT,
                    structured_json TEXT,
                    raw_prompt TEXT,
                    screenshot_path TEXT,
                    ocr_text TEXT,
                    transcript TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS insights (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )
            conn.commit()

    @contextmanager
    def _connection(self):
        conn = sqlite3.connect(self.config.db_path)
        try:
            yield conn
        finally:
            conn.close()

    def insert_observation(self, observation: Dict[str, Any]) -> None:
        structured_json = json.dumps(observation.get("structured", {}))
        with self._connection() as conn:
            conn.execute(
                """
                INSERT INTO observations (timestamp, summary, structured_json, raw_prompt, screenshot_path, ocr_text, transcript)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    observation.get("timestamp"),
                    observation.get("summary"),
                    structured_json,
                    observation.get("raw_prompt"),
                    observation.get("source", {}).get("screenshot"),
                    observation.get("source", {}).get("ocr_text"),
                    observation.get("source", {}).get("transcript"),
                ),
            )
            conn.commit()

    def insert_insight(self, insight_payload: Dict[str, Any]) -> None:
        with self._connection() as conn:
            conn.execute(
                "INSERT INTO insights (timestamp, payload) VALUES (?, ?)",
                (insight_payload.get("timestamp"), json.dumps(insight_payload)),
            )
            conn.commit()

    def fetch_recent_observations(self, minutes: int = 10) -> List[Dict[str, Any]]:
        cutoff = datetime.utcnow() - timedelta(minutes=minutes)
        with self._connection() as conn:
            cursor = conn.execute(
                "SELECT timestamp, summary, structured_json, raw_prompt, screenshot_path, ocr_text, transcript "
                "FROM observations WHERE timestamp >= ? ORDER BY timestamp DESC",
                (cutoff.isoformat(),),
            )
            rows = cursor.fetchall()
        observations: List[Dict[str, Any]] = []
        for row in rows:
            structured = json.loads(row[2]) if row[2] else {}
            observations.append(
                {
                    "timestamp": row[0],
                    "summary": row[1],
                    "structured": structured,
                    "raw_prompt": row[3],
                    "source": {
                        "screenshot": row[4],
                        "ocr_text": row[5],
                        "transcript": row[6],
                    },
                }
            )
        return observations

    def iterate_insights(self, limit: Optional[int] = None) -> Iterable[Dict[str, Any]]:
        query = "SELECT payload FROM insights ORDER BY timestamp DESC"
        if limit:
            query += f" LIMIT {int(limit)}"
        with self._connection() as conn:
            cursor = conn.execute(query)
            for (payload,) in cursor.fetchall():
                yield json.loads(payload)
