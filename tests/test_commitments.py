"""SD-90: As a company, I want the coach to remember what we agreed, so
that follow-through is tracked.

Acceptance criteria (issue #97):
- Commitments are saved and listed.
- They can be recalled by date.

Endpoints:
- POST /companies/{id}/commitments
- GET  /companies/{id}/commitments

"Code to reuse" on the issue names core's existing ZeroMemory
remember/recall action (`core`: zeromemory.py, zeromemory_context.py,
services/memory/zeromemory.py). Confirmed real by reading those files
directly. The issue flags an open question: "Not confirmed whether the
existing recall API supports date-range/point-in-time queries natively —
may need extra filtering/indexing if recall is semantic-only." Re-verified
against the live core code in this pass: `ZeroMemory.recall()` supports an
`as_of` point-in-time filter, but that filter only matches memories whose
*graph edges* were valid at a timestamp (it joins through `entity_edges`),
not a plain created_at date-range over memory rows written via
`remember()` with no edges. Recall-by-date is therefore implemented here,
not assumed to exist upstream: each commitment is written to this
service's own company-scoped store (recall-by-date filters that
directly, matching every other company-scoped store in this repo), while
also being mirrored into ZeroMemory via `remember()` (app/connectors/
zeromemory_client.py) so "the coach remembers" is literally true in the
cross-service memory layer the issue calls for -- same thin-wrapper
pattern as app/connectors/slack_send.py and chat_completions.py (SD-58,
SD-73): a real core endpoint, called read-only... except this one IS a
write by design (recording a commitment), same justified exception
slack_send.py documents for its own write call.

Definition of done also covered here:
- Starts with a failing test (this file).
- Read-only connectors: N/A for the write half -- this story's job is
  recording a commitment, not reading an external tool; the ZeroMemory
  mirror call is justified the same way slack_send.py's write call is.
- No AI arithmetic: a commitment is a caller-supplied (text, agreed_date)
  pair; nothing here is computed or inferred by a model.
- Row-level security test passes: commitments are looked up and written
  strictly by company_id, and a dedicated test proves company A's
  commitments are never reachable through company B's id.
"""
from datetime import date

from fastapi.testclient import TestClient

from app.auth.ainative_auth import require_ainative_user
from app.connectors import zeromemory_client as zeromemory_client_module
from app.main import app
from app.stores.commitments import commitments_store
from app.stores.companies import companies_store
from app.stores.investors import investors_store
from app.stores.members import members_store

client = TestClient(app)

