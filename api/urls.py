from django.urls import path

from . import dashboard_views, views

urlpatterns = [
    path("health/", views.HealthView.as_view(), name="health"),
    path("memories/", views.MemoryListCreateView.as_view(), name="memory-list"),
    path("memories/<uuid:pk>/", views.MemoryDetailView.as_view(), name="memory-detail"),
    path("search/", views.SearchView.as_view(), name="search"),
    path("stats/", views.StatsView.as_view(), name="stats"),
    path("tags/", views.TagsView.as_view(), name="tags"),
    # Ingestion
    path("ingest/file/", views.IngestFileView.as_view(), name="ingest-file"),
    path("ingest/url/", views.IngestURLView.as_view(), name="ingest-url"),
    path("ingest/batch/", views.IngestBatchView.as_view(), name="ingest-batch"),
    # Dashboard (owner only)
    path("projects/", dashboard_views.ProjectListView.as_view(), name="project-list"),
    path(
        "projects/<path:domain>/",
        dashboard_views.ProjectDetailView.as_view(),
        name="project-detail",
    ),
    path("identity/", dashboard_views.IdentityListView.as_view(), name="identity-list"),
    path("identity/file/", dashboard_views.IdentityFileView.as_view(), name="identity-file"),
    path("identity/sync/", dashboard_views.IdentitySyncView.as_view(), name="identity-sync"),
    path("agent-keys/", dashboard_views.AgentKeyListView.as_view(), name="agent-key-list"),
    path("digests/", dashboard_views.DigestListView.as_view(), name="digest-list"),
]
