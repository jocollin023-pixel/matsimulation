"""Messages pages (next.md B3)."""

import json

import plotly
import pytest

from frontend import session as auth_session
from frontend.callbacks import messages as cb
from frontend.pages import messages as pages

from .conftest import USER, token_pair

ERIN = {"id": "u2", "username": "erin", "full_name": "Erin Expert", "role": "expert"}
CONV = {
    "conversation_id": "conv-1",
    "with": ERIN,
    "calculation_id": "calc-1",
    "preview": "Use 8x8x8.",
    "last_message_at": "2026-11-29T10:00:00+00:00",
    "unread": 1,
}


def _render(component) -> str:
    return json.dumps(component, cls=plotly.utils.PlotlyJSONEncoder)


@pytest.fixture
def logged_in(app):
    with app.server.test_request_context("/messages"):
        auth_session.login_session(token_pair(), USER)
        yield


def test_inbox_and_thread_layouts(logged_in):
    inbox = _render(pages.inbox_layout(calculation="calc-7"))
    assert "msg-new-send" in inbox and "calc-7" in inbox
    assert "msg-reply-send" in _render(pages.thread_layout("conv-1"))


def test_layouts_require_login(app):
    with app.server.test_request_context("/messages"):
        assert "Log in" in _render(pages.inbox_layout())


def test_inbox_lists_conversations(logged_in, fake_api):
    fake_api(
        {("GET", "/messaging/conversations/"): (200, {"results": [CONV], "unread": 1})},
        cb,
    )
    out = _render(cb.load_inbox(0))
    assert (
        "Erin Expert (expert)" in out and "/messages/conv-1" in out and "calc-1" in out
    )


def test_send_new_redirects_to_conversation(logged_in, fake_api):
    http = fake_api(
        {
            ("POST", "/messaging/conversations/"): (
                201,
                {"conversation": CONV, "message": {}},
            )
        },
        cb,
    )
    assert "Choose a recipient" in _render(cb.send_new(1, None, "hi", None)[0])
    alert_, path = cb.send_new(1, "erin", "Is my k-mesh fine?", "calc-1")
    assert alert_ is None and path == "/messages/conv-1"
    assert http.calls[-1][2]["json"] == {
        "recipient": "erin",
        "body": "Is my k-mesh fine?",
        "calculation_id": "calc-1",
    }


def test_send_new_shows_policy_errors(logged_in, fake_api):
    fake_api(
        {
            ("POST", "/messaging/conversations/"): (
                403,
                {
                    "error": {
                        "code": "messaging_not_allowed",
                        "message": "A user cannot start a conversation with a user.",
                    }
                },
            )
        },
        cb,
    )
    alert_, path = cb.send_new(1, "ulrich", "hi", None)
    assert "cannot start a conversation" in _render(alert_) and path is cb.no_update


def test_thread_marks_read_and_reply(logged_in, fake_api):
    messages = {
        "conversation": CONV,
        "has_more": False,
        "results": [
            {
                "id": "m1",
                "sender_id": "u1",
                "mine": True,
                "body": "Is my k-mesh fine?",
                "created_at": None,
            },
            {
                "id": "m2",
                "sender_id": "u2",
                "mine": False,
                "body": "Use 8x8x8.",
                "created_at": None,
            },
        ],
    }
    http = fake_api(
        {
            ("GET", "/messaging/conversations/conv-1/messages/"): (200, messages),
            ("POST", "/messaging/conversations/conv-1/read/"): (204, None),
            ("POST", "/messaging/conversations/conv-1/messages/"): (
                201,
                {"message": {}},
            ),
        },
        cb,
    )
    header, body = cb.load_thread(0, 0, "conv-1")
    assert "Erin Expert" in _render(header) and "/calculations/calc-1" in _render(
        header
    )
    assert "Use 8x8x8." in _render(body)
    assert any(c[0] == "POST" and c[1].endswith("/read/") for c in http.calls)
    alert_, value, version = cb.send_reply(1, "Thanks!", "conv-1", 3)
    assert alert_ is None and value == "" and version == 4


def test_unread_badge(logged_in, fake_api):
    fake_api({("GET", "/messaging/unread/"): (200, {"unread": 3})}, cb)
    assert cb.unread_badge(0) == "3"
    fake_api({("GET", "/messaging/unread/"): (200, {"unread": 0})}, cb)
    assert cb.unread_badge(0) is None
