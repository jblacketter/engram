"""Owner-only dashboard endpoints (Phase 14: status-dashboard).

Every view here must subclass OwnerView; a test enumerates the routes.
"""

from asgiref.sync import async_to_sync
from rest_framework import serializers, status
from rest_framework.parsers import JSONParser
from rest_framework.response import Response
from rest_framework.views import APIView

from core.models import AgentKey, Memory
from core.services import identity_service, project_service

from .permissions import OwnerOnly
from .throttling import ReadRateThrottle, WriteRateThrottle

DIGEST_LIMIT = 5


class OwnerView(APIView):
    permission_classes = [OwnerOnly]
    parser_classes = [JSONParser]

    def get_throttles(self):
        if self.request.method == "GET":
            return [ReadRateThrottle()]
        return [WriteRateThrottle()]


def _error(message: str, code: str, http_status: int) -> Response:
    return Response({"error": message, "code": code}, status=http_status)


def _identity_error(exc: identity_service.IdentityFileError) -> Response:
    if isinstance(exc, identity_service.IdentityFileMissing):
        return _error(str(exc), "not_found", status.HTTP_404_NOT_FOUND)
    if isinstance(exc, identity_service.IdentityConflict):
        return _error(str(exc), "conflict", status.HTTP_409_CONFLICT)
    if isinstance(exc, identity_service.IdentityReadOnly):
        return _error(str(exc), "read_only", status.HTTP_409_CONFLICT)
    return _error(str(exc), "invalid", status.HTTP_400_BAD_REQUEST)


class ProjectListView(OwnerView):
    def get(self, request):
        return Response(project_service.list_projects())


class ProjectDetailView(OwnerView):
    def get(self, request, domain):
        project = project_service.get_project(domain)
        if project is None:
            return _error("Project not found.", "not_found", status.HTTP_404_NOT_FOUND)
        return Response(project)


class IdentityListView(OwnerView):
    def get(self, request):
        root = identity_service.identity_root()
        exists = root.is_dir()
        return Response(
            {
                "exists": exists,
                "writable": exists and identity_service.is_writable(root),
                "in_git": exists and identity_service.in_git(root),
                "files": identity_service.sync_states(root) if exists else [],
            }
        )


class IdentityWriteSerializer(serializers.Serializer):
    path = serializers.CharField(trim_whitespace=False)
    content = serializers.CharField(trim_whitespace=False, allow_blank=True)
    # Required even when null, so forgetting it cannot mean "create".
    base_sha256 = serializers.CharField(allow_null=True)


class IdentityFileView(OwnerView):
    def get(self, request):
        path = request.query_params.get("path", "")
        try:
            content, sha256 = identity_service.read_dashboard_file(
                identity_service.identity_root(), path
            )
        except identity_service.IdentityFileError as exc:
            return _identity_error(exc)
        return Response({"path": path, "content": content, "sha256": sha256})

    def put(self, request):
        serializer = IdentityWriteSerializer(data=request.data)
        if not serializer.is_valid():
            detail = "; ".join(f"{k}: {v[0]}" for k, v in serializer.errors.items())
            return _error(detail, "invalid", status.HTTP_400_BAD_REQUEST)
        data = serializer.validated_data
        try:
            sha256 = identity_service.safe_write(
                identity_service.identity_root(),
                data["path"],
                data["content"],
                data["base_sha256"],
            )
        except identity_service.IdentityFileError as exc:
            return _identity_error(exc)
        return Response({"path": data["path"], "sha256": sha256})


class IdentitySyncView(OwnerView):
    def post(self, request):
        root = identity_service.identity_root()
        if not root.is_dir():
            return _error("Identity directory not found.", "not_found", status.HTTP_404_NOT_FOUND)
        try:
            # Never prune or repair from here; deletion stays in the CLI.
            report = async_to_sync(identity_service.sync)(root)
        except identity_service.IdentitySyncBusy as exc:
            return _error(str(exc), "sync_busy", status.HTTP_409_CONFLICT)
        return Response(report)


class AgentKeyListView(OwnerView):
    def get(self, request):
        # Named fields only: key_hash must never leave the server.
        return Response(
            AgentKey.objects.values(
                "name",
                "default_domain",
                "allowed_domains",
                "is_active",
                "created_at",
                "last_used_at",
            )
        )


class DigestListView(OwnerView):
    def get(self, request):
        digests = Memory.objects.filter(tags__contains=["type:digest"]).order_by("-created_at")
        return Response(digests.values("id", "content", "created_at")[:DIGEST_LIMIT])
