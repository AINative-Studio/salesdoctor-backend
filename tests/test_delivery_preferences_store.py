"""SD-58: As a team member, I want Slack delivery I can turn off, so
that I don't get noise I don't want.

Direct store-level coverage for app/stores/delivery_preferences.py's
`get_delivery_preference`. No router or job currently calls this read
function directly (app/routers/members.py only ever writes through
`set_delivery_preference`, and app/jobs/daily_moves_delivery.py reads
through the separate `enabled_preferences_for_company` list instead), so
it has no coverage anywhere else in the suite despite being a real,
exported part of this store's API.
"""
from app.stores.delivery_preferences import (
    delivery_preferences_store,
    get_delivery_preference,
    set_delivery_preference,
)


def setup_function():
    delivery_preferences_store.clear()


def teardown_function():
    delivery_preferences_store.clear()


def test_get_delivery_preference_returns_none_when_never_set():
    """A member who has never saved a delivery preference has no row to
    return — None, not a fabricated default."""
    result = get_delivery_preference("company-a", "member-1")
    assert result is None


def test_get_delivery_preference_returns_the_saved_preference():
    set_delivery_preference(
        "company-a", "member-1", enabled=True, slack_channel="D-sales"
    )

    result = get_delivery_preference("company-a", "member-1")

    assert result is not None
    assert result.company_id == "company-a"
    assert result.member_id == "member-1"
    assert result.enabled is True
    assert result.slack_channel == "D-sales"


def test_get_delivery_preference_is_scoped_strictly_by_company_id():
    """Row-level security: a member_id that belongs to a different
    company must never resolve through another company's bucket, even
    when the member_id string happens to collide."""
    set_delivery_preference(
        "company-a", "member-1", enabled=True, slack_channel="D-a-channel"
    )

    result = get_delivery_preference("company-b", "member-1")

    assert result is None
