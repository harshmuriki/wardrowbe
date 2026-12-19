import base64
import binascii
import re
from datetime import datetime
from enum import StrEnum
from urllib.parse import urlsplit
from uuid import UUID

from cryptography.hazmat.primitives.asymmetric import ec
from pydantic import BaseModel, Field, field_validator

from app.schemas.email import EmailAddress
from app.schemas.outfit import Occasion
from app.utils.errors import CodedValueError

NTFY_SERVER_MAX_LENGTH = 500
NTFY_TOPIC_MIN_LENGTH = 3


class NotificationChannel(StrEnum):
    ntfy = "ntfy"
    mattermost = "mattermost"
    email = "email"
    expo_push = "expo_push"
    web_push = "web_push"


class NtfyConfig(BaseModel):
    server: str = "https://ntfy.sh"
    topic: str
    token: str | None = None

    @field_validator("server")
    @classmethod
    def validate_server(cls, v: str) -> str:
        if not v.startswith("http://") and not v.startswith("https://"):
            raise CodedValueError(
                "Server URL must start with http:// or https://", code="NTFY_SERVER_URL_SCHEME"
            )
        if len(v) > NTFY_SERVER_MAX_LENGTH:
            raise CodedValueError(
                f"Server URL must be {NTFY_SERVER_MAX_LENGTH} characters or fewer",
                code="NTFY_SERVER_URL_TOO_LONG",
                max_length=NTFY_SERVER_MAX_LENGTH,
            )
        return v.rstrip("/")

    @field_validator("topic")
    @classmethod
    def validate_topic(cls, v: str) -> str:
        if not v or len(v) < NTFY_TOPIC_MIN_LENGTH:
            raise CodedValueError(
                f"Topic must be at least {NTFY_TOPIC_MIN_LENGTH} characters",
                code="NTFY_TOPIC_TOO_SHORT",
                min_length=NTFY_TOPIC_MIN_LENGTH,
            )
        if not v.replace("-", "").replace("_", "").isalnum():
            raise CodedValueError(
                "Topic can only contain letters, numbers, - and _",
                code="NTFY_TOPIC_INVALID_CHARACTERS",
            )
        return v


class MattermostConfig(BaseModel):
    webhook_url: str

    @field_validator("webhook_url")
    @classmethod
    def validate_webhook(cls, v: str) -> str:
        if not v.startswith("https://"):
            raise CodedValueError("Webhook URL must use HTTPS", code="MATTERMOST_WEBHOOK_NOT_HTTPS")
        if "/hooks/" not in v:
            raise CodedValueError(
                "Invalid Mattermost webhook URL format", code="MATTERMOST_WEBHOOK_INVALID"
            )
        return v


class EmailConfig(BaseModel):
    address: EmailAddress


class ExpoPushConfig(BaseModel):
    push_token: str

    @field_validator("push_token")
    @classmethod
    def validate_token(cls, v: str) -> str:
        if not v.startswith("ExponentPushToken[") and not v.startswith("ExpoPushToken["):
            raise CodedValueError("Invalid Expo push token format", code="EXPO_PUSH_TOKEN_INVALID")
        return v


WEB_PUSH_ENDPOINT_MAX_LENGTH = 1024
# The server POSTs to a subscription's endpoint, so only the browsers' push services are accepted,
# never an arbitrary (internal) host.
WEB_PUSH_HOSTS = frozenset({"fcm.googleapis.com", "android.googleapis.com"})
WEB_PUSH_HOST_SUFFIXES = (".push.apple.com", ".push.services.mozilla.com", ".notify.windows.com")
WEB_PUSH_P256DH_LENGTH = 65
WEB_PUSH_AUTH_LENGTH = 16


def web_push_host_allowed(host: str) -> bool:
    return host in WEB_PUSH_HOSTS or host.endswith(WEB_PUSH_HOST_SUFFIXES)


def _base64url_bytes(value: str) -> bytes | None:
    if not re.fullmatch(r"[A-Za-z0-9_\-]+={0,2}", value):
        return None
    try:
        return base64.urlsafe_b64decode(value.rstrip("=") + "=" * (-len(value.rstrip("=")) % 4))
    except (binascii.Error, ValueError):
        return None


def _valid_p256dh(raw: bytes) -> bool:
    if len(raw) != WEB_PUSH_P256DH_LENGTH or raw[0] != 0x04:
        return False
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)
    except ValueError:
        return False
    return True


