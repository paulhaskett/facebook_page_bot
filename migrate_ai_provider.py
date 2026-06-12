"""
Database migration: Add per-client AI provider columns to clients table,
and enhance ai_reply_log for usage tracking.

Run once: python3 migrate_ai_provider.py
"""
import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "dashboard.db")

def migrate():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    # Check existing columns
    c.execute("PRAGMA table_info(clients)")
    cols = [r[1] for r in c.fetchall()]

    # Add per-client AI provider columns to clients table
    new_columns = [
        ("ai_provider", "TEXT DEFAULT ''"),
        ("ai_api_key", "TEXT DEFAULT ''"),  # encrypted
        ("ai_model", "TEXT DEFAULT ''"),
        ("ai_base_url", "TEXT DEFAULT ''"),
    ]
    for col_name, col_def in new_columns:
        if col_name not in cols:
            c.execute(f"ALTER TABLE clients ADD COLUMN {col_name} {col_def}")
            print(f"Added column: {col_name}")
        else:
            print(f"Column already exists: {col_name}")

    # Check and enhance ai_reply_log
    c.execute("PRAGMA table_info(ai_reply_log)")
    reply_cols = [r[1] for r in c.fetchall()]

    for col_name, col_def in [("reply_text", "TEXT DEFAULT ''"), ("tokens_used", "INTEGER DEFAULT 0")]:
        if col_name not in reply_cols:
            c.execute(f"ALTER TABLE ai_reply_log ADD COLUMN {col_name} {col_def}")
            print(f"Added column to ai_reply_log: {col_name}")
        else:
            print(f"ai_reply_log column already exists: {col_name}")

    conn.commit()
    conn.close()
    print("\nMigration complete.")

if __name__ == "__main__":
    migrate()
