from decimal import Decimal

from django.db.models import Count, DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce

from inventory.models import Movement, MovementType, signed_quantity_expression
from projects.models import Project


def product_movement_totals(product):
    """Totales históricos de un producto, resueltos en una sola consulta.

    Las entradas y salidas son sumas positivas; los ajustes conservan su
    signo para reflejar el efecto neto sobre el stock.
    """
    decimal_output = DecimalField(max_digits=12, decimal_places=2)

    return Movement.objects.for_product(product).aggregate(
        total_entries=Coalesce(
            Sum("quantity", filter=Q(movement_type=MovementType.ENTRY)),
            Value(0),
            output_field=decimal_output,
        ),
        total_exits=Coalesce(
            Sum("quantity", filter=Q(movement_type=MovementType.EXIT)),
            Value(0),
            output_field=decimal_output,
        ),
        net_adjustments=Coalesce(
            Sum(
                signed_quantity_expression(),
                filter=Q(movement_type=MovementType.ADJUSTMENT),
            ),
            Value(0),
            output_field=decimal_output,
        ),
        movement_count=Count("pk"),
    )


def product_recent_movements(product, limit=10):
    """Últimos movimientos de un producto con su efecto sobre el stock.

    Requiere que `product.stock` haya sido anotado con `with_stock()`.
    Los atributos `stock_before` y `stock_after` se calculan en memoria,
    sin persistir snapshots ni ejecutar consultas adicionales por fila.
    """
    movements = list(
        Movement.objects.for_product(product)
        .select_related("project")
        .order_by("-created_at", "-pk")[:limit]
    )

    stock_after = product.stock
    for movement in movements:
        movement.stock_after = stock_after
        movement.stock_before = stock_after - movement.signed_quantity
        stock_after = movement.stock_before

    return movements


def product_consumption_by_project(product):
    """Consumo histórico de un producto agrupado por proyecto.

    Solo suma salidas con proyecto, de cualquier estado. El total se
    calcula sobre los grupos ya obtenidos para evitar otra consulta.
    """
    projects = list(
        Project.objects.filter(
            movements__product=product,
            movements__movement_type=MovementType.EXIT,
        )
        .annotate(consumed_quantity=Sum("movements__quantity"))
        .order_by("-consumed_quantity", "code")
    )
    total = sum(
        (project.consumed_quantity for project in projects), Decimal("0")
    )

    return {"projects": projects, "total": total}


def product_detail_data(product, recent_limit=10):
    """Datos de movimientos y consumo para la ficha de un producto.

    Coordina los selectors de lectura en tres consultas y deja a la vista
    la única responsabilidad de incorporar el resultado al contexto.
    """
    movement_totals = product_movement_totals(product)
    recent_movements = product_recent_movements(product, limit=recent_limit)
    consumption = product_consumption_by_project(product)

    return {
        "movement_totals": movement_totals,
        "recent_movements": recent_movements,
        "project_consumption": consumption["projects"],
        "project_consumption_total": consumption["total"],
    }
