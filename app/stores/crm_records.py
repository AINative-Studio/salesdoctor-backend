"""In-process CRM-record store, keyed by (company_id, tool, record_type,
external_id).

SD-13 scope only: give each company's synced CRM rows (leads, deals,
meetings, ...) their own bucket, so one company's rows can never be read
back through another company's id — same deliberate in-memory scope as
app/stores/companies.py (SD-02), app/stores/connection_credentials.py
(SD-08) and app/stores/sync_runs.py (SD-11), ahead of a real
dedicated-Postgres table landing with SD-04.

Keying by the external tool's own record id (never a locally generated
one) is what makes a rerun idempotent: `upsert_record` on an id already
seen for that company+tool+record_type overwrites the existing row in
place rather than appending a second copy next to it (AC: "A rerun does
not create duplicates").
"""
from typing import Dict, Tuple

CrmRecordKey = Tuple[str, str, str, str]  # (company_id, tool, record_type, external_id)

crm_records_store: Dict[CrmRecordKey, dict] = {}


def upsert_record(company_id: str, tool: str, record_type: str, external_id: str, data: dict) -> None:
    """Insert a new row, or overwrite an existing one in place by its
    external id. Never appends a duplicate for an id already stored.
    """
    crm_records_store[(company_id, tool, record_type, external_id)] = data


def records_for_company(company_id: str, tool: str | None = None) -> list[dict]:
    """All CRM rows stored for one company (optionally filtered to one
    tool), scoped strictly by company_id — never reachable via another
    company's id.
    """
    return [
        row
        for (c_id, t, _record_type, _external_id), row in crm_records_store.items()
        if c_id == company_id and (tool is None or t == tool)
    ]
