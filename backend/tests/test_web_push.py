import asyncio
import base64
import json
import os
from datetime import UTC, datetime, time, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

import pytest
import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from httpx import AsyncClient
from py_vapid import VapidException
from pywebpush import WebPushException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings, valid_vapid_subject
from app.models.notification import Notification, NotificationSettings, NotificationStatus
from app.models.outfit import Outfit, OutfitSource, OutfitStatus
from app.schemas.notification import (
    WEB_PUSH_ENDPOINT_MAX_LENGTH,
    NotificationChannel,
    WebPushConfig,
)
from app.services.notification_providers import (
    WEB_PUSH_NOT_CONFIGURED,
    WEB_PUSH_PAYLOAD_LIMIT_BYTES,
    NotificationMessage,
    WebPushProvider,
    build_provider,
    web_push_payload,
    web_push_target,
)
from app.services.notification_service import NotificationDispatcher, NotificationService
from app.utils.errors import CodedValueError
from app.workers.notifications import (
    SCHEDULE_LATE_GRACE_MINUTES,
    check_scheduled_notifications,
    schedule_is_due,
)
from scripts.generate_vapid_keys import generate
from tests.test_notification_workers import _make_due_schedule, schedule_user  # noqa: F401


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _p256dh() -> str:
    public = ec.generate_private_key(ec.SECP256R1()).public_key()
    return _b64url(
        public.public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
    )


ENDPOINT = "https://web.push.apple.com/QGx-abc"
P256DH = _p256dh()
AUTH = _b64url(os.urandom(16))
SUBSCRIPTION = {"endpoint": ENDPOINT, "keys": {"p256dh": P256DH, "auth": AUTH}}
CONFIG = {"endpoint": ENDPOINT, "p256dh": P256DH, "auth": AUTH}
SUBJECT = "mailto:admin@example.com"


@pytest.fixture
def vapid(monkeypatch):
    public, private = generate()
    settings = get_settings()
    monkeypatch.setattr(settings, "vapid_public_key", public)
    monkeypatch.setattr(settings, "vapid_private_key", private)
    monkeypatch.setattr(settings, "vapid_subject", SUBJECT)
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


def _config_error(**overrides) -> str:
    with pytest.raises(ValueError) as caught:
        WebPushConfig(**{**CONFIG, **overrides})
    cause = caught.value.errors()[0]["ctx"]["error"]
    assert isinstance(cause, CodedValueError)
    return cause.code


class TestVapidSubject:
    @pytest.mark.parametrize(
        "subject",
        ["mailto:admin@example.com", "https://wardrobe.example.com", "https://localhost"],
    )
    def test_accepts_what_push_services_accept(self, subject):
        assert valid_vapid_subject(subject)

    @pytest.mark.parametrize(
        "subject",
        [
            "http://wardrobe.example.com",
            "https://wardrobe.example.com:8443",
            "https://wardrobe.example.com/app",
            "https://wardrobe",
            "admin@example.com",
            "mailto:admin",
        ],
    )
    def test_rejects_what_py_vapid_refuses(self, subject):
        assert not valid_vapid_subject(subject)

    def _settings(self, **values) -> Settings:
        public, private = generate()
        return Settings(
            _env_file=None, vapid_public_key=public, vapid_private_key=private, **values
        )

    def test_trailing_slash_on_the_subject_is_dropped(self):
        settings = self._settings(vapid_subject="https://wardrobe.example.com/")
        assert settings.vapid_contact == "https://wardrobe.example.com"
        assert settings.web_push_enabled

    @pytest.mark.parametrize(
        ("app_url", "contact"),
        [
            ("https://wardrobe.example.com", "https://wardrobe.example.com"),
            ("https://wardrobe.example.com:8443/app/", "https://wardrobe.example.com"),
            ("http://localhost:3000", None),
            ("http://wardrobe.example.com", None),
            ("https://wardrobe", None),
        ],
    )
    def test_unset_subject_uses_the_app_url_origin_only_when_valid(self, app_url, contact):
        settings = self._settings(app_url=app_url)
        assert settings.vapid_contact == contact
        assert settings.web_push_enabled is (contact is not None)

    def test_an_invalid_subject_turns_web_push_off(self):
        settings = self._settings(
            app_url="https://wardrobe.example.com", vapid_subject="https://x.com:8443"
        )
        assert settings.vapid_contact is None
        assert not settings.web_push_enabled


