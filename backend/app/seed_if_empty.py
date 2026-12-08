"""Seed the demo only when the database has no hospitals yet (used by Docker on start)."""
from sqlalchemy import inspect

from .db import SessionLocal, engine
from .models import Hospital
from . import seed

if __name__ == "__main__":
    empty = not inspect(engine).has_table("hospitals")
    if not empty:
        with SessionLocal() as db:
            empty = db.query(Hospital).count() == 0
    if empty:
        seed.main()
    else:
        print("Database already seeded; skipping.")
