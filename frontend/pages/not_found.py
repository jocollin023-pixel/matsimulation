"""404 page: shown for any path no page is registered for, with a link back to the
dashboard."""

from dash import dcc, html


def layout(**_):
    return html.Div(
        [
            html.H3("Page not found"),
            dcc.Link("Back to the dashboard", href="/dashboard"),
        ]
    )
