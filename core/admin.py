from django.contrib import admin

from .models import Memory


@admin.register(Memory)
class MemoryAdmin(admin.ModelAdmin):
    """View and delete only. Saving here would skip the secret check and the
    embedding, and a rejected form shows what was typed again."""

    list_display = ("id", "short_content", "source", "importance", "created_at")
    list_filter = ("source", "created_at")
    search_fields = ("content",)
    readonly_fields = ("id", "content_tsv", "created_at", "updated_at")
    exclude = ("embedding",)  # 768 numbers, which a read-only page cannot display

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def short_content(self, obj):
        return obj.content[:100]

    short_content.short_description = "Content"
