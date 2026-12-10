from decimal import Decimal

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from employees.models import Department, Employee
from inventory.models import AdjustmentType, Movement, MovementType
from products.models import Category, Product, Unit
from products.selectors import (
    product_consumption_by_project,
    product_detail_data,
    product_movement_totals,
    product_recent_movements,
)
from projects.models import Project, ProjectStatus
from warehouses.models import Warehouse


class ProductStockTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="stock-tester", password="test1234")
        cls.warehouse = Warehouse.objects.create(code="STK-1", name="Almacén de stock")
        cls.category = Category.objects.create(name="Stock test")
        cls.unit = Unit.objects.create(name="Unidades", abbreviation="u")
        cls.department = Department.objects.create(name="Stock department")
        cls.employee = Employee.objects.create(
            first_name="Test",
            last_name="Stock",
            department=cls.department,
            created_by=cls.user,
        )
        cls.product = Product.objects.create(
            sku="STK-0001",
            name="Producto con stock",
            category=cls.category,
            unit=cls.unit,
            warehouse=cls.warehouse,
        )
        cls.empty_product = Product.objects.create(
            sku="STK-0002",
            name="Producto sin stock",
            category=cls.category,
            unit=cls.unit,
            warehouse=cls.warehouse,
        )
        Movement.objects.create(
            product=cls.product,
            employee=cls.employee,
            movement_type=MovementType.ENTRY,
            quantity=Decimal("40"),
            reason="Carga inicial",
            created_by=cls.user,
        )
        Movement.objects.create(
            product=cls.product,
            employee=cls.employee,
            movement_type=MovementType.EXIT,
            quantity=Decimal("10"),
            reason="Consumo de prueba",
            created_by=cls.user,
        )

    def test_with_stock_matches_movement_stock(self):
        product = Product.objects.with_stock().get(pk=self.product.pk)

        self.assertEqual(product.stock, Decimal("30"))
        self.assertEqual(
            product.stock, Movement.get_stock_for_product(self.product)
        )

    def test_with_stock_is_zero_without_movements(self):
        product = Product.objects.with_stock().get(pk=self.empty_product.pk)

        self.assertEqual(product.stock, Decimal("0"))


class LowStockQuerySetTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="low-tester", password="test1234")
        cls.warehouse = Warehouse.objects.create(code="LOW-1", name="Almacén bajo")
        cls.category = Category.objects.create(name="Low stock")
        cls.unit = Unit.objects.create(name="Piezas", abbreviation="p")
        cls.department = Department.objects.create(name="Low stock department")
        cls.employee = Employee.objects.create(
            first_name="Low",
            last_name="Stock",
            department=cls.department,
            created_by=cls.user,
        )
        cls.out_of_stock = Product.objects.create(
            sku="STK-0101",
            name="Producto agotado",
            category=cls.category,
            unit=cls.unit,
            warehouse=cls.warehouse,
            minimum_stock=Decimal("10"),
        )
        cls.low_stock = Product.objects.create(
            sku="STK-0102",
            name="Producto con stock bajo",
            category=cls.category,
            unit=cls.unit,
            warehouse=cls.warehouse,
            minimum_stock=Decimal("10"),
        )
        cls.healthy = Product.objects.create(
            sku="STK-0103",
            name="Producto con stock sano",
            category=cls.category,
            unit=cls.unit,
            warehouse=cls.warehouse,
            minimum_stock=Decimal("10"),
        )
        cls.inactive_out_of_stock = Product.objects.create(
            sku="STK-0104",
            name="Producto inactivo agotado",
            category=cls.category,
            unit=cls.unit,
            warehouse=cls.warehouse,
            minimum_stock=Decimal("10"),
            is_active=False,
        )
        cls.without_minimum = Product.objects.create(
            sku="STK-0105",
            name="Producto sin stock mínimo",
            category=cls.category,
            unit=cls.unit,
            warehouse=cls.warehouse,
        )
        cls.negative_minimum = Product.objects.create(
            sku="STK-0106",
            name="Producto con stock mínimo negativo",
            category=cls.category,
            unit=cls.unit,
            warehouse=cls.warehouse,
            minimum_stock=Decimal("-5"),
        )
        Movement.objects.create(
            product=cls.low_stock,
            employee=cls.employee,
            movement_type=MovementType.ENTRY,
            quantity=Decimal("5"),
            reason="Carga inicial",
            created_by=cls.user,
        )
        Movement.objects.create(
            product=cls.healthy,
            employee=cls.employee,
            movement_type=MovementType.ENTRY,
            quantity=Decimal("50"),
            reason="Carga inicial",
            created_by=cls.user,
        )

    def test_low_stock_includes_only_products_at_or_below_minimum(self):
        skus = {product.sku for product in Product.objects.low_stock()}

        self.assertEqual(
            skus,
            {
                self.out_of_stock.sku,
                self.low_stock.sku,
                self.inactive_out_of_stock.sku,
            },
        )

    def test_low_stock_orders_agotado_first(self):
        skus = [product.sku for product in Product.objects.low_stock()]

        self.assertEqual(
            skus,
            [
                self.out_of_stock.sku,
                self.inactive_out_of_stock.sku,
                self.low_stock.sku,
            ],
        )

    def test_low_stock_matches_the_python_rule(self):
        expected = [
            product
            for product in Product.objects.with_stock()
            if product.is_low_stock
        ]
        expected.sort(
            key=lambda product: (
                product.stock_state != "agotado",
                product.stock_level_pct,
            )
        )

        self.assertEqual(
            [product.sku for product in Product.objects.low_stock()],
            [product.sku for product in expected],
        )

    def test_low_stock_is_lazy(self):
        with self.assertNumQueries(0):
            Product.objects.low_stock()

    def test_low_stock_uses_a_single_query_when_materialized(self):
        with self.assertNumQueries(1):
            list(Product.objects.low_stock())

    def test_low_stock_does_not_trigger_unit_n_plus_one(self):
        with self.assertNumQueries(1):
            abbreviations = [
                product.unit.abbreviation for product in Product.objects.low_stock()
            ]

        self.assertIn("p", abbreviations)


class ProductMovementSelectorsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="totals-tester", password="test1234")
        warehouse = Warehouse.objects.create(code="TOT-1", name="Almacén de totales")
        category = Category.objects.create(name="Categoría de totales")
        unit = Unit.objects.create(name="Piezas de totales", abbreviation="pt")
        department = Department.objects.create(name="Departamento de totales")
        cls.employee = Employee.objects.create(
            first_name="Totales",
            last_name="Selector",
            department=department,
            created_by=cls.user,
        )
        cls.product = Product.objects.create(
            sku="TOT-0001",
            name="Producto con totales",
            category=category,
            unit=unit,
            warehouse=warehouse,
        )
        cls.empty_product = Product.objects.create(
            sku="TOT-0002",
            name="Producto sin movimientos",
            category=category,
            unit=unit,
            warehouse=warehouse,
        )
        cls.project = Project.objects.create(
            code="TOT-PRJ",
            name="Proyecto de totales",
            status=ProjectStatus.APPROVED,
        )
        cls.first_entry = Movement.objects.create(
            product=cls.product,
            employee=cls.employee,
            movement_type=MovementType.ENTRY,
            quantity=Decimal("30"),
            reason="Stock inicial",
            created_by=cls.user,
        )
        cls.second_entry = Movement.objects.create(
            product=cls.product,
            employee=cls.employee,
            movement_type=MovementType.ENTRY,
            quantity=Decimal("20"),
            reason="Reposición",
            created_by=cls.user,
        )
        cls.exit = Movement.objects.create(
            product=cls.product,
            project=cls.project,
            employee=cls.employee,
            movement_type=MovementType.EXIT,
            quantity=Decimal("15"),
            reason="Consumo",
            created_by=cls.user,
        )
        cls.adjustment_in = Movement.objects.create(
            product=cls.product,
            employee=cls.employee,
            movement_type=MovementType.ADJUSTMENT,
            adjustment_type=AdjustmentType.IN,
            quantity=Decimal("5"),
            reason="Corrección de aumento",
            created_by=cls.user,
        )
        cls.adjustment_out = Movement.objects.create(
            product=cls.product,
            employee=cls.employee,
            movement_type=MovementType.ADJUSTMENT,
            adjustment_type=AdjustmentType.OUT,
            quantity=Decimal("2"),
            reason="Corrección de disminución",
            created_by=cls.user,
        )

    def test_product_movement_totals_returns_zero_without_movements(self):
        self.assertEqual(
            product_movement_totals(self.empty_product),
            {
                "total_entries": Decimal("0"),
                "total_exits": Decimal("0"),
                "net_adjustments": Decimal("0"),
                "movement_count": 0,
            },
        )

    def test_product_movement_totals_aggregates_all_types_in_one_query(self):
        with self.assertNumQueries(1):
            totals = product_movement_totals(self.product)

        self.assertEqual(
            totals,
            {
                "total_entries": Decimal("50"),
                "total_exits": Decimal("15"),
                "net_adjustments": Decimal("3"),
                "movement_count": 5,
            },
        )

    def test_product_movement_totals_reconciles_with_current_stock(self):
        totals = product_movement_totals(self.product)
        expected_stock = (
            totals["total_entries"]
            - totals["total_exits"]
            + totals["net_adjustments"]
        )

        self.assertEqual(expected_stock, Decimal("38"))
        self.assertEqual(
            expected_stock, Movement.get_stock_for_product(self.product)
        )

    def test_product_recent_movements_respects_limit_and_order(self):
        product = Product.objects.with_stock().get(pk=self.product.pk)

        movements = product_recent_movements(product, limit=3)

        self.assertEqual(
            [movement.pk for movement in movements],
            [self.adjustment_out.pk, self.adjustment_in.pk, self.exit.pk],
        )

    def test_product_recent_movements_calculates_stock_before_and_after(self):
        product = Product.objects.with_stock().get(pk=self.product.pk)

        movements = product_recent_movements(product)

        self.assertEqual(
            [movement.signed_quantity for movement in movements],
            [
                Decimal("-2"),
                Decimal("5"),
                Decimal("-15"),
                Decimal("20"),
                Decimal("30"),
            ],
        )
        self.assertEqual(
            [
                (movement.stock_before, movement.stock_after)
                for movement in movements
            ],
            [
                (Decimal("40"), Decimal("38")),
                (Decimal("35"), Decimal("40")),
                (Decimal("50"), Decimal("35")),
                (Decimal("30"), Decimal("50")),
                (Decimal("0"), Decimal("30")),
            ],
        )

    def test_product_recent_movements_preloads_projects(self):
        product = Product.objects.with_stock().get(pk=self.product.pk)

        with self.assertNumQueries(1):
            movements = product_recent_movements(product)
            project_codes = [
                movement.project.code
                for movement in movements
                if movement.project_id
            ]

        self.assertEqual(project_codes, [self.project.code])


