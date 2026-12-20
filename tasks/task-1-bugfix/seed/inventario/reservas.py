"""Reservas de stock con caducidad."""
from datetime import date, timedelta


class Reserva:
    def __init__(self, sku: str, cantidad: int, creada: date, dias_validez: int = 7):
        if cantidad <= 0:
            raise ValueError("La cantidad debe ser positiva")
        self.sku = sku
        self.cantidad = cantidad
        self.creada = creada
        self.expira = creada + timedelta(days=dias_validez)

    def expirada(self, hoy: date) -> bool:
        """Una reserva está expirada cuando su fecha de expiración ya pasó."""
        return hoy >= self.expira


class GestorReservas:
    def __init__(self, inventario):
        self.inventario = inventario
        self._reservas: list[Reserva] = []

    def crear(self, sku: str, cantidad: int, hoy: date) -> Reserva:
        articulo = self.inventario.get(sku)
        if articulo.stock < cantidad:
            raise ValueError(f"Stock insuficiente de {sku}: {articulo.stock} < {cantidad}")
        articulo.stock -= cantidad
        reserva = Reserva(sku, cantidad, hoy)
        self._reservas.append(reserva)
        return reserva

    def liberar_expiradas(self, hoy: date) -> int:
        """Devuelve el stock de las reservas expiradas y las elimina."""
        vivas = []
        devuelto = 0
        for r in self._reservas:
            if r.expirada(hoy):
                self.inventario.get(r.sku).stock += r.cantidad
                devuelto += r.cantidad
            else:
                vivas.append(r)
        self._reservas = vivas
        return devuelto

    def activas(self) -> list[Reserva]:
        return list(self._reservas)
