from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    jira_email: str
    jira_token: str
    jira_cloud_id: str
    jira_site_url: str = "https://ytlaicloud.atlassian.net"

    jira_service_desk_id: str = "68"
    jira_queue_id: str = "172"
    jira_monitor_name: str = "NCP ALL PENDING"

    poll_interval: int = 20
    jira_timeout: int = 30

    database_url: str
    event_retention_days: int = 90

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