class WebPushConfig(BaseModel):
    """A browser PushSubscription, flattened so the stored config stays string-valued."""

    endpoint: str
    p256dh: str
    auth: str

    @field_validator("endpoint")
    @classmethod
    def validate_endpoint(cls, v: str) -> str:
        invalid = CodedValueError(
            "Push subscription endpoint must be an https URL", code="WEB_PUSH_ENDPOINT_INVALID"
        )
        if len(v) > WEB_PUSH_ENDPOINT_MAX_LENGTH:
            raise invalid
        try:
            parts = urlsplit(v)
            port = parts.port
        except ValueError:
            raise invalid from None
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
            or port not in (None, 443)
        ):
            raise invalid
        if not web_push_host_allowed(parts.hostname):
            raise CodedValueError(
                f"Push service {parts.hostname} is not supported",
                code="WEB_PUSH_SERVICE_UNSUPPORTED",
                host=parts.hostname,
            )
        return v

    @field_validator("p256dh")
    @classmethod
    def validate_p256dh(cls, v: str) -> str:
        raw = _base64url_bytes(v)
        if raw is None or not _valid_p256dh(raw):
            raise CodedValueError(
                "Push subscription keys are missing or invalid", code="WEB_PUSH_KEYS_INVALID"
            )
        return v

    @field_validator("auth")
    @classmethod
    def validate_auth(cls, v: str) -> str:
        raw = _base64url_bytes(v)
        if raw is None or len(raw) != WEB_PUSH_AUTH_LENGTH:
            raise CodedValueError(
                "Push subscription keys are missing or invalid", code="WEB_PUSH_KEYS_INVALID"
            )
        return v


# Notification settings schemas
class NotificationSettingsBase(BaseModel):
    channel: NotificationChannel
    enabled: bool = True
    priority: int = 1
    config: dict


# Lower sends first. Bounded so an out-of-range value is a 422, not a database overflow.
PRIORITY_MIN = 0
PRIORITY_MAX = 100


class NotificationSettingsCreate(NotificationSettingsBase):
    priority: int = Field(default=1, ge=PRIORITY_MIN, le=PRIORITY_MAX)


class NotificationSettingsUpdate(BaseModel):
    enabled: bool | None = None
    priority: int | None = Field(default=None, ge=PRIORITY_MIN, le=PRIORITY_MAX)
    config: dict | None = None


class NotificationSettingsResponse(NotificationSettingsBase):
    id: UUID
    user_id: UUID
    created_at: datetime
    updated_at: datetime
    config_error: str | None = None
    config_error_code: str | None = None
    config_error_params: dict[str, str | int | float] | None = None

    # A stored config that is not an object is reported through config_error, and showing it as
    # empty keeps the rest of the user's channels listable so the broken one can be deleted.
    @field_validator("config", mode="before")
    @classmethod
    def config_as_object(cls, value: object) -> dict:
        return value if isinstance(value, dict) else {}

    class Config:
        from_attributes = True


# Schedule schemas
class ScheduleBase(BaseModel):
    day_of_week: int  # 0=Monday, 6=Sunday (day to WEAR the outfit)
    notification_time: str  # HH:MM format
    occasion: Occasion = "casual"
    enabled: bool = True
    notify_day_before: bool = False  # If True, notification comes evening before

    @field_validator("day_of_week")
    @classmethod
    def validate_day(cls, v: int) -> int:
        if v < 0 or v > 6:
            raise ValueError("day_of_week must be 0-6 (Monday-Sunday)")
        return v

    @field_validator("notification_time")
    @classmethod
    def validate_time(cls, v: str) -> str:
        if not re.match(r"^([01]?[0-9]|2[0-3]):[0-5][0-9]$", v):
            raise ValueError("notification_time must be in HH:MM format")
        return v


class ScheduleCreate(ScheduleBase):
    pass


class ScheduleUpdate(BaseModel):
    day_of_week: int | None = None
    notification_time: str | None = None
    occasion: Occasion | None = None
    enabled: bool | None = None
    notify_day_before: bool | None = None

    @field_validator("notification_time")
    @classmethod
    def validate_time(cls, v: str | None) -> str | None:
        if v is not None and not re.match(r"^([01]?[0-9]|2[0-3]):[0-5][0-9]$", v):
            raise ValueError("notification_time must be in HH:MM format")
        return v

    @field_validator("day_of_week")
    @classmethod
    def validate_day(cls, v: int | None) -> int | None:
        if v is not None and (v < 0 or v > 6):
            raise ValueError("day_of_week must be 0-6 (Monday-Sunday)")
        return v


class ScheduleResponse(BaseModel):
    id: UUID
    user_id: UUID
    day_of_week: int
    notification_time: str  # Converted from Time object
    occasion: str
    enabled: bool
    notify_day_before: bool
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True

    @field_validator("notification_time", mode="before")
    @classmethod
    def convert_time(cls, v):
        if hasattr(v, "strftime"):
            return v.strftime("%H:%M")
        return v


# Notification delivery tracking
class NotificationResponse(BaseModel):
    id: UUID
    user_id: UUID
    outfit_id: UUID | None
    channel: str
    status: str
    attempts: int
    sent_at: datetime | None
    delivered_at: datetime | None
    error_message: str | None
    created_at: datetime

    class Config:
        from_attributes = True


class TestNotificationRequest(BaseModel):
    pass


class TestNotificationResponse(BaseModel):
    success: bool
    message: str


class MessageResponse(BaseModel):
    message: str
