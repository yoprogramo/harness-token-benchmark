"""Artículos e inventario."""

class Articulo:
    def __init__(self, sku: str, nombre: str, stock: int):
        if stock < 0:
            raise ValueError("El stock no puede ser negativo")
        self.sku = sku
        self.nombre = nombre
        self.stock = stock

    def __repr__(self):
        return f"Articulo({self.sku!r}, {self.nombre!r}, stock={self.stock})"


class Inventario:
    def __init__(self):
        self._articulos: dict[str, Articulo] = {}

    def alta(self, articulo: Articulo) -> None:
        if articulo.sku in self._articulos:
            raise KeyError(f"SKU duplicado: {articulo.sku}")
        self._articulos[articulo.sku] = articulo

    def baja(self, sku: str) -> None:
        if sku not in self._articulos:
            raise KeyError(f"SKU inexistente: {sku}")
        del self._articulos[sku]

    def get(self, sku: str) -> Articulo:
        return self._articulos[sku]

    def contiene(self, sku: str) -> bool:
        return sku in self._articulos

    def total_unidades(self) -> int:
        return sum(a.stock for a in self._articulos.values())

    def por_nombre(self, texto: str) -> list[Articulo]:
        texto = texto.lower()
        return sorted(
            (a for a in self._articulos.values() if texto in a.nombre.lower()),
            key=lambda a: a.sku,
        )
