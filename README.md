# harness-token-benchmark

Benchmark de COSTE EN TOKENS por harness, con el MISMO modelo, para comparar
harnesses (codex, pi, opencode, cline, etc.). La tesis: el harness es una parte
determinante del coste — algunos queman 3-5x más tokens que otros para resolver
la misma tarea, y la brecha cambia a medida que escala la complejidad.

## Principio de diseño

1. **Medir en el cable, no en la telemetría.** Cada harness reporta el uso de
   tokens distinto (o no lo reporta). Aquí TODOS los harness apuntan a un
   proxy local (`proxy/token_proxy.py`) que reenvía al upstream real y registra
   en JSONL el `usage` EXACTO que devuelve el proveedor en cada request:
   prompt/completion tokens, tokens cacheados, nº de requests, latencia.
2. **Un solo modelo desde `.env`, forzado en el cable.** El archivo `.env`
   define `MODEL_API_ID`, `MODEL_API_URL` y `MODEL_API_TOKEN`. El proxy lee
   `.env` automáticamente y reescribe el campo `model` saliente a
   `MODEL_API_ID` (además de inyectar `stream_options.include_usage=true` en
   streaming) para garantizar que todos los harness golpeen exactamente el mismo
   modelo final.
3. **Éxito objetivo e inalterable.** Cada tarea tiene `validate.sh` que ejecuta
   los tests del repo + tests de evaluación ocultos (`eval_tests/`), y verifica
   que los tests protegidos no hayan sido modificados. El titular es el
   **coste por tarea resuelta (`$/éxito`)**, no por run.
4. **Dificultad creciente.** Las 5 tareas escalan desde un bug de 1 línea hasta
   concurrencia multihilo + optimización algorítmica con umbral de latencia.

## Estructura

    .env                    configuración del modelo final (ignorado por git)
    .env.example            plantilla de variables MODEL_*
    proxy/env_config.py     carga de .env y normalización de URLs upstream
    proxy/token_proxy.py    proxy OpenAI-compatible con log de usage y force model
    tasks/task-*/           seed/ (repo), prompt.md, validate.sh, eval_tests/
    runner/load_env.sh      helper bash para cargar .env y localizar pytest
    runner/run_bench.sh     HARNESS x TASK(s) x RUNS con entorno y config aislados
    runner/run_suite.sh     ejecuta la matriz HARNESSES x TASKS x RUNS + analyze.py
    runner/analyze.py       tabla por tarea y resumen acumulado por harness
    tests/                  mock upstream + prueba end-to-end del proxy
    runs/                   SALIDA: usage.jsonl y results.jsonl (no versionar)

## Configuración (`.env`)

Copia `.env.example` a `.env` y define las variables `MODEL_*`:

```env
MODEL_API_TOKEN=sk-...
MODEL_API_URL=https://api.example.com/v1/chat/completions
# Opcional: URL específica para anthropic_proxy.py (claude-code); si se omite usa MODEL_API_URL
MODEL_ANTHROPIC_URL=https://api.example.com/v1/messages
MODEL_API_ID=org/modelo-ejemplo

# Opcional: tarifas $/Mtok para runner/analyze.py (pon 0 para modelos locales)
# MODEL_PRICE_INPUT=3.0
# MODEL_PRICE_CACHED_INPUT=0.30
# MODEL_PRICE_OUTPUT=15.0
```

> `MODEL_API_URL` y `MODEL_ANTHROPIC_URL` aceptan tanto la URL completa del
> endpoint (`https://.../v1/chat/completions`, `https://.../v1/messages`) como
> una URL base (`https://.../v1`). Cada proxy normaliza la ruta para no duplicar
> `/v1`, `/chat/completions` ni `/messages`.

### Setup único

```bash
uv venv .venv && uv pip install pytest --python .venv/bin/python
bash tests/test_proxy.sh   # sanity del proxy sin gastar tokens
```

### Harnesses soportados automáticamente por `run_bench.sh`

`runner/run_bench.sh` genera configuraciones aisladas por harness apuntando al
proxy local (`http://127.0.0.1:$PORT/v1`) con el modelo `MODEL_API_ID` de `.env`
sin tocar tu configuración global:

- **`codex`**: flags `-c model_provider=bench ... -m "$MODEL"`
- **`pi`**: `--agent-dir` aislado con `models.json` generado dinámicamente
- **`opencode`**: `OPENCODE_CONFIG` aislado con `opencode.json` generado dinámicamente
- **`cline`**: `--config` aislado autenticado contra el proxy como proveedor `openai`
- **`claude-code`** (fase 2): `ANTHROPIC_BASE_URL` + `ANTHROPIC_MODEL` apuntando al
  `proxy/anthropic_proxy.py`. Verificado con `tests/test_anthropic_proxy.py`.

### claude code: por qué necesita un segundo proxy (aunque no traduzca nada)

