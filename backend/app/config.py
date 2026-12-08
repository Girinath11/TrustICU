"""Runtime settings, read from environment variables."""
from __future__ import annotations

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
# PhysioNet 2012 once converted (python -m ml.convert_physionet2012), otherwise the bundled MIMIC demo.
_P12 = BACKEND_DIR / "data" / "physionet2012"
DATA_DIR = Path(os.getenv("TRUSTICU_DATA_DIR", _P12 if (_P12 / "icustays.csv").exists() else BACKEND_DIR / "data" / "mimic_demo"))
MODEL_DIR = Path(os.getenv("TRUSTICU_MODEL_DIR", BACKEND_DIR / "models"))
# Built dashboard (frontend/dist copied here) for running without Node or nginx.
STATIC_DIR = Path(os.getenv("TRUSTICU_STATIC_DIR", BACKEND_DIR / "static"))
RUNTIME_DIR = Path(os.getenv("TRUSTICU_RUNTIME_DIR", BACKEND_DIR / "data" / "runtime"))

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{BACKEND_DIR / 'trusticu.db'}")
JWT_SECRET = os.getenv("TRUSTICU_JWT_SECRET", "dev-only-change-me")
JWT_HOURS = int(os.getenv("TRUSTICU_JWT_HOURS", "12"))
CORS_ORIGINS = os.getenv("TRUSTICU_CORS_ORIGINS", "http://localhost:5173").split(",")

# Score each patient once per hour of monitor time.
SCORE_EVERY_MINUTES = int(os.getenv("TRUSTICU_SCORE_EVERY_MINUTES", "60"))
# Same alert kind for the same stay is not repeated within this window (monitor time).
ALERT_COOLDOWN_MINUTES = int(os.getenv("TRUSTICU_ALERT_COOLDOWN_MINUTES", "60"))

# Show the demo accounts on the login page (only accounts at .demo email domains are listed).
DEMO_LOGINS = os.environ.get("TRUSTICU_DEMO_LOGINS", "1") == "1"

# How this server is installed, shown on the Security page:
#   shared      one server for many clinics (each clinic is a tenant with its own encryption key)
#   on_premise  one hospital's own server, inside its network, holding its own master key
DEPLOYMENT = os.getenv("TRUSTICU_DEPLOYMENT", "shared")
# Add the secure-transport headers (HSTS) when the site is served over HTTPS.
HTTPS = os.getenv("TRUSTICU_HTTPS", "0") == "1"
