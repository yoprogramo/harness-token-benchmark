# harness-token-benchmark

Benchmark de COSTE EN TOKENS por harness, con el MISMO modelo, para continuar
la comparativa de harness de yoprogramo.com (cline, opencode, pi vs claude code
y codex). La tesis del post: el harness es una parte del coste — algunos
queman 3-5x más tokens que otros para resolver la misma tarea.

## Principio de diseño

1. **Medir en el cable, no en la telemetría.** Cada harness reporta el uso de
   tokens distinto (o no lo reporta). Aquí TODOS los harness apuntan a un
   proxy local (`proxy/token_proxy.py`) que reenvía al upstream real y registra
   en JSONL el `usage` EXACTO que devuelve el proveedor en cada request:
   prompt/completion tokens, tokens cacheados, nº de requests, latencia.
2. **Un solo modelo, un solo precio.** Mismo modelo => mismo tokenizador y una
   única tarifa en `runner/analyze.py`. Coste = tokens x tarifa, sin cuentas
   raras entre proveedores.
3. **Éxito objetivo.** Cada tarea tiene `validate.sh` (tests). El coste que
   importa es el **coste por tarea resuelta**, no por run.
4. **La complejidad ES el experimento.** En tareas complejas el harness
   decide cuánto contexto reenvía, cuándo compacta, cuántas vueltas da: eso es
   justo lo que se mide. Se controlan modelo, prompt, repo y permisos; se
   acepta que temperatura/system-prompt no siempre son configurables (anótalo
   como limitación en el post).

## Estructura

    proxy/token_proxy.py    proxy OpenAI-compatible con log de usage (stdlib)
    tasks/task-*/           seed/ (repo con bug), prompt.md, validate.sh
    runner/run_bench.sh     HARNESS x TASK x RUNS con entorno fresco por run
    runner/analyze.py       tabla: tokens, requests, coste/run y $/éxito
    tests/                  mock upstream + prueba end-to-end del proxy
    runs/                   SALIDA: usage.jsonl y results.jsonl (no versionar)

## Setup (una vez)

    uv venv .venv && uv pip install pytest --python .venv/bin/python   # para validate.sh
    export UPSTREAM_BASE=https://openrouter.ai/api/v1   # o el proveedor que sea
    export UPSTREAM_API_KEY=sk-...
    export MODEL=<id-del-modelo>                        # p.ej. anthropic/claude-sonnet-4.5

### Configurar cada harness contra el proxy

Todos usan como API key el NOMBRE del harness (el proxy lo usa para
identificar quién consume; la key real va por otra parte):

- **pi**: `models.json` del agent-dir (o del proyecto):
  ```json
  { "providers": { "bench": {
      "baseUrl": "http://127.0.0.1:8099/v1",
      "api": "openai-completions",
      "apiKey": "pi",
      "models": [ { "id": "<MODEL>" } ] } } }
  ```
- **codex**: `run_bench.sh` ya lo inyecta con flags `-c model_provider=bench`.
- **opencode**: `opencode.json` con provider `bench` (baseUrl del proxy, API key "opencode").
- **cline**: settings de API Provider en modo OpenAI-compatible, baseUrl del proxy, key "cline".
- **claude code**: habla protocolo Anthropic (/v1/messages), no OpenAI. Opción
  A: LiteLLM (`litellm --config`) haciendo de traductor delante del upstream.
  Opción B (más honesta para el post): comparar solo los 4 agnósticos de
  modelo en fase 1 y dejar claude code para fase 2.

## Ejecutar y analizar

    bash tests/test_proxy.sh                 # sanity del proxy, sin gastar tokens
    HARNESS=codex RUNS=3 ./runner/run_bench.sh
    HARNESS=pi   RUNS=3 ./runner/run_bench.sh
    python3 runner/analyze.py

Tabla resultante: runs, tasa de éxito, requests, tokens in/out/cached,
coste/run y **coste por tarea resuelta**.

## Metodología recomendada para el post

- N>=3-5 runs por combinación: la varianza entre runs es grande (un run
  desquiciado del harness puede duplicar el gasto).
- Batería de tareas complejas (3-4): bug con causa raíz no obvia (task-1),
  feature cross-file, refactor con tests verdes, debugging con logs. Las tres
  primeras escalan la complejidad; la gracia es ver si el ranking cambia con
  la complejidad.
- Reportar SIEMPRE: tokens cacheados aparte (los harness compactan/cachéan de
  forma muy distinta), nº de requests (vueltas del bucle agéntico) y tasa de
  éxito. El titular es el $ por tarea resuelta.
- Limitaciones que conviene declarar: temperatura y reintentos del upstream no
  son controlables desde el proxy; claude code solo entra vía traductor; los
  planes por suscripción (Pro/Max) no son comparables a tarifa por token.

## Nota sobre caché del proxy

El proxy hace streaming passthrough en vivo, así que no cambia el TF de los
harness (el wall-clock de results.jsonl es válido como métrica secundaria).
El registro del usage se hace tras cerrar el stream.
