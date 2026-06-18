"""
database.py - SQLite database initialization and all CRUD operations.
All other modules import from here; no raw SQL lives anywhere else.
"""

import sqlite3
import os
from datetime import date

DB_PATH = os.path.join(os.path.dirname(__file__), "data", "healthtrack.db")


def get_connection() -> sqlite3.Connection:
    """Return a connection with Row factory enabled for dict-like access."""
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def initialize_database() -> None:
    """Create all tables if they do not already exist."""
    with get_connection() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                name            TEXT    NOT NULL,
                age             INTEGER NOT NULL,
                weight_kg       REAL    NOT NULL,
                height_cm       REAL    NOT NULL,
                gender          TEXT    NOT NULL DEFAULT 'male',
                activity_level  TEXT    NOT NULL,
                health_goal     TEXT    NOT NULL,
                created_at      TEXT    NOT NULL DEFAULT (date('now'))
            );

            CREATE TABLE IF NOT EXISTS meals (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                food_name   TEXT    NOT NULL,
                calories    REAL    NOT NULL,
                protein_g   REAL    NOT NULL DEFAULT 0,
                carbs_g     REAL    NOT NULL DEFAULT 0,
                fats_g      REAL    NOT NULL DEFAULT 0,
                logged_at   TEXT    NOT NULL DEFAULT (date('now'))
            );

            CREATE TABLE IF NOT EXISTS water_intake (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                amount_ml   REAL    NOT NULL,
                logged_at   TEXT    NOT NULL DEFAULT (date('now'))
            );
        """)
        


# ──────────────────────────── USER OPERATIONS ────────────────────────────────

def create_user(name: str, age: int, weight_kg: float, height_cm: float,
                gender: str, activity_level: str, health_goal: str) -> int:
    """Insert a new user and return their generated id."""
    with get_connection() as conn:
        cursor = conn.execute(
            """INSERT INTO users (name, age, weight_kg, height_cm, gender,
               activity_level, health_goal)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (name, age, weight_kg, height_cm, gender, activity_level, health_goal)
        )
        return cursor.lastrowid


def get_user_by_name(name: str) -> sqlite3.Row | None:
    """Return the first user whose name matches (case-insensitive)."""
    with get_connection() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE LOWER(name) = LOWER(?)", (name,)
        ).fetchone()


def get_all_users() -> list[sqlite3.Row]:
    with get_connection() as conn:
        return conn.execute("SELECT id, name FROM users ORDER BY name").fetchall()


def update_user(user_id: int, weight_kg: float, height_cm: float,
                age: int, activity_level: str, health_goal: str) -> None:
    with get_connection() as conn:
        conn.execute(
            """UPDATE users
               SET weight_kg=?, height_cm=?, age=?, activity_level=?, health_goal=?
               WHERE id=?""",
            (weight_kg, height_cm, age, activity_level, health_goal, user_id)
        )


# ──────────────────────────── MEAL OPERATIONS ────────────────────────────────

def log_meal(user_id: int, food_name: str, calories: float,
             protein_g: float, carbs_g: float, fats_g: float) -> None:
    with get_connection() as conn:
        conn.execute(
            """INSERT INTO meals (user_id, food_name, calories, protein_g, carbs_g, fats_g)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (user_id, food_name, calories, protein_g, carbs_g, fats_g)
        )


def get_meals_for_user(user_id: int, for_date: str | None = None) -> list[sqlite3.Row]:
    """Return meals for a user, optionally filtered to a specific ISO date string."""
    with get_connection() as conn:
        if for_date:
            return conn.execute(
                "SELECT * FROM meals WHERE user_id=? AND logged_at=? ORDER BY id DESC",
                (user_id, for_date)
            ).fetchall()
        return conn.execute(
            "SELECT * FROM meals WHERE user_id=? ORDER BY logged_at DESC, id DESC",
            (user_id,)
        ).fetchall()


def get_daily_calorie_totals(user_id: int, days: int = 7) -> list[sqlite3.Row]:
    """Return per-day calorie sums for the last `days` days."""
    with get_connection() as conn:
        return conn.execute(
            """SELECT logged_at AS day, SUM(calories) AS total_calories
               FROM meals
               WHERE user_id = ?
                 AND logged_at >= date('now', ? || ' days')
               GROUP BY logged_at
               ORDER BY logged_at""",
            (user_id, f"-{days - 1}")
        ).fetchall()


def get_macro_totals_today(user_id: int) -> sqlite3.Row | None:
    """Return summed macros for today."""
    today = str(date.today())
    with get_connection() as conn:
        return conn.execute(
            """SELECT SUM(calories) AS calories,
                      SUM(protein_g) AS protein_g,
                      SUM(carbs_g)   AS carbs_g,
                      SUM(fats_g)    AS fats_g
               FROM meals
               WHERE user_id=? AND logged_at=?""",
            (user_id, today)
        ).fetchone()


def delete_meal(meal_id: int) -> None:
    with get_connection() as conn:
        conn.execute("DELETE FROM meals WHERE id=?", (meal_id,))


# ────────────────────────── WATER OPERATIONS ─────────────────────────────────

def log_water(user_id: int, amount_ml: float) -> None:
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO water_intake (user_id, amount_ml) VALUES (?, ?)",
            (user_id, amount_ml)
        )


def get_water_today(user_id: int) -> float:
    """Return total ml consumed today."""
    today = str(date.today())
    with get_connection() as conn:
        row = conn.execute(
            "SELECT SUM(amount_ml) AS total FROM water_intake WHERE user_id=? AND logged_at=?",
            (user_id, today)
        ).fetchone()
        return row["total"] or 0.0


def get_all_data_for_export(user_id: int) -> dict:
    """Return all user data as raw row lists for CSV export."""
    with get_connection() as conn:
        meals = conn.execute(
            "SELECT * FROM meals WHERE user_id=? ORDER BY logged_at", (user_id,)
        ).fetchall()
        water = conn.execute(
            "SELECT * FROM water_intake WHERE user_id=? ORDER BY logged_at", (user_id,)
        ).fetchall()
    return {"meals": meals, "water": water}
