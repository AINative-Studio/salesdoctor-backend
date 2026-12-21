from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    ainative_verify_url: str = "https://api.ainative.studio/api/v1/public/api-keys/verify"
    ainative_project_id: str = ""
    ainative_organization_id: str = ""
    ainative_api_key: str = ""
    zerobooks_base_url: str = "https://books.ainative.studio"
    database_url: str = ""

    # SD-08: key for encrypting connector credentials at rest (AES-256-GCM,
    # reused from core's credential vault service). A fixed test default is
    # used only when unset, so tests never require local env setup; real
    # deployments MUST set a real secret via ENCRYPTION_SECRET.
    encryption_secret: str = "salesdoctor-test-encryption-secret-do-not-use-in-prod"

    # SD-09: Google OAuth client credentials for Google-backed connectors
    # (google_analytics, google_ads). No real Google Cloud OAuth client
    # exists yet -- these stay empty until one is created and the real
    # values are set via env, never committed. Tests inject/mock these.
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""

    # SD-09 AC: "returns the owner to the Connections page." No deployed
    # frontend URL exists yet for this service -- configurable so the real
    # URL can be set via env once one exists, defaulting to a localhost
    # placeholder for local/dev use in the meantime.
    frontend_url: str = "http://localhost:3000"


settings = Settings()
