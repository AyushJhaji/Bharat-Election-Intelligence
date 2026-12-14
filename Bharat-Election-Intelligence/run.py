"""
Startup entrypoint for Bharat Election Intelligence.
Automatically runs ETL preparation if the SQLite database is missing,
then launches the FastAPI + Uvicorn server.
"""

from __future__ import annotations

import os
from pathlib import Path

import uvicorn

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "elections.db"


def main() -> None:
    if not DB_PATH.exists():
        print("[Startup] SQLite database not found. Running ETL pipeline...")
        from pipeline.prepare_data import main as run_etl

        run_etl()

    port = int(os.environ.get("PORT", "8000"))
    host = os.environ.get("HOST", "127.0.0.1")
    print(f"[Startup] Launching Bharat Election Intelligence at http://{host}:{port}")
    print(f"[Startup] Swagger API Docs available at http://{host}:{port}/docs")
    uvicorn.run("backend.main:app", host=host, port=port, reload=False)


if __name__ == "__main__":
    main()
