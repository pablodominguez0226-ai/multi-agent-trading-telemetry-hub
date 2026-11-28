# Multi-Agent Algorithmic Trading Floor & Unified Telemetry Hub

> Orquestación en tiempo real de tres motores cuantitativos independientes (**Cripto BTC**, **Índices Sintéticos BOOM/CRASH** y **Oro XAUUSD**) bajo un gateway unificado sin CORS, persistencia **SQLite WAL**, puente **MQL5 / MetaTrader 5** y un trading floor interactivo en **HTML5 Canvas 2D / React + TypeScript a 60 FPS**.

---

## Arquitectura

El sistema consolida la telemetría operativa, libros de órdenes, métricas de riesgo y diálogo entre agentes especialistas de tres motores cuantitativos autónomos bajo un único origen HTTP (`server.py`, puerto `4173`), eliminando fricciones CORS y evitando bloqueos sobre los hilos de ejecución en vivo:

1. **Gateway Unificado sin CORS (`server.py` — Puerto `4173`)**:
   - Sirve el bundle estático de producción (`dist/`) y expone endpoints JSON normalizados consumidos por el frontend cada `2.5s`:
     - `GET /api/btc/state` → Proxy HTTP hacia el motor cuantitativo BTC Futures (`BTC_UPSTREAM_URL`).
     - `GET /api/synth/state` → Proxy HTTP hacia el motor `aiohttp` de Índices Sintéticos Boom & Crash (`SYNTH_UPSTREAM_URL`) con **reconciliación automática offline** vía SQLite de solo lectura.
     - `GET /api/gold/state` → Lectura directa no bloqueante en SQLite WAL (`?mode=ro` + `PRAGMA query_only = ON`) sobre la base de XAUUSD.
     - `GET /api/health` → Endpoint de verificación de disponibilidad del gateway.
2. **Puente MQL5 / MetaTrader 5 (`MQL5 Bridge`)**:
   - Sincroniza colas de órdenes `LIMIT`, ejecuciones `TRIGGERED`, actualización de Stop Loss estructural y telemetría de PnL (`realized_pnl_usd`, `floating_pnl_usd`, `net_pnl_usd`, `swap_usd`) entre los motores cuantitativos y la terminal MetaTrader 5.
3. **Persistencia SQLite WAL de Solo Lectura**:
   - Consultas mediante URI `?mode=ro` y `PRAGMA query_only = ON` que garantizan auditoría continua de Win Rate, Profit Factor, R:R y Break-Even sin contención ni bloqueos sobre las escrituras de los bots de trading.
4. **Trading Floor Interactivo a 60 FPS (`PixelTradingFloor.tsx`)**:
   - Motor de renderizado puro en **HTML5 Canvas 2D** con `imageSmoothingEnabled = false`, sprites ejecutivos `32×48 px` escalados `3×` (`96×144 px`), LED Wall panorámico en tiempo real, máquina de estados autónoma para reuniones en el *War Room* y bitácora cronológica interactiva (`SidePanel.jsx`).

```text
+--------------------------+   HTTP JSON    +-------------------------------------+
| BTC Futures Quant Engine | -------------> |                                     |
| (9 Multi-Agent Modules)  |                |  Unified Telemetry Gateway          |
+--------------------------+                |  server.py (Port 4173, CORS-Free)   |
                                            |  + Static React/TS dist/ Server     |
+--------------------------+  aiohttp+MT5   |                                     |
| Boom & Crash Hunter      | -------------> |  - GET /api/btc/state               |
| (8 Indices + MQL5 Bridge)|  + SQLite RO   |  - GET /api/synth/state             | ---> React + TypeScript
+--------------------------+                |  - GET /api/gold/state              |      HTML5 Canvas 2D
                                            |  - GET /api/health                  |      (60 FPS Floor)
+--------------------------+  SQLite WAL RO +-------------------------------------+
| XAUUSD Gold Vault Bot    | ------------->
| (DXY/US10Y + 1:1.65 R:R) |
+--------------------------+
```

---

## Capacidades Principales

