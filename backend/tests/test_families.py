from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.api.auth import create_access_token
from app.config import Settings
from app.models.user import User
from app.services.notification_providers import EmailProvider
from tests.identity_helpers import add_users_with_identities


class TestFamilyInviteEmail:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("smtp", "send_result"),
        [
            ({}, None),
            (
                {"smtp_host": "smtp.example.com", "smtp_user": "mailer"},
                {"success": False, "error": "SMTPUTF8 is not supported by this server"},
            ),
        ],
        ids=["smtp-unconfigured", "send-failed"],
    )
    async def test_invite_reports_an_email_that_did_not_go_out(
        self, client: AsyncClient, test_user, auth_headers, monkeypatch, smtp, send_result
    ):
        settings = Settings(_env_file=None, **smtp)
        monkeypatch.setattr("app.services.notification_providers.get_settings", lambda: settings)
        send = AsyncMock(return_value=send_result)

        await client.post("/api/v1/families", json={"name": "Household"}, headers=auth_headers)
        with patch.object(EmailProvider, "send", send):
            response = await client.post(
                "/api/v1/families/me/invite",
                json={"email": "guest@example.com"},
                headers=auth_headers,
            )

        assert response.status_code == 201
        assert response.json()["email_sent"] is False
        assert send.await_count == (1 if smtp else 0)


class TestFamilyInviteEmailValidation:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("submitted", "stored"),
        [
            (" Bob@Home.local", "bob@home.local"),
            ("o'brien@example.com", "o'brien@example.com"),
            ("user@münchen.de", "user@münchen.de"),
        ],
    )
    async def test_invite_accepts_and_mails_what_sign_in_accepts(
        self, client: AsyncClient, test_user, auth_headers, monkeypatch, submitted, stored
    ):
        settings = Settings(_env_file=None, smtp_host="smtp.example.com", smtp_user="mailer")
        monkeypatch.setattr("app.services.notification_providers.get_settings", lambda: settings)
        send = AsyncMock(return_value={"success": True})
        await client.post("/api/v1/families", json={"name": "Household"}, headers=auth_headers)

        with patch.object(EmailProvider, "send", send):
            response = await client.post(
                "/api/v1/families/me/invite",
                json={"email": submitted},
                headers=auth_headers,
            )

        assert response.status_code == 201
        assert response.json()["email"] == stored
        assert response.json()["email_sent"] is True
        send.assert_awaited_once()
        assert send.call_args.args[0].to == stored

    @pytest.mark.asyncio
    async def test_invite_rejects_malformed_email(
        self, client: AsyncClient, test_user, auth_headers
    ):
        await client.post("/api/v1/families", json={"name": "Household"}, headers=auth_headers)

        response = await client.post(
            "/api/v1/families/me/invite",
            json={"email": "not-an-email"},
            headers=auth_headers,
        )

        assert response.status_code == 422


class TestJoinByCodeSettlesEmailInvite:
    @pytest.mark.asyncio
    async def test_joining_by_code_clears_the_pending_invite_for_that_email(
        self, client: AsyncClient, db_session, test_user, auth_headers
    ):
        guest = User(
            id=uuid4(),
            external_id=f"guest-{uuid4()}",
            email=f"Guest-{uuid4()}@Example.com",
            display_name="Guest",
            timezone="UTC",
            is_active=True,
        )
        (guest_identity,) = await add_users_with_identities(db_session, guest)
        await db_session.commit()
        guest_headers = {
            "Authorization": f"Bearer {create_access_token(guest.id, guest_identity.id)}"
        }

        created = await client.post(
            "/api/v1/families", json={"name": "Household"}, headers=auth_headers
        )
        invite_code = created.json()["invite_code"]
        with patch.object(EmailProvider, "send", AsyncMock(return_value=None)):
            invited = await client.post(
                "/api/v1/families/me/invite",
                json={"email": guest.email.lower()},
                headers=auth_headers,
            )
        assert invited.status_code == 201
        before = await client.get("/api/v1/families/me", headers=auth_headers)
        assert [i["email"] for i in before.json()["pending_invites"]] == [guest.email.lower()]

        joined = await client.post(
            "/api/v1/families/join", json={"invite_code": invite_code}, headers=guest_headers
        )

        assert joined.status_code == 200
        after = await client.get("/api/v1/families/me", headers=auth_headers)
        assert after.json()["pending_invites"] == []
        assert guest.email in [m["email"] for m in after.json()["members"]]
