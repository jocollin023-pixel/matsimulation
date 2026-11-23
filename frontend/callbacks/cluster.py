"""Cluster status page: loads the aggregated SLURM summary from the API on each refresh."""

from dash import Input, Output, callback

from frontend import session as auth_session
from frontend.api_client import ApiError, AuthExpired, session_client
from frontend.components.common import alert, login_required_notice
from frontend.pages.cluster import cluster_view


@callback(Output("cluster-body", "children"), Input("cluster-refresh", "n_intervals"))
def refresh_cluster(_n):
    try:
        return cluster_view(session_client().cluster_summary())
    except AuthExpired:
        auth_session.logout_session()
        return login_required_notice()
    except ApiError as exc:
        return alert(exc.message, "warning")
