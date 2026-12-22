"""Cluster status API (webapp.md 2.5, 4.8, 5.7). Read-only; aggregated for users,
detailed for admins."""

from rest_framework.response import Response
from rest_framework.views import APIView

from backend.apps.calculations.repository import CalculationRepository
from backend.apps.cluster.monitor import get_monitor
from backend.common.exceptions import NotFound
from backend.common.permissions import IsAdmin


class ClusterSummaryView(APIView):
    """GET /api/v1/cluster/summary/ - node states, CPUs, memory per partition, queue
    counts (no user data)."""

    def get(self, request):
        return Response(get_monitor().summary())


class AdminClusterNodesView(APIView):
    """GET /api/v1/admin/cluster/nodes/ - per-node details (administrators)."""

    permission_classes = [IsAdmin]

    def get(self, request):
        return Response(get_monitor().node_details())


class CalculationResourceUsageView(APIView):
    """GET /api/v1/calculations/{id}/resource-usage/ - sacct accounting for the
    calculation's SLURM jobs (when the cluster keeps accounting) and, under
    ``measured``, the usage the jobs measured themselves (cgroup probe, always
    available)."""

    def get(self, request, calculation_id: str):
        repo = CalculationRepository()
        doc = (
            repo.get(calculation_id)
            if request.user.is_admin
            else repo.get_visible(request.user.id, calculation_id)
        )
        if doc is None:
            raise NotFound("Calculation not found.")
        from backend.apps.calculations import resource_usage

        return Response(
            {
                "calculation_id": calculation_id,
                **get_monitor().job_usage(doc.get("slurm_job_ids") or []),
                "measured": resource_usage.calculation_records(calculation_id),
            }
        )
