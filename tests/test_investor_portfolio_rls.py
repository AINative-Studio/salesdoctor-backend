"""SD-82a: As a developer, I want a row-level security policy for
"companies that invited me," so that an investor's cross-company read is
as safe as a company's own single-tenant read.

Narrowed scope per docs/gap-analysis.md's "Proposed splits" section (and
issue #89's comment recording it) -- same precedent as SD-80/80a (#87,
PR #132): the original SD-82 (3pts) bundled this RLS policy/data-model
problem with the portfolio-list endpoint that reads through it. This story
is only the data-layer policy: `companies_invited_into(email)` must return
exactly the companies that explicitly invited one investor, and must never
leak another investor's companies, before any real investor account or
endpoint touches it. The endpoint itself (`GET /portfolio`) is SD-82b,
which depends on this story's function and is explicitly not built here.

Row-level security note: this is the *inverted* tenant case the gap
analysis calls out (SD-80/82/84) -- an investor reads across a company
boundary by design, the opposite of the normal single-tenant pattern SD-04
tests for. Per .ainative/rules/code-quality.md, the isolation test is the
deliverable, not an afterthought: it must prove the inversion is safe (an
investor sees only what explicitly invited them, zero others), not merely
that auth exists.
"""
from app.stores.companies import companies_store
from app.stores.investors import companies_invited_into, investors_store
from app.stores.members import members_store


def setup_function():
    companies_store.clear()
    members_store.clear()
    investors_store.clear()


def teardown_function():
    companies_store.clear()
    members_store.clear()
    investors_store.clear()


def _make_company(company_id: str, name: str) -> None:
    companies_store[company_id] = {
        "id": company_id,
        "name": name,
        "owner_user_id": "owner",
        "owner_email": "owner@example.com",
    }


def _invite(company_id: str, email: str) -> str:
    investor_id = f"inv-{company_id}-{email}"
    investors_store.setdefault(company_id, {})[investor_id] = {
        "id": investor_id,
        "email": email,
        "invited_by_user_id": "owner",
    }
    return investor_id


def test_investor_sees_only_the_companies_that_invited_them():
    _make_company("company-a", "Acme Inc")
    _make_company("company-b", "Beta Co")
    _make_company("company-c", "Gamma LLC")
    _invite("company-a", "investor@fund.com")
    _invite("company-c", "investor@fund.com")
    # company-b never invites this investor.

    result = companies_invited_into("investor@fund.com")

    ids = {c["id"] for c in result}
    assert ids == {"company-a", "company-c"}
    assert "company-b" not in ids


def test_investor_with_zero_invitations_gets_zero_companies():
    _make_company("company-a", "Acme Inc")

    result = companies_invited_into("nobody@fund.com")

    assert result == []


def test_two_investors_never_see_each_others_portfolios_row_level_security():
    """The core isolation guarantee: investor X's identity must never
    surface a company that invited investor Y but not X, even when both
    investors' invitations live in the same process-wide store and even
    when both are invited into overlapping companies otherwise."""
    _make_company("company-a", "Acme Inc")
    _make_company("company-b", "Beta Co")
    _make_company("company-c", "Shared Co")

    _invite("company-a", "investor-x@fund.com")
    _invite("company-b", "investor-y@fund.com")
    _invite("company-c", "investor-x@fund.com")
    _invite("company-c", "investor-y@fund.com")

    x_portfolio = {c["id"] for c in companies_invited_into("investor-x@fund.com")}
    y_portfolio = {c["id"] for c in companies_invited_into("investor-y@fund.com")}

    assert x_portfolio == {"company-a", "company-c"}
    assert y_portfolio == {"company-b", "company-c"}
    # Neither investor's exclusive company leaks into the other's view.
    assert "company-b" not in x_portfolio
    assert "company-a" not in y_portfolio


def test_revoked_investor_no_longer_sees_the_company_in_their_portfolio():
    """Revocation (SD-80a) must be reflected immediately in the
    cross-company view too, not just in the single-company read path
    SD-81 already covers -- same live-check guarantee, applied here."""
    _make_company("company-a", "Acme Inc")
    investor_id = _invite("company-a", "investor@fund.com")

    assert "company-a" in {c["id"] for c in companies_invited_into("investor@fund.com")}

    del investors_store["company-a"][investor_id]

    assert companies_invited_into("investor@fund.com") == []


def test_company_member_who_is_not_an_invited_investor_sees_no_portfolio():
    """Being a member of a company (the normal, non-inverted case) grants
    no cross-company investor view by itself -- membership and investor
    invitation are deliberately distinct, unrelated grants."""
    _make_company("company-a", "Acme Inc")
    members_store["company-a"] = {
        "m1": {"id": "m1", "user_id": "u1", "email": "member@acme.com", "role": "Executive"}
    }

    result = companies_invited_into("member@acme.com")

    assert result == []


def test_unknown_company_id_referenced_by_a_stale_investor_row_is_skipped_not_crashed():
    """Defensive: if an investor row ever outlives its company (e.g. a
    company deleted without cascading, not currently possible via any
    endpoint but not structurally prevented either), the policy must not
    leak a phantom company or raise -- it simply omits it."""
    _invite("ghost-company", "investor@fund.com")

    result = companies_invited_into("investor@fund.com")

    assert result == []