Los cuatro harness anteriores hablan OpenAI (chat completions / responses), así
que `token_proxy.py` es un passthrough que solo reescribe el campo `model`.
Claude Code habla el protocolo **Anthropic Messages** (`/v1/messages`,
`x-api-key`, eventos SSE propios, bloques `tool_use`, `cache_control`). Si tu
motor de inferencia sirve además un modo Anthropic, el proxy de claude code
también es un passthrough:

  claude code --(/v1/messages, Anthropic)--> anthropic_proxy --(/v1/messages, Anthropic)--> upstream

Requisito: `MODEL_ANTHROPIC_URL` (o `MODEL_API_URL` como fallback si comparten
host/base) debe apuntar a un upstream que sirva `/v1/messages`. Tener
`MODEL_ANTHROPIC_URL` separada permite mantener ambos endpoints en `.env` sin
conflictos. El proxy fuerza `MODEL_API_ID`, sustituye la key del harness por
`MODEL_API_TOKEN` y registra el `usage` Anthropic que reporta el motor,
normalizado al esquema OpenAI que ya consumen los demás harness y
`runner/analyze.py` (el crudo se guarda en `usage_anthropic`).

Otra pieza crítica para claude code: la **ventana de contexto**. Claude Code no
reconoce IDs de modelos no-Claude y asume 1M de ventana, con lo que compacta
demasiado tarde y desborda la ventana real del motor. Define en `.env`:

    MODEL_CONTEXT_TOKENS=<ventana real que sirve tu motor, en tokens>

`run_bench.sh` la exporta como `CLAUDE_CODE_MAX_CONTEXT_TOKENS` (para un ID
desconocido sin `[1m]`, se aplica por sí sola, según
https://code.claude.com/docs/en/model-config#correct-the-window-for-a-gateway-or-custom-model-id).
Sin esto, claude code compacta tarde y puede desbordar la ventana real del motor.

Y la lección que de verdad costó un 0/15 fantasma: el **entorno de validación**.
Si `resolve_pytest` no encuentra pytest, `validate.sh` falla en silencio y todos
los runs cuentan como fallidos aunque el código esté bien. La primera ronda de
claude code dio 0/15 por exactamente esto. `run_bench.sh` hace ahora un
preflight y aborta con un mensaje claro si pytest no está disponible.

Nota métrica: Anthropic cuenta `input_tokens` excluyendo los cacheados y
OpenAI los incluye en `prompt_tokens`; la normalización los cuadra, pero antes
de publicar números conviene calibrar enviando la misma petición por
`/v1/chat/completions` y por `/v1/messages` y comparando totales.

(El historial de la rama conserva una versión traductora Anthropic<->OpenAI
por si algún día el upstream no tuviera modo Anthropic.)

## Batería de pruebas (dificultad creciente)

| Nivel | Tarea | Tipo | Qué mide en el harness |
|---:|---|---|---|
| 1 | `task-1-bugfix` | Bug puntual (1 línea, 3 módulos) | Overhead base del harness (system prompt, lectura mínima, 1 edición) |
| 2 | `task-2-feature-crossfile` | Feature cross-file (`Decimal`, cupones combinables, IVA tras descuento, JSON) | Diseño multi-archivo, reglas de negocio y casos borde contables |
| 3 | `task-3-debug-multiroot` | Debugging con `logs/incident.log` y 3 causas raíz en 4 módulos | Correlación de logs + código, iteración en el bucle agéntico |
| 4 | `task-4-refactor-architecture` | Refactor modular (`proration.py`, `audit.py`) + prorrateo y créditos con 100% compatibilidad | Gestión de contexto largo, edición multi-archivo segura con tests verdes |
| 5 | `task-5-perf-concurrency` | Índice invertido TF-IDF + caché LRU O(1) + concurrencia thread-safe (< 0.6s) | Razonamiento algorítmico, sincronización sin deadlocks, verificación bajo carga |

## Ejecutar y analizar

```bash
# Un harness en una tarea concreta (lee .env automáticamente)
HARNESS=codex TASK=task-1-bugfix RUNS=3 ./runner/run_bench.sh

# Un harness en toda la escalera de dificultad
HARNESS=pi TASK=all RUNS=3 ./runner/run_bench.sh

# Comparativa completa entre varios harnesses en todas las tareas
HARNESSES="codex pi opencode cline" TASKS=all RUNS=3 ./runner/run_suite.sh

# Ver tabla detallada + resumen acumulado por harness
python3 runner/analyze.py
```

## Metodología recomendada

- **N >= 3 runs por combinación**: la varianza entre runs es grande.
- **Reportar siempre**: tokens cacheados aparte, nº de requests (vueltas del
  bucle agéntico), tasa de éxito por nivel de dificultad y **`$/éxito`**.
- **Sobrescritura puntual**: cualquier variable exportada en shell (`MODEL`,
  `UPSTREAM_BASE`, `UPSTREAM_API_KEY`, `FORCE_MODEL=0`) tiene prioridad sobre
  `.env` sin necesidad de editar el archivo.
