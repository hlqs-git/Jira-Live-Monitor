import base64
import hashlib
import hmac
import json

import httpx
import pytest

from app.feishu_client import FeishuClient, FeishuDeliveryError, generate_signature


def test_signature_matches_feishu_algorithm():
    timestamp = 1723435200
    secret = "signing-secret"
    expected = base64.b64encode(
        hmac.new(f"{timestamp}\n{secret}".encode(), digestmod=hashlib.sha256).digest()
    ).decode()
    assert generate_signature(timestamp, secret) == expected


@pytest.mark.asyncio
async def test_send_adds_signature():
    captured = {}
    def handler(request):
        captured["body"] = request.read()
        return httpx.Response(200, json={"code": 0, "msg": "success"})
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = FeishuClient("https://example.invalid/hook", "secret", 10,
                          http_client=http, clock=lambda: 1723435200)
    await client.send({"msg_type": "interactive", "card": {}})
    body = json.loads(captured["body"])
    assert body["timestamp"] == "1723435200"
    assert body["sign"] == generate_signature(1723435200, "secret")


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [429, 500, 503])
async def test_temporary_http_error_is_retryable(status):
    http = httpx.AsyncClient(transport=httpx.MockTransport(
        lambda request: httpx.Response(status)
    ))
    client = FeishuClient("https://example.invalid/hook", "secret", 10, http_client=http)
    with pytest.raises(FeishuDeliveryError) as caught:
        await client.send({"msg_type": "interactive", "card": {}})
    assert caught.value.retryable is True


@pytest.mark.asyncio
async def test_business_rate_limit_is_retryable_but_bad_sign_is_not():
    responses = iter([
        httpx.Response(200, json={"code": 11232, "msg": "rate limited"}),
        httpx.Response(200, json={"code": 19021, "msg": "bad sign"}),
    ])
    http = httpx.AsyncClient(transport=httpx.MockTransport(
        lambda request: next(responses)
    ))
    client = FeishuClient("https://example.invalid/hook", "secret", 10, http_client=http)
    with pytest.raises(FeishuDeliveryError) as first:
        await client.send({"msg_type": "interactive", "card": {}})
    with pytest.raises(FeishuDeliveryError) as second:
        await client.send({"msg_type": "interactive", "card": {}})
    assert first.value.retryable is True
    assert second.value.retryable is False
