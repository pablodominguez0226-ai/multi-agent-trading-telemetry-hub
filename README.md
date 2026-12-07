# Multi-Agent Trading Telemetry Hub (`trading-hub-3d`)

[![Status](https://img.shields.io/badge/Status-Production%20Ready-10b981?style=flat-square)](#)
[![Frontend](https://img.shields.io/badge/Frontend-React%2018%20%2B%20Canvas%202D%20HiDPI-3b82f6?style=flat-square)](#como-funciona-el-frontend-oficinas-virtuales-interactivas)
[![Backend](https://img.shields.io/badge/Backend-FastAPI%20%2B%20WebSocket%201.5s-0ea5e9?style=flat-square)](#arquitectura-backend-y-seguridad)
[![SQLite](https://img.shields.io/badge/SQLite-Strict%20Read--Only%20WAL-f59e0b?style=flat-square)](#lectura-no-bloqueante-sqlite-wal)
[![Security](https://img.shields.io/badge/Control-HUB__API__TOKEN%20%2B%20Sudoers-ef4444?style=flat-square)](#autenticacion-y-control-systemd)

Centro de comando visual en tiempo real que unifica la observabilidad, telemetría de ejecución y control operativo de **3 sistemas algorítmicos autónomos** conectados a **MetaTrader 5**:

1. **Oro (`XAUUSD`)** — Motor cuantitativo macro/técnico (`gold-bot.service`).
2. **BTC Futures (`BTCUSDT / BTCUSD`)** — Arquitectura multi-agente sincronizada vía `telemetry_state` (`btc-trading.service`).
3. **Deriv Synthetic Indices (`BOOM / CRASH`)** — Escáner y ejecutor especializado de spikes (`synth-hunter.service`).

---

## Arquitectura General

```text
+----------------------------------------------------------------------------------+
|                       SISTEMAS ALGORÍTMICOS AUTÓNOMOS                            |
|                                                                                  |
|  +----------------------+   +------------------------+   +--------------------+  |
|  | Oro XAUUSD           |   | BTC Futures Multi-Agent|   | Deriv Boom & Crash |  |
|  | gold-bot.service     |   | btc-trading.service    |   | synth-hunter.svc   |  |
|  | gold_trades.db + log |   | trading_bot.db + log   |   | synth_orders.db    |  |
|  +----------+-----------+   +-----------+------------+   +---------+----------+  |
|             |                           |                          |             |
+-------------|---------------------------|--------------------------|-------------+
              | SQLite URI ?mode=ro       | SQLite URI ?mode=ro      | SQLite RO
              | + PRAGMA query_only=ON    | + telemetry_state        | + journalctl
              v                           v                          v
+----------------------------------------------------------------------------------+
|                    BACKEND FASTAPI (backend/main.py :8090)                       |
|                                                                                  |
|  [Colector Asíncrono]  collect_hub_snapshot() -> asyncio.gather() sin bloqueo    |
|  [WebSocket /ws/telemetry]  Push cada 1.5s (WS_PUSH_INTERVAL_SEC)                |
|  [REST API]  GET /api/health  |  GET /api/snapshot  |  POST /api/control/...     |
|  [Control Plane]  X-API-Token (hmac) -> sudo -n systemctl + flags/*.killswitch   |
+-----------------------------------------+----------------------------------------+
                                          | WebSocket JSON + REST + Static SPA
                                          v
+----------------------------------------------------------------------------------+
|                FRONTEND REACT + TYPESCRIPT (frontend/dist/)                      |
|                                                                                  |
|  [VirtualOfficeCanvas]  Canvas 2D HiDPI (devicePixelRatio) a 60 FPS en 5 capas   |
|  [4 Salas Conectadas]   Oficina Oro | Oficina BTC | Oficina Deriv | Sala MT5     |
|  [HUD & Drawers]        TopBar | BotInspector | Cola MT5 | Chat ZEP | LogConsole |
+----------------------------------------------------------------------------------+
```

---

## Cómo funciona el Frontend (Oficinas Virtuales Interactivas)

El frontend (`frontend/src/office/`) renderiza un **plano arquitectónico Top-Down** en **HTML5 Canvas 2D de alta densidad** (`devicePixelRatio` escalado hasta `2.5×`) con paleta oscura (`#0b0e14` exterior, `#181b20` / `#22262e` pisos y `#2e3440` muros), manteniendo legibilidad nítida en monitores 4K y pantallas móviles.

### Navegación y Renderizado por Capas (60 FPS)

- **Navegación fluida:** Pan arrastrando con mouse o dedo, zoom con rueda del ratón centrado en el cursor, gestos táctiles **pinch-to-zoom** en móvil y botones flotantes (`+`, `-`, `Centrar`). Al seleccionar una sala o abrir un panel (`Resumen`, `Cola MT5`, `Chat`, `Logs`), la cámara encuadra automáticamente la zona visible libre de HUD.
- **Pipeline estricto en 5 capas (`VirtualOfficeCanvas.tsx` + `renderer.ts`):**
  1. **Capa 1:** Pisos, cuadrícula, corredores, puertas y muros con resaltado de sala activa/hover y tinte de alerta cuando un nodo está offline.
  2. **Capa 2:** Pantallas murales, racks de telemetría con LEDs animados, bóveda de lingotes (`VAULT XAU`), pizarra, lounge y estaciones de trabajo con doble monitor de velas en vivo.
  3. **Capa 3:** Avatares ordenados por coordenada `Y` (profundidad correcta) y pulsos luminosos de señal viajando hacia la sala central.
  4. **Capa 4:** Etiquetas compactas (*nameplates*) en coordenadas de pantalla con punto de estado por agente.
  5. **Capa 5:** Burbujas de diálogo en coordenadas de pantalla con **resolución de colisiones AABB** (evitando solaparse entre sí o cubrir el monitor central `HDMI1`).

### 4 Salas Conectadas (`layout.ts`)

| Sala | Mercado / Función | Agentes / Elementos Clave |
| :--- | :--- | :--- |
| **Oficina Oro** | `XAUUSD` | **3 agentes** (*Macro Analyst*, *Gold Quant*, *Risk Guard*), pantalla *Calendario Macro XAUUSD*, *Vault XAU* con lingotes y rack de logs `gold-bot`. |
| **Oficina BTC** | `BTC FUTURES` | **5 agentes** sincronizados en tiempo real con la tabla `telemetry_state` de SQLite (*CIO / Lead Quant*, *SMC Order Blocks*, *Liquidez / Delta*, *Ejecución Maker*, *Risk Manager*), *Monitor Orderbook BTC*, pizarra y racks. |
| **Oficina Deriv** | `BOOM & CRASH` | **4 agentes especializados** (*Boom 500/1000*, *Crash 500/1000*, *Zone Sniper* y *MT5 Dispatcher*), *Radar de Spikes Boom/Crash* y rack conectado a `journalctl`. |
| **Sala Central MT5 Bridge** | Puente `MetaTrader 5` | **Monitor mural `HDMI1`** (`MT5 BRIDGE TERMINAL`) con estado (`HEALTHY`, `DEGRADED`, `OFFLINE`), `LIMIT ACTIVAS`, `COLA SIN PROC.`, `OPEN TRADES` y `LATENCIA`, más mesa de conferencias con 6 posiciones exclusivas para reuniones y despacho. |

### Agentes Vivos e Interactividad

- **Máquina de estados visual:** Cada agente evalúa el estado del servicio y señales en vivo para mostrarse en `IDLE` (ámbar, escribiendo en escritorio), `EXECUTING` (verde, señal/orden activa) o `OFFLINE` (rojo, pausado con indicador `Zzz`).
- **Desplazamiento autónomo al puente MT5:** Al activarse señales (`EXECUTING`) o durante ciclos de coordinación, los agentes salen de sus escritorios, recorren los pasillos evitando colisiones con la mesa central, despachan hacia la sala central emitiendo pulsos al monitor `HDMI1` y regresan a su puesto.
- **Feed de Chat estilo ZEP (`ChatFeed.tsx`):** Bitácora cronológica en vivo que captura cada cambio de diálogo en `telemetry_state`, transiciones de estado (`IDLE`/`EXECUTING`/`OFFLINE`) y nuevas órdenes en la cola MT5.
- **Consola de Logs (`LogConsole.tsx`):** Consola unificada filtrable por oficina, nivel (`ALL`, `ERROR`, `WARN`, `INFO`) y búsqueda de texto libre; accesible desde el dock inferior o haciendo clic en los racks de cada sala.
- **Tabla `Cola MT5` (`OrdersTable.tsx`):** Vista consolidada de órdenes con filtro `Solo PLACE_LIMIT`, símbolo, lado, precio límite, lotaje, ticket, estado y latencia en milisegundos.
- **Inspector de Oficina (`BotInspector.tsx`):** Muestra PnL neto/diario/flotante, Win Rate, Max Drawdown, PID, CPU, RAM, uptime y estado de cada agente, junto con botones de operación **`Start`**, **`Restart`**, **`Stop`** y **`Kill-Switch`** (con confirmación previa).

---

## Arquitectura Backend y Seguridad

El backend (`backend/`) está construido con **FastAPI** y **Uvicorn** y opera de forma desacoplada respecto a los bots de trading:

### Lectura no bloqueante SQLite WAL

Todos los adaptadores (`backend/adapters/oro.py`, `btc.py`, `deriv.py`) utilizan `open_sqlite_ro()` (`backend/adapters/base.py`):

- Conexión mediante URI estricto `?mode=ro` y `timeout=2.0`.
- Ejecución inmediata de `PRAGMA query_only = ON;` tras abrir la conexión.
- Cero escrituras y cero contención sobre las bases SQLite WAL de los bots en producción.
- Lectura acotada de archivos de log (últimos `96 KB` desde EOF en `tail_file_logs`) y filtrado de ruido de polling repetitivo en `journalctl` (`tail_journal_logs`).

### Streaming WebSocket (`1.5s`) y Endpoints

- `GET /api/health`: Estado del hub, clientes conectados y resumen `node_state` (`healthy`, `degraded`, `down`) por bot.
- `GET /api/snapshot`: Snapshot JSON consolidado (`HubSnapshot`).
- `WS /ws/telemetry`: Envía el snapshot inicial al conectar y difunde actualizaciones cada `1.5s` (`WS_PUSH_INTERVAL_SEC`).
- `POST /api/control/{bot}/{action}` (`start`, `stop`, `restart`, `killswitch`): Control operativo protegido.

### Autenticación y Control `systemd`

1. **Autenticación por `HUB_API_TOKEN`:**
   - Todos los endpoints bajo `/api/control/*` exigen la cabecera `X-API-Token` validada en tiempo constante mediante `hmac.compare_digest`.
   - Si `HUB_API_TOKEN` no está definido en `.env`, `backend/config.py` genera automáticamente un token criptográfico (`secrets.token_urlsafe(32)`) al iniciar y lo persiste en `.env`.
   - Desde el frontend, el operador introduce su token una sola vez en el icono de llave de la barra superior (`TopBar`), almacenándose localmente en `localStorage` del navegador.
2. **Permisos mínimos con `sudoers` y Kill-Switch:**
   - `backend/control.py` invoca `asyncio.create_subprocess_exec("sudo", "-n", "systemctl", ...)` **sin shell** (sin riesgo de inyección).
   - El archivo `deploy/sudoers-trading-hub-3d` restringe `NOPASSWD` exclusivamente a `start`, `stop` y `restart` de las 3 unidades (`gold-bot.service`, `btc-trading.service`, `synth-hunter.service`).
   - La acción `killswitch` escribe/elimina un flag persistente en `flags/<bot>.killswitch` y detiene o reactiva el servicio correspondiente.

---

## Estructura del Repositorio

```text
trading-hub-3d/
├── backend/
│   ├── adapters/          # Colectores read-only (oro.py, btc.py, deriv.py, base.py)
│   ├── collector.py       # Agregador concurrente de snapshots y métricas MT5
│   ├── config.py          # Carga de .env, autogeneración de HUB_API_TOKEN y rutas
│   ├── control.py         # Router /api/control con X-API-Token + sudo systemctl
│   ├── main.py            # FastAPI, WebSocket /ws/telemetry y servidor SPA estático
│   └── models.py          # Esquemas Pydantic (HubSnapshot, BotSnapshot, Mt5QueueOrder)
├── frontend/
│   ├── src/
│   │   ├── components/    # TopBar, BotInspector, OrdersTable, ChatFeed, LogConsole
│   │   ├── hooks/         # useTelemetry.ts (WebSocket + REST + X-API-Token)
│   │   ├── office/        # VirtualOfficeCanvas.tsx, renderer.ts, layout.ts, sprites.ts
│   │   └── App.tsx        # Layout full-viewport, drawers desktop y bottom sheet móvil
│   ├── package.json
│   └── vite.config.ts     # Proxy dev hacia 127.0.0.1:8090
├── deploy/
│   ├── trading-hub-3d.service     # Unit systemd de producción (uvicorn)
│   └── sudoers-trading-hub-3d     # Reglas sudo NOPASSWD acotadas
├── .env.example           # Plantilla segura de variables de entorno
└── .gitignore             # Bloqueo estricto de secretos, DBs, logs y builds
```

---

## Instalación y Despliegue

### Requisitos previos

- **Linux** con `systemd`
- **Python** `>= 3.10`
- **Node.js** `>= 18` y `npm`

### 1. Clonar y configurar variables de entorno

```bash
git clone https://github.com/pablodominguez0226-ai/multi-agent-trading-telemetry-hub.git
cd multi-agent-trading-telemetry-hub

cp .env.example .env
```

Edita `.env` con las rutas reales de tus bases de datos SQLite y logs locales:

```dotenv
HUB_HOST=0.0.0.0
HUB_PORT=8090
WS_PUSH_INTERVAL_SEC=1.5
# Déjalo vacío para autogenerarlo en el primer arranque o define uno propio
HUB_API_TOKEN=

GOLD_SERVICE_NAME=gold-bot.service
GOLD_DB_PATH=/path/to/oro/data/gold_trades.db
GOLD_LOG_PATH=/path/to/oro/logs/gold_bot.log

BTC_SERVICE_NAME=btc-trading.service
BTC_DB_PATH=/path/to/btc-trading-agents/data/trading_bot.db
BTC_LOG_PATH=/path/to/btc-trading-agents/logs/antigravity_core.log

SYNTH_SERVICE_NAME=synth-hunter.service
SYNTH_DB_PATH=/path/to/synth_hunter/synth_orders.db
```

### 2. Instalar entorno Python y compilar el Frontend

```bash
# Entorno virtual Python para el backend FastAPI
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install fastapi "uvicorn[standard]" pydantic python-dotenv psutil

# Compilar SPA React + TypeScript hacia frontend/dist/
cd frontend
npm install
npm run build
cd ..
```

### 3. Ejecución manual / desarrollo

```bash
# Backend en producción local (sirve API, WS y frontend/dist)
.venv/bin/uvicorn backend.main:app --host 0.0.0.0 --port 8090 --ws-ping-interval 20 --ws-ping-timeout 20

# Opcional en otra terminal: modo desarrollo Vite con HMR (puerto 5175 -> proxy a :8090)
cd frontend && npm run dev
```

### 4. Despliegue en producción con `systemd` y `sudoers`

1. Personaliza `<APP_USER>` y `/path/to/trading-hub-3d` en `deploy/sudoers-trading-hub-3d` y `deploy/trading-hub-3d.service`.
2. Instala las reglas de `sudoers` y el servicio `systemd`:

```bash
# Instalar sudoers con validación de sintaxis (visudo -c)
sudo install -m 0440 deploy/sudoers-trading-hub-3d /etc/sudoers.d/trading-hub-3d
sudo visudo -cf /etc/sudoers.d/trading-hub-3d

# Crear directorio de logs e instalar unidad systemd
mkdir -p logs
sudo cp deploy/trading-hub-3d.service /etc/systemd/system/trading-hub-3d.service
sudo systemctl daemon-reload
sudo systemctl enable --now trading-hub-3d.service
sudo systemctl status trading-hub-3d.service
```

### 5. Exposición segura remota con Tailscale Serve

Para acceder al centro de comando desde cualquier dispositivo (desktop o móvil) con TLS automático sin abrir puertos públicos en el firewall:

```bash
tailscale serve --bg http://127.0.0.1:8090
tailscale serve status
```

> **Tip:** El primer acceso tras habilitar Tailscale Serve redirige tanto HTTP/HTTPS como WebSockets (`wss://.../ws/telemetry`) hacia el backend local. Abre el icono de llave en la barra superior e introduce el valor de `HUB_API_TOKEN` guardado en tu `.env` para habilitar los controles `Start`, `Restart`, `Stop` y `Kill-Switch`.
