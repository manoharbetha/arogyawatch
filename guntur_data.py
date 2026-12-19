"""District data loader (Guntur by default). All scenarios operate on request-local copies."""
from datetime import date, timedelta
from pathlib import Path
from typing import Annotated, Literal

import pandas as pd
import database
from pydantic import BeforeValidator, BaseModel, ConfigDict, Field, model_validator

ROOT = Path(__file__).resolve().parent
WEATHER = ROOT / "guntur_50_rows.csv"
CASES = ROOT / "data/simulated_guntur_cases.csv"
HOSPITALS = ROOT / "data/simulated_guntur_hospitals.csv"
# The city points are for display and Open-Meteo. Krishna uses Machilipatnam.
POINTS = {"Guntur": (16.31, 80.44), "Krishna": (16.19, 81.14),
          "Visakhapatnam": (17.69, 83.22), "Kurnool": (15.83, 78.04),
          "Nellore": (14.44, 79.99)}
District = Annotated[
    Literal["Guntur", "Krishna", "Visakhapatnam", "Kurnool", "Nellore"],
    BeforeValidator(lambda value: value.title() if isinstance(value, str) else value),
]


def source_paths(district):
    if district not in POINTS:
        raise ValueError("Unsupported district")
    if district == "Guntur":
        return WEATHER, CASES, HOSPITALS
    slug = district.lower()
    return (ROOT / f"{slug}_50_rows.csv", ROOT / f"data/simulated_{slug}_cases.csv",
            ROOT / f"data/simulated_{slug}_hospitals.csv")


Disease = Literal["dengue", "malaria", "chikungunya", "waterborne", "heat_illness"]
DISEASES = ("dengue", "malaria", "chikungunya", "waterborne", "heat_illness")
MEASURES = ("temperature_c", "humidity_pct", "rain_mm")
SUPPLIES = ("total_beds", "occupied_beds", "medicine_units", "diagnostic_kits", "staff_available")


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    mode: Literal["dataset", "heavy_rainfall", "heatwave", "disease_surge",
                  "hospital_shortage", "custom"] = "dataset"
    temperature_c: float | None = Field(None, ge=-50, le=60, description="Custom daily temperature for the last seven days")
    humidity_pct: float | None = Field(None, ge=0, le=100)
    rain_mm: float | None = Field(None, ge=0, le=1000, description="Custom rain per day for the last seven days")
    disease: Disease = "dengue"
    case_count: int | None = Field(None, ge=0, le=1000000, description="Latest weekly count for the selected disease")
    available_beds: int | None = Field(None, ge=0, le=100000)
    medicine_units: int | None = Field(None, ge=0, le=1000000)
    extra_rain_mm: float = Field(35, gt=0, le=500)
    heatwave_c: float = Field(45, ge=40, le=60)
    case_multiplier: float = Field(3, gt=1, le=20)
    remaining_fraction: float = Field(0.05, ge=0, lt=1)

    @model_validator(mode="after")
    def relevant_fields(self):
        allowed = {"dataset": set(), "heavy_rainfall": {"extra_rain_mm"},
                   "heatwave": {"heatwave_c"}, "disease_surge": {"case_multiplier"},
                   "hospital_shortage": {"remaining_fraction"},
                   "custom": {*MEASURES, "case_count", "disease", "available_beds", "medicine_units"}}
        if self.model_fields_set - allowed[self.mode] - {"mode"}:
            raise ValueError("Use only fields for the selected scenario. Choose custom for manual overrides.")
        return self


def clean_weather(frame, district="Guntur"):
    frame = frame.copy()
    required = ["district", "date", "source", *MEASURES]
    missing = sorted(set(required) - set(frame))
    if missing:
        raise ValueError("Missing weather columns: " + ", ".join(missing))
    summary = dict(district=district, filename=source_paths(district)[0].name, total_records=len(frame),
                   available_columns=list(frame), types=frame.dtypes.astype(str).to_dict(),
                   missing_values=int(frame.isna().sum().sum()),
                   missing_by_column=frame.isna().sum().to_dict(),
                   unavailable_features=["cases", "hospital resources", "subdistrict locations", "coordinates"])
    frame["date"] = pd.to_datetime(frame.date, format="%Y-%m-%d", errors="coerce")
    valid = frame.date.notna() & frame.district.eq(district) & frame.source.isin(["simulated", "observed"])
    for key, limits in zip(MEASURES, [(-50, 60), (0, 100), (0, 2000)]):
        frame[key] = pd.to_numeric(frame[key], errors="coerce")
        valid &= frame[key].between(*limits)
    if "state" in frame:
        valid &= frame.state.eq("Andhra Pradesh")
    for flag, limit, operator in [("extreme_heat", "hot_threshold_c", "ge"),
                                  ("extreme_cold", "cold_threshold_c", "le")]:
        if {flag, limit} <= set(frame):
            cutoff = pd.to_numeric(frame[limit], errors="coerce")
            expected = getattr(frame.temperature_c, operator)(cutoff)
            valid &= cutoff.between(-50, 60) & frame[flag].eq(expected)
    valid = valid.fillna(False)
    good = frame[valid].sort_values("date", kind="stable")
    unique = good.drop_duplicates("date")
    warnings = []
    stats = {"invalid_records": int((~valid).sum()), "duplicate_records": len(good) - len(unique),
             "missing_values": summary["missing_values"]}
    if unique.empty:
        raise ValueError(f"No valid {district} daily records")
    dates = unique.date.dt.strftime("%Y-%m-%d").tolist()
    stats["missing_days"] = (unique.date.max() - unique.date.min()).days + 1 - len(unique)
    for name, count in stats.items():
        if count:
            warnings.append(f"{name}: {count}")
    rows = unique[["date", "source", "district", *MEASURES]].copy()
    rows["date"] = dates
    summary.update(stats, valid_records=len(rows), date_range=[dates[0], dates[-1]],
                   source=sorted(set(rows.source)), warnings=warnings,
                   valid_pct=round(100 * len(rows) / len(frame), 1))
    return summary, rows.to_dict("records")


