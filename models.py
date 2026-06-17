"""
models.py - Business logic for BMI, BMR, and daily calorie targets.
All formulas are stateless class methods; no DB calls here.
"""

from dataclasses import dataclass


# Activity level multipliers (Harris-Benedict)
ACTIVITY_MULTIPLIERS = {
    "sedentary":        1.2,    # little or no exercise
    "lightly_active":   1.375,  # light exercise 1-3 days/week
    "moderately_active":1.55,   # moderate exercise 3-5 days/week
    "very_active":      1.725,  # hard exercise 6-7 days/week
    "extra_active":     1.9,    # very hard exercise & physical job
}

# Human-readable labels used in UI dropdowns
ACTIVITY_LABELS = {
    "sedentary":         "Sedentary (little/no exercise)",
    "lightly_active":    "Lightly Active (1-3 days/week)",
    "moderately_active": "Moderately Active (3-5 days/week)",
    "very_active":       "Very Active (6-7 days/week)",
    "extra_active":      "Extra Active (physical job + exercise)",
}

HEALTH_GOALS = ["weight_loss", "muscle_gain", "maintenance"]

HEALTH_GOAL_LABELS = {
    "weight_loss":  "Weight Loss",
    "muscle_gain":  "Muscle Gain",
    "maintenance":  "Maintenance",
}


@dataclass
class UserProfile:
    """
    Holds one user's data and exposes all health metric calculations.
    Constructed directly from a sqlite3.Row returned by database.py.
    """
    id:             int
    name:           str
    age:            int
    weight_kg:      float
    height_cm:      float
    gender:         str          # 'male' | 'female'
    activity_level: str          # key from ACTIVITY_MULTIPLIERS
    health_goal:    str          # key from HEALTH_GOALS

    # ── Factories ──────────────────────────────────────────────────────────────

    @classmethod
    def from_db_row(cls, row) -> "UserProfile":
        """Build a UserProfile from a sqlite3.Row."""
        return cls(
            id=row["id"],
            name=row["name"],
            age=row["age"],
            weight_kg=row["weight_kg"],
            height_cm=row["height_cm"],
            gender=row["gender"],
            activity_level=row["activity_level"],
            health_goal=row["health_goal"],
        )

    # ── BMI ────────────────────────────────────────────────────────────────────

    @property
    def bmi(self) -> float:
        """Body Mass Index = weight(kg) / height(m)²"""
        height_m = self.height_cm / 100
        return round(self.weight_kg / (height_m ** 2), 1)

    @property
    def bmi_category(self) -> str:
        bmi = self.bmi
        if bmi < 18.5:
            return "Underweight"
        if bmi < 25.0:
            return "Normal weight"
        if bmi < 30.0:
            return "Overweight"
        return "Obese"

    # ── BMR (Harris-Benedict Revised) ──────────────────────────────────────────

    @property
    def bmr(self) -> float:
        """
        Revised Harris-Benedict formula.
        Male:   88.362 + (13.397 × kg) + (4.799 × cm) - (5.677 × age)
        Female: 447.593 + (9.247 × kg) + (3.098 × cm) - (4.330 × age)
        """
        if self.gender.lower() == "female":
            bmr = 447.593 + (9.247 * self.weight_kg) + (3.098 * self.height_cm) - (4.330 * self.age)
        else:
            bmr = 88.362 + (13.397 * self.weight_kg) + (4.799 * self.height_cm) - (5.677 * self.age)
        return round(bmr, 1)

    # ── TDEE & Calorie Target ──────────────────────────────────────────────────

    @property
    def tdee(self) -> float:
        """Total Daily Energy Expenditure = BMR × activity multiplier."""
        multiplier = ACTIVITY_MULTIPLIERS.get(self.activity_level, 1.2)
        return round(self.bmr * multiplier, 1)

    @property
    def daily_calorie_target(self) -> float:
        """
        Adjust TDEE based on health goal:
          weight_loss  → -500 kcal (≈0.45 kg/week deficit)
          muscle_gain  → +300 kcal (lean bulk surplus)
          maintenance  → TDEE unchanged
        """
        adjustments = {
            "weight_loss": -500,
            "muscle_gain": +300,
            "maintenance":    0,
        }
        delta = adjustments.get(self.health_goal, 0)
        return max(1200, round(self.tdee + delta, 1))  # floor at 1200 kcal

    # ── Water Recommendation ───────────────────────────────────────────────────

    @property
    def daily_water_target_ml(self) -> float:
        """35 ml per kg of body weight, rounded to nearest 50 ml."""
        raw = self.weight_kg * 35
        return round(raw / 50) * 50

    # ── Macro Targets ──────────────────────────────────────────────────────────

    @property
    def macro_targets(self) -> dict[str, float]:
        """
        Returns recommended daily grams for protein, carbs, fats.
        Ratios by goal:
          weight_loss  → P 40% / C 30% / F 30%
          muscle_gain  → P 35% / C 45% / F 20%
          maintenance  → P 30% / C 40% / F 30%
        Calories per gram: protein=4, carbs=4, fat=9
        """
        cal = self.daily_calorie_target
        ratios = {
            "weight_loss": (0.40, 0.30, 0.30),
            "muscle_gain": (0.35, 0.45, 0.20),
            "maintenance": (0.30, 0.40, 0.30),
        }
        p_ratio, c_ratio, f_ratio = ratios.get(self.health_goal, (0.30, 0.40, 0.30))
        return {
            "protein_g": round((cal * p_ratio) / 4, 1),
            "carbs_g":   round((cal * c_ratio) / 4, 1),
            "fats_g":    round((cal * f_ratio) / 9, 1),
        }

    # ── Summary ────────────────────────────────────────────────────────────────

    def summary(self) -> dict:
        """Convenience dict used by the dashboard and export modules."""
        return {
            "name":                 self.name,
            "age":                  self.age,
            "weight_kg":            self.weight_kg,
            "height_cm":            self.height_cm,
            "gender":               self.gender,
            "activity_level":       ACTIVITY_LABELS.get(self.activity_level, self.activity_level),
            "health_goal":          HEALTH_GOAL_LABELS.get(self.health_goal, self.health_goal),
            "bmi":                  self.bmi,
            "bmi_category":         self.bmi_category,
            "bmr":                  self.bmr,
            "tdee":                 self.tdee,
            "daily_calorie_target": self.daily_calorie_target,
            "daily_water_target_ml":self.daily_water_target_ml,
            **self.macro_targets,
        }
