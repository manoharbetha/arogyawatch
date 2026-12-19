"""Transparent hackathon scoring rules. All cutoffs are demonstration settings."""
from datetime import date
from math import ceil
from statistics import mean, pstdev

from guntur_data import MEASURES

HEAVY_MM = 20
HOT_C = 40
Z_LIMIT = 2
GROWTH_ALERT = 50
OCCUPANCY_ALERT = 90
BANDS = [(80, "Critical"), (60, "High Alert"), (30, "Watch"), (0, "Normal")]
# Each row gives the relative points for the six normalized features below.
FACTORS = ("rain", "humidity", "warmth", "hot_days", "growth", "above_history")
WEIGHTS = {
    "dengue": (25, 20, 10, 0, 25, 20),
    "malaria": (30, 25, 5, 0, 20, 20),
    "chikungunya": (20, 15, 15, 0, 30, 20),
    "waterborne": (45, 5, 0, 0, 30, 20),
    "heat_illness": (0, 10, 25, 35, 20, 10),
}
ASSUMPTIONS = dict(visits_per_case=1.2, admission_fraction=0.12, stay_days=3,
                   kits_per_visit=0.5, medicine_units_per_visit=1)
RESOURCES = ("available_beds", "diagnostic_kits", "medicine_units")


def consecutive(rows):
    return all((date.fromisoformat(b["date"]) - date.fromisoformat(a["date"])).days == 1
               for a, b in zip(rows, rows[1:]))


def weather_metrics(rows):
    temp, humidity, rain = [[r[key] for r in rows] for key in MEASURES]
    longest = streak = 0
    for index, value in enumerate(temp):
        if index and not consecutive(rows[index-1:index+1]):
            streak = 0
        streak = streak + 1 if value >= HOT_C else 0
        longest = max(longest, streak)
    week = None
    trend = None
    if len(rows) >= 7 and consecutive(rows[-7:]):
        week = dict(mean_c=round(mean(temp[-7:]), 2), humidity_pct=round(mean(humidity[-7:]), 2),
                    rain_mm=round(sum(rain[-7:]), 2), hot_days=sum(t >= HOT_C for t in temp[-7:]))
    if len(rows) >= 14 and consecutive(rows[-14:]):
        trend = {key: round(mean(values[-7:]) - mean(values[-14:-7]), 2)
                 for key, values in zip(MEASURES, [temp, humidity, rain])}
    return dict(period=[rows[0]["date"], rows[-1]["date"]], records=len(rows),
                average_c=round(mean(temp), 2), maximum_c=max(temp), minimum_c=min(temp),
                average_humidity_pct=round(mean(humidity), 2), maximum_humidity_pct=max(humidity),
                total_rain_mm=round(sum(rain), 2), average_rain_mm=round(mean(rain), 2),
                heavy_rain_days=sum(x >= HEAVY_MM for x in rain), heavy_threshold_mm=HEAVY_MM,
                longest_hot_streak_days=longest, hot_threshold_c=HOT_C,
                last_seven_days=week, weekly_change_in_daily_means=trend)


def weekly(series):
    previous, current = series[-2:]
    history = [v for v in series[:-1] if v is not None]
    growth = None
    trend = "unavailable"
    if previous is not None and current is not None:
        if previous > 0:
            growth = round(100 * (current - previous) / previous, 2)
        trend = "stable" if current == previous else ("increasing" if current > previous else "decreasing")
    return dict(current=current, previous=previous, growth_pct=growth, trend=trend,
                growth_note="No percentage with zero or missing denominator or missing count" if growth is None else None,
                historical_average=round(mean(history), 2) if history else None,
                three_week_average=round(mean(series[-3:]), 2) if None not in series[-3:] else None,
                weeks_reported=len(series) - series.count(None))


def clamp(value):
    return min(1, max(0, value)) if value is not None else None


