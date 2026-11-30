from django.contrib import admin
from django.contrib.auth.models import User
from django.db import models
from .models import Department, Employee


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ["name", "employee_count", "created_at"]
    search_fields = ["name", "description"]
    ordering = ["name"]
    readonly_fields = ["created_at"]

    fieldsets = (
        ("Información Principal", {"fields": ("name", "description")}),
        ("Metadatos", {"fields": ("created_at",), "classes": ("collapse",)}),
    )

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            _employee_count=models.Count(
                "employees", filter=models.Q(employees__is_active=True)
            )
        )

    def employee_count(self, obj):
        return getattr(obj, "_employee_count", 0)

    employee_count.short_description = "Empleados Activos"


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = [
        "last_name",
        "first_name",
        "department",
        "role_display",
        "cuenta",
        "is_active",
        "created_at",
        "created_by",
    ]
    # "role" en el filtro alcanza también para saber quién tiene
    # cuenta: el CheckConstraint employee_role_staff_has_user garantiza
    # que staff ⇔ cuenta vinculada, así que no hace falta otro filtro.
    list_filter = ["department", "is_active", "role"]
    search_fields = ["first_name", "last_name"]
    ordering = ["last_name", "first_name"]
    list_editable = ["is_active"]
    list_per_page = 25
    readonly_fields = ["created_at", "created_by"]
    # Cuenta como buscador (select2) en lugar de un <select> con todos
    # los usuarios: funciona sin configurar nada porque el admin de
    # auth.User ya define search_fields.
    autocomplete_fields = ["user"]
    empty_value_display = "—"

    fieldsets = (
        ("Información Personal", {"fields": ("first_name", "last_name")}),
        ("Departamento", {"fields": ("department",)}),
        ("Rol y cuenta", {"fields": ("role", "user")}),
        ("Estado", {"fields": ("is_active",)}),
        (
            "Metadatos",
            {"fields": ("created_at", "created_by"), "classes": ("collapse",)},
        ),
    )

    def role_display(self, obj):
        # get_role_display() muestra la etiqueta en español ("Staff" /
        # "Producción"); el campo crudo pintaría el valor guardado.
        return obj.get_role_display()

    role_display.short_description = "Rol"

    def cuenta(self, obj):
        # Producción nunca tiene cuenta (constraint), así que el guion
        # es el estado normal de la mayoría de la lista.
        return obj.user.username if obj.user else "—"

    cuenta.short_description = "Cuenta"

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        # Endurecimiento de UX, no la regla: solo ofrece cuentas que
        # Employee.clean() aceptaría. La regla sigue siendo triple:
        # este queryset, clean() (errores en español) y el
        # CheckConstraint en la base de datos.
        if db_field.name == "user":
            kwargs["queryset"] = User.objects.filter(is_staff=True)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def save_model(self, request, obj, form, change):
        if not change:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)
