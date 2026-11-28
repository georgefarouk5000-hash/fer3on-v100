import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

TARGET_DIRS = [
    "__pycache__",
    ".pytest_cache",
]


def clean_repo() -> int:
    removed = []
    for rel in TARGET_DIRS:
        path = ROOT / rel
        if path.is_dir():
            resolved_path = path.resolve()
            if ROOT not in resolved_path.parents:
                raise ValueError(f"Refusing to clean path outside repository: {rel}")
            shutil.rmtree(resolved_path)
            removed.append(str(path.relative_to(ROOT)))

    print("Cleaned repository artifacts:")
    for item in removed:
        print(f" - {item}")
    return 0


if __name__ == "__main__":
    raise SystemExit(clean_repo())
