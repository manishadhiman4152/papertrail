import sqlite3
from datetime import datetime

DB = "database.db"

def init_log():
    conn = sqlite3.connect(DB)
    cur = conn.cursor()

    cur.execute("""
    CREATE TABLE IF NOT EXISTS action_logs(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        action TEXT,
        details TEXT,
        created_at TEXT
    )
    """)

    conn.commit()
    conn.close()

def log_action(action, details):
    conn = sqlite3.connect(DB)
    cur = conn.cursor()

    cur.execute("""
    INSERT INTO action_logs(action,details,created_at)
    VALUES (?,?,?)
    """, (
        action,
        details,
        datetime.now().isoformat()
    ))

    conn.commit()
    conn.close()