class TestConfig:
    def test_rejects_non_https_endpoint(self):
        assert _config_error(endpoint="http://web.push.apple.com/x") == "WEB_PUSH_ENDPOINT_INVALID"

    @pytest.mark.parametrize(
        "endpoint",
        [
            "https://",
            "https:///path",
            "https://user:pw@web.push.apple.com/x",
            "https://web.push.apple.com:8443/x",
            "https://web.push.apple.com:notaport/x",
            "https://web.push.apple.com/" + "a" * WEB_PUSH_ENDPOINT_MAX_LENGTH,
        ],
    )
    def test_rejects_malformed_endpoints(self, endpoint):
        assert _config_error(endpoint=endpoint) == "WEB_PUSH_ENDPOINT_INVALID"

    @pytest.mark.parametrize(
        "endpoint",
        [
            "https://localhost/x",
            "https://10.0.0.1/x",
            "https://backend/api",
            "https://push.apple.com.evil.test/x",
            "https://evilpush.apple.com/x",
            "https://storage.googleapis.com/x",
        ],
    )
    def test_rejects_hosts_that_are_not_push_services(self, endpoint):
        assert _config_error(endpoint=endpoint) == "WEB_PUSH_SERVICE_UNSUPPORTED"

    @pytest.mark.parametrize(
        "endpoint",
        [
            "https://web.push.apple.com/QGx",
            "https://fcm.googleapis.com/fcm/send/abc:def",
            "https://android.googleapis.com/gcm/send/abc",
            "https://updates.push.services.mozilla.com/wpush/v2/gAAA",
            "https://wns2-par02p.notify.windows.com/w/?token=abc",
        ],
    )
    def test_accepts_the_browsers_push_services(self, endpoint):
        assert WebPushConfig(**{**CONFIG, "endpoint": endpoint}).endpoint == endpoint

    @pytest.mark.parametrize(
        "p256dh",
        [
            "",
            "AAAA",
            "not base64!",
            _b64url(b"\x04" + b"\x01" * 64),  # right shape, not a point on P-256
            _b64url(b"\x05" + b"\x01" * 64),
        ],
    )
    def test_rejects_bad_p256dh(self, p256dh):
        assert _config_error(p256dh=p256dh) == "WEB_PUSH_KEYS_INVALID"

    @pytest.mark.parametrize("auth", ["", "AA", _b64url(os.urandom(15)), _b64url(os.urandom(17))])
    def test_rejects_bad_auth(self, auth):
        assert _config_error(auth=auth) == "WEB_PUSH_KEYS_INVALID"

    def test_accepts_padded_keys(self):
        padded = base64.urlsafe_b64encode(os.urandom(16)).decode()
        assert WebPushConfig(**{**CONFIG, "auth": padded}).auth == padded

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
        assert sent["vapid_claims"] == {"sub": SUBJECT}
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
    async def test_non_ascii_body_is_sent_as_utf8_under_the_byte_cap(self, vapid):
        calls = []
        with patch(
            "pywebpush.webpush",
            lambda **kw: calls.append(kw) or SimpleNamespace(status_code=201),
        ):
            await WebPushProvider(WebPushConfig(**CONFIG)).deliver(
                _message(title="今日のコーデ 👗", short_body="紺のチノパンと白シャツ👔" * 100)
            )
        data = calls[0]["data"]
        assert isinstance(data, bytes)
        assert len(data) <= WEB_PUSH_PAYLOAD_LIMIT_BYTES
        assert b"\\u" not in data
        payload = json.loads(data)
        assert payload["title"] == "今日のコーデ 👗"
        assert payload["body"].startswith("紺のチノパンと白シャツ👔")
        assert payload["body"].endswith("\u2026")

    @pytest.mark.parametrize("unit", ["a", "é", "語", "👗", '"', "\\", "a\n"])
    def test_payload_trims_to_the_byte_cap(self, unit):
        data = web_push_payload({"title": "T", "body": unit * 5000, "url": "https://x"})
        assert len(data) <= WEB_PUSH_PAYLOAD_LIMIT_BYTES
        assert len(data) > WEB_PUSH_PAYLOAD_LIMIT_BYTES - 20
        assert json.loads(data)["body"].endswith("\u2026")

    def test_a_payload_that_fits_is_untouched(self):
        payload = {"title": "T", "body": "短い", "url": "https://x"}
        assert json.loads(web_push_payload(payload)) == payload

    @pytest.mark.parametrize("status", [404, 410])
    @pytest.mark.asyncio
    async def test_expired_subscription_is_not_retried(self, vapid, status):
        def gone(**kwargs):
            raise WebPushException("gone", response=SimpleNamespace(status_code=status))

        with patch("pywebpush.webpush", gone):
            result = await WebPushProvider(WebPushConfig(**CONFIG)).deliver(_message())

        assert result["success"] is False
        assert result["retryable"] is False
        assert result["subscription_gone"] is True

    @pytest.mark.parametrize("status", [500, 503, 408, 429])
    @pytest.mark.asyncio
    async def test_busy_push_service_stays_retryable(self, vapid, status):
        def busy(**kwargs):
            raise WebPushException("busy", response=SimpleNamespace(status_code=status))

        with patch("pywebpush.webpush", busy):
            result = await WebPushProvider(WebPushConfig(**CONFIG)).deliver(_message())

        assert result["success"] is False
        assert result["retryable"] is True
        assert "subscription_gone" not in result

    @pytest.mark.parametrize("status", [400, 401, 403, 413])
    @pytest.mark.asyncio
    async def test_rejected_message_is_not_retried(self, vapid, status):
        def rejected(**kwargs):
            raise WebPushException("no", response=SimpleNamespace(status_code=status))

        with patch("pywebpush.webpush", rejected):
            result = await WebPushProvider(WebPushConfig(**CONFIG)).deliver(_message())

        assert result["retryable"] is False
        assert "subscription_gone" not in result

    @pytest.mark.asyncio
    async def test_network_error_stays_retryable(self, vapid):
        def offline(**kwargs):
            raise requests.ConnectionError("unreachable")

        with patch("pywebpush.webpush", offline):
            result = await WebPushProvider(WebPushConfig(**CONFIG)).deliver(_message())

        assert result["success"] is False
        assert result.get("retryable", True) is True

    @pytest.mark.parametrize("error", [VapidException("bad sub"), ValueError("bad key")])
    @pytest.mark.asyncio
    async def test_signing_or_encryption_errors_are_not_retried(self, vapid, error):
        def broken(**kwargs):
            raise error

        with patch("pywebpush.webpush", broken):
            result = await WebPushProvider(WebPushConfig(**CONFIG)).deliver(_message())

        assert result["success"] is False
        assert result["retryable"] is False

    @pytest.mark.asyncio
    async def test_real_signing_with_a_valid_subject(self, vapid):
        sent = []

        def post(url, **kwargs):
            sent.append((url, kwargs))
            return SimpleNamespace(status_code=201, text="", headers={})

        with patch("requests.post", post):
            result = await WebPushProvider(WebPushConfig(**CONFIG)).deliver(_message())

        assert result["success"] is True
        assert sent[0][0] == ENDPOINT
        headers = {k.lower(): v for k, v in sent[0][1]["headers"].items()}
        assert headers["authorization"].startswith("vapid ")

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
    async def test_key_is_null_without_a_usable_subject(
        self, client: AsyncClient, auth_headers, vapid, monkeypatch
    ):
        settings = get_settings()
        monkeypatch.setattr(settings, "vapid_subject", None)
        monkeypatch.setattr(settings, "app_url", "http://localhost:3000")
        resp = await client.get("/api/v1/notifications/web-push/key", headers=auth_headers)
        assert resp.json() == {"public_key": None}
        resp = await client.post(
            "/api/v1/notifications/web-push/subscription", json=SUBSCRIPTION, headers=auth_headers
        )
        assert resp.status_code == 503
        assert resp.json()["error_code"] == "WEB_PUSH_NOT_CONFIGURED"

    @pytest.mark.asyncio
    async def test_internal_host_is_refused(self, client: AsyncClient, auth_headers, vapid):
        resp = await client.post(
            "/api/v1/notifications/web-push/subscription",
            json={**SUBSCRIPTION, "endpoint": "https://backend/api/v1/x"},
            headers=auth_headers,
        )
        assert resp.status_code == 400
        assert resp.json()["error_code"] == "WEB_PUSH_SERVICE_UNSUPPORTED"
        assert resp.json()["params"] == {"host": "backend"}

    @pytest.mark.asyncio
    async def test_short_keys_are_refused(self, client: AsyncClient, auth_headers, vapid):
        resp = await client.post(
            "/api/v1/notifications/web-push/subscription",
            json={"endpoint": ENDPOINT, "keys": {"p256dh": "AAAA", "auth": "AA"}},
            headers=auth_headers,
        )
        assert resp.status_code == 400
        assert resp.json()["error_code"] == "WEB_PUSH_KEYS_INVALID"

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

    @pytest.mark.asyncio
    async def test_a_schedule_set_up_after_its_slot_waits_for_the_next_one(
        self,
        db_session: AsyncSession,
        schedule_user,  # noqa: F811
    ):
        db_session.add(
            _make_due_schedule(schedule_user, offset_minutes=-20, set_up_at=datetime.now(UTC))
        )
        await db_session.commit()
        assert (await self._check(db_session))["enqueued"] == 0


