import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import AsyncClient
from pywebpush import WebPushException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models.notification import NotificationSettings
from app.schemas.notification import NotificationChannel, WebPushConfig
from app.services.notification_providers import (
    WEB_PUSH_NOT_CONFIGURED,
    NotificationMessage,
    WebPushProvider,
    build_provider,
    web_push_target,
)
from app.workers.notifications import SCHEDULE_LATE_GRACE_MINUTES, check_scheduled_notifications
from scripts.generate_vapid_keys import generate
from tests.test_notification_workers import _make_due_schedule, schedule_user  # noqa: F401

ENDPOINT = "https://web.push.apple.com/QGx-abc"
SUBSCRIPTION = {"endpoint": ENDPOINT, "keys": {"p256dh": "BNc-key_1=", "auth": "aGVsbG8"}}
CONFIG = {"endpoint": ENDPOINT, "p256dh": "BNc-key_1=", "auth": "aGVsbG8"}


@pytest.fixture
def vapid(monkeypatch):
    public, private = generate()
    settings = get_settings()
    monkeypatch.setattr(settings, "vapid_public_key", public)
    monkeypatch.setattr(settings, "vapid_private_key", private)
    monkeypatch.setattr(settings, "vapid_subject", None)
    return public


@pytest.fixture
def no_vapid(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "vapid_public_key", None)
    monkeypatch.setattr(settings, "vapid_private_key", None)


def _message(**overrides) -> NotificationMessage:
    fields = {
        "title": "Today's Work Outfit",
        "body": "long body",
        "short_body": "Navy chinos and a white shirt",
        "url": "https://app.test/dashboard/history",
        "data": {"outfit_id": "abc"},
    }
    fields.update(overrides)
    return NotificationMessage(**fields)


class TestConfig:
    def test_rejects_non_https_endpoint(self):
        with pytest.raises(ValueError, match="https"):
            WebPushConfig(endpoint="http://push.test/x", p256dh="a", auth="b")

    def test_rejects_missing_keys(self):
        with pytest.raises(ValueError, match="keys"):
            WebPushConfig(endpoint=ENDPOINT, p256dh="", auth="b")

    def test_channel_builds_its_provider(self):
        assert isinstance(build_provider(NotificationChannel.web_push, CONFIG), WebPushProvider)


class TestProvider:
    def test_tap_opens_the_outfit(self):
        assert web_push_target(_message()) == get_settings().app_link("/dashboard/outfits/abc")

    def test_tap_without_outfit_opens_the_message_link(self):
        assert web_push_target(_message(data={})) == "https://app.test/dashboard/history"

    @pytest.mark.asyncio
    async def test_delivers_title_body_and_target(self, vapid):
        calls = []

        def fake_webpush(**kwargs):
            calls.append(kwargs)
            return SimpleNamespace(status_code=201)

        with patch("pywebpush.webpush", fake_webpush):
            result = await WebPushProvider(WebPushConfig(**CONFIG)).deliver(_message())

        assert result["success"] is True
        sent = calls[0]
        assert sent["subscription_info"] == SUBSCRIPTION
        assert sent["vapid_claims"] == {"sub": get_settings().app_url}
        payload = json.loads(sent["data"])
        assert payload["title"] == "Today's Work Outfit"
        assert payload["body"] == "Navy chinos and a white shirt"
        assert payload["url"].endswith("/dashboard/outfits/abc")

    @pytest.mark.asyncio
    async def test_long_body_is_shortened(self, vapid):
        calls = []
        with patch(
            "pywebpush.webpush",
            lambda **kw: calls.append(kw) or SimpleNamespace(status_code=201),
        ):
            await WebPushProvider(WebPushConfig(**CONFIG)).deliver(_message(short_body="x" * 5000))
        assert len(json.loads(calls[0]["data"])["body"]) <= 600

    @pytest.mark.asyncio
    async def test_expired_subscription_is_not_retried(self, vapid):
        def gone(**kwargs):
            raise WebPushException("gone", response=SimpleNamespace(status_code=410))

        with patch("pywebpush.webpush", gone):
            result = await WebPushProvider(WebPushConfig(**CONFIG)).deliver(_message())

        assert result["success"] is False
        assert result["retryable"] is False

    @pytest.mark.asyncio
    async def test_other_push_errors_stay_retryable(self, vapid):
        def busy(**kwargs):
            raise WebPushException("busy", response=SimpleNamespace(status_code=503))

        with patch("pywebpush.webpush", busy):
            result = await WebPushProvider(WebPushConfig(**CONFIG)).deliver(_message())

        assert result["success"] is False
        assert result.get("retryable", True) is True

    @pytest.mark.asyncio
    async def test_without_keys_fails_without_retry(self, no_vapid):
        result = await WebPushProvider(WebPushConfig(**CONFIG)).deliver(_message())
        assert result == {"success": False, "error": WEB_PUSH_NOT_CONFIGURED, "retryable": False}


