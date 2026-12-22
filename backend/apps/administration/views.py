"""Administrator APIs (webapp.md 5). Every view requires the administrator role."""

from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.throttling import BaseThrottle
from rest_framework.views import APIView

from backend.apps.administration import (
    catalog_admin,
    operations,
    policies,
    stats,
    users_admin,
)
from backend.apps.administration.audit import AuditLog
from backend.apps.calculations import approval_service, submission_service
from backend.apps.cluster.monitor import get_monitor
from backend.common.exceptions import NotFound
from backend.common.params import int_param
from backend.common.permissions import IsAdmin


def _ip(request) -> str | None:
    return BaseThrottle().get_ident(request) or None


def _body(request) -> dict:
    if not isinstance(request.data, dict):
        raise ValidationError({"body": ["Must be a JSON object."]})
    return dict(request.data)


class AdminView(APIView):
    permission_classes = [IsAdmin]


class ReconcileCalculationsView(AdminView):
    """POST /api/v1/admin/calculations/reconcile/ - synchronize every non-terminal
    calculation (one bounded batch)."""

    def post(self, request):
        result = submission_service.reconcile_all()
        AuditLog().record(
            "calculation.reconcile", actor_id=request.user.id, details=result
        )
        return Response(result)


# --- users (5.1) ----------------------------------------------------------------------


class AdminUsersView(AdminView):
    def get(self, request):
        q = request.query_params
        return Response(
            users_admin.list_users(
                search=q.get("search", ""),
                role=q.get("role") or None,
                status=q.get("status") or None,
                page=int_param(q.get("page"), 1),
                page_size=int_param(q.get("page_size"), 25),
            )
        )


class AdminUserDetailView(AdminView):
    def get(self, request, user_id: str):
        return Response(users_admin.detail(user_id))

    def patch(self, request, user_id: str):
        data = _body(request)
        unknown = set(data) - {"role", "status"}
        if unknown:
            raise ValidationError(
                {k: ["This field cannot be changed here."] for k in unknown}
            )
        return Response(
            users_admin.update(
                user_id,
                actor=request.user,
                role=data.get("role"),
                status=data.get("status"),
                ip=_ip(request),
            )
        )


class AdminUserPasswordView(AdminView):
    def post(self, request, user_id: str):
        password = _body(request).get("new_password")
        if not isinstance(password, str) or not password:
            raise ValidationError({"new_password": ["This field is required."]})
        return Response(
            users_admin.reset_password(
                user_id, actor=request.user, new_password=password, ip=_ip(request)
            )
        )


# --- catalog (5.2, 5.3) and workflows (5.5) -------------------------------------------


class AdminCatalogView(AdminView):
    def get(self, request):
        return Response(catalog_admin.catalog_overview())


class AdminProgramView(AdminView):
    def patch(self, request, program_id: str):
        return Response(
            {
                "program": catalog_admin.update_program(
                    program_id,
                    _body(request),
                    actor_id=request.user.id,
                    ip=_ip(request),
                )
            }
        )


class AdminCatalogItemView(AdminView):
    """PATCH properties/<id>, methods/<id>, profiles/<id> of a program."""

    updaters = {
        "properties": catalog_admin.update_property,
        "methods": catalog_admin.update_method,
        "profiles": catalog_admin.update_profile,
    }

    def patch(self, request, program_id: str, kind: str, item_id: str):
        updater = self.updaters.get(kind)
        if updater is None:
            raise NotFound("Unknown catalog section.")
        return Response(
            {
                "item": updater(
                    program_id,
                    item_id,
                    _body(request),
                    actor_id=request.user.id,
                    ip=_ip(request),
                )
            }
        )


class AdminWorkflowsView(AdminView):
    def get(self, request):
        return Response(operations.workflows())


# --- calculations (5.4), policies (5.6), usage (5.7) ----------------------------------


class AdminCalculationsView(AdminView):
    def get(self, request):
        return Response(operations.list_calculations(request.query_params))


class AdminStatsView(AdminView):
    """GET /api/v1/admin/stats/?days=7|30|90|365 - platform statistics from the
    application's database."""

    def get(self, request):
        try:
            days = int(request.query_params.get("days", 30))
        except ValueError:
            raise ValidationError({"days": ["Must be a number of days."]}) from None
        return Response(stats.platform_stats(days))


