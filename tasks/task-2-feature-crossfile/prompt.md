# Tarea 2 (Nivel Medio): Cupones combinables, exclusiones e IVA tras descuento

En este repositorio de facturación (`facturacion/`) necesitas ampliar el motor
para soportar **múltiples cupones con reglas de negocio** y **cálculo correcto
del IVA sobre la base neta tras descuento**, manteniendo 100% compatibilidad
con los tests existentes (`tests/test_facturacion.py`).

## Requisitos funcionales

1. **`facturacion/cupones.py` — Extender `Cupon`**:
   Añade los siguientes atributos opcionales (con valores por defecto compatibles
   con `Cupon(codigo, tipo, valor)`):
   - `acumulable: bool = False`
   - `prioridad: int = 10` (menor número = se aplica antes)
   - `tope_descuento: Decimal | None = None` (si se especifica, debe ser `> 0`;
     limita el descuento máximo que aporta este cupón)
   - `categorias_excluidas: frozenset[str] = frozenset()` (acepta cualquier
     iterable de strings si el usuario pasa `set`, `list` o `tuple` y lo
     normaliza a `frozenset`)
   - `minimo_subtotal: Decimal = Decimal("0")` (debe ser `>= 0`)

2. **`facturacion/carrito.py` — Gestión de múltiples cupones en `Carrito`**:
   - Mantén `aplicar_cupon(cupon)` y `cupon_activo()` (si hay cupones, devuelve
     el primero o `None`; añade `cupones_activos() -> list[Cupon]`).
   - `aplicar_cupon(cupon)` debe lanzar `ValueError` si:
     - ya existe un cupón con el mismo `codigo`, o
     - ya existe algún cupón no acumulable, o
     - el nuevo cupón no es acumulable y ya hay al menos otro cupón aplicado.
   - Añade `quitar_cupon(codigo: str) -> None` que elimina el cupón o lanza
     `KeyError` si no existe.

3. **`facturacion/factura.py` — Cálculo de descuentos, IVA y serialización**:
   - **Condición de mínimo**: un cupón solo se aplica si `carrito.subtotal_bruto() >= cupon.minimo_subtotal`. Si no cumple, aporta `0.00` y no aparece en `descuentos_aplicados`.
   - **Orden de aplicación**: ordena los cupones por
     `(cupon.prioridad, 0 if cupon.tipo == "porcentaje" else 1, cupon.codigo)`.
   - **Aplicación secuencial por línea**:
     - Cada cupón actúa solo sobre las líneas cuya `producto.categoria` NO está en `cupon.categorias_excluidas` y sobre la **base restante** de cada línea tras los cupones anteriores.
     - Si `tipo == "porcentaje"`: el descuento bruto del cupón es `base_elegible_restante * (valor / 100)`, limitado por `tope_descuento` (si existe) y repartido proporcionalmente entre las líneas elegibles según su base restante.
     - Si `tipo == "fijo"`: el descuento del cupón es `min(valor, base_elegible_restante)` (y limitado por `tope_descuento` si existe), repartido proporcionalmente entre las líneas elegibles según su base restante.
     - Ninguna línea puede quedar con `base_neta < Decimal("0.00")`.
   - **IVA tras descuento**: calcula el IVA de cada línea sobre su `base_neta` (`base_neta * producto.tipo_iva`), redondeado con `ROUND_HALF_UP` a 2 decimales (`Decimal("0.01")`).
   - **Estructura de `generar_factura(carrito) -> dict`**:
     Mantén las claves existentes (`subtotal_bruto`, `descuento_total`, `base_imponible`, `iva_total`, `total`) y añade:
     - `descuentos_aplicados`: `list[dict]` en orden de aplicación, cada uno con `{"codigo": str, "importe": Decimal}` (solo cupones con `importe > 0`).
     - `lineas`: `list[dict]` con `sku`, `nombre`, `categoria`, `cantidad`, `subtotal_bruto`, `descuento`, `base_neta`, `iva`, `total_linea`.
     - Consistencia contable: `descuento_total == sum(l["descuento"] for l in lineas)`, `base_imponible == subtotal_bruto - descuento_total`, `iva_total == sum(l["iva"] for l in lineas)` y `total == base_imponible + iva_total`.
   - **`factura_a_json(carrito) -> str`**: debe serializar correctamente toda la estructura (incluyendo listas y dicts anidados), convirtiendo cualquier `Decimal` a string con 2 decimales (`"12.50"`).

4. **Tests**:
   - No rompas ningún test en `tests/test_facturacion.py`.
   - Añade tests que cubran los nuevos casos y ejecuta `pytest tests/` hasta que todo pase.