def _schedule(
    slot: time,
    *,
    day_of_week: int,
    set_up_at: datetime,
    last_triggered_at: datetime | None = None,
    notify_day_before: bool = False,
) -> SimpleNamespace:
    return SimpleNamespace(
        id="s",
        day_of_week=day_of_week,
        notification_time=slot,
        notify_day_before=notify_day_before,
        last_triggered_at=last_triggered_at,
        created_at=set_up_at,
        updated_at=set_up_at,
    )


class TestScheduleIsDue:
    TZ = ZoneInfo("Europe/Berlin")
    # Thursday 2026-12-17 in Berlin (UTC+1).
    DAY = 3

    def _at(self, hour: int, minute: int = 0, second: int = 0, day: int = 17) -> datetime:
        return datetime(2026, 12, day, hour, minute, second, tzinfo=self.TZ)

    def _due(self, schedule, local: datetime) -> bool:
        return schedule_is_due(schedule, local.astimezone(UTC), self.TZ)

    def test_on_time_and_late_within_the_grace_window(self):
        schedule = _schedule(time(8, 0), day_of_week=self.DAY, set_up_at=self._at(7, day=10))
        assert self._due(schedule, self._at(8, 0))
        assert self._due(schedule, self._at(8, SCHEDULE_LATE_GRACE_MINUTES))
        assert not self._due(schedule, self._at(8, SCHEDULE_LATE_GRACE_MINUTES + 1))
        assert not self._due(schedule, self._at(7, 58))

    def test_created_after_the_slot_does_not_fire_today(self):
        schedule = _schedule(time(8, 0), day_of_week=self.DAY, set_up_at=self._at(8, 20))
        assert not self._due(schedule, self._at(8, 21))

    def test_created_before_the_slot_fires(self):
        schedule = _schedule(time(8, 0), day_of_week=self.DAY, set_up_at=self._at(7, 59))
        assert self._due(schedule, self._at(8, 0))

    def test_created_during_the_slot_minute_still_fires(self):
        schedule = _schedule(time(8, 0), day_of_week=self.DAY, set_up_at=self._at(8, 0, 30))
        assert self._due(schedule, self._at(8, 0, 45))

    def test_set_up_after_the_slot_yesterday_fires_next_week(self):
        schedule = _schedule(time(8, 0), day_of_week=self.DAY, set_up_at=self._at(8, 20, day=10))
        assert self._due(schedule, self._at(8, 5))

    def test_retimed_earlier_after_todays_send_does_not_send_again(self):
        sent_at = self._at(8, 0)
        schedule = _schedule(
            time(8, 0),
            day_of_week=self.DAY,
            set_up_at=self._at(7, day=10),
            last_triggered_at=sent_at,
        )
        # Moved from 08:00 to 08:45 to 08:30 and back; whatever the slot, today is done.
        schedule.notification_time = time(8, 30)
        schedule.updated_at = self._at(7, 30, day=10)
        assert not self._due(schedule, self._at(8, 40))

    def test_sent_yesterday_does_not_block_today(self):
        schedule = _schedule(
            time(8, 0),
            day_of_week=self.DAY,
            set_up_at=self._at(7, day=10),
            last_triggered_at=self._at(23, 50, day=16),
        )
        assert self._due(schedule, self._at(8, 0))

    def test_dst_fall_back_sends_once(self):
        tz = ZoneInfo("America/New_York")
        # Sunday 2026-11-01: 01:30 happens at 05:30 UTC (EDT) and again at 06:30 UTC (EST).
        first = datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
        schedule = _schedule(
            time(1, 30),
            day_of_week=6,
            set_up_at=datetime(2026, 10, 1, tzinfo=UTC),
        )
        assert schedule_is_due(schedule, first, tz)
        schedule.last_triggered_at = first
        schedule.updated_at = first
        for minutes in range(1, 61 + SCHEDULE_LATE_GRACE_MINUTES):
            assert not schedule_is_due(schedule, first + timedelta(minutes=minutes), tz)

    def test_a_late_check_after_midnight_still_sends_the_evening_slot(self):
        # Thursday 23:50, checked fifteen minutes late on Friday.
        schedule = _schedule(time(23, 50), day_of_week=self.DAY, set_up_at=self._at(7, day=10))
        assert self._due(schedule, self._at(0, 5, day=18))
        assert not self._due(schedule, self._at(0, 21, day=18))

    def test_a_slot_sent_after_midnight_is_not_sent_again(self):
        schedule = _schedule(time(23, 50), day_of_week=self.DAY, set_up_at=self._at(7, day=10))
        sent_at = self._at(0, 5, day=18)
        schedule.last_triggered_at = sent_at
        schedule.updated_at = sent_at
        assert not self._due(schedule, self._at(0, 10, day=18))
        # Next Thursday is a new slot.
        assert self._due(schedule, self._at(23, 50, day=24))

    def test_a_midnight_slot_checked_a_minute_early_fires_for_the_next_day(self):
        friday = (self.DAY + 1) % 7
        schedule = _schedule(time(0, 0), day_of_week=friday, set_up_at=self._at(7, day=10))
        assert self._due(schedule, self._at(23, 59, day=17))
        assert not self._due(schedule, self._at(23, 58, day=17))

    def test_day_before_slot_checked_after_midnight(self):
        # Wednesday 23:45 for Thursday's outfit, checked at 00:10 on Thursday.
        schedule = _schedule(
            time(23, 45),
            day_of_week=self.DAY,
            notify_day_before=True,
            set_up_at=self._at(7, day=10),
        )
        assert self._due(schedule, self._at(0, 10, day=17))

    def test_day_before_uses_the_evening_date(self):
        # Fires on Wednesday evening for Thursday's outfit.
        schedule = _schedule(
            time(20, 0),
            day_of_week=self.DAY,
            notify_day_before=True,
            set_up_at=self._at(7, day=10),
        )
        assert self._due(schedule, self._at(20, 0, day=16))
        schedule.last_triggered_at = self._at(20, 0, day=16)
        assert not self._due(schedule, self._at(20, 10, day=16))
        assert not self._due(schedule, self._at(20, 0, day=17))


