from django.db.models import Count, DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce

from inventory.models import Movement, MovementType, signed_quantity_expression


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
