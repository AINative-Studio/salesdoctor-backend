from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    ainative_verify_url: str = "https://api.ainative.studio/api/v1/public/api-keys/verify"
    ainative_project_id: str = ""
    ainative_organization_id: str = ""
    ainative_api_key: str = ""
    database_url: str = ""


settings = Settings()
