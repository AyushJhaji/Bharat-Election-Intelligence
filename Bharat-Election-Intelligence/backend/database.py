"""
SQLite connection utilities and dynamic multi-dimension filter query builder.
Supports filtering by year, state, party, gender, constituency, poll_type, and assembly_no (Lok Sabha).
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "elections.db"

BASE_JOIN = """
FROM results r
JOIN elections e ON r.election_id = e.election_id
JOIN states s ON r.state_id = s.state_id
JOIN constituencies c ON r.constituency_id = c.constituency_id
JOIN parties p ON r.party_id = p.party_id
"""


@contextmanager
def get_db() -> Iterator[sqlite3.Connection]:
    """Yield a SQLite connection configured with Row dictionary access."""
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def _parse_csv_param(val: str | None) -> list[str]:
    if not val:
        return []
    return [v.strip() for v in str(val).split(",") if v.strip() and v.strip().lower() != "all"]


def build_where_clause(
    *,
    year: str | None = None,
    state: str | None = None,
    party: str | None = None,
    gender: str | None = None,
    constituency: str | None = None,
    poll_type: str | None = None,
    assembly_no: int | None = None,
    exclude_nota: bool = True,
    general_only: bool = False,
) -> tuple[str, list[Any]]:
    """
    Build a parameterized SQL WHERE clause for all dashboard filters:
    year, state, party, gender, constituency, poll_type ('all'|'general'|'bye'), assembly_no.
    """
    clauses: list[str] = []
    params: list[Any] = []

    if exclude_nota:
        clauses.append("r.is_nota = 0")

    if assembly_no is not None:
        clauses.append("e.assembly_no = ?")
        params.append(int(assembly_no))

    pt = (poll_type or "").strip().lower()
    if pt == "general":
        clauses.append("r.poll_no = 0")
    elif pt == "bye":
        clauses.append("r.poll_no > 0")

    years = _parse_csv_param(year)
    int_years = [int(y) for y in years if y.isdigit()]
    if int_years:
        placeholders = ",".join("?" for _ in int_years)
        clauses.append(f"r.year IN ({placeholders})")
        params.extend(int_years)
        if general_only and pt != "bye":
            clauses.append("(r.poll_no = 0 OR e.has_general_poll = 0)")
    elif general_only and pt == "":
        clauses.append("r.poll_no = 0")

    states = _parse_csv_param(state)
    if states:
        placeholders = ",".join("?" for _ in states)
        clauses.append(f"s.state_name IN ({placeholders})")
        params.extend(states)

    parties = _parse_csv_param(party)
    if parties:
        upper_parties = [p_item.upper() for p_item in parties]
        placeholders = ",".join("?" for _ in upper_parties)
        clauses.append(f"p.party_code IN ({placeholders})")
        params.extend(upper_parties)

    genders = _parse_csv_param(gender)
    if genders:
        placeholders = ",".join("?" for _ in genders)
        clauses.append(f"r.sex IN ({placeholders})")
        params.extend(genders)

    const_val = (constituency or "").strip()
    if const_val and const_val.lower() != "all":
        clauses.append("LOWER(c.constituency_name) LIKE LOWER(?)")
        params.append(f"%{const_val}%")

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    return where_sql, params
