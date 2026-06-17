"""
export.py - CSV export for HealthTrack Pro.
Exports meals, water intake, and a daily summary to timestamped CSV files.
Uses pandas for data shaping; no direct Tkinter widgets (caller handles UI).
"""

import os
from datetime import datetime

import pandas as pd
from tkinter import filedialog, messagebox

import database as db
from models import UserProfile


def _timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _ask_directory() -> str | None:
    """Open a folder-picker dialog; return path or None if cancelled."""
    folder = filedialog.askdirectory(
        title="Choose export folder",
        mustexist=True,
    )
    return folder if folder else None


# ── Individual exporters ───────────────────────────────────────────────────────

def export_meals(profile: UserProfile, folder: str) -> str:
    """
    Export all meal records for the user to a CSV file.
    Returns the full file path written.
    """
    rows = db.get_meals_for_user(profile.id)

    if not rows:
        return ""

    df = pd.DataFrame(
        [dict(r) for r in rows],
        columns=["id", "user_id", "food_name", "calories",
                 "protein_g", "carbs_g", "fats_g", "logged_at"],
    )
    df.drop(columns=["user_id"], inplace=True)
    df.rename(columns={
        "id":        "Meal ID",
        "food_name": "Food",
        "calories":  "Calories (kcal)",
        "protein_g": "Protein (g)",
        "carbs_g":   "Carbs (g)",
        "fats_g":    "Fat (g)",
        "logged_at": "Date",
    }, inplace=True)

    df["Calories (kcal)"] = df["Calories (kcal)"].round(1)
    df["Protein (g)"]     = df["Protein (g)"].round(1)
    df["Carbs (g)"]       = df["Carbs (g)"].round(1)
    df["Fat (g)"]         = df["Fat (g)"].round(1)

    filename = os.path.join(folder, f"meals_{profile.name}_{_timestamp()}.csv")
    df.to_csv(filename, index=False)
    return filename


def export_water(profile: UserProfile, folder: str) -> str:
    """
    Export all water intake records to a CSV file.
    Returns the full file path written.
    """
    data = db.get_all_data_for_export(profile.id)
    rows = data["water"]

    if not rows:
        return ""

    df = pd.DataFrame(
        [dict(r) for r in rows],
        columns=["id", "user_id", "amount_ml", "logged_at"],
    )
    df.drop(columns=["user_id"], inplace=True)
    df.rename(columns={
        "id":        "Entry ID",
        "amount_ml": "Amount (ml)",
        "logged_at": "Date",
    }, inplace=True)

    filename = os.path.join(folder, f"water_{profile.name}_{_timestamp()}.csv")
    df.to_csv(filename, index=False)
    return filename


def export_daily_summary(profile: UserProfile, folder: str) -> str:
    """
    Aggregate meals by day and export a per-day nutrition summary.
    Columns: Date | Total Calories | Protein | Carbs | Fat | Water (ml)
    Returns the full file path written.
    """
    meal_rows  = db.get_meals_for_user(profile.id)
    data       = db.get_all_data_for_export(profile.id)
    water_rows = data["water"]

    # ── Meal aggregation ──────────────────────────────────────────────────────
    if meal_rows:
        meal_df = pd.DataFrame(
            [dict(r) for r in meal_rows],
            columns=["id", "user_id", "food_name", "calories",
                     "protein_g", "carbs_g", "fats_g", "logged_at"],
        )
        daily_meals = meal_df.groupby("logged_at").agg(
            total_calories=("calories",  "sum"),
            total_protein= ("protein_g", "sum"),
            total_carbs=   ("carbs_g",   "sum"),
            total_fat=     ("fats_g",    "sum"),
        ).reset_index()
    else:
        daily_meals = pd.DataFrame(columns=[
            "logged_at", "total_calories", "total_protein", "total_carbs", "total_fat"
        ])

    # ── Water aggregation ─────────────────────────────────────────────────────
    if water_rows:
        water_df = pd.DataFrame(
            [dict(r) for r in water_rows],
            columns=["id", "user_id", "amount_ml", "logged_at"],
        )
        daily_water = water_df.groupby("logged_at").agg(
            total_water_ml=("amount_ml", "sum")
        ).reset_index()
    else:
        daily_water = pd.DataFrame(columns=["logged_at", "total_water_ml"])

    # ── Merge ─────────────────────────────────────────────────────────────────
    summary = pd.merge(daily_meals, daily_water, on="logged_at", how="outer")
    summary.fillna(0, inplace=True)
    summary.sort_values("logged_at", inplace=True)

    # ── Calorie target comparison ─────────────────────────────────────────────
    target = profile.daily_calorie_target
    summary["calorie_target"]   = target
    summary["calories_vs_goal"] = (summary["total_calories"] - target).round(1)

    # Round numeric columns
    num_cols = ["total_calories", "total_protein", "total_carbs",
                "total_fat", "total_water_ml", "calories_vs_goal"]
    summary[num_cols] = summary[num_cols].round(1)

    summary.rename(columns={
        "logged_at":       "Date",
        "total_calories":  "Total Calories (kcal)",
        "total_protein":   "Protein (g)",
        "total_carbs":     "Carbs (g)",
        "total_fat":       "Fat (g)",
        "total_water_ml":  "Water (ml)",
        "calorie_target":  "Calorie Target (kcal)",
        "calories_vs_goal":"vs Target (kcal)",
    }, inplace=True)

    if summary.empty:
        return ""

    filename = os.path.join(folder, f"daily_summary_{profile.name}_{_timestamp()}.csv")
    summary.to_csv(filename, index=False)
    return filename


# ── Master export function (called from main.py) ───────────────────────────────

def export_all(master_widget, profile: UserProfile) -> None:
    """
    Prompt the user for a folder, then write all three CSVs.
    Shows a summary messagebox on completion.
    """
    folder = _ask_directory()
    if not folder:
        return  # user cancelled

    written = []
    skipped = []

    for label, fn in [
        ("Meal log",       export_meals),
        ("Water intake",   export_water),
        ("Daily summary",  export_daily_summary),
    ]:
        try:
            path = fn(profile, folder)
            if path:
                written.append(f"  ✓  {label}\n      {os.path.basename(path)}")
            else:
                skipped.append(f"  –  {label}  (no data recorded)")
        except Exception as exc:
            skipped.append(f"  ✗  {label}  (error: {exc})")

    parts = []
    if written:
        parts.append("Exported to:\n  " + folder + "\n\n" + "\n\n".join(written))
    if skipped:
        parts.append("\nSkipped:\n" + "\n".join(skipped))

    if written:
        messagebox.showinfo("Export Complete", "\n".join(parts))
    else:
        messagebox.showwarning("Export", "No data to export.\n" + "\n".join(skipped))
