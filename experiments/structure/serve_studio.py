"""Linux/WSL loopback only; explicit noncommercial research opt-in."""
import os
import re
from pathlib import Path
from .studio_api import Studio
from .library_api import create_app
if os.environ.get("DRUMSCRIBE_RESEARCH_ONLY")!="1":raise RuntimeError("Research-only opt-in required")
if os.environ.get("GITHUB_TOKEN"):raise RuntimeError("Do not supply cloud write credentials")
origin=os.environ["DRUMSCRIBE_ORIGIN"]
if not re.fullmatch(r"http://127\.0\.0\.1:\d+",origin):raise RuntimeError("Loopback only")
studio=Studio(os.environ["DRUMSCRIBE_EXPERIMENT_ROOT"],os.environ["DRUMSCRIBE_STRUCTURE_PYTHON"],mode=os.environ.get("DRUMSCRIBE_STUDIO_MODE","split"))
app=create_app(studio.store,os.environ["DRUMSCRIBE_USER"],os.environ["DRUMSCRIBE_PASSWORD"],origin,
               preview_root=Path(__file__).resolve().parents[2],studio=studio)
