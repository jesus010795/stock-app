from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.contrib.auth.models import User


class DepartmentQuerySet(models.QuerySet):
    def with_employee_count(self):
        """Anota la cantidad de empleados asociados al departamento."""
        return self.annotate(_employee_count=models.Count("employees"))


class DepartmentManager(models.Manager):
    def get_queryset(self):
        return DepartmentQuerySet(self.model, using=self._db)

    def with_employee_count(self):
        return self.get_queryset().with_employee_count()


class Department(models.Model):
    name = models.CharField(max_length=100, unique=True, verbose_name="Nombre del Departamento")
    description = models.TextField(blank=True, verbose_name="Descripción")
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def employee_count(self):
        """Cantidad de empleados en el departamento.

        Requiere que el queryset haya sido anotado mediante
        Department.objects.with_employee_count().
        """
        return getattr(self, "_employee_count", 0) or 0

    objects = DepartmentManager()

    class Meta:
        verbose_name = "Departamento"
        verbose_name_plural = "Departamentos"
        ordering = ["name"]

    def __str__(self):
        return self.name


class EmployeeRole(models.TextChoices):
    STAFF = "STAFF", "Staff"
    PRODUCCION = "PRODUC", "Producción"


class EmployeeQuerySet(models.QuerySet):
    def staff(self):
        """Empleados con rol staff (tienen cuenta de usuario vinculada)."""
        return self.filter(role=EmployeeRole.STAFF)

    def production(self):
        """Empleados con rol producción (sin cuenta de usuario)."""
        return self.filter(role=EmployeeRole.PRODUCCION)

    def with_consumption(self):
        """Anota la cantidad de productos distintos y el total consumido.

        El consumo se calcula a partir de los movimientos de tipo EXIT
        asociados a cada empleado.
        """
        from inventory.models import MovementType

        return self.annotate(
            _product_count=models.Count("movements__product", distinct=True),
            _total_qty=models.Sum(
                "movements__quantity",
                filter=models.Q(movements__movement_type=MovementType.EXIT),
            ),
        )


class EmployeeManager(models.Manager):
    def get_queryset(self):
        return EmployeeQuerySet(self.model, using=self._db)

    def staff(self):
        return self.get_queryset().staff()

    def production(self):
        return self.get_queryset().production()

    def with_consumption(self):
        return self.get_queryset().with_consumption()


class Employee(models.Model):
    first_name = models.CharField(max_length=100, verbose_name="Nombre")
    last_name = models.CharField(max_length=100, verbose_name="Apellido")
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name="employees",
        verbose_name="Departamento"
    )
    role = models.CharField(
        max_length=6,
        choices=EmployeeRole.choices,
        default=EmployeeRole.PRODUCCION,
        verbose_name="Rol",
    )
    user = models.OneToOneField(
        User,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="employee",
        verbose_name="Cuenta de usuario (solo staff)",
    )
    is_active = models.BooleanField(default=True, verbose_name="Activo")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Fecha de Creación")
    created_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name="created_employees",
        verbose_name="Creado por (Admin)"
    )

    @property
    def product_count(self):
        """Cantidad de productos distintos consumidos por el empleado.

        Requiere que el queryset haya sido anotado mediante
        Employee.objects.with_consumption().
        """
        return getattr(self, "_product_count", 0) or 0

    @property
    def total_consumed(self):
        """Cantidad total de unidades consumidas (salidas) por el empleado.

        Requiere que el queryset haya sido anotado mediante
        Employee.objects.with_consumption().
        """
        return getattr(self, "_total_qty", 0) or 0

    @property
    def project_product_count(self):
        """Productos distintos consumidos por el empleado EN UN proyecto.

        Requiere que el queryset haya sido anotado con
        _project_product_count (ver Project.involved_employees()).
        """
        return getattr(self, "_project_product_count", 0) or 0

    @property
    def project_total_consumed(self):
        """Unidades totales consumidas (salidas) por el empleado EN UN proyecto.

        Requiere que el queryset haya sido anotado con _project_total_qty
        (ver Project.involved_employees()).
        """
        return getattr(self, "_project_total_qty", 0) or 0

    objects = EmployeeManager()

    class Meta:
        verbose_name = "Empleado"
        verbose_name_plural = "Empleados"
        ordering = ["last_name", "first_name"]
        constraints = [
            # Coherencia rol ⇔ cuenta a nivel de base de datos: protege
            # los caminos que bypassan clean() (bulk_create, update(),
            # SQL crudo, loaddata). Ramas booleanas explícitas con
            # isnull: en SQLite un NULL silencioso dejaría pasar el
            # CHECK (lógica de tres valores).
            models.CheckConstraint(
                condition=(
                    (Q(role=EmployeeRole.STAFF) & Q(user__isnull=False))
                    | (~Q(role=EmployeeRole.STAFF) & Q(user__isnull=True))
                ),
                name="employee_role_staff_has_user",
            ),
        ]

    def clean(self):
        super().clean()

        if self.role == EmployeeRole.STAFF and not self.user:
            raise ValidationError(
                {"user": "Un empleado staff debe tener una cuenta de usuario vinculada"}
            )
        if self.role == EmployeeRole.PRODUCCION and self.user:
            raise ValidationError(
                {"user": "Un empleado de producción no puede tener cuenta de usuario"}
            )
        if self.user and not self.user.is_staff:
            raise ValidationError(
                {"user": "La cuenta vinculada debe pertenecer a un usuario staff"}
            )

    def __str__(self):
        return f"{self.last_name}, {self.first_name} ({self.department.name})"

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    @property
    def initials(self):
        """Iniciales para el avatar de presentación (p. ej. "AM")."""
        return f"{self.first_name[:1]}{self.last_name[:1]}".upper()

    @property
    def years_in_company(self):
        """Antigüedad en años, con 1 decimal (para presentación)."""
        from django.utils import timezone

        days = (timezone.now() - self.created_at).days
        return round(days / 365.25, 1)

    def total_movements(self):
        """Cantidad total de movimientos registrados por el empleado."""
        return self.movements.count()

    def recent_movements(self, limit=10):
        """Últimos movimientos registrados por el empleado.

        Retorna un queryset optimizado para la ficha del empleado:
        producto (con unidad), proyecto y almacén precargados.
        """
        from inventory.models import Movement

        return (
            Movement.objects.filter(employee=self)
            .select_related("product__unit", "project", "warehouse")
            .order_by("-created_at")[:limit]
        )

    def consumed_projects(self, limit=None):
        """Proyectos con movimientos registrados por el empleado.

        Distinct por proyecto, ordenados del más reciente al más
        antiguo según su fecha de registro. `limit` recorta la lista.
        """
        from projects.models import Project

        qs = (
            Project.objects.filter(movements__employee=self)
            .distinct()
            .order_by("-created_at")
        )
        if limit:
            qs = qs[:limit]
        return qs

    def exit_groups(self):
        """Historial de salidas del empleado agrupado por proyecto.

        Retorna una lista de diccionarios [{"project", "movements"}]
        con los proyectos ordenados por su salida más reciente y, dentro
        de cada grupo, las salidas también de la más reciente a la más
        antigua. Los movimientos sin proyecto se agrupan con project=None.
        """
        from collections import OrderedDict

        from inventory.models import Movement, MovementType

        movements = (
            Movement.objects.filter(employee=self, movement_type=MovementType.EXIT)
            .select_related("product__unit", "project", "warehouse")
            .order_by("-created_at")
        )

        groups = OrderedDict()
        for movement in movements:
            groups.setdefault(movement.project, []).append(movement)
        return [
            {"project": project, "movements": items}
            for project, items in groups.items()
        ]
