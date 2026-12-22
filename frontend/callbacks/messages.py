"""Messages page callbacks (next.md B3) and the navbar unread badge."""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import Input, Output, State, callback, dcc, html, no_update

from frontend import session as auth_session
from frontend.api_client import ApiError, AuthExpired, error_message, session_client
from frontend.callbacks.common import session_expired
from frontend.components.common import alert, fmt_time

ROLE_LABEL = {"admin": "administrator", "expert": "expert", "user": "user"}


def _person(card: dict | None) -> str:
    if not card:
        return "(deleted user)"
    name = card.get("full_name") or card["username"]
    return f"{name} ({ROLE_LABEL.get(card.get('role'), card.get('role'))})"


def conversation_list(rows: list[dict]):
    if not rows:
        return html.Div("No conversations yet.", className="text-muted small")
    return dbc.ListGroup(
        [
            dbc.ListGroupItem(
                [
                    html.Div(
                        [
                            html.Span(
                                _person(r.get("with")),
                                className="fw-semibold" if r.get("unread") else "",
                            ),
                            (
                                dbc.Badge(r["unread"], color="danger", className="ms-2")
                                if r.get("unread")
                                else None
                            ),
                            html.Small(
                                fmt_time(r.get("last_message_at")),
                                className="text-muted float-end",
                            ),
                        ]
                    ),
                    html.Div(
                        [
                            (
                                html.Code(r["calculation_id"], className="me-2")
                                if r.get("calculation_id")
                                else None
                            ),
                            html.Small(r.get("preview") or "", className="text-muted"),
                        ]
                    ),
                ],
                href=f"/messages/{r['conversation_id']}",
                action=True,
            )
            for r in rows
        ],
        flush=True,
    )


def message_list(rows: list[dict]):
    if not rows:
        return html.Div("No messages yet.", className="text-muted small")
    return html.Div(
        [
            html.Div(
                [
                    html.Div(
                        m["body"],
                        className="p-2 rounded "
                        + ("bg-primary text-white" if m["mine"] else "bg-light"),
                        style={
                            "whiteSpace": "pre-wrap",
                            "display": "inline-block",
                            "maxWidth": "80%",
                        },
                    ),
                    html.Div(
                        html.Small(
                            fmt_time(m.get("created_at")), className="text-muted"
                        )
                    ),
                ],
                className="mb-2 " + ("text-end" if m["mine"] else "text-start"),
            )
            for m in rows
        ]
    )


def _error(exc: Exception):
    if isinstance(exc, AuthExpired):
        return session_expired()
    return alert(error_message(exc))


# --- inbox ----------------------------------------------------------------------------


@callback(
    Output("msg-inbox-body", "children"),
    Input("msg-inbox-refresh", "n_intervals"),
)
def load_inbox(_n):
    try:
        data = session_client().conversations()
    except ApiError as exc:
        return _error(exc)
    return conversation_list(data["results"])


@callback(
    Output("msg-new-recipient", "options"),
    Input("msg-new-recipient", "search_value"),
)
def load_contacts(search):
    try:
        contacts = session_client().message_contacts(search or "")
    except ApiError:
        return no_update
    return [{"label": _person(c), "value": c["username"]} for c in contacts]


@callback(
    Output("msg-new-alert", "children"),
    Output("msg-new-redirect", "pathname"),
    Input("msg-new-send", "n_clicks"),
    State("msg-new-recipient", "value"),
    State("msg-new-body", "value"),
    State("msg-new-calculation", "data"),
    prevent_initial_call=True,
)
def send_new(n, recipient, body, calculation_id):
    if not n:
        return no_update, no_update
    if not recipient or not (body or "").strip():
        return alert("Choose a recipient and write a message.", "warning"), no_update
    try:
        data = session_client().start_conversation(
            recipient, body, calculation_id=calculation_id
        )
    except ApiError as exc:
        return _error(exc), no_update
    return None, f"/messages/{data['conversation']['conversation_id']}"


# --- conversation ---------------------------------------------------------------------


@callback(
    Output("msg-thread-header", "children"),
    Output("msg-thread-body", "children"),
    Input("msg-thread-refresh", "n_intervals"),
    Input("msg-thread-version", "data"),
    State("msg-thread-id", "data"),
)
def load_thread(_n, _version, conversation_id):
    if not conversation_id:
        return alert("No conversation selected."), None
    try:
        client = session_client()
        data = client.conversation_messages(conversation_id)
        if data["conversation"].get("unread"):
            client.mark_conversation_read(conversation_id)
    except ApiError as exc:
        return _error(exc), None
    conv = data["conversation"]
    header = html.Div(
        [
            html.H4(
                ["Conversation with ", _person(conv.get("with"))], className="mb-1"
            ),
            (
                html.Div(
                    [
                        "About calculation ",
                        dcc.Link(
                            html.Code(conv["calculation_id"]),
                            href=f"/calculations/{conv['calculation_id']}",
                        ),
                    ],
                    className="small",
                )
                if conv.get("calculation_id")
                else None
            ),
            html.Small(
                "Older messages are not shown." if data.get("has_more") else "",
                className="text-muted",
            ),
        ]
    )
    return header, message_list(data["results"])


@callback(
    Output("msg-reply-alert", "children"),
    Output("msg-reply-body", "value"),
    Output("msg-thread-version", "data"),
    Input("msg-reply-send", "n_clicks"),
    State("msg-reply-body", "value"),
    State("msg-thread-id", "data"),
    State("msg-thread-version", "data"),
    prevent_initial_call=True,
)
def send_reply(n, body, conversation_id, version):
    if not n:
        return no_update, no_update, no_update
    if not (body or "").strip():
        return alert("Write a message first.", "warning"), no_update, no_update
    try:
        session_client().send_message(conversation_id, body)
    except ApiError as exc:
        return _error(exc), no_update, no_update
    return None, "", (version or 0) + 1


# --- navbar badge ---------------------------------------------------------------------


@callback(
    Output("nav-unread-messages", "children"),
    Input("nav-unread-poll", "n_intervals"),
)
def unread_badge(_n):
    if not auth_session.is_logged_in():
        return None
    try:
        count = session_client().unread_messages()
    except ApiError:
        return no_update
    return str(count) if count else None