class ProductConsumptionSelectorTest(TestCase):
    @classmethod
    def create_movement(cls, product, movement_type, quantity, **kwargs):
        kwargs.setdefault("reason", "Movimiento de prueba")
        return Movement.objects.create(
            product=product,
            employee=cls.employee,
            movement_type=movement_type,
            quantity=quantity,
            created_by=cls.user,
            **kwargs,
        )

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username="consumption-tester", password="test1234"
        )
        warehouse = Warehouse.objects.create(code="CON-1", name="Almacén de consumo")
        category = Category.objects.create(name="Categoría de consumo")
        unit = Unit.objects.create(name="Piezas de consumo", abbreviation="pc")
        department = Department.objects.create(name="Departamento de consumo")
        cls.employee = Employee.objects.create(
            first_name="Consumo",
            last_name="Selector",
            department=department,
            created_by=cls.user,
        )
        cls.product = Product.objects.create(
            sku="CON-0001",
            name="Producto con consumo",
            category=category,
            unit=unit,
            warehouse=warehouse,
        )
        cls.other_product = Product.objects.create(
            sku="CON-0002",
            name="Otro producto",
            category=category,
            unit=unit,
            warehouse=warehouse,
        )
        cls.empty_product = Product.objects.create(
            sku="CON-0003",
            name="Producto sin consumo",
            category=category,
            unit=unit,
            warehouse=warehouse,
        )
        cls.project = Project.objects.create(
            code="PRJ-002",
            name="Proyecto con mayor consumo",
            status=ProjectStatus.APPROVED,
        )
        cls.finished_project = Project.objects.create(
            code="PRJ-001",
            name="Proyecto histórico",
            status=ProjectStatus.APPROVED,
        )

        cls.create_movement(cls.product, MovementType.ENTRY, Decimal("200"))
        cls.create_movement(
            cls.product,
            MovementType.EXIT,
            Decimal("12"),
            project=cls.project,
        )
        cls.create_movement(
            cls.product,
            MovementType.EXIT,
            Decimal("8"),
            project=cls.project,
        )
        cls.create_movement(
            cls.product,
            MovementType.EXIT,
            Decimal("6"),
            project=cls.finished_project,
        )
        cls.create_movement(
            cls.product,
            MovementType.EXIT,
            Decimal("4"),
            project=cls.finished_project,
        )
        cls.create_movement(cls.product, MovementType.EXIT, Decimal("5"))
        cls.create_movement(
            cls.product,
            MovementType.ENTRY,
            Decimal("4"),
            project=cls.project,
        )
        cls.create_movement(
            cls.product,
            MovementType.ADJUSTMENT,
            Decimal("2"),
            adjustment_type=AdjustmentType.OUT,
            project=cls.project,
        )
        cls.create_movement(cls.other_product, MovementType.ENTRY, Decimal("30"))
        cls.create_movement(
            cls.other_product,
            MovementType.EXIT,
            Decimal("25"),
            project=cls.project,
        )

        cls.finished_project.status = ProjectStatus.FINISHED
        cls.finished_project.save(update_fields=["status"])

    def test_product_consumption_groups_orders_and_includes_history(self):
        result = product_consumption_by_project(self.product)
        projects = result["projects"]

        self.assertEqual(
            [project.pk for project in projects],
            [self.project.pk, self.finished_project.pk],
        )
        self.assertEqual(
            [project.consumed_quantity for project in projects],
            [Decimal("20"), Decimal("10")],
        )
        self.assertEqual(result["total"], Decimal("30"))
        self.assertEqual(projects[1].status, ProjectStatus.FINISHED)

    def test_product_consumption_excludes_non_project_and_other_movements(self):
        result = product_consumption_by_project(self.product)
        totals = product_movement_totals(self.product)

        self.assertEqual(totals["total_exits"], Decimal("35"))
        self.assertEqual(result["total"], Decimal("30"))
        self.assertEqual(len(result["projects"]), 2)

    def test_product_consumption_returns_zero_without_consumption(self):
        self.assertEqual(
            product_consumption_by_project(self.empty_product),
            {"projects": [], "total": Decimal("0")},
        )

    def test_product_consumption_uses_one_query_without_n_plus_one(self):
        with self.assertNumQueries(1):
            result = product_consumption_by_project(self.product)
            rows = [
                (
                    project.pk,
                    project.code,
                    project.name,
                    project.consumed_quantity,
                )
                for project in result["projects"]
            ]

        self.assertEqual(len(rows), 2)

    def test_product_detail_data_uses_three_queries_without_n_plus_one(self):
        product = Product.objects.with_stock().get(pk=self.product.pk)

        with self.assertNumQueries(3):
            data = product_detail_data(product, recent_limit=6)
            recent_project_codes = {
                movement.project.code
                for movement in data["recent_movements"]
                if movement.project_id
            }
            consumption_rows = [
                (project.code, project.consumed_quantity)
                for project in data["project_consumption"]
            ]

        self.assertEqual(data["movement_totals"]["movement_count"], 8)
        self.assertEqual(len(data["recent_movements"]), 6)
        self.assertEqual(recent_project_codes, {"PRJ-001", "PRJ-002"})
        self.assertEqual(
            consumption_rows,
            [("PRJ-002", Decimal("20")), ("PRJ-001", Decimal("10"))],
        )
        self.assertEqual(data["project_consumption_total"], Decimal("30"))

    def test_product_detail_view_exposes_selector_context(self):
        response = self.client.get(
            reverse("products:product_detail", args=[self.product.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["movement_totals"],
            {
                "total_entries": Decimal("204"),
                "total_exits": Decimal("35"),
                "net_adjustments": Decimal("-2"),
                "movement_count": 8,
            },
        )
        self.assertEqual(len(response.context["recent_movements"]), 8)
        self.assertEqual(
            [project.pk for project in response.context["project_consumption"]],
            [self.project.pk, self.finished_project.pk],
        )
        self.assertEqual(
            response.context["project_consumption_total"], Decimal("30")
        )

    def test_product_detail_renders_movement_totals(self):
        response = self.client.get(
            reverse("products:product_detail", args=[self.product.pk])
        )

        self.assertContains(response, "Resumen histórico")
        self.assertContains(response, "Entradas acumuladas")
        self.assertContains(response, "+204")
        self.assertContains(response, "Salidas acumuladas")
        self.assertContains(response, "-35")
        self.assertContains(response, "Ajustes netos")
        self.assertContains(response, "-2")

    def test_product_detail_renders_recent_movements_and_history_link(self):
        response = self.client.get(
            reverse("products:product_detail", args=[self.product.pk])
        )
        history_url = f"{reverse('inventory:historial')}?q={self.product.sku}"

        self.assertContains(response, "Últimos movimientos")
        self.assertContains(response, "registros recientes")
        self.assertContains(response, "Stock anterior (pc)")
        self.assertContains(response, "Nuevo stock (pc)")
        self.assertContains(response, "Ajuste · Disminución")
        self.assertContains(response, "Movimiento de prueba")
        self.assertContains(response, "+4")
        self.assertContains(response, "169")
        self.assertContains(response, "167")
        self.assertContains(
            response,
            f'href="{reverse("projects:project_detail", args=[self.project.pk])}"',
        )
        self.assertContains(
            response,
            f'href="{reverse("projects:project_detail", args=[self.finished_project.pk])}"',
        )
        self.assertContains(response, f'href="{history_url}"')

    def test_product_detail_renders_project_consumption(self):
        response = self.client.get(
            reverse("products:product_detail", args=[self.product.pk])
        )
        projects = response.context["project_consumption"]
        total = response.context["project_consumption_total"]

        self.assertContains(response, "Consumo por proyecto")
        self.assertContains(response, "Histórico")
        self.assertContains(
            response, 'class="product-detail-consumption-link"', count=2
        )
        self.assertContains(response, f'max="{str(total)}"', count=2)
        for project in projects:
            self.assertContains(response, project.code)
            self.assertContains(response, project.name)
            self.assertContains(
                response, f'value="{str(project.consumed_quantity)}"'
            )
            self.assertContains(response, f"Consumo en {project.code}:")
            self.assertContains(
                response,
                f'href="{reverse("projects:project_detail", args=[project.pk])}"',
            )


class ProductDetailViewTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.warehouse = Warehouse.objects.create(
            code="DET-1", name="Almacén de detalle"
        )
        cls.category = Category.objects.create(name="Categoría de detalle")
        cls.unit = Unit.objects.create(name="Unidades de detalle", abbreviation="ud")
        cls.product = Product.objects.create(
            sku="DET-0001",
            name="Producto de detalle",
            category=cls.category,
            unit=cls.unit,
            warehouse=cls.warehouse,
            description="Descripción de prueba del producto.",
        )
        cls.minimal_product = Product.objects.create(
            sku="DET-0002",
            name="Producto sin datos opcionales",
            category=cls.category,
            unit=cls.unit,
            warehouse=None,
            is_active=False,
        )

    def test_detail_renders_product_information_and_stock(self):
        response = self.client.get(
            reverse("products:product_detail", args=[self.product.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "products/product_detail.html")
        self.assertEqual(response.context["product"], self.product)
        self.assertEqual(response.context["product"].stock, Decimal("0"))
        self.assertContains(response, self.product.name)
        self.assertContains(response, self.product.sku)
        self.assertContains(response, self.product.description)
        self.assertContains(response, self.category.name)
        self.assertContains(response, self.unit.name)
        self.assertContains(response, self.warehouse.name)
        self.assertContains(response, "Existencias actuales")
        self.assertContains(response, "No definido")
        self.assertContains(response, "product-detail-stock-agotado")
        self.assertContains(response, "Agotado")
        self.assertContains(response, "Resumen histórico")

    def test_detail_renders_optional_field_fallbacks_and_inactive_state(self):
        response = self.client.get(
            reverse("products:product_detail", args=[self.minimal_product.pk])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Sin almacén")
        self.assertContains(response, "Sin descripción")
        self.assertContains(response, "Inactivo")
        self.assertContains(response, "product-detail-stock-inactivo")

    def test_detail_context_is_empty_without_movements(self):
        response = self.client.get(
            reverse("products:product_detail", args=[self.product.pk])
        )

        self.assertEqual(
            response.context["movement_totals"],
            {
                "total_entries": Decimal("0"),
                "total_exits": Decimal("0"),
                "net_adjustments": Decimal("0"),
                "movement_count": 0,
            },
        )
        self.assertEqual(response.context["recent_movements"], [])
        self.assertEqual(response.context["project_consumption"], [])
        self.assertEqual(response.context["project_consumption_total"], Decimal("0"))
        self.assertContains(response, "Sin movimientos")
        self.assertContains(response, "Este producto aún no registra movimientos.")
        self.assertContains(response, "Sin consumo por proyecto")
        self.assertContains(
            response, "Este producto aún no registra salidas asociadas a proyectos."
        )
        self.assertNotContains(response, "<progress")

    def test_detail_returns_404_for_unknown_product(self):
        response = self.client.get(reverse("products:product_detail", args=[99999]))

        self.assertEqual(response.status_code, 404)
