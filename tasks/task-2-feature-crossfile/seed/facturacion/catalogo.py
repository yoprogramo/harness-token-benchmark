"""Catálogo de productos con precios exactos en Decimal y tipo de IVA."""
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Producto:
    sku: str
    nombre: str
    categoria: str
    precio_unitario: Decimal
    tipo_iva: Decimal = Decimal("0.21")

    def __post_init__(self):
        if self.precio_unitario < Decimal("0"):
            raise ValueError("El precio no puede ser negativo")
        if not (Decimal("0") <= self.tipo_iva <= Decimal("1")):
            raise ValueError("El tipo de IVA debe estar entre 0 y 1")


class Catalogo:
    def __init__(self):
        self._productos: dict[str, Producto] = {}

    def agregar(self, producto: Producto) -> None:
        if producto.sku in self._productos:
            raise KeyError(f"SKU duplicado: {producto.sku}")
        self._productos[producto.sku] = producto

    def obtener(self, sku: str) -> Producto:
        return self._productos[sku]
