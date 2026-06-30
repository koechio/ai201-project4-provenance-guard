import sqlite3
from datetime import datetime, timezone

DB_PATH = "provenance_guard.db"


def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with _connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS submissions (
                content_id        TEXT PRIMARY KEY,
                creator_id        TEXT NOT NULL,
                text              TEXT NOT NULL,
                llm_score         REAL,
                heur_score        REAL,
                final_score       REAL,
                attribution       TEXT,
                label             TEXT,
                status            TEXT DEFAULT 'classified',
                creator_reasoning TEXT,
                created_at        TEXT NOT NULL
            )
        """)
        conn.commit()


def insert_submission(content_id, creator_id, text, llm_score, heur_score,
                      final_score, attribution, label):
    created_at = datetime.now(timezone.utc).isoformat()
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO submissions
                (content_id, creator_id, text, llm_score, heur_score,
                 final_score, attribution, label, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'classified', ?)
            """,
            (content_id, creator_id, text, llm_score, heur_score,
             final_score, attribution, label, created_at),
        )
        conn.commit()


def get_submission(content_id):
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM submissions WHERE content_id = ?", (content_id,)
        ).fetchone()
    return dict(row) if row else None


def update_appeal(content_id, creator_reasoning):
    with _connect() as conn:
        conn.execute(
            """
            UPDATE submissions
            SET status = 'under_review', creator_reasoning = ?
            WHERE content_id = ?
            """,
            (creator_reasoning, content_id),
        )
        conn.commit()


def get_log(limit=20):
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM submissions ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]