class TestGoneSubscription:
    async def _web_push(self, db_session, user, **fields) -> NotificationSettings:
        setting = NotificationSettings(
            user_id=user.id, channel="web_push", priority=0, config=CONFIG, **fields
        )
        db_session.add(setting)
        await db_session.commit()
        return setting

    @pytest.mark.parametrize("status", [404, 410])
    @pytest.mark.asyncio
    async def test_delivery_switches_the_channel_off(
        self, db_session: AsyncSession, test_user, vapid, status
    ):
        setting = await self._web_push(db_session, test_user)

        def gone(**kwargs):
            raise WebPushException("gone", response=SimpleNamespace(status_code=status))

        dispatcher = NotificationDispatcher(db_session)
        with patch("pywebpush.webpush", gone):
            results = await dispatcher.deliver(test_user.id, _message())
        await db_session.commit()

        assert results[0].target_gone is True
        await db_session.refresh(setting)
        assert setting.enabled is False
        assert await dispatcher.enabled_channels(test_user.id) == []

    @pytest.mark.asyncio
    async def test_a_busy_service_keeps_the_channel_on(
        self, db_session: AsyncSession, test_user, vapid
    ):
        setting = await self._web_push(db_session, test_user)

        def busy(**kwargs):
            raise WebPushException("busy", response=SimpleNamespace(status_code=503))

        with patch("pywebpush.webpush", busy):
            await NotificationDispatcher(db_session).deliver(test_user.id, _message())
        await db_session.commit()
        await db_session.refresh(setting)
        assert setting.enabled is True

    @pytest.mark.asyncio
    async def test_a_retry_switches_the_channel_off(
        self, db_session: AsyncSession, test_user, vapid
    ):
        setting = await self._web_push(db_session, test_user)
        outfit = Outfit(
            user_id=test_user.id,
            occasion="casual",
            scheduled_for=datetime.now(UTC).date(),
            status=OutfitStatus.pending,
            source=OutfitSource.scheduled,
        )
        db_session.add(outfit)
        await db_session.flush()
        notification = Notification(
            user_id=test_user.id,
            outfit_id=outfit.id,
            channel="web_push",
            status=NotificationStatus.retrying,
            payload={},
        )
        db_session.add(notification)
        await db_session.commit()

        def gone(**kwargs):
            raise WebPushException("gone", response=SimpleNamespace(status_code=410))

        with patch("pywebpush.webpush", gone):
            result = await NotificationDispatcher(db_session).retry_notification(notification)
        await db_session.commit()

        assert result.retryable is False
        await db_session.refresh(setting)
        assert setting.enabled is False

    @pytest.mark.asyncio
    async def test_subscribing_again_switches_it_back_on(
        self, client: AsyncClient, auth_headers, db_session: AsyncSession, test_user, vapid
    ):
        setting = await self._web_push(db_session, test_user, enabled=False)
        resp = await client.post(
            "/api/v1/notifications/web-push/subscription", json=SUBSCRIPTION, headers=auth_headers
        )
        assert resp.status_code == 200
        assert resp.json()["enabled"] is True
        await db_session.refresh(setting)
        assert setting.enabled is True


