"""Run only on a private host behind HTTPS; local loopback in CI."""
import os
from pathlib import Path
from .library_store import SectionStore
from .library_api import create_app
store=SectionStore(os.environ["DRUMSCRIBE_LIBRARY"],os.environ["DRUMSCRIBE_SECTIONS_DB"])
app=create_app(store,os.environ["DRUMSCRIBE_USER"],os.environ["DRUMSCRIBE_PASSWORD"],
               os.environ["DRUMSCRIBE_ORIGIN"],preview_root=Path(__file__).resolve().parents[2])
