"""Database migration: Add location, village, rating, and privacy consent fields."""
import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "agriconnect.db")

def migrate():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    columns_user = [
        ("latitude", "REAL DEFAULT 13.93"),
        ("longitude", "REAL DEFAULT 75.57"),
        ("village", "TEXT DEFAULT 'Harnahalli'"),
        ("phone_visible", "INTEGER DEFAULT 1"),
        ("rating", "REAL DEFAULT 4.8"),
        ("reviews_count", "INTEGER DEFAULT 18"),
    ]
    for col, col_type in columns_user:
        try:
            cur.execute(f"ALTER TABLE users ADD COLUMN {col} {col_type}")
        except sqlite3.OperationalError:
            pass

    cur.execute("""
        UPDATE users SET 
            latitude = 13.93, longitude = 75.57, village = 'Harnahalli', 
            district = 'Shivamogga', rating = 4.9, phone_visible = 1 
        WHERE mobile = '9000000001'
    """)
    cur.execute("""
        UPDATE users SET 
            latitude = 14.47, longitude = 75.92, village = 'Harihara Rural', 
            district = 'Davanagere', rating = 4.7, phone_visible = 1 
        WHERE mobile = '9000000002'
    """)
    cur.execute("""
        UPDATE users SET 
            latitude = 12.52, longitude = 76.90, village = 'Maddur Taluk', 
            district = 'Mandya', rating = 4.8, phone_visible = 0 
        WHERE mobile = '9000000003'
    """)

    conn.commit()
    conn.close()
    print("Migration successful")

if __name__ == "__main__":
    migrate()