def load_cases(end, warnings, path, frame=None):
    # Anchor to the dataset date so a missing report never becomes a zero.
    weeks = [(date.fromisoformat(end) - timedelta(weeks=i)).isoformat() for i in reversed(range(7))]
    result = {key: [None] * len(weeks) for key in DISEASES}
    if frame is None and path.is_file():
        frame = pd.read_csv(path)
    if frame is not None:
        if "week_end" in frame:
            if frame.week_end.duplicated().any():
                warnings.append("Duplicate case weeks excluded")
            frame = frame.drop_duplicates("week_end", keep=False).set_index("week_end")
            for key in DISEASES:
                if key in frame:
                    for i, value in enumerate(pd.to_numeric(frame[key].reindex(weeks), errors="coerce")):
                        if pd.notna(value) and 0 <= value <= 1000000 and float(value).is_integer():
                            result[key][i] = int(value)
    for key, counts in result.items():
        if None in counts:
            warnings.append(f"{key}: {counts.count(None)} missing or invalid weekly reports")
    return result


def load_hospitals(end, warnings, path, frame=None):
    if frame is None and not path.is_file():
        warnings.append("No hospital file")
        return None
    if frame is None:
        frame = pd.read_csv(path)
    if not {"facility", "as_of", *SUPPLIES} <= set(frame):
        warnings.append("Hospital fields missing")
        return None
    frame = frame[frame.as_of == end]
    values = frame[list(SUPPLIES)].apply(pd.to_numeric, errors="coerce")
    if (frame.empty or frame.facility.duplicated().any() or frame.facility.isna().any()
            or not ((values >= 0) & (values <= 1000000) & (values % 1 == 0)).all().all()
            or (values.occupied_beds > values.total_beds).any() or (values.total_beds == 0).any()):
        warnings.append("Missing, duplicate or invalid facility snapshot. District capacity unavailable.")
        return None
    inventory = values.sum().astype(int).to_dict()
    inventory["available_beds"] = inventory["total_beds"] - inventory["occupied_beds"]
    return inventory


def load_inputs(district="Guntur"):
    weather_file, case_file, hospital_file = source_paths(district)
    weekly = stock = None
    if database.settings.cloud:
        daily, weekly, stock = map(pd.DataFrame, database.district_rows(district))
    else:
        daily = pd.read_csv(weather_file)
    summary, rows = clean_weather(daily, district)
    if database.settings.cloud:
        summary["storage"] = "Supabase PostgreSQL"
        summary["tables"] = ["weather_daily", "cases_weekly", "hospital_snapshots"]
    end = rows[-1]["date"]
    cases = load_cases(end, summary["warnings"], case_file, weekly)
    hospitals = load_hospitals(end, summary["warnings"], hospital_file, stock)
    return dict(dataset_summary=summary, cleaned_data=rows, cases=cases, inventory=hospitals)


def simulate(state, options):
    rows = state["cleaned_data"]
    start = date.fromisoformat(rows[-1]["date"]) - timedelta(days=6)
    changes = []
    for row in rows:
        if date.fromisoformat(row["date"]) < start:
            continue
        before = row.copy()
        if options.mode == "heavy_rainfall":
            row["rain_mm"] = round(row["rain_mm"] + options.extra_rain_mm, 2)
        elif options.mode == "heatwave":
            row["temperature_c"] = max(options.heatwave_c, row["temperature_c"])
        elif options.mode == "custom":
            for field in MEASURES:
                if getattr(options, field) is not None:
                    row[field] = getattr(options, field)
        if row != before:
            changes.append({"date": row["date"], "original": before, "simulated": row.copy()})
    for key, series in state["cases"].items():
        if options.mode == "disease_surge" and series[-1] is not None:
            series[-1] = round(series[-1] * options.case_multiplier)
        if options.mode == "custom" and key == options.disease and options.case_count is not None:
            series[-1] = options.case_count
    stock = state["inventory"]
    if stock is not None:
        if options.mode == "hospital_shortage":
            for key in ("available_beds", "medicine_units", "diagnostic_kits"):
                stock[key] = int(stock[key] * options.remaining_fraction)
        elif options.mode == "custom":
            for key in ("available_beds", "medicine_units"):
                if getattr(options, key) is not None:
                    stock[key] = getattr(options, key)
        if stock["available_beds"] > stock["total_beds"]:
            raise ValueError("Available beds exceed total district capacity")
        stock["occupied_beds"] = stock["total_beds"] - stock["available_beds"]
    elif options.mode == "hospital_shortage" or options.available_beds is not None or options.medicine_units is not None:
        raise ValueError("Hospital scenario requires a valid capacity snapshot")
    return changes
