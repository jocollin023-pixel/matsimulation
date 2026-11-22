"""Account page callbacks: profile update and password change."""

from __future__ import annotations

from dash import Input, Output, State, callback

from frontend import session as auth_session
from frontend.api_client import ApiError, AuthExpired, error_message, session_client
from frontend.components.common import alert, login_required_notice


@callback(
    Output("profile-alert", "children"),
    Input("profile-save", "n_clicks"),
    State("profile-name", "value"),
    State("profile-company", "value"),
    State("profile-position", "value"),
    prevent_initial_call=True,
)
def save_profile(_clicks, name, company, position):
    if not name or not name.strip():
        return alert("Full name cannot be empty.")
    try:
        user = session_client().update_me(full_name=name.strip(), company=(company or "").strip(),
                                          position=(position or "").strip())
    except AuthExpired:
        auth_session.logout_session()
        return login_required_notice()
    except ApiError as exc:
        return alert(error_message(exc))
    auth_session.update_user(user)
    return alert("Profile saved.", "success")


@callback(
    Output("pw-alert", "children"),
    Input("pw-save", "n_clicks"),
    State("pw-current", "value"),
    State("pw-new", "value"),
    State("pw-confirm", "value"),
    prevent_initial_call=True,
)
def change_password(_clicks, current, new, confirm):
    if not current or not new:
        return alert("Enter your current and new password.")
    if new != confirm:
        return alert("New passwords do not match.")
    try:
        data = session_client().change_password(current, new)
    except AuthExpired:
        auth_session.logout_session()
        return login_required_notice()
    except ApiError as exc:
        return alert(error_message(exc))
    return alert(data.get("detail", "Password changed."), "success")
