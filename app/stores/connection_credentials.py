"""In-process connection-credential store, keyed by (company_id, tool).

SD-08 scope only: give each company's connector credentials their own
bucket, so one company's stored key can never be read, replaced, or
deleted through another company's id — same deliberate in-memory scope as
app/stores/companies.py (SD-02) and app/stores/sync_runs.py (SD-11), ahead
of a real dedicated-Postgres credential_vault table (core's schema, per
this story's "Code to reuse" note) landing with SD-04.

Only the encrypted value and a masked display value are ever stored here
— never the raw key (AC: "never shown again after saving").
"""
from typing import Dict, Tuple, TypedDict


class ConnectionCredential(TypedDict):
    tool: str
    encrypted_value: str
    masked_value: str


connection_credentials_store: Dict[Tuple[str, str], ConnectionCredential] = {}
