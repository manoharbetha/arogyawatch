"""Run all unit tests in local mode even when a developer has configured Supabase."""
import os
import unittest
from unittest.mock import patch


if __name__ == "__main__":
    for name in ("AROGYA_ENV", "AROGYA_ORIGIN", "SUPABASE_URL", "SUPABASE_DB_URL",
                 "SUPABASE_PUBLISHABLE_KEY", "SUPABASE_DB_CA"):
        os.environ.pop(name, None)
    with patch("dotenv.dotenv_values", return_value={}):
        suite = unittest.defaultTestLoader.discover(".")
        result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not result.wasSuccessful())
