"""Preserve empty architectural package directories in Git (no external access)."""
from pathlib import Path

root = Path(__file__).resolve().parents[1]
python_packages = [
    "backend/app/integrations",
    "backend/app/integrations/idp",
    "backend/app/modules/data_source",
    "backend/app/modules/bill",
    "backend/app/modules/annotation",
    "backend/app/modules/evaluation",
    "backend/app/modules/report",
    "backend/app/modules/exception",
    "backend/app/repositories",
    "backend/app/schemas",
]
gitkeep = [
    "frontend/src/assets",
    "frontend/src/components/ImageViewer",
    "frontend/src/components/BillTabs",
    "frontend/src/components/FieldEditor",
    "frontend/src/components/TableEditor",
    "frontend/src/components/StatusTag",
    "frontend/src/components/TaskProgress",
    "frontend/src/views/recognition",
    "frontend/src/views/annotation",
    "frontend/src/views/evaluation",
    "frontend/src/views/reports",
    "frontend/src/views/exceptions",
    "frontend/src/views/settings",
    "tests/integration",
    "tests/e2e",
    "tests/fixtures",
]
created = 0
for directory in python_packages:
    dest = root / directory / "__init__.py"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        dest.write_text("", encoding="utf-8")
        created += 1
for directory in gitkeep:
    dest = root / directory / ".gitkeep"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        dest.write_text("", encoding="utf-8")
        created += 1
print("Structure markers created:", created)
