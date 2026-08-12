import base64
import hashlib
import hmac
import time
from collections.abc import Callable
from typing import Any

import httpx


class FeishuDeliveryError(Exception):
    def __init__(self, message: str, *, retryable: bool, status_code: int | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code


def generate_signature(timestamp: int, secret: str) -> str:
    key = f"{timestamp}\n{secret}".encode("utf-8")
    return base64.b64encode(hmac.new(key, digestmod=hashlib.sha256).digest()).decode()


class FeishuClient:
    def __init__(self, webhook_url: str, secret: str, timeout: float, *,
                 http_client: httpx.AsyncClient | None = None,
                 clock: Callable[[], float] = time.time):
        self._url = webhook_url
        self._secret = secret
        self._clock = clock
        self._owns_client = http_client is None
        self._http = http_client or httpx.AsyncClient(
            timeout=timeout, headers={"Content-Type": "application/json; charset=utf-8"}
        )

    async def send(self, payload: dict[str, Any]) -> None:
        timestamp = int(self._clock())
        request_payload = {**payload, "timestamp": str(timestamp),
                           "sign": generate_signature(timestamp, self._secret)}
        try:
            response = await self._http.post(self._url, json=request_payload)
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            raise FeishuDeliveryError(type(exc).__name__, retryable=True) from exc
        status = response.status_code
        if status == 429 or status >= 500:
            raise FeishuDeliveryError("temporary HTTP error", retryable=True, status_code=status)
        if status >= 400:
            raise FeishuDeliveryError("permanent HTTP error", retryable=False, status_code=status)
        try:
            data = response.json()
        except ValueError as exc:
            raise FeishuDeliveryError("invalid JSON", retryable=False) from exc
        code = data.get("code", data.get("StatusCode"))
        if code != 0:
            raise FeishuDeliveryError(f"business error code={code}", retryable=code == 11232)

    async def close(self) -> None:
        if self._owns_client:
            await self._http.aclose()
