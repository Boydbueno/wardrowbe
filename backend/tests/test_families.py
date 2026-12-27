from datetime import date
from decimal import Decimal
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.auth import create_access_token
from app.config import Settings
from app.models import ClothingItem, Family, Outfit, User
from app.models.outfit import OutfitItem, OutfitSource, OutfitStatus
from app.schemas.family import FamilyUpdate
from app.services.family_service import FamilyService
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


@pytest.mark.asyncio
async def test_family_browsing_is_opt_in_read_only_and_independent_of_feed(
    client: AsyncClient, test_user: User, auth_headers: dict[str, str], db_session: AsyncSession
):
    family_url = "/api/v1/families/me"
    created = await client.post(
        "/api/v1/families", json={"name": "Household"}, headers=auth_headers
    )
    assert created.status_code == 201
    member, outsider = (
        User(
            external_id=f"{name}-{uuid4()}",
            email=f"{name}-{uuid4()}@example.com",
            display_name=name,
            timezone="UTC",
            is_active=True,
        )
        for name in ("Member", "Outsider")
    )
    identity, outsider_identity = await add_users_with_identities(db_session, member, outsider)
    member_headers = {"Authorization": f"Bearer {create_access_token(member.id, identity.id)}"}
    outsider_headers = {
        "Authorization": f"Bearer {create_access_token(outsider.id, outsider_identity.id)}"
    }
    active = ClothingItem(
        user_id=test_user.id,
        type="top",
        image_path=f"{test_user.id}/top.jpg",
        purchase_date=date(2025, 6, 15),
        purchase_price=Decimal("29.99"),
        tags={"size": "M", "material": "cotton", "source_url": "https://shop.example/top"},
    )
    archived = ClothingItem(
        user_id=test_user.id, type="shoes", image_path=f"{test_user.id}/shoes.jpg", is_archived=True
    )
    suggested = Outfit(
        user_id=test_user.id,
        occasion="casual",
        scheduled_for=date.today(),
        status=OutfitStatus.pending,
        source=OutfitSource.scheduled,
    )
    lookbook = Outfit(user_id=test_user.id, occasion="casual", source=OutfitSource.manual)
    db_session.add_all([active, archived, suggested, lookbook])
    await db_session.flush()
    db_session.add(OutfitItem(outfit_id=suggested.id, item_id=active.id, position=0))
    await db_session.commit()

    response = await client.post(
        "/api/v1/families/join",
        json={"invite_code": created.json()["invite_code"]},
        headers=member_headers,
    )
    assert response.status_code == 200
    browse_params = {"browse_family_member_id": str(test_user.id)}
    item_list, outfit_list = "/api/v1/items", "/api/v1/outfits"
    browse_urls = (item_list, outfit_list)
    family = (await client.get(family_url, headers=member_headers)).json()
    assert family["family_browsing_enabled"] is False
    assert family["family_feed_enabled"] is True

    for url in browse_urls:
        response = await client.get(url, params=browse_params, headers=member_headers)
        assert response.status_code == 403
        assert response.json()["error_code"] == "FAMILY_BROWSING_DISABLED"

    response = await client.patch(
        family_url, json={"family_browsing_enabled": True}, headers=member_headers
    )
    assert response.status_code == 403
    assert response.json()["error_code"] == "FAMILY_ADMIN_REQUIRED"

    response = await client.post(
        f"{outfit_list}/{suggested.id}/family-rating", json={"rating": 4}, headers=member_headers
    )
    assert response.status_code == 200

    for changes in ({"family_feed_enabled": False}, {"family_browsing_enabled": True}):
        response = await client.patch(family_url, json=changes, headers=auth_headers)
        assert response.status_code == 200
    assert response.json()["family_feed_enabled"] is False
    assert response.json()["family_browsing_enabled"] is True

    response = await client.get(item_list, params=browse_params, headers=member_headers)
    assert response.status_code == 200
    (item,) = response.json()["items"]
    assert item["id"] == str(active.id)
    assert "sig=" in item["image_url"]
    assert item["tags"] == {"size": "M", "material": "cotton"}
    assert "purchase_date" not in item
    assert "purchase_price" not in item

    response = await client.get(item_list, headers=auth_headers)
    assert response.status_code == 200
    (owner_item,) = response.json()["items"]
    assert owner_item["purchase_date"] == "2025-06-15"
    assert owner_item["purchase_price"] == "29.99"
    assert owner_item["tags"]["source_url"] == "https://shop.example/top"

    response = await client.get(outfit_list, params=browse_params, headers=member_headers)
    assert response.status_code == 200
    assert {outfit["id"] for outfit in response.json()["outfits"]} == {
        str(suggested.id),
        str(lookbook.id),
    }
    response = await client.get(
        outfit_list,
        params={**browse_params, "date_from": date.today().isoformat()},
        headers=member_headers,
    )
    (outfit,) = response.json()["outfits"]
    assert outfit["id"] == str(suggested.id)
    assert outfit["status"] == "pending"
    assert outfit["family_ratings"] is None
    assert outfit["family_rating_average"] is None
    assert outfit["family_rating_count"] is None

    response = await client.get(f"{outfit_list}/{suggested.id}", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["family_ratings"][0]["rating"] == 4

    response = await client.get(
        outfit_list, params={**browse_params, "item_id": str(active.id)}, headers=member_headers
    )
    assert response.status_code == 200
    (outfit,) = response.json()["outfits"]
    assert outfit["id"] == str(suggested.id)
    (outfit_item,) = outfit["items"]
    assert outfit_item["id"] == str(active.id)
    assert "purchase_date" not in outfit_item
    assert "purchase_price" not in outfit_item

    for url in browse_urls:
        response = await client.get(url, params=browse_params, headers=outsider_headers)
        assert response.status_code == 403
        assert response.json()["error_code"] == "NOT_IN_FAMILY"
        response = await client.get(
            url, params={"browse_family_member_id": str(outsider.id)}, headers=member_headers
        )
        assert response.status_code == 403
        assert response.json()["error_code"] == "MEMBER_NOT_IN_FAMILY"

    response = await client.get(
        outfit_list, params={"family_member_id": str(test_user.id)}, headers=member_headers
    )
    assert response.status_code == 403
    assert response.json()["error_code"] == "FAMILY_FEED_DISABLED"
    response = await client.patch(
        f"{item_list}/{active.id}", json={"name": "Changed"}, headers=member_headers
    )
    assert response.status_code == 404
    response = await client.delete(f"{outfit_list}/{suggested.id}", headers=member_headers)
    assert response.status_code == 404

    member_params = {"browse_family_member_id": str(member.id)}
    for url in browse_urls:
        response = await client.get(url, params=member_params, headers=auth_headers)
        assert response.status_code == 200
    member.is_active = False
    await db_session.commit()
    for url in browse_urls:
        response = await client.get(url, params=member_params, headers=auth_headers)
        assert response.status_code == 403
        assert response.json()["error_code"] == "MEMBER_NOT_IN_FAMILY"
    member.is_active = True
    await db_session.commit()

    response = await client.patch(
        family_url, json={"family_browsing_enabled": False}, headers=auth_headers
    )
    assert response.json()["family_browsing_enabled"] is False
    for url in browse_urls:
        response = await client.get(url, params=browse_params, headers=member_headers)
        assert response.status_code == 403
        assert response.json()["error_code"] == "FAMILY_BROWSING_DISABLED"
        assert (await client.get(url, headers=auth_headers)).status_code == 200


@pytest.mark.asyncio
async def test_family_settings_merge_latest_values(
    client: AsyncClient,
    auth_headers: dict[str, str],
    session_maker: async_sessionmaker[AsyncSession],
):
    family_url = "/api/v1/families/me"
    created = await client.post(
        "/api/v1/families", json={"name": "Household"}, headers=auth_headers
    )
    assert created.status_code == 201
    family_id = UUID(created.json()["id"])
    response = await client.patch(
        family_url, json={"family_feed_enabled": True}, headers=auth_headers
    )
    assert response.status_code == 200

    async with session_maker() as session:
        family = await session.get(Family, family_id)
        assert family is not None
        assert family.family_feed_enabled is True
        response = await client.patch(
            family_url, json={"family_feed_enabled": False}, headers=auth_headers
        )
        assert response.status_code == 200

        service = FamilyService(session)
        await service.update(family, FamilyUpdate(family_feed_enabled=True))
        await session.commit()

        response = await client.patch(
            family_url, json={"family_browsing_enabled": True}, headers=auth_headers
        )
        assert response.status_code == 200
        await service.update(family, FamilyUpdate(family_feed_enabled=False))
        await session.commit()

    response = await client.get(family_url, headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["family_feed_enabled"] is False
    assert response.json()["family_browsing_enabled"] is True
