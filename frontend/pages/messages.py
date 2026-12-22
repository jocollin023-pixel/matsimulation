"""Messages (next.md B3): inbox at /messages and a conversation at
/messages/<conversation_id>.

Delivery is by polling: the inbox refreshes every 30 s and an open conversation every 15
s. ``/messages?calculation=<id>`` pre-fills a new conversation about that calculation
(the "Ask an expert" link on the calculation page).
"""

from __future__ import annotations

import dash_bootstrap_components as dbc
from dash import dcc, html

from frontend import session as auth_session
from frontend.components.common import login_required_notice, page_header

INBOX_REFRESH_MS = 30_000
THREAD_REFRESH_MS = 15_000
MAX_BODY = 5000


def inbox_layout(calculation: str | None = None, **_):
    if not auth_session.is_logged_in():
        return login_required_notice()
    about = (
        html.Div(["About calculation ", html.Code(calculation)], className="small mb-2")
        if calculation
        else None
    )
    compose = dbc.Card(
        [
            dbc.CardHeader(html.Span("New message", className="fw-semibold")),
            dbc.CardBody(
                [
                    about,
                    dcc.Store(id="msg-new-calculation", data=calculation),
                    dcc.Dropdown(
                        id="msg-new-recipient",
                        placeholder="To (experts and administrators)",
                        className="mb-2",
                    ),
                    dbc.Textarea(
                        id="msg-new-body",
                        placeholder="Write your message...",
                        maxLength=MAX_BODY,
                        style={"minHeight": "120px"},
                        className="mb-2",
                    ),
                    dbc.Button(
                        "Send",
                        id="msg-new-send",
                        color="primary",
                        size="sm",
                        n_clicks=0,
                    ),
                    html.Div(id="msg-new-alert", className="mt-2"),
                    dcc.Location(id="msg-new-redirect", refresh=False),
                ]
            ),
        ],
        className="shadow-sm mb-3",
    )
    return html.Div(
        [
            page_header(
                "Messages",
                icon="chat",
                eyebrow="Ask / discuss / decide",
                lead="Talk to experts and administrators about your calculations.",
            ),
            dcc.Interval(
                id="msg-inbox-refresh", interval=INBOX_REFRESH_MS, n_intervals=0
            ),
            dbc.Row(
                [
                    dbc.Col(
                        dbc.Card(
                            [
                                dbc.CardHeader(
                                    html.Span("Conversations", className="fw-semibold")
                                ),
                                dbc.CardBody(
                                    dcc.Loading(
                                        html.Div(id="msg-inbox-body"), delay_show=400
                                    )
                                ),
                            ],
                            className="shadow-sm mb-3",
                        ),
                        lg=7,
                    ),
                    dbc.Col(compose, lg=5),
                ]
            ),
        ]
    )


def thread_layout(conversation_id: str | None = None, **_):
    if not auth_session.is_logged_in():
        return login_required_notice()
    return html.Div(
        [
            dcc.Link("← All conversations", href="/messages", className="small"),
            dcc.Store(id="msg-thread-id", data=conversation_id),
            dcc.Store(id="msg-thread-version", data=0),
            dcc.Interval(
                id="msg-thread-refresh", interval=THREAD_REFRESH_MS, n_intervals=0
            ),
            html.Div(id="msg-thread-header", className="mt-2 mb-3"),
            dbc.Card(
                dbc.CardBody(
                    html.Div(
                        id="msg-thread-body",
                        style={"maxHeight": "60vh", "overflowY": "auto"},
                    )
                ),
                className="shadow-sm mb-3",
            ),
            dbc.Textarea(
                id="msg-reply-body",
                placeholder="Reply...",
                maxLength=MAX_BODY,
                style={"minHeight": "90px"},
                className="mb-2",
            ),
            dbc.Button(
                "Send", id="msg-reply-send", color="primary", size="sm", n_clicks=0
            ),
            html.Div(id="msg-reply-alert", className="mt-2"),
        ]
    )
