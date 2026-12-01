import importlib

from django.apps import apps
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse

from .models import Department, Employee, EmployeeRole


class EmployeeRoleTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.plain_user = User.objects.create_user(
            username="empleado-plain", password="test1234"
        )
        cls.staff_user = User.objects.create_user(
            username="empleado-staff", password="test1234", is_staff=True
        )
        cls.department = Department.objects.create(name="Sistemas")
        cls.production_employee = Employee.objects.create(
            first_name="Ana",
            last_name="Pérez",
            department=cls.department,
            created_by=cls.plain_user,
        )
        cls.staff_employee = Employee.objects.create(
            first_name="Bea",
            last_name="Luna",
            department=cls.department,
            role=EmployeeRole.STAFF,
            user=cls.staff_user,
            created_by=cls.plain_user,
        )


class EmployeeRoleModelTest(EmployeeRoleTestBase):
    def test_new_employee_defaults_to_production(self):
        # Regla que clasificó a los empleados existentes en la
        # migración 0002: sin rol explícito, producción.
        self.assertEqual(self.production_employee.role, EmployeeRole.PRODUCCION)

    def test_staff_and_production_querysets(self):
        # Scoped al departamento de la prueba: la BD trae además el
        # empleado placeholder "Sin Asignar" (data migration
        # inventory.0005), que cae en producción por el default.
        staff = Employee.objects.staff().filter(department=self.department)
        production = Employee.objects.production().filter(
            department=self.department
        )
        self.assertEqual(list(staff), [self.staff_employee])
        self.assertEqual(list(production), [self.production_employee])

    def test_clean_rejects_staff_without_account(self):
        employee = Employee(
            first_name="Cara",
            last_name="Sol",
            department=self.department,
            role=EmployeeRole.STAFF,
        )
        with self.assertRaises(ValidationError) as ctx:
            employee.full_clean()
        self.assertIn(
            "Un empleado staff debe tener una cuenta de usuario vinculada",
            ctx.exception.message_dict["user"],
        )

    def test_clean_rejects_production_with_account(self):
        employee = Employee(
            first_name="Cara",
            last_name="Sol",
            department=self.department,
            user=self.staff_user,
        )
        with self.assertRaises(ValidationError) as ctx:
            employee.full_clean()
        self.assertIn(
            "Un empleado de producción no puede tener cuenta de usuario",
            ctx.exception.message_dict["user"],
        )

    def test_clean_rejects_non_staff_account(self):
        employee = Employee(
            first_name="Cara",
            last_name="Sol",
            department=self.department,
            role=EmployeeRole.STAFF,
            user=self.plain_user,
        )
        with self.assertRaises(ValidationError) as ctx:
            employee.full_clean()
        self.assertIn(
            "La cuenta vinculada debe pertenecer a un usuario staff",
            ctx.exception.message_dict["user"],
        )

    def test_clean_accepts_staff_with_staff_account(self):
        self.staff_employee.full_clean()

    def test_bulk_update_rejects_staff_without_account(self):
        # update() no pasa por clean(): el CheckConstraint es la
        # protección real. El savepoint externo restaura la transacción
        # rota para el resto de la prueba (mismo patrón que
        # MovementConstraintsTest).
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Employee.objects.filter(pk=self.production_employee.pk).update(
                    role=EmployeeRole.STAFF
                )

    def test_bulk_update_rejects_production_with_account(self):
        otra_cuenta = User.objects.create_user(
            username="empleado-otra", password="test1234", is_staff=True
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Employee.objects.filter(pk=self.production_employee.pk).update(
                    user=otra_cuenta
                )

    def test_second_employee_with_same_account_is_rejected(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Employee.objects.create(
                    first_name="Dana",
                    last_name="Río",
                    department=self.department,
                    role=EmployeeRole.STAFF,
                    user=self.staff_user,
                    created_by=self.plain_user,
                )

    def test_deleting_linked_account_is_protected(self):
        with self.assertRaises(ProtectedError):
            self.staff_user.delete()


class EmployeeStaffDataMigrationTest(TestCase):
    """La data migration 0003, ejecutada directamente.

    El módulo de migración empieza con dígitos, así que se importa con
    importlib. Se le pasa el registry real de apps y schema_editor=None
    porque la función no lo usa; lo importante es su lógica: departamento
    "Administración" + una ficha staff por cuenta sin vínculo.
    """

    @classmethod
    def setUpTestData(cls):
        cls.staff_user = User.objects.create_user(
            username="migracion-staff", password="test1234", is_staff=True
        )

    def run_data_migration(self):
        migration = importlib.import_module(
            "employees.migrations.0003_departamento_administracion_empleados_staff"
        )
        migration.create_departamento_administracion_y_empleados_staff(apps, None)

    def test_creates_departamento_and_staff_employee(self):
        self.run_data_migration()

        employee = Employee.objects.get(user=self.staff_user)
        self.assertEqual(employee.role, EmployeeRole.STAFF)
        self.assertEqual(employee.department.name, "Administración")
        self.assertEqual(employee.user, self.staff_user)
        self.assertTrue(employee.is_active)
        self.assertEqual(employee.created_by, self.staff_user)

    def test_is_idempotent(self):
        self.run_data_migration()
        self.run_data_migration()

        self.assertEqual(
            Employee.objects.filter(user=self.staff_user).count(), 1
        )
        self.assertEqual(
            Department.objects.filter(name="Administración").count(), 1
        )

    def test_ignores_users_without_staff_flag(self):
        plain = User.objects.create_user(
            username="migracion-plain", password="test1234"
        )
        self.run_data_migration()

        self.assertFalse(Employee.objects.filter(user=plain).exists())


class EmployeeListViewRoleTest(EmployeeRoleTestBase):
    """Frontend público: badges de rol (paso 4 de docs/rev03/01)."""

    def test_list_shows_role_badges(self):
        response = self.client.get(reverse("employees:employees_list"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, ">Staff</span>")
        self.assertContains(response, ">Producción</span>")

    def test_detail_shows_role_badge(self):
        response = self.client.get(
            reverse("employees:employee_detail", args=[self.staff_employee.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, ">Staff</span>")

    def test_public_detail_never_exposes_account_username(self):
        # La ficha es de lectura pública: el rol sí, la cuenta jamás.
        response = self.client.get(
            reverse("employees:employee_detail", args=[self.staff_employee.pk])
        )

        self.assertNotContains(response, self.staff_user.username)
