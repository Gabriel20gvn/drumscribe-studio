"""Package only the allowlisted experimental source files, never user media."""
import argparse
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
FILES = ["app.py", "probe_models.py", "requirements.txt", "packages.txt", "README.md"]
SHARED = ["processor.py", "drum_timing.py"]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("output", type=Path)
    args = p.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    for name in FILES:
        shutil.copy2(HERE / name, out / name)
    for name in SHARED:
        shutil.copy2(REPO / name, out / name)
    assert sorted(p.name for p in out.iterdir()) == sorted(FILES + SHARED)


if __name__ == "__main__":
    main()
