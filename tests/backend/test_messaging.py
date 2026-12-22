"""Messaging between users, experts and administrators (next.md B3)."""

import pytest

from backend.apps.messaging.policy import can_start
from backend.common.db import collection
from backend.integrations.mongodb.collections import NOTIFICATIONS
from shared.enums import UserRole

from .helpers import req, submitted

M = "/api/v1/messaging"


@pytest.fixture
def people(auth_client):
    return {
        "user": auth_client("ursula"),
        "user2": auth_client("ulrich"),
        "expert": auth_client("erin", role=UserRole.EXPERT),
        "expert2": auth_client("evan", role=UserRole.EXPERT),
        "admin": auth_client("root", role=UserRole.ADMIN),
    }


def start(client, recipient, body="Hello", **extra):
    return client.post(
        f"{M}/conversations/",
        {"recipient": recipient, "body": body, **extra},
        format="json",
    )


@pytest.mark.parametrize(
    "sender, recipient, allowed",
    [
        (UserRole.USER, UserRole.EXPERT, True),
        (UserRole.USER, UserRole.ADMIN, True),
        (UserRole.USER, UserRole.USER, False),
        (UserRole.EXPERT, UserRole.EXPERT, True),
        (UserRole.EXPERT, UserRole.ADMIN, True),
        (UserRole.EXPERT, UserRole.USER, False),
        (UserRole.ADMIN, UserRole.USER, True),
    ],
)
def test_policy(sender, recipient, allowed):
    assert can_start(sender, recipient) is allowed


def test_user_writes_to_expert_and_expert_replies(people):
    user, _ = people["user"]
    expert, expert_user = people["expert"]
    resp = start(user, "erin", "Is my k-mesh fine?")
    assert resp.status_code == 201, resp.json()
    conv_id = resp.json()["conversation"]["conversation_id"]
    assert resp.json()["conversation"]["with"]["username"] == "erin"

    assert expert.get(f"{M}/unread/").json() == {"unread": 1}
    listing = expert.get(f"{M}/conversations/").json()
    assert (
        listing["unread"] == 1
        and listing["results"][0]["preview"] == "Is my k-mesh fine?"
    )
    thread = expert.get(f"{M}/conversations/{conv_id}/messages/").json()
    assert [m["body"] for m in thread["results"]] == [
        "Is my k-mesh fine?"
    ] and not thread["results"][0]["mine"]

    assert expert.post(f"{M}/conversations/{conv_id}/read/").status_code == 204
    assert expert.get(f"{M}/unread/").json() == {"unread": 0}
    reply = expert.post(
        f"{M}/conversations/{conv_id}/messages/", {"body": "Use 8x8x8."}, format="json"
    )
    assert reply.status_code == 201 and reply.json()["message"]["mine"] is True
    thread = user.get(f"{M}/conversations/{conv_id}/messages/").json()
    assert [m["body"] for m in thread["results"]] == [
        "Is my k-mesh fine?",
        "Use 8x8x8.",
    ]
    assert collection(NOTIFICATIONS).count_documents({"user_id": expert_user.id}) == 1


def test_same_pair_reuses_conversation_and_notifies_once(people):
    user, _ = people["user"]
    _, expert_user = people["expert"]
    first = start(user, "erin", "one").json()["conversation"]["conversation_id"]
    second = start(user, "erin", "two").json()["conversation"]["conversation_id"]
    assert first == second
    # only the first unread message notifies
    assert collection(NOTIFICATIONS).count_documents({"user_id": expert_user.id}) == 1


def test_user_to_user_is_refused_but_admin_can_write_users(people):
    user, _ = people["user"]
    admin, _ = people["admin"]
    assert start(user, "ulrich").status_code == 403
    assert user.get(f"{M}/conversations/").json()["results"] == []
    resp = start(admin, "ursula", "About your request...")
    assert resp.status_code == 201
    conv_id = resp.json()["conversation"]["conversation_id"]
    # the user can always reply inside an existing conversation
    assert (
        user.post(
            f"{M}/conversations/{conv_id}/messages/", {"body": "Thanks"}, format="json"
        ).status_code
        == 201
    )


def test_outsiders_cannot_read_or_post(people):
    user, _ = people["user"]
    other, _ = people["expert2"]
    conv_id = start(user, "erin").json()["conversation"]["conversation_id"]
    assert other.get(f"{M}/conversations/{conv_id}/messages/").status_code == 404
    assert (
        other.post(
            f"{M}/conversations/{conv_id}/messages/", {"body": "hi"}, format="json"
        ).status_code
        == 404
    )


@pytest.mark.parametrize(
    "payload, field",
    [
        ({"recipient": "erin", "body": "  "}, "body"),
        ({"recipient": "erin", "body": "x" * 5001}, "body"),
        ({"recipient": "nobody", "body": "hi"}, "recipient"),
        ({"recipient": "ursula", "body": "hi"}, "recipient"),
    ],
)
def test_validation(people, payload, field):
    user, _ = people["user"]
    resp = user.post(f"{M}/conversations/", payload, format="json")
    assert resp.status_code == 400 and field in str(resp.json())


def test_contacts_follow_policy(people):
    user, _ = people["user"]
    expert, _ = people["expert"]
    assert {c["username"] for c in user.get(f"{M}/contacts/").json()["results"]} == {
        "erin",
        "evan",
        "root",
    }
    assert {c["username"] for c in expert.get(f"{M}/contacts/").json()["results"]} == {
        "evan",
        "root",
    }
    assert [
        c["username"]
        for c in user.get(f"{M}/contacts/", {"search": "ER"}).json()["results"]
    ] == ["erin"]


def test_conversation_about_a_calculation(setup, auth_client):
    client, _, mid = setup  # an expert owning a calculation
    calc = submitted(client, req(mid, ["static"]))
    auth_client("evan", role=UserRole.EXPERT)
    resp = start(client, "evan", "Look at this", calculation_id=calc["calculation_id"])
    assert (
        resp.status_code == 201
        and resp.json()["conversation"]["calculation_id"] == calc["calculation_id"]
    )
    stranger, _ = auth_client("ursula")
    assert (
        start(stranger, "evan", "x", calculation_id=calc["calculation_id"]).status_code
        == 400
    )


def test_pagination_returns_newest_last(people):
    user, _ = people["user"]
    expert, _ = people["expert"]
    conv_id = start(user, "erin", "m0").json()["conversation"]["conversation_id"]
    for i in range(1, 5):
        expert.post(
            f"{M}/conversations/{conv_id}/messages/", {"body": f"m{i}"}, format="json"
        )
    page = user.get(f"{M}/conversations/{conv_id}/messages/", {"limit": 2}).json()
    assert [m["body"] for m in page["results"]] == ["m3", "m4"] and page["has_more"]
    older = user.get(
        f"{M}/conversations/{conv_id}/messages/",
        {"limit": 10, "before": page["results"][0]["id"]},
    ).json()
    assert [m["body"] for m in older["results"]] == ["m0", "m1", "m2"]


def test_messaging_is_listed_as_a_service(people):
    user, _ = people["user"]
    services = {s["id"] for s in user.get("/api/v1/services/").json()["services"]}
    assert "messaging" in services