OWNER = {
    "status": "READY",
    "email": "owner@example.com",
    "user_id": "11111111-1111-1111-1111-111111111111",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

STRANGER = {
    "status": "READY",
    "email": "stranger@example.com",
    "user_id": "44444444-4444-4444-4444-444444444444",
    "project_id": "proj-1",
    "organization_id": "org-1",
    "auth_method": "api_key",
    "tier": "pro",
    "role": "user",
}

_current_user = OWNER


def _override_verified_user():
    return _current_user


async def _fake_remember(**kwargs):
    """Default no-op ZeroMemory mirror -- a commitment is still saved and
    listed locally even when this succeeds; tests that care about the
    mirror call itself replace this with a spy or a failure."""
    return {"memory_id": "mem-fake", "status": "stored"}


def setup_function():
    global _current_user
    _current_user = OWNER
    companies_store.clear()
    members_store.clear()
    investors_store.clear()
    commitments_store.clear()
    app.dependency_overrides[require_ainative_user] = _override_verified_user


def teardown_function():
    app.dependency_overrides.pop(require_ainative_user, None)
    companies_store.clear()
    members_store.clear()
    investors_store.clear()
    commitments_store.clear()


def _create_company(name="Acme Inc"):
    resp = client.post("/companies", json={"name": name})
    assert resp.status_code == 201
    return resp.json()


def test_a_commitment_can_be_saved(monkeypatch):
    """AC: 'Commitments are saved and listed.'"""
    monkeypatch.setattr(zeromemory_client_module, "remember", _fake_remember)
    company = _create_company()

    resp = client.post(
        f"/companies/{company['id']}/commitments",
        json={"text": "Ship the pricing page by Friday", "agreed_date": "2026-12-18"},
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["text"] == "Ship the pricing page by Friday"
    assert body["agreed_date"] == "2026-12-18"
    assert body["company_id"] == company["id"]
    assert body["recorded_by_email"] == OWNER["email"]


def test_saved_commitments_are_listed(monkeypatch):
    """AC: 'Commitments are saved and listed.'"""
    monkeypatch.setattr(zeromemory_client_module, "remember", _fake_remember)
    company = _create_company()

    client.post(
        f"/companies/{company['id']}/commitments",
        json={"text": "Call the top 5 churned accounts", "agreed_date": "2026-12-01"},
    )
    client.post(
        f"/companies/{company['id']}/commitments",
        json={"text": "Finalize the Q1 hiring plan", "agreed_date": "2026-12-10"},
    )

    resp = client.get(f"/companies/{company['id']}/commitments")

    assert resp.status_code == 200
    texts = {c["text"] for c in resp.json()["commitments"]}
    assert texts == {"Call the top 5 churned accounts", "Finalize the Q1 hiring plan"}


def test_commitments_can_be_recalled_by_date(monkeypatch):
    """AC: 'They can be recalled by date.'"""
    monkeypatch.setattr(zeromemory_client_module, "remember", _fake_remember)
    company = _create_company()

    client.post(
        f"/companies/{company['id']}/commitments",
        json={"text": "Agreed on Dec 1st", "agreed_date": "2026-12-01"},
    )
    client.post(
        f"/companies/{company['id']}/commitments",
        json={"text": "Agreed on Dec 10th", "agreed_date": "2026-12-10"},
    )
    client.post(
        f"/companies/{company['id']}/commitments",
        json={"text": "Agreed on Dec 18th", "agreed_date": "2026-12-18"},
    )

    resp = client.get(
        f"/companies/{company['id']}/commitments",
        params={"agreed_date": "2026-12-10"},
    )

    assert resp.status_code == 200
    texts = {c["text"] for c in resp.json()["commitments"]}
    assert texts == {"Agreed on Dec 10th"}


def test_commitments_can_be_recalled_by_date_range(monkeypatch):
    """AC: 'They can be recalled by date.' A range covers the common
    'what did we agree on this past week' recall case, not just one
    exact day."""
    monkeypatch.setattr(zeromemory_client_module, "remember", _fake_remember)
    company = _create_company()

    client.post(
        f"/companies/{company['id']}/commitments",
        json={"text": "Too early", "agreed_date": "2026-11-01"},
    )
    client.post(
        f"/companies/{company['id']}/commitments",
        json={"text": "In range start", "agreed_date": "2026-12-01"},
    )
    client.post(
        f"/companies/{company['id']}/commitments",
        json={"text": "In range end", "agreed_date": "2026-12-10"},
    )
    client.post(
        f"/companies/{company['id']}/commitments",
        json={"text": "Too late", "agreed_date": "2026-12-20"},
    )

    resp = client.get(
        f"/companies/{company['id']}/commitments",
        params={"agreed_from": "2026-12-01", "agreed_to": "2026-12-10"},
    )

    assert resp.status_code == 200
    texts = {c["text"] for c in resp.json()["commitments"]}
    assert texts == {"In range start", "In range end"}


def test_create_commitment_mirrors_into_zeromemory(monkeypatch):
    """The coach must actually remember what was agreed -- this story's
    own title -- so creating a commitment calls core's real ZeroMemory
    remember() action (app/connectors/zeromemory_client.py), not just
    this service's local store."""
    calls = []

    async def _spy_remember(**kwargs):
        calls.append(kwargs)
        return {"memory_id": "mem-123", "status": "stored"}

    monkeypatch.setattr(zeromemory_client_module, "remember", _spy_remember)
    company = _create_company()

    resp = client.post(
        f"/companies/{company['id']}/commitments",
        json={"text": "Mirror me into ZeroMemory", "agreed_date": "2026-12-18"},
    )

    assert resp.status_code == 201
    assert len(calls) == 1
    assert calls[0]["content"] == "Mirror me into ZeroMemory"
    assert calls[0]["entity_id"] == company["id"]
    assert calls[0]["namespace"] == f"project:{company['id']}"


def test_create_commitment_still_saved_locally_when_zeromemory_mirror_fails(monkeypatch):
    """A failure to mirror into ZeroMemory must never silently lose the
    commitment itself -- it is still saved and listed locally, matching
    code-quality.md's structural guarantees over a single remote call."""

    async def _failing_remember(**kwargs):
        raise zeromemory_client_module.ZeroMemoryError("core is down")

    monkeypatch.setattr(zeromemory_client_module, "remember", _failing_remember)
    company = _create_company()

    resp = client.post(
        f"/companies/{company['id']}/commitments",
        json={"text": "Still saved even if the mirror fails", "agreed_date": "2026-12-18"},
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["zeromemory_mirrored"] is False

    list_resp = client.get(f"/companies/{company['id']}/commitments")
    texts = {c["text"] for c in list_resp.json()["commitments"]}
    assert "Still saved even if the mirror fails" in texts


def test_commitments_require_authentication(monkeypatch):
    monkeypatch.setattr(zeromemory_client_module, "remember", _fake_remember)
    company = _create_company()
    app.dependency_overrides.pop(require_ainative_user, None)

    resp = client.get(f"/companies/{company['id']}/commitments")

    assert resp.status_code == 401


def test_commitments_404_for_unknown_company():
    resp = client.get("/companies/does-not-exist/commitments")
    assert resp.status_code == 404


def test_create_commitment_rejects_empty_text(monkeypatch):
    monkeypatch.setattr(zeromemory_client_module, "remember", _fake_remember)
    company = _create_company()

    resp = client.post(
        f"/companies/{company['id']}/commitments",
        json={"text": "", "agreed_date": "2026-12-18"},
    )

    assert resp.status_code == 422


def test_commitments_are_scoped_to_their_own_company_row_level_security(monkeypatch):
    """Row-level security: a commitment saved on company A must never be
    readable through company B's id."""
    monkeypatch.setattr(zeromemory_client_module, "remember", _fake_remember)
    company_a = _create_company("Acme Inc")
    company_b = _create_company("Beta Co")

    client.post(
        f"/companies/{company_a['id']}/commitments",
        json={"text": "Only Acme agreed to this", "agreed_date": "2026-12-18"},
    )

    resp_b = client.get(f"/companies/{company_b['id']}/commitments")

    assert resp_b.status_code == 200
    texts_b = {c["text"] for c in resp_b.json()["commitments"]}
    assert "Only Acme agreed to this" not in texts_b


def test_a_company_member_who_is_not_owner_can_still_list_commitments(monkeypatch):
    """Commitments are a normal company 'numbers' read: any current
    member may list them, same access model as SD-81's KPI trend
    endpoint (app.stores.investors.can_read_company) -- not restricted to
    the creator alone."""
    global _current_user
    monkeypatch.setattr(zeromemory_client_module, "remember", _fake_remember)
    company = _create_company()
    client.post(
        f"/companies/{company['id']}/commitments",
        json={"text": "Agreed with the whole team", "agreed_date": "2026-12-18"},
    )

    member_id = list(members_store[company["id"]].keys())[0]
    members_store[company["id"]][member_id]["email"] = OWNER["email"]
    another_member_id = "member-2"
    members_store[company["id"]][another_member_id] = {
        "id": another_member_id,
        "user_id": STRANGER["user_id"],
        "email": STRANGER["email"],
        "role": "Sales",
    }

    _current_user = STRANGER
    resp = client.get(f"/companies/{company['id']}/commitments")

    assert resp.status_code == 200
    texts = {c["text"] for c in resp.json()["commitments"]}
    assert "Agreed with the whole team" in texts


def test_an_unrelated_authenticated_user_cannot_read_commitments(monkeypatch):
    global _current_user
    monkeypatch.setattr(zeromemory_client_module, "remember", _fake_remember)
    company = _create_company()
    client.post(
        f"/companies/{company['id']}/commitments",
        json={"text": "Private to this company", "agreed_date": "2026-12-18"},
    )

    _current_user = STRANGER
    resp = client.get(f"/companies/{company['id']}/commitments")

    assert resp.status_code == 403
