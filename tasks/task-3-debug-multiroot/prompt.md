# Tarea 3 (Nivel Medio-Alto): Debugging de incidente con múltiples causas raíz

Se ha producido un incidente en producción en el motor de colas `jobqueue/`.
Tienes el log del incidente en `logs/incident.log` y la suite de tests en
`tests/test_jobqueue.py` (donde fallan 4 de 5 tests).

## Tu misión

1. Revisa `logs/incident.log` y reproduce los fallos con `pytest tests/`.
2. Identifica todas las causas raíz en `jobqueue/` (están repartidas en varios
   módulos: política de reintentos, planificador, almacenamiento y worker).
3. Aplica fixes limpios y mínimos que resuelvan cada problema de raíz (incluidos
   casos con múltiples jobs futuros intercalados con jobs listos de distintas
   prioridades).
4. **No modifiques `tests/test_jobqueue.py`**.
5. Ejecuta `pytest tests/` y confirma que todos los tests pasan.