class TestEndpoints:
    @pytest.mark.asyncio
    async def test_key_is_served_when_configured(self, client: AsyncClient, auth_headers, vapid):
        resp = await client.get("/api/v1/notifications/web-push/key", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json() == {"public_key": vapid}

    @pytest.mark.asyncio
    async def test_key_is_null_when_not_configured(
        self, client: AsyncClient, auth_headers, no_vapid
    ):
        resp = await client.get("/api/v1/notifications/web-push/key", headers=auth_headers)
        assert resp.json() == {"public_key": None}

    @pytest.mark.asyncio
    async def test_subscribing_twice_keeps_one_channel(
        self, client: AsyncClient, auth_headers, db_session: AsyncSession, test_user, vapid
    ):
        url = "/api/v1/notifications/web-push/subscription"
        first = await client.post(url, json=SUBSCRIPTION, headers=auth_headers)
        moved = {**SUBSCRIPTION, "endpoint": "https://fcm.googleapis.com/fcm/send/xyz"}
        second = await client.post(url, json=moved, headers=auth_headers)

        assert first.status_code == 200 and second.status_code == 200
        assert second.json()["channel"] == "web_push"
        assert second.json()["priority"] == 0
        rows = (
            (
                await db_session.execute(
                    select(NotificationSettings).where(
                        NotificationSettings.user_id == test_user.id,
                        NotificationSettings.channel == "web_push",
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(rows) == 1
        assert rows[0].config["endpoint"] == moved["endpoint"]

    @pytest.mark.asyncio
    async def test_bad_subscription_is_a_coded_400(self, client: AsyncClient, auth_headers, vapid):
        resp = await client.post(
            "/api/v1/notifications/web-push/subscription",
            json={"endpoint": "http://insecure.test/x", "keys": {"p256dh": "a", "auth": "b"}},
            headers=auth_headers,
        )
        assert resp.status_code == 400
        assert resp.json()["error_code"] == "WEB_PUSH_ENDPOINT_INVALID"

    @pytest.mark.asyncio
    async def test_subscribing_without_keys_is_503(
        self, client: AsyncClient, auth_headers, no_vapid
    ):
        resp = await client.post(
            "/api/v1/notifications/web-push/subscription", json=SUBSCRIPTION, headers=auth_headers
        )
        assert resp.status_code == 503
        assert resp.json()["error_code"] == "WEB_PUSH_NOT_CONFIGURED"


class TestLateScheduleCheck:
    async def _check(self, db_session):
        ctx = {"redis": MagicMock(enqueue_job=AsyncMock())}
        with (
            patch("app.workers.notifications.get_db_session", return_value=db_session),
            patch.object(db_session, "close", new_callable=AsyncMock),
        ):
            return await check_scheduled_notifications(ctx)

    @pytest.mark.asyncio
    async def test_a_late_check_still_sends(self, db_session: AsyncSession, schedule_user):  # noqa: F811
        db_session.add(_make_due_schedule(schedule_user, offset_minutes=-20))
        await db_session.commit()
        assert (await self._check(db_session))["enqueued"] == 1

    @pytest.mark.asyncio
    async def test_a_late_check_sends_only_once(self, db_session: AsyncSession, schedule_user):  # noqa: F811
        db_session.add(_make_due_schedule(schedule_user, offset_minutes=-10))
        await db_session.commit()
        assert (await self._check(db_session))["enqueued"] == 1
        assert (await self._check(db_session))["enqueued"] == 0

    @pytest.mark.asyncio
    async def test_past_the_grace_window_is_skipped(
        self,
        db_session: AsyncSession,
        schedule_user,  # noqa: F811
    ):
        db_session.add(
            _make_due_schedule(schedule_user, offset_minutes=-(SCHEDULE_LATE_GRACE_MINUTES + 5))
        )
        await db_session.commit()
        assert (await self._check(db_session))["enqueued"] == 0

    def test_grace_is_inside_the_resend_guard(self):
        # The guard skips anything triggered within the last hour, so a grace window
        # shorter than that can never send a schedule twice in one day.
        assert timedelta(minutes=SCHEDULE_LATE_GRACE_MINUTES) < timedelta(hours=1)
        assert datetime.now(UTC)
