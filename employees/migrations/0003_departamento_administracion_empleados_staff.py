"""Departamento "Administración" y empleados staff para usuarios sin vínculo.

Data migration del plan docs/rev03/01_administracion_usuarios_24_11_2026.md:

- crea el departamento "Administración" (get_or_create: idempotente) para
  los empleados staff;
- por cada usuario staff/superusuario sin empleado vinculado, crea su
  Employee con role=STAFF y la cuenta enlazada, de modo que el
  superusuario actual quede dentro de la lista de empleados.

No usa bulk_create ni .save() sin validación: cada fila es coherente
(STAFF con cuenta), así que pasa el CheckConstraint
employee_role_staff_has_user.
"""

from django.db import migrations
from django.db.models import Q


def create_departamento_administracion_y_empleados_staff(apps, schema_editor):
    Department = apps.get_model("employees", "Department")
    Employee = apps.get_model("employees", "Employee")
    User = apps.get_model("auth", "User")

    depto, _ = Department.objects.get_or_create(name="Administración")

    # Solo usuarios staff/superusuario SIN empleado vinculado: la
    # migración puede ejecutarse varias veces sin duplicar fichas.
    usuarios_sin_ficha = User.objects.filter(
        Q(is_staff=True) | Q(is_superuser=True),
        employee__isnull=True,
    )
    for user in usuarios_sin_ficha:
        Employee.objects.create(
            first_name=user.first_name or user.username,
            last_name=user.last_name or user.username,
            department=depto,
            role="STAFF",
            is_active=True,
            user=user,
            created_by=user,
        )


class Migration(migrations.Migration):

    dependencies = [
        ("employees", "0002_employee_role_employee_user_and_more"),
    ]

    operations = [
        migrations.RunPython(
            create_departamento_administracion_y_empleados_staff,
            migrations.RunPython.noop,
        ),
    ]
