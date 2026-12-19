"""Optional operator command to create baseline reports from the configured database."""
import database
from guntur_data import POINTS, Scenario
from health_api import run_analysis


def main():
    if not database.settings.cloud:
        raise SystemExit("Configure Supabase staging first. The local dashboard creates reports on demand.")
    if not database.check_seed(POINTS):
        raise SystemExit("Missing demo inputs. Check supabase/verify.sql first.")
    for name in POINTS:
        report = run_analysis(name, Scenario())
        print(name, report["report_id"], report["pending_reviews"], "pending reviews")


if __name__ == "__main__":
    try:
        main()
    finally:
        if database.pool.cache_info().currsize:
            database.pool().close()
            database.pool.cache_clear()
