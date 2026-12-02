"""
app/config.py - where the web app reads and writes its files (Person 4, Manisha).

Two ways to run:
  * real mode  - reads Person 1 and Person 2 output files in outputs/ and writes the ledger to
                 ERP_Data.xlsx and database.db in the project folder (the same files Person 3 uses).
  * demo mode  - everything lives in demo_run/ (fictional demo data, safe to delete and rebuild).
                 Start it with:  python -m app.run --demo

Tests call settings.configure(tmp_path) so they never touch real files.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent          # the project folder (where run_inbox.py lives)
load_dotenv(ROOT / ".env")                             # PAPERTRAIL_* settings (and Person 1's keys)


@dataclass
class Settings:
    root: Path = ROOT
    base: Path = ROOT                                   # folder for everything the app writes
    outputs: Path = field(default_factory=lambda: ROOT / "outputs")  # Person 1 + 2 output files
    mode: str = os.getenv("PAPERTRAIL_MODE", "agent")   # Person 1 mode: agent / single / rules
    suffix: str = os.getenv("PAPERTRAIL_SUFFIX", "")    # "" = sample inbox, "_gmail", "_unseen"
    demo: bool = False
    reviewer: str = os.getenv("PAPERTRAIL_REVIEWER", "owner")
    gmail_drafts: bool = os.getenv("PAPERTRAIL_GMAIL_DRAFTS", "0") == "1"
    gmail_send: bool = os.getenv("PAPERTRAIL_GMAIL_SEND", "0") == "1"   # real sending from the app

    # --- files the app writes (derived from base) ---
    @property
    def workbook(self) -> Path:          # Person 3's ledger (Mandana: sheets.py uses ERP_Data.xlsx)
        return self.base / "ERP_Data.xlsx"

    @property
    def log_db(self) -> Path:            # Person 3's action log (Mandana: logger.py uses database.db)
        return self.base / "database.db"

    @property
    def projects_dir(self) -> Path:      # filed documents: Projects/<Project>/Receipts|Quotes
        return self.base / "Projects"

    @property
    def registry_file(self) -> Path:     # the project list; demo runs and tests use their own copy
        return self.base / "project_registry.json" if self.demo else ROOT / "project_registry.json"

    @property
    def state_dir(self) -> Path:         # the app's own state: review queue + LangGraph checkpoints
        return self.base / "app_state"

    @property
    def uploads_dir(self) -> Path:
        return self.state_dir / "uploads"

    def configure(self, base: Path, outputs: Path | None = None, demo: bool = False,
                  suffix: str | None = None, mode: str | None = None):
        self.base = Path(base)
        self.outputs = Path(outputs) if outputs else self.base / "outputs"
        self.demo = demo
        if suffix is not None:
            self.suffix = suffix
        if mode is not None:
            self.mode = mode
        self.state_dir.mkdir(parents=True, exist_ok=True)
        if demo and not self.registry_file.exists():
            import shutil
            shutil.copy2(ROOT / "project_registry.json", self.registry_file)
        use_registry(self.registry_file)


def use_registry(path: Path) -> None:
    """Point Person 1's and Person 2's code at the project list this run uses (they read it from
    the project folder by default)."""
    import json as _json
    try:
        import project_matching
        project_matching.ROOT = path.parent          # it reads ROOT / "project_registry.json"
        import tools
        tools.REGISTRY[:] = _json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass


settings = Settings()

DEMO_BASE = ROOT / "demo_run"
