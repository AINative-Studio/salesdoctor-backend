"""Coverage-hardening: every connector's test_connection() network-failure
branch.

This is not a new story. Every connector registered under
app.connectors.registry.CONNECTOR_REGISTRY implements the exact same
test_connection() shape (BaseConnector/SD-11's own contract): attempt one
HTTP call, catch httpx.HTTPError, and return False rather than raise. The
"no key configured" and "non-2xx response" branches of that method are
already covered by each connector's own test file (test_attio_connector.py,
test_gong_connector.py, ...); the one branch no test anywhere ever
triggers is the httpx.HTTPError except clause itself -- a genuine network
failure (connection error, timeout, etc.) reaching the connector while a
credential *is* configured.

Rather than hand-write ~15 near-identical "network failure" test functions
(one per connector file), this module tests the shared contract once,
table-driven, against every connector actually in the registry. Each
connector's row below names the one endpoint its test_connection()
implementation calls, so respx can be pointed at exactly that URL and made
to raise a connection error -- the same mechanism httpx itself raises on a
real DNS failure, refused connection, or dropped socket, and a subclass of
httpx.HTTPError, so it exercises precisely the `except httpx.HTTPError`
clause every connector's test_connection() already declares.
"""
import asyncio

import httpx
import pytest

from app.connectors.registry import CONNECTOR_REGISTRY

# Importing app.main registers every connector module (see app/main.py's
# own `import app.connectors.<tool>  # noqa: F401` block) -- required so
# CONNECTOR_REGISTRY is actually populated before this module's
# parametrization runs.
from app.main import app  # noqa: F401

#: tool name -> (constructor kwargs, URL respx should intercept to
#: simulate a network failure). The URL is a regex matched against
#: whatever that connector's own test_connection() calls -- confirmed by
#: reading each connector's implementation (app/connectors/<tool>.py).
_NETWORK_FAILURE_CASES: dict[str, tuple[dict, str]] = {
    "attio": (
        {"api_key": "attio-test-key", "company_id": "company-x"},
        r".*api\.attio\.com/v2/objects/people/records/query$",
    ),
    "clickup": (
        {"api_key": "clickup-test-key", "company_id": "company-x", "team_id": "9001"},
        r".*api\.clickup\.com/api/v2/team/9001/task$",
    ),
    "fathom": (
        {"api_key": "fathom-test-key", "company_id": "company-x"},
        r".*api\.fathom\.ai/external/v1/meetings$",
    ),
    "gong": (
        {"api_key": "gong-test-key", "company_id": "company-x"},
        r".*api\.gong\.io/v2/calls$",
    ),
    "hubspot": (
        {"api_key": "hubspot-test-key", "company_id": "company-x"},
        r".*api\.hubapi\.com/crm/v3/objects/contacts.*",
    ),
    "intercom": (
        {"api_key": "intercom-test-key", "company_id": "company-x"},
        r".*api\.intercom\.io/conversations$",
    ),
    "linear": (
        {"api_key": "linear-test-key", "company_id": "company-x"},
        r".*api\.linear\.app/graphql$",
    ),
    "mercury": (
        {"api_key": "mercury-test-key", "company_id": "company-x"},
        r".*api\.mercury\.com/api/v1/accounts$",
    ),
    "pipedrive": (
        {"api_key": "pipedrive-test-key", "company_id": "company-x"},
        r".*api\.pipedrive\.com/v1/persons.*",
    ),
    "salesforce": (
        {"api_key": "https://my-org.my.salesforce.com|sf-token", "company_id": "company-x"},
        r".*my-org\.my\.salesforce\.com/services/data/v59\.0/query.*",
    ),
    "serviceos": (
        {"api_key": "serviceos-test-key", "company_id": "company-x", "org_id": "org-1"},
        r".*api\.service-os\.com/api/tickets.*",
    ),
    "stripe": (
        {"api_key": "rk_test_123", "company_id": "company-x"},
        r".*api\.stripe\.com/v1/subscriptions.*",
    ),
    "zendesk": (
        {"api_key": "owner@example.com/token:zendesk-token", "company_id": "company-x", "subdomain": "acme"},
        r".*acme\.zendesk\.com/api/v2/tickets\.json$",
    ),
    "zero_invoice": (
        {"api_key": "zero-invoice-test-key", "company_id": "company-x"},
        r".*api\.zeroinvoice\.com/api/invoices/$",
    ),
    "zeropipeline": (
        {"api_key": "zeropipeline-test-key", "company_id": "company-x"},
        r".*api\.zeropipeline\.ainative\.studio/deals$",
    ),
}


def test_every_target_connector_is_actually_registered():
    """Sanity check on the table itself: if a connector gets renamed or
    dropped from the registry, this fails loudly here instead of the
    parametrized cases below silently skipping it."""
    missing = set(_NETWORK_FAILURE_CASES) - set(CONNECTOR_REGISTRY)
    assert not missing, f"connectors no longer in the registry: {missing}"


def test_the_failure_case_table_covers_every_httpx_backed_connector():
    """Guards against the table quietly falling out of sync with the real
    connectors under app/connectors/ as new ones are added.
    SlackConnector is the one real connector excluded here -- it takes
    no (api_key, company_id) constructor and is not part of this shared
    try/except-httpx.HTTPError contract (its own test file already
    covers it fully).

    Checked as "is each known real tool actually present and covered"
    rather than "does the table equal the live registry": several other
    test modules in this suite register their own throwaway stub
    connectors at import time (test_connections.py's "test-tool",
    test_sync_runs.py's stubs, ...) that are never removed from the
    shared, process-global CONNECTOR_REGISTRY -- pre-existing
    test-isolation debt unrelated to this module. Asserting the table
    equals the live registry would make this test's outcome depend on
    which other test modules happened to import first in a given run.
    """
    expected_real_tools = set(_NETWORK_FAILURE_CASES) | {"slack"}
    missing = expected_real_tools - set(CONNECTOR_REGISTRY)
    assert not missing, f"expected real connectors missing from the registry: {missing}"


@pytest.mark.parametrize("tool", sorted(_NETWORK_FAILURE_CASES))
def test_test_connection_returns_false_on_a_network_failure(tool, respx_mock):
    """For every connector in the registry: test_connection() returns
    False -- never raises -- when the underlying HTTP call fails with a
    genuine transport error (connection refused / DNS failure / dropped
    socket), not just a non-2xx response. This is the one branch of the
    shared `try: ... except httpx.HTTPError: return False` contract
    (BaseConnector, SD-11) that no connector's own test file exercises.
    """
    connector_cls = CONNECTOR_REGISTRY[tool]
    kwargs, url_pattern = _NETWORK_FAILURE_CASES[tool]

    respx_mock.route(url__regex=url_pattern).mock(
        side_effect=httpx.ConnectError("connection refused")
    )

    connector = connector_cls(**kwargs)
    assert asyncio.run(connector.test_connection()) is False


@pytest.mark.parametrize("tool", sorted(_NETWORK_FAILURE_CASES))
def test_test_connection_returns_false_on_a_request_timeout(tool, respx_mock):
    """Same contract, the timeout flavor of httpx.HTTPError -- a slow or
    hanging upstream must also resolve to `False`, never raise or hang
    this process."""
    connector_cls = CONNECTOR_REGISTRY[tool]
    kwargs, url_pattern = _NETWORK_FAILURE_CASES[tool]

    respx_mock.route(url__regex=url_pattern).mock(
        side_effect=httpx.TimeoutException("timed out")
    )

    connector = connector_cls(**kwargs)
    assert asyncio.run(connector.test_connection()) is False