- **Ejecución Automatizada de *Structural Profit-Lock***: Protección dinámica de beneficios que blinda automáticamente el Stop Loss sobre niveles estructurales cuando una posición supera el umbral de progreso (`>45%` del Take Profit en Boom & Crash) o activa Break-Even `1.0R` en XAUUSD.
- **Reconciliación de Estado Offline**: Si un upstream HTTP (`aiohttp`) no responde temporalmente, el gateway conmuta de forma transparente al fallback SQLite WAL en modo solo lectura (`_synth_ro_fallback`), reconstruyendo operaciones activas, órdenes `LIMIT` pendientes y PnL acumulado sin perder visibilidad.
- **Control y Alertas vía Telegram**: Integración operativa en los motores conectados para supervisión remota, pausas de emergencia, notificaciones de entradas y reportes de protección de capital.
- **Dashboard Interactivo a 60 FPS**: Cambio instantáneo de salas mediante atajos `[1]`, `[2]`, `[3]`, inspector de agentes al hacer clic sobre el canvas, barra de progreso TP con marcador de *Profit-Lock* al `45%` y modo presentación/grabación (`?promo=1`, `?view=vertical`).

---

## Stack Tecnológico

| Capa | Tecnología |
| :--- | :--- |
| **Backend & Gateway** | Python (`aiohttp` en motores upstream, gateway HTTP unificado sin dependencias externas) |
| **Persistencia** | SQLite en modo **WAL** (`?mode=ro`, `PRAGMA query_only = ON`) |
| **Ejecución & Broker** | MetaTrader 5 (**MQL5 Bridge** para sincronización de órdenes y telemetría) |
| **Frontend & Renderizado** | React 18, TypeScript, Tailwind CSS, **HTML5 Canvas 2D** (60 FPS), Vite |
| **Infraestructura & Ops** | Linux `systemd`, variables de entorno `.env` |

---

## Despliegue Paso a Paso

### Requisitos Previos
- **Python** `>= 3.10`
- **Node.js** `>= 18` y `npm`
- Linux con `systemd` (opcional para ejecución como servicio persistente)

### 1. Clonar el repositorio
```bash
git clone https://github.com/pablodominguez0226-ai/multi-agent-trading-telemetry-hub.git
cd multi-agent-trading-telemetry-hub
```

### 2. Configurar variables de entorno
Copia la plantilla `.env.example` hacia `.env` y completa las rutas y URLs de tus motores cuantitativos:
```bash
cp .env.example .env
```

Variables principales en `.env`:
- `HUB_HOST`: Interfaz de escucha del gateway (por defecto `0.0.0.0`).
- `HUB_PORT`: Puerto HTTP del gateway y frontend (por defecto `4173`).
- `BTC_UPSTREAM_URL`: Endpoint JSON del motor BTC (ej. `http://127.0.0.1:8008/api/state`).
- `SYNTH_UPSTREAM_URL`: Endpoint JSON del motor Boom & Crash en `aiohttp` (ej. `http://127.0.0.1:8012/api/office-state`).
- `GOLD_DB_PATH`: Ruta a la base SQLite WAL de XAUUSD (`gold_trades.db`).
- `SYNTH_DB_PATH`: Ruta a la base SQLite WAL de respaldo para índices sintéticos (`synth_orders.db`).
- `SYNTH_LOT_SIZE`, `SYNTH_INITIAL_CAPITAL_USD`, `GOLD_INITIAL_CAPITAL_USD`: Parámetros de normalización de PnL.

### 3. Instalar dependencias y compilar el frontend
```bash
npm install
npm run build
```

### 4. Iniciar el Gateway Unificado
```bash
python3 server.py
```
Accede al dashboard en `http://localhost:4173` (o verifica el estado en `http://localhost:4173/api/health`).

### 5. Modo Desarrollo (Vite HMR + Proxy `/api`)
```bash
# Terminal 1: Gateway API
python3 server.py

# Terminal 2: Servidor de desarrollo Vite
npm run dev
```

### 6. Despliegue en Producción con `systemd`
Se incluye una plantilla lista para producción en `systemd/office-dashboard.service`:
1. Ajusta `User`, `Group`, `WorkingDirectory` y `EnvironmentFile` en `systemd/office-dashboard.service` según tu servidor.
2. Instala y habilita el servicio:
   ```bash
   sudo cp systemd/office-dashboard.service /etc/systemd/system/trading-hub.service
   sudo systemctl daemon-reload
   sudo systemctl enable --now trading-hub.service
   sudo systemctl status trading-hub.service
   ```
