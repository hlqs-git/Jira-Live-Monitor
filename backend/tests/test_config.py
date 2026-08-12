import pytest
from pydantic import ValidationError

from app.config import Settings


BASE = {
    "jira_email": "test@example.com",
    "jira_token": "jira-token",
    "jira_cloud_id": "cloud-id",
    "database_url": "sqlite+aiosqlite:///:memory:",
}


def make_settings(**overrides):
    return Settings(_env_file=None, **BASE, **overrides)


def test_feishu_is_disabled_by_default():
    value = make_settings()
    assert value.feishu_enabled is False
    assert value.feishu_webhook_url is None
    assert value.feishu_secret is None
    assert value.feishu_timeout == 10
    assert value.feishu_max_retries == 3
    assert value.feishu_queue_size == 1000


@pytest.mark.parametrize("missing", ["feishu_webhook_url", "feishu_secret"])
def test_enabled_feishu_requires_both_credentials(missing):
    values = {
        "feishu_enabled": True,
        "feishu_webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/test",
        "feishu_secret": "secret",
    }
    values[missing] = None
    with pytest.raises(ValidationError, match=missing):
        make_settings(**values)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("feishu_timeout", 0),
        ("feishu_max_retries", -1),
        ("feishu_max_retries", 11),
        ("feishu_queue_size", 0),
    ],
)
def test_feishu_numeric_ranges(field, value):
    with pytest.raises(ValidationError):
        make_settings(**{field: value})

@pytest.mark.parametrize("url", ["http://open.feishu.cn/open-apis/bot/v2/hook/x", "https://example.com/hook"])
def test_enabled_feishu_requires_official_https_webhook(url):
    with pytest.raises(ValidationError, match="feishu_webhook_url"):
        make_settings(feishu_enabled=True, feishu_webhook_url=url, feishu_secret="secret")


def test_enabled_feishu_rejects_blank_secret():
    with pytest.raises(ValidationError, match="feishu_secret"):
        make_settings(feishu_enabled=True, feishu_webhook_url="https://open.feishu.cn/open-apis/bot/v2/hook/x", feishu_secret="   ")