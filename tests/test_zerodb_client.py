import httpx
import pytest

from app.zerodb_client import ZeroDBClient


@pytest.fixture
def client():
    return ZeroDBClient(
        project_id="53d5eddc-650a-46c2-a206-5d47e742dc11",
        api_key="sk_test_key",
        base_url="https://api.ainative.studio",
    )


def test_provision_postgres_sends_project_scoped_request(client, respx_mock):
    route = respx_mock.post(
        "https://api.ainative.studio/api/v1/projects/53d5eddc-650a-46c2-a206-5d47e742dc11/postgres"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "success": True,
                "message": "Provisioning started",
                "project_id": "53d5eddc-650a-46c2-a206-5d47e742dc11",
                "instance_size": "micro-1",
                "postgres_version": "17",
                "estimated_completion_time_minutes": 5,
                "status": "provisioning",
            },
        )
    )

    result = client.provision_postgres()

    assert route.called
    sent_headers = route.calls[0].request.headers
    assert sent_headers["x-api-key"] == "sk_test_key"
    assert result.status == "provisioning"
    assert result.instance_size == "micro-1"


def test_get_connection_details_returns_connection_string(client, respx_mock):
    respx_mock.get(
        "https://api.ainative.studio/api/v1/projects/53d5eddc-650a-46c2-a206-5d47e742dc11/postgres/connection"
    ).mock(
        return_value=httpx.Response(
            200,
            json={
                "connection_string": "postgresql://user:pass@host:5432/db",
                "host": "host",
                "port": 5432,
                "database": "db",
                "username": "user",
                "password": "pass",
            },
        )
    )

    result = client.get_connection_details()

    assert result.connection_string == "postgresql://user:pass@host:5432/db"


def test_provision_postgres_raises_on_error_response(client, respx_mock):
    respx_mock.post(
        "https://api.ainative.studio/api/v1/projects/53d5eddc-650a-46c2-a206-5d47e742dc11/postgres"
    ).mock(return_value=httpx.Response(403, json={"detail": "not available on FREE plan"}))

    with pytest.raises(httpx.HTTPStatusError):
        client.provision_postgres()
