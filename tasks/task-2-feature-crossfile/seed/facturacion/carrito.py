"""Carrito de compra."""
from dataclasses import dataclass
from decimal import Decimal

from .catalogo import Producto
from .cupones import Cupon


@dataclass
class LineaCarrito:
    producto: Producto
    cantidad: int

    def __post_init__(self):
        if self.cantidad <= 0:
            raise ValueError("La cantidad debe ser positiva")

    @property
    def subtotal_bruto(self) -> Decimal:
        return self.producto.precio_unitario * self.cantidad


class Carrito:
    def __init__(self):
        self._lineas: list[LineaCarrito] = []
        self._cupon: Cupon | None = None

    def agregar(self, producto: Producto, cantidad: int = 1) -> None:
        for linea in self._lineas:
            if linea.producto.sku == producto.sku:
                linea.cantidad += cantidad
                return
        self._lineas.append(LineaCarrito(producto=producto, cantidad=cantidad))

    def lineas(self) -> list[LineaCarrito]:
        return list(self._lineas)

    def aplicar_cupon(self, cupon: Cupon) -> None:
        self._cupon = cupon

    def cupon_activo(self) -> Cupon | None:
        return self._cupon

    def subtotal_bruto(self) -> Decimal:
        return sum((l.subtotal_bruto for l in self._lineas), Decimal("0.00"))