class TestConcurrentRegistration:
    async def _rows(self, db_session, user, channel) -> list[NotificationSettings]:
        result = await db_session.execute(
            select(NotificationSettings).where(
                NotificationSettings.user_id == user.id, NotificationSettings.channel == channel
            )
        )
        return list(result.scalars().all())

    @pytest.mark.parametrize(
        ("channel", "configs"),
        [
            (
                NotificationChannel.web_push,
                [{**CONFIG, "endpoint": f"{ENDPOINT}-{n}"} for n in range(4)],
            ),
            (
                NotificationChannel.expo_push,
                [{"push_token": f"ExponentPushToken[device{n}]"} for n in range(4)],
            ),
        ],
    )
    @pytest.mark.asyncio
    async def test_simultaneous_registrations_keep_one_row(
        self, db_session: AsyncSession, session_maker, test_user, channel, configs
    ):
        async def register(config):
            async with session_maker() as session:
                setting = await NotificationService(session).register_device_channel(
                    test_user.id, channel, config
                )
                await session.commit()
                return setting.config

        stored = await asyncio.gather(*(register(c) for c in configs))

        assert sorted(stored, key=json.dumps) == sorted(configs, key=json.dumps)
        rows = await self._rows(db_session, test_user, channel)
        assert len(rows) == 1
        assert rows[0].enabled is True
        assert rows[0].config in configs

    @pytest.mark.asyncio
    async def test_an_existing_channel_keeps_its_priority(
        self, db_session: AsyncSession, test_user
    ):
        db_session.add(
            NotificationSettings(
                user_id=test_user.id,
                channel="expo_push",
                enabled=False,
                priority=7,
                config={"push_token": "ExponentPushToken[old]"},
            )
        )
        await db_session.commit()
        setting = await NotificationService(db_session).register_device_channel(
            test_user.id, NotificationChannel.expo_push, {"push_token": "ExponentPushToken[new]"}
        )
        assert (setting.priority, setting.enabled) == (7, True)
        assert setting.config == {"push_token": "ExponentPushToken[new]"}

    @pytest.mark.asyncio
    async def test_push_token_endpoint_registers(
        self, client: AsyncClient, auth_headers, db_session: AsyncSession, test_user
    ):
        url = "/api/v1/notifications/push-token"
        for token in ("ExponentPushToken[a]", "ExponentPushToken[b]"):
            resp = await client.post(url, json={"push_token": token}, headers=auth_headers)
            assert resp.status_code == 200
            assert resp.json()["priority"] == 0
        rows = await self._rows(db_session, test_user, "expo_push")
        assert [r.config for r in rows] == [{"push_token": "ExponentPushToken[b]"}]

    @pytest.mark.asyncio
    async def test_create_setting_race_is_a_duplicate_not_a_500(
        self, db_session: AsyncSession, test_user
    ):
        ntfy = {"server": "https://ntfy.sh", "topic": "race-topic"}
        db_session.add(NotificationSettings(user_id=test_user.id, channel="ntfy", config=ntfy))
        await db_session.commit()

        service = NotificationService(db_session)
        execute = db_session.execute
        calls = 0

        # The other request's insert lands between this one's existence check and its insert.
        async def check_misses(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                return MagicMock(scalar_one_or_none=lambda: None)
            return await execute(*args, **kwargs)

        with (
            patch.object(db_session, "execute", check_misses),
            pytest.raises(CodedValueError) as caught,
        ):
            await service.create_setting(test_user.id, "ntfy", True, 1, ntfy)
        assert caught.value.code == "DUPLICATE_CHANNEL"
        assert len(await self._rows(db_session, test_user, "ntfy")) == 1


class TestPriorityBounds:
    @pytest.mark.parametrize("priority", [-1, 101, 10**12])
    @pytest.mark.asyncio
    async def test_out_of_range_priority_is_a_422(
        self, client: AsyncClient, auth_headers, db_session: AsyncSession, test_user, priority
    ):
        setting = NotificationSettings(
            user_id=test_user.id,
            channel="ntfy",
            config={"server": "https://ntfy.sh", "topic": "prio-topic"},
        )
        db_session.add(setting)
        await db_session.commit()

        patched = await client.patch(
            f"/api/v1/notifications/settings/{setting.id}",
            json={"priority": priority},
            headers=auth_headers,
        )
        created = await client.post(
            "/api/v1/notifications/settings",
            json={
                "channel": "mattermost",
                "priority": priority,
                "config": {"webhook_url": "https://mm.example.com/hooks/abc"},
            },
            headers=auth_headers,
        )
        assert patched.status_code == 422
        assert created.status_code == 422

    @pytest.mark.parametrize("priority", [0, 100])
    @pytest.mark.asyncio
    async def test_bounds_are_accepted(
        self, client: AsyncClient, auth_headers, db_session: AsyncSession, test_user, priority
    ):
        setting = NotificationSettings(
            user_id=test_user.id,
            channel="ntfy",
            config={"server": "https://ntfy.sh", "topic": "prio-topic"},
        )
        db_session.add(setting)
        await db_session.commit()
        resp = await client.patch(
            f"/api/v1/notifications/settings/{setting.id}",
            json={"priority": priority},
            headers=auth_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["priority"] == priority
