from pydantic import Field, model_validator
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

    feishu_enabled: bool = False
    feishu_webhook_url: str | None = None
    feishu_secret: str | None = None
    feishu_timeout: float = Field(default=10, gt=0)
    feishu_max_retries: int = Field(default=3, ge=0, le=10)
    feishu_queue_size: int = Field(default=1000, gt=0)

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @model_validator(mode="after")
    def validate_feishu_credentials(self):
        if self.feishu_enabled:
            if not self.feishu_webhook_url:
                raise ValueError("feishu_webhook_url is required when Feishu is enabled")
            if not self.feishu_secret:
                raise ValueError("feishu_secret is required when Feishu is enabled")
        return self


settings = Settings()