from dash import html


def layout(**_):
    return html.Div([html.H3("Page not found"), html.A("Back to the dashboard", href="/")])
