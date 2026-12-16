from datetime import date
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import create_access_token
from app.config import Settings
from app.models import Family, Outfit, User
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


@pytest.mark.asyncio
async def test_family_admin_can_toggle_feed_and_member_access(
    client: AsyncClient, test_user: User, auth_headers: dict[str, str], db_session: AsyncSession
):
    family_url = "/api/v1/families/me"
    outfits_url = "/api/v1/outfits"
    created = await client.post(
        "/api/v1/families", json={"name": "Household"}, headers=auth_headers
    )
    assert created.status_code == 201
    family = await db_session.get(Family, UUID(created.json()["id"]))
    assert family is not None
    family.settings = {"other_setting": True}

    member = User(
        external_id=f"member-{uuid4()}",
        email=f"member-{uuid4()}@example.com",
        display_name="Member",
        timezone="UTC",
        is_active=True,
    )
    (identity,) = await add_users_with_identities(db_session, member)
    member_headers = {"Authorization": f"Bearer {create_access_token(member.id, identity.id)}"}
    outfit = Outfit(user_id=test_user.id, occasion="casual", scheduled_for=date.today())
    db_session.add(outfit)
    await db_session.commit()

    response = await client.post(
        "/api/v1/families/join",
        json={"invite_code": created.json()["invite_code"]},
        headers=member_headers,
    )
    assert response.status_code == 200
    response = await client.get(family_url, headers=member_headers)
    assert response.json()["family_feed_enabled"] is True

    feed_url = f"{outfits_url}?family_member_id={test_user.id}"
    rating_url = f"{outfits_url}/{outfit.id}/family-rating"
    ratings_url = f"{outfits_url}/{outfit.id}/family-ratings"
    assert (await client.get(feed_url, headers=member_headers)).status_code == 200
    response = await client.post(rating_url, json={"rating": 4}, headers=member_headers)
    assert response.status_code == 200

    response = await client.patch(
        family_url, json={"family_feed_enabled": False}, headers=member_headers
    )
    assert response.status_code == 403
    assert response.json()["error_code"] == "FAMILY_ADMIN_REQUIRED"

    response = await client.patch(
        family_url, json={"name": None, "family_feed_enabled": False}, headers=auth_headers
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Household"
    assert response.json()["family_feed_enabled"] is False
    assert family.settings == {"other_setting": True, "family_feed_enabled": False}
    response = await client.get(family_url, headers=member_headers)
    assert response.json()["family_feed_enabled"] is False

    for method, url, kwargs in [
        ("GET", feed_url, {}),
        ("GET", ratings_url, {}),
        ("POST", rating_url, {"json": {"rating": 5}}),
        ("DELETE", rating_url, {}),
        ("GET", f"/api/v1/images/{test_user.id}/photo.jpg", {}),
    ]:
        response = await client.request(method, url, headers=member_headers, **kwargs)
        assert response.status_code == 403, (method, url, response.json())
        assert response.json()["error_code"] == "FAMILY_FEED_DISABLED"

    response = await client.get(ratings_url, headers=auth_headers)
    assert response.status_code == 403
    assert response.json()["error_code"] == "FAMILY_FEED_DISABLED"
    assert (await client.get(outfits_url, headers=auth_headers)).status_code == 200
    assert (await client.get(f"{outfits_url}/{outfit.id}", headers=auth_headers)).status_code == 200

    response = await client.patch(
        family_url, json={"name": "Renamed", "family_feed_enabled": None}, headers=auth_headers
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Renamed"
    assert response.json()["family_feed_enabled"] is False
    response = await client.patch(
        family_url, json={"family_feed_enabled": True}, headers=auth_headers
    )
    assert response.json()["family_feed_enabled"] is True
    assert (await client.get(feed_url, headers=member_headers)).status_code == 200
    assert (await client.get(ratings_url, headers=member_headers)).json()[0]["rating"] == 4
    assert (await client.delete(rating_url, headers=member_headers)).status_code == 204
