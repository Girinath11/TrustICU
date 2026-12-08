import os
import sys
import tempfile
from pathlib import Path

# Each test run gets its own SQLite file; set before the app is imported.
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["TRUSTICU_KEY_FILE"] = f"{_tmp}/master.key"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