def score_disease(key, week, cases):
    history = cases["historical_average"]
    excess = None
    if history and cases["current"] is not None:
        excess = cases["current"] / history - 1
    values = [week["rain_mm"] / 140 if week else None,
              (week["humidity_pct"] - 40) / 50 if week else None,
              (week["mean_c"] - 25) / 20 if week else None,
              week["hot_days"] / 7 if week else None,
              cases["growth_pct"] / 100 if cases["growth_pct"] is not None else None, excess]
    weights = dict(zip(FACTORS, WEIGHTS[key]))
    features = {name: clamp(v) for name, v in zip(FACTORS, values) if weights[name]}
    missing = [k for k, v in features.items() if v is None]
    usable = sum(weights[k] for k in features if k not in missing)
    points = {k: round(100 * v * weights[k] / usable, 3)
              for k, v in features.items() if v is not None}
    score = min(100, round(sum(points.values()), 1)) if usable else None
    band = next((name for threshold, name in BANDS if score is not None and score >= threshold), "Unavailable")
    return dict(score=score, band=band, contributions=points, normalized_factors=features,
                weights=weights, missing=missing, available_weight_pct=round(100 * usable / sum(weights.values()), 1),
                limitation="Illustrative index from simulated inputs. No clinical validation or probability interpretation.")


def detect(rows, cases, warnings):
    findings = [{"reason": "Data quality", "evidence": message} for message in warnings]
    tested = 0
    for i in range(7, len(rows)):
        window = rows[i-7:i+1]
        if not consecutive(window):
            continue
        tested += 1
        for field in ("rain_mm", "temperature_c"):
            past = [r[field] for r in window[:-1]]
            value = rows[i][field]
            deviation = pstdev(past)
            if value > mean(past) + Z_LIMIT * deviation:
                findings.append(dict(reason=f"{field} exceeds prior week mean + {Z_LIMIT} standard deviations",
                                     date=rows[i]["date"], value=value, mean=round(mean(past), 2),
                                     sd=round(deviation, 2)))
    for key, series in cases.items():
        result = weekly(series)
        if (result["growth_pct"] is not None and result["growth_pct"] >= GROWTH_ALERT
                or result["previous"] == 0 and result["current"]):
            findings.append(dict(reason=f"{key} weekly increase from zero or at least {GROWTH_ALERT}%",
                                 previous=result["previous"], current=result["current"],
                                 growth_pct=result["growth_pct"]))
    return dict(findings=findings, weather_windows_checked=tested,
                limitations=[] if tested else ["Need eight consecutive daily records"])


def project(diseases):
    estimates = {}
    for key, data in diseases.items():
        recent = data["current"]
        if recent is None:
            return {"status": "unavailable", "reason": "Incomplete latest case reports", "required": None}
        moving = data["three_week_average"]
        projected = recent if moving is None else max(0, recent + (recent - moving) / 2)
        estimates[key] = round(projected, 2)
    visits = ceil(sum(estimates.values()) * ASSUMPTIONS["visits_per_case"])
    admissions = ceil(visits * ASSUMPTIONS["admission_fraction"])
    required = dict(available_beds=ceil(admissions * ASSUMPTIONS["stay_days"] / 7),
                    diagnostic_kits=ceil(visits * ASSUMPTIONS["kits_per_visit"]),
                    medicine_units=ceil(visits * ASSUMPTIONS["medicine_units_per_visit"]))
    return dict(status="simulated scenario estimate", horizon_days=7,
                formula="Latest cases + half the difference from the three-week mean, floored at zero. Use latest alone if history is short. Round resource counts up.",
                assumptions=ASSUMPTIONS, projected_cases=estimates, clinic_visits=visits,
                admissions=admissions, simultaneous_beds=required["available_beds"], required=required)


def gaps(stock, required):
    if not stock or not required:
        return dict(status="unavailable", shortages=None, priorities=[])
    deficits = {key: max(0, required[key] - stock[key]) for key in RESOURCES}
    priorities = [key for key in RESOURCES if deficits[key]]
    priorities.sort(key=lambda k: deficits[k] / required[k], reverse=True)
    return dict(status="simulated", shortages=deficits, priorities=priorities,
                basis="Largest unmet fraction of projected needs first. Human review only.")