class AdminUsageReportView(AdminView):
    def get(self, request):
        q = request.query_params
        return Response(operations.usage_report(q.get("from"), q.get("to")))


class AdminResourceModelsView(AdminView):
    """GET /api/v1/admin/resources/ - measured job resources and the estimation model
    per program stage. POST .../resources/collect/ - record finished jobs of every
    calculation now (backfill).
    """

    def get(self, request):
        from backend.apps.calculations import resource_usage

        return Response(
            resource_usage.summary(
                max(1, min(int_param(request.query_params.get("limit"), 200), 2000))
            )
        )


class AdminCollectUsageView(AdminView):
    def post(self, request):
        from backend.apps.calculations import resource_usage

        result = resource_usage.backfill()
        AuditLog().record("resources.collect", actor_id=request.user.id, details=result)
        return Response(result)


class AdminPoliciesView(AdminView):
    def get(self, request):
        return Response(policies.describe())

    def patch(self, request):
        changes, errors = policies.validate(_body(request))
        if errors:
            raise ValidationError({k: [v] for k, v in errors.items()})
        before = policies.current()
        policies.update(changes, request.user.id)
        AuditLog().record(
            "policy.updated",
            actor_id=request.user.id,
            target_type="settings",
            target_id="policies",
            details={
                "changes": {
                    k: {"from": before.get(k), "to": v} for k, v in changes.items()
                }
            },
            ip=_ip(request),
        )
        return Response(policies.describe())


# --- cluster monitoring (5.7), read-only ----------------------------------------------


class AdminClusterQueueView(AdminView):
    def get(self, request):
        return Response(operations.queue_with_platform_jobs())


class AdminClusterHealthView(AdminView):
    def get(self, request):
        return Response(get_monitor().health())


class AdminClusterUtilizationView(AdminView):
    def get(self, request):
        q = request.query_params
        start = operations.parse_date(q.get("from"), "from")
        end = operations.parse_date(q.get("to"), "to", end=True)
        if not start or not end or end <= start:
            raise ValidationError(
                {
                    "from": [
                        "Give a start and an end date (YYYY-MM-DD), the end after the"
                        " start."
                    ]
                }
            )
        if (end - start).days > operations.MAX_REPORT_DAYS:
            raise ValidationError(
                {
                    "from": [
                        f"The range may span at most {operations.MAX_REPORT_DAYS} days."
                    ]
                }
            )
        return Response(
            get_monitor().utilization(start.date().isoformat(), end.date().isoformat())
        )


# --- audit logs (5.8) -----------------------------------------------------------------


class AdminAuditLogView(AdminView):
    def get(self, request):
        return Response(operations.audit_logs(request.query_params))


# --- approvals (next.md B2) -----------------------------------------------------------


def _calc_out(request, doc: dict) -> dict:
    from backend.apps.calculations.serializers import calculation_detail

    return calculation_detail(doc, viewer_id=request.user.id, viewer_is_admin=True)


class AdminApprovalsView(AdminView):
    """GET /api/v1/admin/approvals/ - calculations waiting for approval, oldest
    first."""

    def get(self, request):
        q = request.query_params
        return Response(
            approval_service.list_pending(
                page=int_param(q.get("page"), 1),
                page_size=int_param(q.get("page_size"), 50),
            )
        )


class AdminApproveView(AdminView):
    def post(self, request, calculation_id: str):
        doc = approval_service.approve(request.user, calculation_id, ip=_ip(request))
        return Response({"calculation": _calc_out(request, doc)})


class AdminRejectView(AdminView):
    def post(self, request, calculation_id: str):
        doc = approval_service.reject(
            request.user, calculation_id, _body(request).get("reason"), ip=_ip(request)
        )
        return Response({"calculation": _calc_out(request, doc)})


class AdminApproveBatchView(AdminView):
    def post(self, request, batch_id: str):
        return Response(
            approval_service.approve_batch(request.user, batch_id, ip=_ip(request))
        )


class AdminRejectBatchView(AdminView):
    def post(self, request, batch_id: str):
        return Response(
            approval_service.reject_batch(
                request.user, batch_id, _body(request).get("reason"), ip=_ip(request)
            )
        )
