from django.contrib import admin
from .models import PlazaJugador


@admin.register(PlazaJugador)
class PlazaJugadorAdmin(admin.ModelAdmin):
    list_display = ("numero", "usuario", "actualizada_en")
    readonly_fields = ("numero", "actualizada_en")
    fields = ("numero", "usuario", "actualizada_en")
    list_select_related = ("usuario",)
    actions = None

    # Solo el superusuario del portal administra las plazas en esta fase.
    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_change_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
