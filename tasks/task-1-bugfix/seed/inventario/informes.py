"""Informes de ocupación del inventario."""
from collections import Counter


def informe_ocupacion(inventario, gestor) -> dict:
    """Resumen: unidades en stock, unidades reservadas y artículos bloqueados."""
    reservadas = Counter()
    for r in gestor.activas():
        reservadas[r.sku] += r.cantidad
    libres = {a.sku: a.stock for a in inventario.por_nombre("")}
    return {
        "unidades_stock": sum(libres.values()),
        "unidades_reservadas": sum(reservadas.values()),
        "por_sku": {
            sku: {"stock": libres.get(sku, 0), "reservado": reservadas.get(sku, 0)}
            for sku in sorted(set(libres) | set(reservadas))
        },
    }
