"""Cluster status page: loads the aggregated SLURM summary from the API on each refresh."""

from dash import Input, Output, callback

from frontend.api_client import ApiError, AuthExpired, session_client
from frontend.callbacks.common import session_expired
from frontend.components.common import alert
from frontend.pages.cluster import cluster_view


@callback(Output("cluster-body", "children"), Input("cluster-refresh", "n_intervals"))
def refresh_cluster(_n):
    try:
        return cluster_view(session_client().cluster_summary())
    except AuthExpired:
        return session_expired()
    except ApiError as exc:
        return alert(exc.message, "warning")
