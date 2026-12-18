import httpx
from pydantic import BaseModel


class ProvisionPostgresResult(BaseModel):
    success: bool
    message: str
    project_id: str
    instance_size: str
    postgres_version: str
    estimated_completion_time_minutes: int
    status: str


class PostgresConnectionDetails(BaseModel):
    connection_string: str
    host: str
    port: int
    database: str
    username: str
    password: str


class ZeroDBClient:
    """Thin client for AINative core's dedicated-Postgres provisioning API.

    Calls core directly (POST/GET /api/v1/projects/{project_id}/postgres*)
    rather than reimplementing provisioning — per the gap analysis, this
    service never rolls its own ZeroDB infra logic.
    """

    def __init__(self, project_id: str, api_key: str, base_url: str = "https://api.ainative.studio"):
        self.project_id = project_id
        self._headers = {"X-API-Key": api_key, "Accept": "application/json"}
        self._base_url = base_url.rstrip("/")

    def provision_postgres(self, instance_size: str = "micro-1", postgres_version: str = "17") -> ProvisionPostgresResult:
        resp = httpx.post(
            f"{self._base_url}/api/v1/projects/{self.project_id}/postgres",
            headers=self._headers,
            json={"instance_size": instance_size, "postgres_version": postgres_version, "tags": []},
        )
        resp.raise_for_status()
        return ProvisionPostgresResult(**resp.json())

    def get_connection_details(self, credential_type: str = "primary") -> PostgresConnectionDetails:
        resp = httpx.get(
            f"{self._base_url}/api/v1/projects/{self.project_id}/postgres/connection",
            headers=self._headers,
            params={"credential_type": credential_type},
        )
        resp.raise_for_status()
        return PostgresConnectionDetails(**resp.json())
