from dash import dcc, html


def layout(**_):
    return html.Div([html.H3("Page not found"), dcc.Link("Back to the dashboard", href="/dashboard")])
