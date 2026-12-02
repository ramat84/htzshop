import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ["docker", "compose"]
SQL_CLIENT = [*COMPOSE, "exec", "-T", "db", "/srv/app/scripts/csv_importer_client.sh"]
DB_HOST = os.environ.get("DB_HOST", "127.0.0.1")
DB_PORT = int(os.environ.get("DB_PORT", "3306"))
DB_USER = os.environ.get("DB_USER", "htzshop_reader")
DB_PASSWORD = os.environ.get("DB_PASSWORD", "")


def sql(query: str) -> str:
    project = os.environ.get("COMPOSE_PROJECT_NAME", "")
    if not project.startswith("htzshop-db-verify-search-"):
        raise RuntimeError("A disposable search optimization test project is required")
    result = subprocess.run(
        SQL_CLIENT, cwd=ROOT, input=query + "\n", text=True, encoding="utf-8",
        capture_output=True, check=True, timeout=60,
    )
    return result.stdout.rstrip("\n")
