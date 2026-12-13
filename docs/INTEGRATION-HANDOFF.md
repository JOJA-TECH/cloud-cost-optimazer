# Cloud Cost Optimizer — Documento de Handoff e Integración

**Proyecto:** Cloud Cost Optimizer (CCO)\
**Versión:** Release 1.0 (main)\
**Área:** Integración total y auditoría de contratos (frontend → backend → bases de datos → servicio ML/gRPC)\
**Idioma:** español\
**Estado:** revisado; ver resultados en §10.5

---

## 1. Resumen ejecutivo

Este documento está pensado para que otro modelo (o integrante humano) realice la integración total del proyecto y audite que esté bien: nombres de variables, contratos, cada función, clase y variable usados entre el frontend Next.js, el backend monolito modular en Go, las dos bases de datos PostgreSQL (`cco_app` y `cco_data`) y el servicio de forecasting en Python (gRPC `forecast.v1`).

Incluye:
- Arquitectura general, mapa de puertos/servicios y variables de entorno.
- Contratos HTTP de cada endpoint: request, response, permisos, códigos de error.
- Esquemas de las dos bases de datos: tablas, columnas, relaciones, vistas de contrato.
- Contrato gRPC `forecast.v1` (proto y servidor Python).
- Contratos frontend: tipos TypeScript, funciones de servicio, mapeos a endpoints.
- Convenciones de nombres/IDs/serialización (PascalCase vs snake_case, JSON).
- Matriz de inconsistencias detectadas entre capas.
- Checklist de verificación e integración.

---

## 2. Arquitectura general

### 2.1 Componentes principales

| Componente | Tecnología | Puerto | Descripción |
|---|---|---|---|
| Frontend | Next.js 16 / React 19 | `:3000` | SPA + landing. Consume API del backend. Modo demo aislado. |
| Backend | Go (monolito modular) | `:8080` | API HTTP REST, autenticación JWT/OIDC, módulos de negocio, worker de jobs duraderos. |
| Base operativa | PostgreSQL | `cco_app` | Usuarios, organizaciones, cloud accounts, resource bindings, jobs, auditoría, reportes. |
| Base analítica | PostgreSQL | `cco_data` | Telemetría, features, modelos ML, recomendaciones, vistas de contrato (`contract.*`). |
| Servicio ML / forecasting | Python | `127.0.0.1:50051` | gRPC `forecast.v1`. Inferencia, información de modelo y entrenamiento. Valkey opcional para estado compartido. |

### 2.2 Flujo de datos end-to-end

1. El usuario inicia sesión (JWT/OIDC) y obtiene `access_token` + `refresh_token` en `sessionStorage`.
2. El frontend consulta recursos, métricas, costos, analítica, recomendaciones y reportes a través de `apiFetch` con header `Authorization: Bearer <token>` y `X-Project-ID`.
3. El backend valida identidad/permisos (`iam`), consulta `cco_app` y/o `cco_data`, y devuelve JSON.
4. Para forecast, el backend llama al servicio Python vía gRPC (`MLPort` → `GrpcMLClient`). El servidor Python persiste en `cco_data.ml.forecast` y devuelve `forecast_uid`.
5. Los jobs pesados (adquisición, reportes, analítica, recomendaciones, entrenamiento ML) se encolan en `cco_app.app.jobs` y son procesados por un worker con reintentos (backoff+jitter).

### 2.3 Reglas de dependencia entre módulos (backend)

```
iam (transversal) ◄── cloud ◄── acquisition ──► data ──► analytics ──┐
                                                  │                    │
                                                  └──────────► ai ◄────┘       │
                                                            MLPort/LLMPort/MLManagement  │
                                                                                 ▼
                                                                      recommendation
                                                                              │
                                                                        cco_data.opt
iam ──► cloud ──► acquisition ──► data ──► analytics ──► ai ──► recommendation ──► audit
 └───────────────────────────────────────────────────────────────────────────────► audit
```

- `iam` no depende de ningún módulo de negocio; todos los demás dependen de `iam`.
- `audit` no importa `Recommendation`, `Analytics`, `Cloud` ni GORM desde el dominio de auditoría.
- Ninguna recomendación ejecuta cambios automáticos sobre recursos cloud.

---

## 3. Mapa de puertos, servicios y variables de entorno

### 3.1 Puertos y servicios (desarrollo local)

| Servicio | Puerto | Protocolo | Descripción |
|---|---|---|---|
| Frontend Next.js | `:3000` | HTTP | `npm run dev` desde `frontend/`. |
| Backend Go | `:8080` | HTTP | `CCO_HTTP_ADDR`. Desde `backend/`. |
| PostgreSQL `cco_app` | `:5432` (o `:55432` local forecasting) | TCP | DSN `CCO_DB_DSN` / `CCO_DATA_DSN`. |
| Servicio ML / forecasting Python | `127.0.0.1:50051` | gRPC | `CCO_ML_ENDPOINT` / `FORECAST_GRPC_ADDR`. Solo loopback por defecto (fail-closed con TLS si no es loopback). |
| Valkey (opcional) | `:6379` | TCP | `CCO_VALKEY_ADDR`. Fallback en memoria si está vacío. |

### 3.2 Variables de entorno del backend (`CCO_*`)

| Variable | Default | Descripción |
|---|---|---|
| `CCO_DB_DSN` | `file::memory:?cache=shared` | DSN de `cco_app` (SQLite en dev; PostgreSQL en prod). |
| `CCO_DB_DRIVER` | `sqlite` | `sqlite` o `postgres`. |
| `CCO_DATA_DSN` | (vacío) | DSN de `cco_data` (PostgreSQL). Sin él, `data`/`analytics`/`acquisition`/`recommendation` responden `503` y el scheduler no arranca. |
| `CCO_JWT_SIGNING_KEY` | `dev-secret-change-in-production` | Clave JWT HS256. |
| `CCO_HTTP_ADDR` | `:8080` | Dirección y puerto del servidor HTTP. |
| `CCO_LOG_FORMAT` | (texto) | `json` para salida de logs JSON. |
| `CCO_OIDC_ISSUER_URL` | (vacío) | Issuer OIDC (Entra ID / Keycloak / Google). |
| `CCO_OIDC_CLIENT_ID` | (vacío) | Client ID de OIDC. |
| `CCO_OIDC_CLIENT_SECRET` | (vacío) | Client secret de OIDC. |
| `CCO_OIDC_REDIRECT_URL` | (vacío) | URL de redirect de OIDC. |
| `CCO_COOKIE_DOMAIN` | (vacío) | Dominio para cookies de auth. |
| `CCO_COOKIE_SECURE` | `false` | Cookies solo sobre HTTPS. |
| `CCO_ALLOWED_ORIGINS` | `*` | Orígenes CORS permitidos. |
| `CCO_CSP` | — | Cabecera `Content-Security-Policy`. |
| `CCO_ENV` | — | `prod` exige `CCO_JWT_SIGNING_KEY`. |
| `CCO_VALKEY_ADDR` | — | Dirección de Valkey (vacío = modo dev, fallback en memoria). |
| `CCO_VALKEY_PASSWORD` | — | Contraseña de Valkey. |
| `CCO_VALKEY_DB` | — | Número de base de Valkey. |
| `CCO_CLOUD_PROVIDER_MODE` | — | `azure` activa adaptadores reales; otro valor usa adaptadores falsos. |
| `CCO_ACQ_INTERVAL_SECONDS` | `60` | Intervalo del scheduler de adquisición. |
| `CCO_ACQ_COST_INTERVAL_SECONDS` | `21600` | Intervalo del ciclo de costos (6 h). |
| `CCO_ACQ_MONITOR_DELAY_SECONDS` | `90` | Retraso de ventana de métricas. |
| `CCO_ACQ_MONITOR_LOOKBACK_SECONDS` | `300` | Ventana de lookback de métricas. |
| `CCO_ACQ_COST_LOOKBACK_DAYS` | `3` | Lookback de costos (días). |
| `CCO_ACQ_SQL_USER` | — | Credencial SQL para DMVs/Query Store. |
| `CCO_ACQ_SQL_PASSWORD` | — | Contraseña SQL para DMVs/Query Store. |
| `CCO_ML_MODE` | `baseline` | `baseline` (fake), `not_available`, `grpc` (cliente productivo al servicio Python). |
| `CCO_ML_ENDPOINT` | `127.0.0.1:50051` | Endpoint del servicio Python `forecast.v1` (solo si `CCO_ML_MODE=grpc`). |
| `CCO_ML_REQUEST_TIMEOUT_SECONDS` | `10` | Timeout de solicitudes gRPC al servicio ML. |

### 3.3 Variables de entorno del frontend (`NEXT_PUBLIC_*`)

| Variable | Default | Descripción |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | `http://localhost:8080` | URL base de la API backend. Usada por `apiFetch`. |

### 3.4 Variables del servicio ML Python (`FORECAST_*`)

| Variable | Default | Descripción |
|---|---|---|
| `FORECAST_GRPC_ADDR` | `127.0.0.1:50051` | Dirección de escucha gRPC. |
| `FORECAST_MODEL_DIR` | (requerido) | Directorio del artefacto del modelo. |
| `FORECAST_DATA_DSN` | — | DSN de la base `cco_data` (lectura de features y escritura en ml.*). |
| `FORECAST_MAX_STALE_MINUTES` | `120` | Máxima antigüedad de datos aceptable. |
| `FORECAST_SUPPORTED_HORIZON_MINUTES` | `60` | Horizonte soportado (solo 1 hora en R1). |
| `FORECAST_MAX_RECEIVE_MESSAGE_MB` | `4` | Límite de mensaje gRPC entrante. |
| `FORECAST_MAX_CONCURRENT_STREAMS` | `100` | Streams concurrentes gRPC. |
| `FORECAST_DB_TIMEOUT_SECONDS` | `10` | Timeout de consulta a la base. |
| `FORECAST_TLS_MODE` | `disabled` | `disabled` / `required` (obligatorio si no es loopback). |
| `FORECAST_TLS_CERT_FILE` | — | Ruta del certificado TLS. |
| `FORECAST_TLS_KEY_FILE` | — | Ruta de la clave TLS. |
| `FORECAST_TLS_CA_FILE` | — | Ruta del CA TLS. |
| `FORECAST_MODEL_VERSION` | (vacío) | Versión por defecto del modelo. |
| `FORECAST_DEFAULT_TARGET` | (vacío) | Target por defecto. |

---

---

## 4. Contratos HTTP por módulo (request / response / permisos / errores)

Todas las respuestas de error del backend tienen forma:

```json
{ "code": "CODIGO_DE_ERROR", "message": "descripción legible" }
```

Los tokens de auth viajan como `Authorization: Bearer <access_token>` (o cookie `cco_access`). La mayoría de endpoints requieren autenticación y un permiso (`RequirePermission(perm, "<resource>", "<action>")`). Los permisos se evalúan con wildcards: `resource:*` y `*:*`.

### 4.1 Módulo IAM (Identidad y Acceso)

**Rutas:**

| Método | Ruta | Permiso | Descripción |
|---|---|---|---|
| GET | `/` | — | Root handler (público). |
| GET | `/healthz` | — | Health check (público, anónimo). |
| GET | `/readyz` | — | Readiness check (público, anónimo). |
| POST | `/auth/register` | — | Registro de usuario (email/password). Cuerpo: `RegisterRequest`. |
| POST | `/auth/login` | — | Login. Cuerpo: `LoginRequest`. Respuesta: `LoginResponse`. |
| POST | `/auth/token/refresh` | — | Refresh de token. Cuerpo: `{ refresh_token }`. Respuesta: nuevo par de tokens. |
| GET | `/auth/oidc/login` | — | Inicia flujo OIDC (Entra ID). |
| GET | `/auth/oidc/callback` | — | Callback de OIDC tras autenticación externa. |
| GET | `/auth/oidc/session` | — | Información de sesión OIDC. |
| POST | `/auth/m2m/token` | — | Token máquina-a-máquina (client credentials). |
| GET | `/api/v1/users` | `users:read` | Lista de usuarios. |
| POST | `/api/v1/can` | — | Consulta de permisos del identity actual. |

**DTOs (JSON):**

`LoginRequest` (POST `/auth/login`):
```json
{ "email": "string", "password": "string" }
```

`RegisterRequest` (POST `/auth/register`):
```json
{ "email": "string", "display_name": "string", "password": "string" }
```

`LoginResponse` (200):
```json
{
  "access_token": "string",
  "refresh_token": "string",
  "expires_at": 1234567890,
  "user_id": "string (UUID)",
  "email": "string",
  "display_name": "string",
  "org_id": "string (UUID)",
  "org_role": "string"
}
```

**Cookies de sesión (backend, `cco_access` / `cco_refresh`):**
- `cco_access`: access token JWT, `MaxAge = AccessTokenTTL` (15 min por defecto).
- `cco_refresh`: refresh token, `MaxAge = RefreshTokenTTL` (7 días por defecto).

**Claves `sessionStorage` del frontend:**
`cco_access_token`, `cco_refresh_token`, `cco_expires_at`, `cco_project_id`, `cco_user_name`, `cco_user_email`, `cco_resource_uid`, `cco_time_range`.

**Códigos de error IAM:** `UNAUTHORIZED`, `INVALID_REQUEST`, `FORBIDDEN`, `USER_ALREADY_EXISTS`, `INVALID_CREDENTIALS`, `TOKEN_EXPIRED`, `REFRESH_FAILED`, `OIDC_ERROR`.

**Headers de trazabilidad (middleware de auditoría):** `X-Request-ID`, `X-Correlation-ID`, `X-Operation-ID` (UUIDs). Se propagan en respuesta y se inyectan en el contexto de la petición.

---

### 4.2 Módulo Cloud (Gestión de Nube y Fuentes de Datos)

**Rutas:**

| Método | Ruta | Permiso | Descripción |
|---|---|---|---|
| POST | `/api/v1/cloud-accounts` | `cloud_accounts:write` | Crea una cuenta cloud. |
| GET | `/api/v1/cloud-accounts` | `cloud_accounts:read` | Lista cuentas cloud. |
| GET | `/api/v1/cloud-accounts/{id}` | `cloud_accounts:read` | Detalle de una cuenta. |
| POST | `/api/v1/cloud-accounts/{id}/validate` | `cloud_accounts:write` | Valida conexión a la cuenta cloud. |
| POST | `/api/v1/cloud-accounts/{id}/sync` | `cloud_accounts:write` | Sincroniza recursos desde el proveedor. |
| GET | `/api/v1/cloud-accounts/{id}/resources` | `resources:read` | Lista recursos de una cuenta. |
| POST | `/api/v1/resource-bindings` | `data_sources:write` | Crea un binding recurso ↔ cuenta. |
| GET | `/api/v1/resource-bindings` | `data_sources:read` | Lista bindings. |
| PATCH | `/api/v1/resource-bindings/{id}` | `data_sources:write` | Actualiza un binding. |

**DTOs:**

`CloudResource` (respuesta `GET /api/v1/cloud-accounts/{id}/resources`):
```typescript
interface CloudResource {
  cloud_account_id: string;
  resource_uid: string;
  server_name: string;
  database_name: string;
  region_code: string;
  status: string;
  sku_name?: string;
  capacity_vcores?: number;
  ...otros campos del recurso Azure
}
```

`CloudAccount`:
```typescript
interface CloudAccount {
  cloud_account_id: string;
  subscription_id: string;
  tenant_id?: string;
  status: string;
  created_at: number; // epoch ms
}
```

**Códigos de error Cloud:** `INVALID_REQUEST`, `CLOUD_ACCOUNT_NOT_FOUND`, `VALIDATION_FAILED`, `SYNC_FAILED`, `RESOURCE_BINDING_ERROR`, `UNAUTHORIZED`, `FORBIDDEN`.

---

### 4.3 Módulo Acquisition (Adquisición y Monitoreo de Datos)

**Rutas:**

| Método | Ruta | Permiso | Descripción |
|---|---|---|---|
| POST | `/api/v1/acquisitions/run` | `acquisitions:run` | Ejecuta un ciclo de adquisición de telemetría. |
| GET | `/api/v1/acquisitions` | `acquisitions:read` | Lista runs de adquisición. |
| GET | `/api/v1/acquisitions/{id}` | `acquisitions:read` | Detalle de un run. |

**DTOs:**

`POST /api/v1/acquisitions/run` (cuerpo):
```json
{ "resource_uid": "UUID", "scope": "string", "metrics": ["string"] }
```

**Códigos de error Acquisition:** `INVALID_REQUEST`, `RESOURCE_NOT_FOUND`, `ACQUISITION_FAILED`, `UNAUTHORIZED`, `FORBIDDEN`, `STORAGE_UNAVAILABLE` (503 si no hay `CCO_DATA_DSN`).

---

---

### 4.4 Módulo Data (Gestión de Datos — lectura de `cco_data`)

Todas las rutas requieren `data:read` y responden `503 STORAGE_UNAVAILABLE` si no hay `CCO_DATA_DSN`.

| Método | Ruta | Query params | Descripción |
|---|---|---|---|
| GET | `/api/v1/data/metrics` | `resource_uid` (UUID, req), `metric_code` (req), `from` (RFC3339, req), `to` (RFC3339, req), `limit` | Serie histórica de una métrica. |
| GET | `/api/v1/data/costs` | `resource_uid` o `scope_type`+`scope_name`, `from`, `to` | Costos diarios. |
| GET | `/api/v1/data/config-snapshots` | `resource_uid` | Snapshots de configuración de recursos. |
| GET | `/api/v1/data/coverage` | `resource_uid`, `metric_code`, `from`, `to` | Cobertura de datos (ratio, gaps, estado). |
| GET | `/api/v1/data/top-operations` | `resource_uid`, `from`, `to`, `limit` | Top operaciones por consumo. |
| GET | `/api/v1/data/wait-categories` | `resource_uid`, `from`, `to` | Categorías de espera (SQL Server). |

**Respuesta `GET /api/v1/data/metrics` (200):**
```json
{
  "resource_uid": "UUID",
  "metric_code": "cpu_percent",
  "points": [
    { "timestamp_utc": "string", "interval_seconds": number, "avg": number, "min": number, "max": number, "total": number, "count": number }
  ]
}
```

**Respuesta `GET /api/v1/data/costs` (200):** lista de `CostRecord`:
```json
{
  "resource_uid": "string|null",
  "provider_code": "string",
  "scope_type": "string",
  "scope_name": "string",
  "service_name": "string",
  "region_code": "string",
  "usage_date": "string (date)",
  "currency": "string",
  "source_charge_id": "string",
  "meter_id": "string",
  "pre_tax_cost": number,
  "usage_quantity": number,
  "usage_unit": "string",
  "pricing_model": "string",
  "charge_category": "string",
  "source": "string"
}
```

**Códigos de error Data:** `INVALID_QUERY`, `STORAGE_UNAVAILABLE`, `RESOURCE_NOT_FOUND`.

---

### 4.5 Módulo Analytics (Analítica y Optimización — 17 endpoints)

Todas requieren `analytics:read` (GET) o `analytics:write` (POST). Responden `503` sin `CCO_DATA_DSN`.

**GET (lectura):**

| Método | Ruta | Query params | Descripción |
|---|---|---|---|
| GET | `/api/v1/analytics/snapshots` | `resource_uid`, `period_type`, `from`, `to`, `limit` | Snapshots de features (feature_snapshot). |
| GET | `/api/v1/analytics/percentiles` | `resource_uid`, `metric_code`, `period_type`, `from`, `to` | Percentiles de una métrica. |
| GET | `/api/v1/analytics/trends` | `resource_uid`, `from`, `to` | Tendencias (slope, R²). |
| GET | `/api/v1/analytics/patterns` | `resource_uid`, `from`, `to` | Patrones de carga de trabajo. |
| GET | `/api/v1/analytics/capacity` | `resource_uid`, `period_type`, `period_start` | Análisis de capacidad. |
| GET | `/api/v1/analytics/costs` | `resource_uid`, `from`, `to` | Análisis de costos. |
| GET | `/api/v1/analytics/des` | `resource_uid`, `period_type`, `period_start` | Componentes del DES (Database Efficiency Score). |
| GET | `/api/v1/analytics/datasets` | — | Datasets disponibles. |
| GET | `/api/v1/analytics/forecasts` | `resource_uid`, `target_metric`, `from`, `to` | Pronósticos almacenados (ml.forecast vía `contract.v_forecast`). |

**POST (cálculo síncrono; para jobs usar `/api/v1/jobs/analytics`):**

| Método | Ruta | Cuerpo | Descripción |
|---|---|---|---|
| POST | `/api/v1/analytics/snapshots` | `{ resource_uid, from, to }` | Computa snapshots. |
| POST | `/api/v1/analytics/percentiles` | `{ resource_uid, metric_code, from, to, period_type }` | Computa percentiles. |
| POST | `/api/v1/analytics/trends` | `{ resource_uid, from, to }` | Computa tendencias. |
| POST | `/api/v1/analytics/patterns` | `{ resource_uid, from, to }` | Detecta patrones. |
| POST | `/api/v1/analytics/capacity` | `{ resource_uid, period_type, period_start }` | Computa capacidad. |
| POST | `/api/v1/analytics/costs` | `{ resource_uid, from, to }` | Computa costos. |
| POST | `/api/v1/analytics/des` | `{ resource_uid, period_type, period_start }` | Computa DES. |
| POST | `/api/v1/analytics/datasets` | — | Prepara datasets. |
| POST | `/api/v1/analytics/forecasts` | `{ resource_uid, target_metric, ... }` | Solicita forecast. |

**DTOs de respuesta (snake_case en la API Go, vea inconsistencias en §9):**

`PercentileResult` (Go `analytics.PercentileResult`, serializado snake_case en JSON):
```json
{
  "resource_uid": "UUID",
  "period_type": "string",
  "period_start_utc": "RFC3339",
  "metric_code": "string",
  "percentile": number,
  "value": number|null,
  "method": "string",
  "observation_count": number,
  "source_granularity": "string",
  "computed_at": "RFC3339"
}
```

`TrendResult`:
```json
{
  "resource_uid": "UUID",
  "metric_code": "string",
  "window_start": "RFC3339",
  "window_end": "RFC3339",
  "slope": number,
  "r_squared": number,
  "r_squared_available": boolean,
  "computed_at": "RFC3339"
}
```

`CapacityAnalysis`:
```json
{
  "resource_uid": "UUID",
  "period_type": "string",
  "period_start_utc": "RFC3339",
  "current_vcores": number,
  "headroom_pct": number,
  "peak_utilization": number,
  "growth_rate_vcores": number,
  "recommended_vcores": number,
  "capacity_e": number,
  "computed_at": "RFC3339"
}
```

`CostAnalysis`:
```json
{
  "resource_uid": "UUID",
  "period_start_utc": "RFC3339",
  "period_end_utc": "RFC3339",
  "currency": "string",
  "actual_monthly_cost": number,
  "cost_per_vcore": number,
  "projected_monthly": number,
  "savings_vs_current": number,
  "cost_e": number,
  "available": boolean,
  "computed_at": "RFC3339"
}
```

`DESComponents`:
```json
{
  "resource_uid": "UUID",
  "period_type": "string",
  "period_start_utc": "RFC3339",
  "capacity_e": number,
  "cost_e": number,
  "performance_e": number,
  "weights_version": "string",
  "computed_at": "RFC3339"
}
```

**Códigos de error Analytics:** `INVALID_QUERY`, `STORAGE_UNAVAILABLE`, `RESOURCE_NOT_FOUND`, `COMPUTATION_FAILED`.

---

### 4.6 Módulo AI / Forecast (Integración con ML)

**Rutas:**

| Método | Ruta | Permiso | Descripción |
|---|---|---|---|
| GET | `/api/v1/ml/models` | `analytics:read` | Registro de versiones en `cco_data`: `{items, count}`. No requiere el servidor gRPC. |

`GetModelInfo` consulta el artefacto cargado por el servidor gRPC (§6). El registro SQL y el artefacto cumplen funciones distintas. Para persistir una predicción el modelo debe tener una versión registrada con `training_run_id` válido.

**Contrato gRPC `forecast.v1` (detalle en §6).** El backend Go implementa `MLPort` (`Forecast`, `ValidateContract`) y `MLManagement` (`Train`) sobre el cliente gRPC `GrpcMLClient`. El servicio Python es el único que escribe `cco_data.ml.forecast` y devuelve `forecast_uid`.

**Códigos de error AI:** `ML_UNAVAILABLE`, `INVALID_QUERY`, `NOT_FOUND`, `DEADLINE_EXCEEDED`.

---

---

### 4.7 Módulo Recommendation (Motor de Recomendaciones)

Requiere `recommendations:read` / `recommendations:write` / `recommendations:evaluate`. Responde `503 RECOMMENDATION_STORAGE_UNAVAILABLE` sin `cco_data`.

| Método | Ruta | Permiso | Descripción |
|---|---|---|---|
| GET | `/api/v1/recommendations/policies` | `recommendations:read` | Lista políticas de optimización. |
| GET | `/api/v1/recommendations/scenarios` | `recommendations:read` | Lista escenarios para un recurso (`resource_uid`, `limit`). |
| POST | `/api/v1/recommendations/policies` | `recommendations:write` | Crea una política. |
| POST | `/api/v1/recommendations` | `recommendations:write` | Genera y persiste una recomendación (201). |
| POST | `/api/v1/recommendations/evaluate` | `recommendations:evaluate` | Evalúa candidatos sin persistir (ForceRefresh). |
| GET | `/api/v1/recommendations` | `recommendations:read` | Lista recomendaciones (filtros: `resource_uid`, `status`, `limit`, `offset`). |
| GET | `/api/v1/recommendations/{uid}` | `recommendations:read` | Detalle de una recomendación. |
| GET | `/api/v1/recommendations/{uid}/evidence` | `recommendations:read` | Evidencia asociada. |
| POST | `/api/v1/recommendations/{uid}/evaluate` | `recommendations:evaluate` | Reevalúa sin mutar historial. |
| POST | `/api/v1/recommendations/{uid}/accept` | `recommendations:write` | Transición a `accepted`. |
| POST | `/api/v1/recommendations/{uid}/reject` | `recommendations:write` | Transición a `rejected`. |
| POST | `/api/v1/recommendations/{uid}/dismiss` | `recommendations:write` | Transición a `dismissed`. |
| POST | `/api/v1/recommendations/{uid}/apply` | `recommendations:write` | Transición a `applied` (solo informativo, no toca cloud). |
| GET | `/api/v1/recommendations/{uid}/trace` | `recommendations:read` | Trazabilidad de la decisión. |

**Cuerpo `POST /api/v1/recommendations` y `/evaluate` (`generateRequest`, `DisallowUnknownFields`):**
```json
{
  "resource_uid": "UUID (obligatorio, no nulo)",
  "policy_uid": "UUID (obligatorio, no nulo)",
  "horizon_days": number,
  "from": "RFC3339",
  "to": "RFC3339",
  "currency": "string",
  "force_refresh": boolean
}
```
⚠️ `DisallowUnknownFields`: campos desconocidos rechazan la petición con 400 `INVALID_REQUEST_BODY`.

**Respuesta `POST /api/v1/recommendations` (201, `recommendationResponse`):**
```json
{
  "recommendation_uid": "UUID",
  "scenario_uid": "UUID",
  "policy_uid": "UUID",
  "policy_version": number,
  "resource_uid": "UUID",
  "version": number,
  "status": "string",
  "generation_state": "complete|no_action|insufficient_information",
  "action": { "type": "string", "description": "string", "parameters?: {...}" },
  "current_configuration": {...},
  "proposed_configuration": {...},
  "estimated_saving": {
    "current_monthly_cost": number,
    "proposed_monthly_cost": number,
    "monthly_amount": number,
    "monthly_percentage": number,
    "currency": "string",
    "current_cost_basis": "string",
    "proposed_cost_basis": "string",
    "interpretation": "string",
    "comparison_assumptions": ["string"],
    "period_start": "string",
    "period_end": "string",
    "method": "string"
  },
  "risk": { "score": number, "level": "string" },
  "confidence": {
    "score": number, "data_quality_score": number, "evidence_completeness_score": number,
    "forecast_quality_score": number, "simulation_feasibility_score": number,
    "policy_match_score": number, "method": "string"
  },
  "rationale": { "summary": "string", "factors": ["string"] },
  "evidence_count": number,
  "created_at": "string",
  "audit_status?": "string"
}
```

**Estados de recomendación:** `proposed`, `under_review`, `accepted`, `rejected`, `applied`, `dismissed`. Transiciones explícitas (no hay auto-aplicación sobre recursos cloud).

**Códigos de error Recommendation:** `INVALID_RECOMMENDATION_UID`, `INVALID_RESOURCE_UID`, `INVALID_POLICY_UID`, `INVALID_FROM`, `INVALID_TO`, `INVALID_REQUEST_BODY`, `RECOMMENDATION_STATUS_CONFLICT` (409), `RECOMMENDATION_DEPENDENCY_UNAVAILABLE` (503), `RECOMMENDATION_STORAGE_UNAVAILABLE` (503), `INVALID_STATUS`.

---

### 4.8 Módulo Reporting (Reportes y exportación)

Requiere `reports:read` / `reports:write` / `reports:export`. Proyecto activo obligatorio (`X-Project-ID` / `identity.ProjectID`).

| Método | Ruta | Permiso | Descripción |
|---|---|---|---|
| POST | `/api/v1/reports/optimization` | `reports:write` | Genera reporte de optimización de forma síncrona (201). |
| POST | `/api/v1/reports` | `reports:write` | Encola reporte como job (202 Accepted). |
| GET | `/api/v1/reports/{uid}` | `reports:read` | Consulta un reporte generado. |
| GET | `/api/v1/reports/{uid}/status` | `reports:read` | Estado del job de reporte. |
| POST | `/api/v1/reports/{uid}/cancel` | `reports:write` | Cancela un job de reporte. |
| GET | `/api/v1/reports/{uid}/artifact` | `reports:read` / `export` | Descarga el artefacto del reporte (binario). |

**Cuerpo `POST /api/v1/reports/optimization` y `/api/v1/reports` (`optimizationReportRequest`, `DisallowUnknownFields`):**
```json
{
  "resource_uid": "UUID (obligatorio, no nulo)",
  "from": "RFC3339 (obligatorio)",
  "to": "RFC3339 (obligatorio)",
  "format": "json|csv|html",
  "recommendation_uids": ["UUID"],
  "include_audit": boolean,
  "include_trace": boolean,
  "include_evidence": boolean,
  "include_risks": boolean,
  "include_metrics": boolean,
  "title": "string",
  "parameters": { ... }
}
```
⚠️ Validación: `include_audit` y `include_trace` deben coincidir si ambos se envían; `include_trace` requiere `include_audit=true`. `resource_uid` debe ser UUID no nulo. `from`/`to` RFC3339. `DisallowUnknownFields`.

**Respuesta `POST /api/v1/reports/optimization` (201):**
```json
{
  "report": {
    "uid": "UUID",
    "status": "pending|generating|completed|failed|cancelled",
    "format": "json|csv|html",
    "resource_uid?": "UUID",
    "created_at": "string",
    "completed_at?": "string"
  },
  "artifact": { "uid": "UUID", "storage_uri": "string", "mime_type": "string", "file_size_bytes?": number }
}
```

**Respuesta `POST /api/v1/reports` (202, job encolado):**
```json
{ "job_uid": "UUID", "status": "queued|running|completed|failed|cancelled", "report_uid?": "UUID", "created_at": "string", "report_type?": "string" }
```

**Respuesta `GET /api/v1/reports/{uid}/status`:**
```json
{ "job_uid": "UUID", "status": "...", "report_uid?": "UUID", "artifact_uid?": "UUID", "created_at": "string", "started_at?": "string", "completed_at?": "string", "error_message?": "string" }
```

**Respuesta `POST /api/v1/reports/{uid}/cancel` (200):**
```json
{ "job_uid": "UUID", "status": "cancelled" }
```

**Códigos de error Reporting:** `INVALID_REPORT_REQUEST`, `PROJECT_REQUIRED` (400), `INVALID_RESOURCE_UID`, `INVALID_PERIOD`, `REPORT_NOT_FOUND` (404), `FORBIDDEN`, `REPORTING_UNAVAILABLE` (503), `REPORT_GENERATION_FAILED` (500), `ARTIFACT_NOT_FOUND` (404), `ARTIFACT_READ_FAILED`.

---

### 4.9 Módulo Audit (Auditoría y Trazabilidad)

Requiere `audit:read` / `audit:read:organization` / `audit:read:own`. `viewer` no tiene permisos de auditoría.

| Método | Ruta | Query params | Descripción |
|---|---|---|---|
| GET | `/api/v1/audit/events` | `limit` (1-200), `offset`, `action`, `entity_type`, `entity_id`, `correlation_id`, `operation_id`, `user_id`, `from`, `to` | Lista eventos de auditoría. |
| GET | `/api/v1/audit/events/{event_id}` | — | Detalle de un evento. |
| GET | `/api/v1/audit/correlations/{correlation_id}` | (filtros opcionales) | Historial por correlation_id. |
| GET | `/api/v1/audit/resources/{entity_type}/{entity_id}/history` | — | Historial de un recurso. |

**Filtros de `GET /api/v1/audit/events`:** `resource_uid` NO es un filtro soportado por el backend. Filtros soportados: `action`, `entity_type`, `entity_id`, `correlation_id`, `operation_id`, `user_id`, `from`, `to`, `limit`, `offset`. Para `platform_admin` también `organization_id`.

**DTO `AuditEvent`:**
```json
{
  "event_id": number,
  "organization_id?": "UUID",
  "actor": { "user_id?": "UUID", "actor_type": "string", "auth_method": "string", "principal_id?": "string" },
  "action": "string",
  "resource": { "type": "string", "id?": "UUID", "external_id?": "string" },
  "occurred_at": "RFC3339",
  "trace": { "request_id": "UUID", "correlation_id": "UUID", "operation_id?": "UUID" },
  "metadata": { ... },
  "ip_address?": "string",
  "user_agent?": "string"
}
```

**Respuesta `GET /api/v1/audit/events`:** `{ items: AuditEvent[], count: number }` (o lista directa según implementación).

**Códigos de error Audit:** `UNAUTHORIZED`, `FORBIDDEN`, `INVALID_EVENT_ID`, `INVALID_LIMIT`, `INVALID_OFFSET`, `INVALID_ACTION`, `INVALID_ENTITY_TYPE`, `INVALID_FROM`, `INVALID_TO`, `INVALID_TIME_RANGE`, `AUDIT_UNAVAILABLE` (503), `AUDIT_EVENT_NOT_FOUND` (404).

---

### 4.10 Módulo Jobs (cola duradera y worker)

Requiere `jobs:read` / `jobs:write` / `jobs:cancel` / `acquisitions:run` / `analytics:compute`.

| Método | Ruta | Permiso | Descripción |
|---|---|---|---|
| POST | `/api/v1/jobs` | `jobs:write` | Encola un job genérico. |
| GET | `/api/v1/jobs` | `jobs:read` | Lista jobs. |
| GET | `/api/v1/jobs/{id}` | `jobs:read` | Detalle de un job. |
| DELETE | `/api/v1/jobs/{id}` | `jobs:cancel` | Cancela un job. |
| POST | `/api/v1/jobs/acquisition` | `acquisitions:run` | Encola job de adquisición (`acquisition:run`). |
| POST | `/api/v1/jobs/report` | `reports:write` | Encola job de reporte (`report:optimization`). |
| POST | `/api/v1/jobs/analytics` | `analytics:compute` | Encola job analítico (`analytics:compute`). |
| POST | `/api/v1/jobs/recommendation` | `recommendations:write` | Encola job de recomendación (`recommendation:generate`). |

**Cuerpo `POST /api/v1/jobs` (`enqueueRequest`, `DisallowUnknownFields`):**
```json
{
  "type": "string (obligatorio)",
  "payload?: any",
  "organization_id?": "string (UUID)",
  "project_id?": "string (UUID)",
  "idempotency_key?": "string",
  "max_attempts?": number,
  "schedule_in_sec?": number
}
```

**Tipos de job soportados por el worker:**
- `acquisition:run` — ciclo de adquisición de telemetría.
- `acquisition:cost` — ciclo de costos.
- `report:optimization` — generación de reporte de optimización.
- `analytics:compute` — operaciones: `percentiles`, `feature_snapshot`, `trends`, `patterns`, `capacity`, `costs`, `forecast`.
- `ml:train` — entrenamiento de modelo ML (vía `Train` al servicio Python).
- `recommendation:generate` — generación pesada de recomendaciones.

**DTO `Job` (app.jobs en `cco_app`):**
```json
{
  "id": "UUID",
  "type": "string",
  "organization_id?": "UUID",
  "project_id?": "UUID",
  "payload": "JSON crudo",
  "status": "queued|running|completed|failed|cancelled",
  "max_attempts": number,
  "attempts": number,
  "created_at": "RFC3339",
  "started_at?": "RFC3339",
  "finished_at?": "RFC3339",
  "error?": "string"
}
```

**Estados terminales:** `completed`, `failed`, `cancelled` (`EsTerminal` = true). Reintentos con backoff+jitter. Idempotencia vía `idempotency_key`. Reclamación con `FOR UPDATE SKIP LOCKED`.

**Códigos de error Jobs:** `INVALID_REQUEST`, `JOB_NOT_FOUND`, `JOBS_UNAVAILABLE`, `UNAUTHORIZED`, `FORBIDDEN`.

---

---

## 5. Esquemas de base de datos

El proyecto usa dos bases de datos PostgreSQL separadas: `cco_app` (operativa) y `cco_data` (analítica/ML). No hay joins ni FK cross-database. Los UUID públicos se generan en Go; las surrogate keys (`resource_id`, `policy_id`, etc.) son internas de `cco_data` y no se exponen fuera.

### 5.1 Base `cco_app` — esquemas: `iam`, `organization`, `cloud`, `app`, `audit`

#### Tabla `iam.users`
| Columna | Tipo | Notas |
|---|---|---|
| user_id | uuid PK | |
| email | text NOT NULL UNIQUE | |
| display_name | text NOT NULL | |
| status | text NOT NULL DEFAULT 'active' | |
| email_verified | bool NOT NULL DEFAULT false | |
| last_login_at | timestamptz | |
| password_hash | text | Dev/local fallback; producción usa OIDC. |
| created_at, updated_at | timestamptz NOT NULL | |

#### Tabla `iam.external_identities`
Identidades externas (OIDC/managed identity/service principal).

#### Tabla `iam.roles`
role_id (serial PK), role_code (unique), nombre, descripción.

#### Tabla `iam.permissions`
permission_id (serial PK), permission_code (unique), descripción.

#### Tabla `iam.role_permissions`
role_id → permission_id (many-to-many).

#### Tabla `iam.user_roles`
user_id → role_id.

#### Tabla `organization.organizations`
organization_id (uuid PK), nombre, código, estado, created_at.

#### Tabla `organization.projects`
project_id (uuid PK), organization_id FK, nombre, código, estado.

#### Tabla `organization.members`
member_id, organization_id FK, user_id FK, rol, estado.

#### Tabla `cloud.accounts`
cloud_account_id (uuid PK), subscription_id, tenant_id, provider_code, status, created_at.

#### Tabla `cloud.resources`
resource_id (serial PK interno de cco_app), cloud_account_id FK, azure_resource_id, nombre, región, sku, estado.

#### Tabla `cloud.account_projects`
cloud_account_id → project_id (asociación).

#### Tabla `cloud.resource_bindings`
binding_id (uuid PK), cloud_account_id FK, resource_uid (UUID, contrato público con cco_data.core.resource), datos de binding.

#### Tabla `app.jobs` (worker de jobs duraderos)
| Columna | Tipo | Notas |
|---|---|---|
| id | uuid PK | |
| job_type | text NOT NULL, index | `acquisition:run`, `report:optimization`, etc. |
| organization_id | uuid index | |
| project_id | uuid index | |
| payload | jsonb | interpretación según handler del tipo |
| status | text | queued/running/completed/failed/cancelled |
| max_attempts, attempts | int | |
| created_at, started_at, finished_at | timestamptz | |
| error | text | |

#### Tabla `app.report_requests`
Solicitudes de reportes (domínio de reporting).

#### Tabla `app.report_artifacts`
Artefactos generados (JSON/CSV/HTML) con storage_uri, mime_type, tamaño.

#### Tabla `app.dashboard_preferences`, `app.notifications`, `app.notification_deliveries`, `app.saved_views`, `app.user_preferences`, `app.recommendation_interactions`

#### Tabla `audit.events` (append-only, autorizada)
| Columna | Tipo | Notas |
|---|---|---|
| event_id | bigserial PK | |
| organization_id | uuid | |
| actor (user_id, actor_type, auth_method, principal_id) | jsonb/cols | |
| action | text | |
| resource (type, id, external_id) | jsonb/cols | |
| occurred_at | timestamptz | |
| trace (request_id, correlation_id, operation_id) | jsonb/cols | |
| metadata | jsonb | |
| ip_address, user_agent | text | |

#### Modelo GORM vs DDL SQL
Los modelos GORM están en `backend/internal/platform/database/models.go` (UserModel, ExternalIdentityModel, RoleModel, PermissionModel, RolePermissionModel, UserRoleModel, OrganizationModel, MemberModel, ProjectModel, CloudAccountModel, ResourceModel, AccountProjectModel, ResourceBindingModel, DashboardPreferenceModel, NotificationModel, NotificationDeliveryModel, SavedViewModel, UserPreferenceModel, RecommendationInteractionModel, ReportRequestModel, ReportArtifactModel, AuditEventModel, RefreshTokenModel). Los nombres de tabla se resuelven vía `database.TableName` (sin esquema en SQLite, con esquema de 5 esquemas en PostgreSQL).

**Migraciones:** `database.Migrate` crea los 5 esquemas (`iam`, `organization`, `cloud`, `app`, `audit`) y aplica migraciones versionadas idempotentes registradas en `app.schema_migrations` con SHA-256. El dump PostgreSQL en `databases/cco_app/cco_app.sql` es la referencia de producción (RLS, checks, índices, triggers, FKs).

---

---

### 5.2 Base `cco_data` — esquemas: `catalog`, `core`, `raw`, `feat`, `ml`, `opt`, `contract`

#### Esquema `catalog` (dominios compartidos)
| Tabla | PK | Descripción |
|---|---|---|
| `catalog.cloud_provider` | provider_code (text) | 'azure', futuro 'aws'/'gcp'. Seed: azure. |
| `catalog.region` | (provider_code, region_code) | Regiones normalizadas por proveedor. |
| `catalog.metric_catalog` | metric_code | Catálogo de métricas (declarar antes de insertar en raw.metric_reading). |
| `catalog.workload_class` | workload_class_id | Clasificación de carga de trabajo. |
| `catalog.sql_sku` | sku_id | SKUs de Azure SQL. |

#### Esquema `core` (recursos, configuración, precios, costos)
| Tabla | PK | Descripción |
|---|---|---|
| `core.resource` | resource_id (serial) | resource_uid (uuid, inmutable, contrato público con cco_app), subscription_id, resource_group, server_name, database_name, azure_resource_id, region_code, kind, lifecycle_status, registered_at, deactivated_at. Trigger impide cambiar resource_uid tras publicación. |
| `core.resource_config_snapshot` | config_snapshot_id | Historial append-only de configuración ARM (SKU, tier, capacidad, etc.). |
| `core.price_catalog` | price_id | Precios de lista vigentes por región/moneda. |
| `core.cost_daily` | (resource_id, usage_date) | Costos diarios agregados. |
| `core.workload_run`, `core.workload_cycle` | — | Runs y ciclos de carga controlados. |

#### Esquema `raw` (telemetría cruda append-only, espejo de APIs)
| Tabla | PK | Descripción |
|---|---|---|
| `raw.collector_run` | collector_run_id (identity) | Auditoría de ingesta por fuente (azure_monitor_metrics, cost_management, query_store, advisor, activity_log...). |
| `raw.metric_reading` | (resource_id, ...) PARTITION BY RANGE | Lecturas de métricas crudas (particionado por tiempo; particiones p2026_09/10/11 + default). |
| `raw.metric_sample`, `raw.db_resource_stats` | particionado | Estadísticas de recursos DB. |
| `raw.query_store_query`, `raw.query_store_runtime_stats`, `raw.query_store_wait_stats` | — | Query Store de SQL Server. |
| `raw.db_session_snapshot` | — | Snapshots de sesiones. |
| `raw.activity_log` | particionado | Log de actividad del proveedor cloud. |
| `raw.advisor_recommendation` | — | Recomendaciones de Azure Advisor. |

#### Esquema `feat` (feature store, tabla ancha para entrenamiento)
| Tabla | PK | Descripción |
|---|---|---|
| `feat.feature_definition` | feature_id | Definición de features. |
| `feat.percentile_statistic` | — | Percentiles computados (métrica, periodo, percentil, valor, método). |
| `feat.feature_snapshot` | (resource_id, period_type, period_start_utc) PARTITION BY RANGE | Una fila por recurso/tipo de periodo/inicio de ventana. Columnas anchas: CPUAvg, CPUP50/95/99, DataIOAvg, LogWriteAvg, storage_used_bytes, is_peak_hour, deadlock_count, latency_p95_ms, etc. |
| `feat.v_training_base` (vista) | — | Base de entrenamiento. |

#### Esquema `ml` (modelos y pronósticos)
| Tabla | PK | Descripción |
|---|---|---|
| `ml.experiment` | experiment_id | Experimentos de entrenamiento. |
| `ml.training_dataset` | dataset_id | Datasets de entrenamiento. |
| `ml.training_run` | training_run_id | Runs de entrenamiento (vía `Train` RPC). |
| `ml.model_version` | model_version_id | Versiones de modelo registradas. |
| `ml.forecast` | forecast_id | Pronósticos persistidos (forecast_uid uuid inmutable, resource_id FK, target_metric, horizon_steps, step_unit, period_start_utc, y_pred, y_lower, y_upper, alpha, generated_at). Trigger impide cambiar forecast_uid. |
| `ml.forecast_evaluation` | — | Evaluación de pronósticos (MAE en hold-out temporal). |
| `ml.v_model_leaderboard` (vista) | — | Leaderboard de modelos. |
| `ml.promotion_policy` | — | Umbrales de promoción a champion (mae_max, min_improvement_pct, min_training_rows). `ml.can_promote()`. |

#### Esquema `opt` (optimización y recomendaciones)
| Tabla | PK | Descripción |
|---|---|---|
| `opt.optimization_policy` | policy_id | policy_uid (uuid), name, version, objective_weights, constraints, enabled. |
| `opt.scenario` | scenario_id | scenario_uid (uuid), resource_id FK, policy_id FK, horizon_days, objective_weights, constraints, status, created_by, created_at, completed_at. |
| `opt.candidate_configuration` | candidate_id | Configuraciones candidatas (SKU, vCores, etc.). |
| `opt.scenario_simulation` | — | Resultados de simulación por escenario/candidato. |
| `opt.experiment_trial` | — | Medición real de workload vs configuración (ground truth). FK a config_snapshot. |
| `opt.recommendation` | recommendation_id | recommendation_uid (uuid, inmutable), scenario_id FK, policy_id FK, chosen_candidate_id, action_type, estimated costs/savings, risk, confidence, rationale, status, timestamps. |
| `opt.recommendation_evidence` | — | Evidencia de una recomendación. |
| `opt.risk_assessment`, `opt.efficiency_score`, `opt.advisor_comparison` | — | Evaluaciones de riesgo, score de eficiencia, comparación con Advisor. |
| `opt.v_recommendation_latest` (vista) | — | Última recomendación por recurso. |

#### Esquema `contract` (vista externa con cco_app, read-only, sin FK cross-database)
| Vista | Columnas expuestas | Descripción |
|---|---|---|
| `contract.v_resource` | resource_uid, provider_code, subscription_id, resource_group, server_name, database_name, azure_resource_id, region_code, kind, lifecycle_status, registered_at, deactivated_at | `cco_app.cloud.resource_bindings.data_resource_uid = resource_uid. No se expone resource_id.` |
| `contract.v_forecast` | forecast_uid, model_version_id, resource_uid, target_metric, horizon_steps, step_unit, period_start_utc, y_pred, y_lower, y_upper, alpha, generated_at | Read-only. Consumidores usan forecast_uid y resource_uid. |
| `contract.v_scenario` | scenario_uid, resource_uid, policy_uid, policy_name, policy_version, horizon_days, objective_weights, constraints, status, created_by, created_at, completed_at | |
| `contract.v_percentile_statistic` | resource_uid, period_type, period_start_utc, metric_code, percentile, value, method, observation_count, source_granularity, computed_at | |
| `contract.v_recommendation` | recommendation_uid, scenario_uid, resource_uid, policy_uid, policy_name, policy_version, version, action_type, action_description, action_parameters, current_sku_name, ..., estimated_savings_pct, estimated_monthly_savings, saving_currency, saving_period_start_utc, saving_period_end_utc, saving_method, current_cost_basis, proposed_cost_basis, confidence, confidence_components, status, rationale, generated_by, created_at, decided_at, decided_by, applied_at | Read-only. cco_app almacena recommendation_uid en interacciones; nunca actualiza cco_data directamente. |

#### Tabla `contract.contract_version`
contract_name (PK), contract_version, producer, consumer, status, published_at, notes. Seed: `('cco_data.external','v1',...)`.

#### Triggers de inmutabilidad
- `trg_resource_uid_immutable` en `core.resource` (evita cambiar resource_uid).
- `trg_forecast_uid_immutable` en `ml.forecast`.
- `trg_scenario_uid_immutable` en `opt.scenario`.
- `trg_recommendation_uid_immutable` en `opt.recommendation`.

#### Roles
Rol `app_mlservice` (SQL en `databases/cco_data/roles/ml_service.sql`): lectura de feat/raw/core/catalog, escritura solo en ml.*.

---

---

## 6. Contrato gRPC `forecast.v1` (servicio Python → backend Go)

**Fuente:** `src/forecasting/proto/forecast/v1/forecast.proto`\
**Package:** `forecast.v1`\
**Go import path:** `github.com/JOJA-TECH/cloud-cost-optimazer/backend/internal/ai/forecast/v1`\
**Servidor:** `src/forecasting/serving/` (Python). Escucha en `FORECAST_GRPC_ADDR` (default `127.0.0.1:50051`).\
**Cliente Go:** `backend/internal/ai/adapters/grpc_ml_client.go` (`GrpcMLClient` implementa `ai.MLPort` y `ai.MLManagement`).\
**Regla:** service-to-service. Los navegadores/frontends NO deben conectar directamente.

### 6.1 Servicio y RPCs

| RPC | Request | Response | Descripción |
|---|---|---|---|
| `Predict` | `PredictRequest` | `PredictResponse` | Pronóstico de 1 hora adelante para un recurso observado. |
| `GetModelInfo` | `GetModelInfoRequest` (vacío) | `GetModelInfoResponse` | Info estática del artefacto cargado y versiones disponibles. |
| `Train` | `TrainRequest` | `TrainResponse` | Entrena un candidato modelo y lo registra en `ml.training_run` / `ml.model_version`. Invocado por el Jobs worker (`ml:train`). |

### 6.2 Mensaje `PredictRequest`

| Campo | Tipo | Nro | Descripción |
|---|---|---|---|
| `resource_uid` | string | 1 | ID público e inmutable del recurso (`core.resource.resource_uid` en cco_data). Nunca el surrogate `resource_id`. |
| `target` | string | 2 | Target a pronosticar. Debe coincidir con el target del artefacto. Inicialmente solo `"target_cpu_avg_next1h"`. |
| `horizon_minutes` | int32 | 3 | Horizonte en minutos. Inicialmente solo 60 (1 hora). |
| `request_id` | string | 4 | ID de correlación para tracing. No es token de autorización. |
| `cutoff_time` | google.protobuf.Timestamp | 5 | Tiempo de corte opcional. Si se omite, se usa la última ventana horaria completamente observada. UTC. |
| `model_version` | string | 6 | Versión opcional del modelo. Si se omite, se usa la default (`FORECAST_MODEL_VERSION` o la única disponible). |
| `dataset_hash` | string | 7 | Hash opcional del dataset de features para reproducibilidad/idempotencia. |

### 6.3 Mensaje `PredictionInterval`

| Campo | Tipo | Nro | Descripción |
|---|---|---|---|
| `lower` | double | 1 | Límite inferior (misma unidad que `value`). |
| `upper` | double | 2 | Límite superior. |
| `method` | string | 3 | Método de calibración, ej. `"jackknife_plus"` o `"split_conformal"`. |
| `nominal_coverage` | double | 4 | Nivel de cobertura nominal (0 < v < 1). |

### 6.4 Mensaje `PredictResponse`

| Campo | Tipo | Nro | Descripción |
|---|---|---|---|
| `resource_uid` | string | 1 | |
| `target` | string | 2 | |
| `unit` | string | 3 | Unidad del valor punto, ej. `"percent"`. |
| `horizon_minutes` | int32 | 4 | |
| `period_start_utc` | Timestamp | 5 | Inicio del período futuro pronosticado (UTC). |
| `generated_at_utc` | Timestamp | 6 | Timestamp de generación del servidor (UTC). |
| `value` | DoubleValue | 7 | Predicción punto. Presente solo si `status == "ok"`. |
| `model_name` | string | 8 | |
| `model_version` | string | 9 | |
| `status` | string | 10 | `"ok" | "insufficient_data" | "stale_data"`. |
| `experimental` | bool | 11 | Siempre `true` en esta release. |
| `request_id` | string | 12 | Eco del ID de correlación si se proporcionó. |
| `interval` | PredictionInterval | 13 | Presente solo si el artefacto tiene intervalo calibrado. |
| `forecast_uid` | string | 14 | ID público estable del pronóstico persistido en `ml.forecast`. Vacío si no se pudo persistir (status no-ok). |

### 6.5 Mensaje `GetModelInfoRequest` / `GetModelInfoResponse`

`GetModelInfoRequest`: vacío.

`GetModelInfoResponse`:
| Campo | Tipo | Nro | Descripción |
|---|---|---|---|
| `model_name` | string | 1 | |
| `model_version` | string | 2 | |
| `target` | string | 3 | |
| `horizon_minutes` | int32 | 4 | |
| `unit` | string | 5 | |
| `feature_list` | repeated string | 6 | |
| `ready` | bool | 7 | |
| `experimental` | bool | 8 | |
| `prediction_interval_method` | string | 9 | |
| `available_versions` | repeated string | 10 | Versiones disponibles para inferencia. |
| `default_version` | string | 11 | Versión usada cuando `Predict` omite `model_version`. |

### 6.6 Mensaje `TrainRequest` / `TrainResponse`

`TrainRequest`:
| Campo | Tipo | Nro | Descripción |
|---|---|---|---|
| `resource_uid` | string | 1 | ID público del recurso. |
| `target` | string | 2 | Target a entrenar. |
| `model_name` | string | 3 | Nombre del artefacto. |
| `model_version` | string | 4 | Versión (semver). |
| `algorithm` | string | 5 | `"random_forest"` o `"linear"`. |
| `hours` | int32 | 6 | Horas de historial para entrenamiento. |

`TrainResponse`:
| Campo | Tipo | Nro | Descripción |
|---|---|---|---|
| `status` | string | 1 | `"ok" | "insufficient_data" | "error"`. |
| `training_run_id` | int64 | 2 | ID interno del run de entrenamiento. |
| `model_version_id` | int64 | 3 | ID interno de la versión de modelo. |
| `model_name` | string | 4 | |
| `model_version` | string | 5 | |
| `mae` | double | 6 | MAE en hold-out temporal. |
| `training_rows` | int32 | 7 | |
| `artefact_path` | string | 8 | |
| `error_message` | string | 9 | |

### 6.7 Mapeo Go ↔ Python (cliente `GrpcMLClient`)

| Concepto | Go (`ai.ForecastRequest`) | gRPC (`PredictRequest`) | Notas |
|---|---|---|---|
| resource_uid | `ResourceUID uuid.UUID` | `ResourceUid string` | `req.ResourceUID.String()` |
| target | `TargetMetric string` (`cpu_avg` | `workload_intensity` | `storage_used_bytes`) | `Target string` (`target_cpu_avg_next1h` | `target_workload_next1h` | `target_storage_next1h`) | Mapeo vía `targetToServer`. |
| horizon | `HorizonSteps int` + `StepUnit string` (solo `1x 1h`) | `HorizonMinutes int32` (60) | Mapeo vía `horizonToServer`. Rechaza cualquier otra combinación. |
| cutoff | `PeriodStartUTC time.Time` | `CutoffTime Timestamp` | Se resta el horizonte al inicio previsto para obtener la última ventana observada. |
| request_id | `RequestID string` | `RequestId string` | |
| model_version | `ModelVersionID *int64` | `model_version string` | Go usa surrogate id (no soportado por Python: rechaza si no es nil; usar champion/nil). |
| respuesta | `ForecastResponse` (ForecastUID, YPred, YLower, YUpper, Alpha, GeneratedAt, status) | `PredictResponse` | El servidor persiste en `ml.forecast` y devuelve `forecast_uid`. |

### 6.8 Mapa de errores gRPC → error tipado Go (`ai`)

| gRPC code | Error Go `ai` |
|---|---|
| `InvalidArgument` | `CodeInvalidQuery` / `ErrInvalidQuery` |
| `NotFound` | `CodeNotFound` / `ErrNotFound` |
| `FailedPrecondition` | `CodeMLUnavailable` / `ErrMLUnavailable` |
| `Unavailable` | `CodeMLUnavailable` / `ErrMLUnavailable` |
| `DeadlineExceeded` | `CodeMLUnavailable` ("ML request timeout") |
| default | `CodeMLUnavailable` |

### 6.9 Variables de entorno del servicio Python

`FORECAST_GRPC_ADDR`, `FORECAST_MODEL_DIR` (requerido, debe ser directorio), `FORECAST_DATA_DSN`, `FORECAST_MAX_STALE_MINUTES` (120), `FORECAST_SUPPORTED_HORIZON_MINUTES` (60), `FORECAST_MAX_RECEIVE_MESSAGE_MB` (4), `FORECAST_MAX_CONCURRENT_STREAMS` (100), `FORECAST_DB_TIMEOUT_SECONDS` (10), `FORECAST_TLS_MODE` (disabled; `required` si no es loopback y exige cert/key), `FORECAST_TLS_CERT_FILE`, `FORECAST_TLS_KEY_FILE`, `FORECAST_TLS_CA_FILE`, `FORECAST_MODEL_VERSION`, `FORECAST_DEFAULT_TARGET`.

**Fail-closed:** si `require_tls()` y no es loopback sin `FORECAST_TLS_MODE=required`, el servidor falla al iniciar.

---

---

## 7. Contratos frontend (tipos TypeScript y funciones de servicio)

**Archivos clave:**
- `frontend/lib/api.ts` — cliente `apiFetch`/`apiJson`, base URL `NEXT_PUBLIC_API_URL` (default `http://localhost:8080`), refresh automático en 401, header `X-Project-ID`, isolation de modo demo.
- `frontend/lib/auth.ts` — login/register/refresh, claves `sessionStorage`, `LoginRequest`/`LoginResponse`.
- `frontend/lib/api-services.ts` — todos los servicios, tipos TS y mapeos a endpoints (1296 líneas).
- `frontend/lib/ai-services.ts` — tipos de evidencia analítica y llamadas a analytics/recommendations/jobs (311 líneas).
- `frontend/lib/demo-mode.ts` — `isDemoMode()` aísla el frontend del backend.
- `frontend/lib/mock-data.ts` — datos mock y `ServiceResult`.
- `frontend/components/auth-provider.tsx` / `auth-guard.tsx` — proveedor y guardia de auth.

### 7.1 Tipo base `ServiceResult<T>`

```typescript
export interface ServiceResult<T> {
  data: T | null
  source: 'backend' | 'mock' | null
  status: 'loading' | 'ready' | 'empty' | 'error'
  error: string | null
}
```

Helpers: `backendResult<T>(data)`, `emptyResult<T>(reason)`, `mockResult<T>(data, reason)`, `errorResult<T>(message)`.

### 7.2 Tipos de cloud y datos (`api-services.ts`)

**`CloudAccount`:**
```typescript
{ cloud_account_id: string, organization_id: string, provider_code: string, display_name: string, subscription_id: string, tenant_id?: string, status: string, created_at: number }
```

**`CloudResource`:**
```typescript
{ cloud_account_id: string, resource_uid: string, server_name: string, database_name: string, region_code: string, status: string, ... }
```

**`DashboardResource`:** recurso seleccionado para el dashboard.

**`MetricPoint` (respuesta `GET /api/v1/data/metrics` → `points[]`):**
```typescript
{ timestamp_utc: string, interval_seconds: number, avg: number, min: number, max: number, total: number, count: number }
```

**`MetricsResponse`:**
```typescript
{ resource_uid: string, metric_code: string, points: MetricPoint[] }
```

**`CostRecord` (respuesta `GET /api/v1/data/costs`):**
```typescript
{ resource_uid: string|null, provider_code: string, scope_type: string, scope_name: string, service_name: string, region_code: string, usage_date: string, currency: string, source_charge_id: string, meter_id: string, pre_tax_cost: number, usage_quantity: number, usage_unit: string, pricing_model: string, charge_category: string, source: string }
```

**`ConfigSnapshot`:**
```typescript
{ observed_at_utc: string, sku_name: string, tier: string, family: string, capacity_vcores: number, compute_model: string, max_size_bytes: number, auto_pause_delay_minutes: number|null, status: string, free_limit: boolean }
```

⚠️ `ConfigSnapshot` usa snake_case; el backend `ConfigurationSnapshot` usa tags JSON `observed_at_utc`, `sku_name`, etc. (coherente). `MetricPoint` usa snake_case y coincide con el backend. `CostRecord` usa snake_case y coincide con el backend `CostRecord` (tags JSON snake_case).

### 7.3 Tipos de recomendación (`RecommendationItem` — vista del frontend)

```typescript
export interface RecommendationItem {
  id: string
  resourceUid?: string
  status?: string
  title: string
  from: string
  to: string
  savingsPct: number
  savingsAbs: number
  risk: RiskLevel
  confidence: number
  latencyImpact: number|null
  analysisPeriod: string
  generated: string
  modelVersion: string
  evidence: Array<{ label: string; value: string; tone: EvidenceTone }>
  constraints: Array<{ label: string; pass: boolean }>
  limitations: string[]
  rationale: string
}
```
⚠️ Este tipo es de presentación (PascalCase/camelCase mixto) y NO coincide 1:1 con `BackendRecommendation` del backend (snake_case). Se mapea en `mapRecommendation`.

### 7.4 Tipos de escenario

**`ScenarioItem`:**
```typescript
{ id: string, label: string, capacity: string, vCores: number, ... }
```

**`PersistedScenario`:**
```typescript
{ scenario_uid: string, resource_uid: string, policy_uid: string, horizon_days: number, status: string, created_at: string, candidates: [...] }
```

### 7.5 Tipos de analítica

`frontend/lib/analytics-types.ts` define `PercentileResult`, `TrendResult`, `WorkloadPattern`, `CapacityAnalysis`, `CostAnalysis`, `DESComponents`, `FeatureSnapshotRow` y `ForecastResponse`. Los campos HTTP son `snake_case`, incluidos `resource_uid`, `period_start_utc`, `window_start`, `slope`, `forecast_uid`, `y_pred` y `generated_at`. Se conservan los `null` de valores ausentes.

### 7.6 Tipos de evidencia analítica (`ai-services.ts`)

Los nombres de evidencia son alias de los mismos tipos HTTP. La transformación al formato de gráficos se hace solo en la capa de presentación.

**`BackendRecommendation`:** snake_case completo (coincide con `contract.v_recommendation` y la respuesta Go `recommendationResponse`):
```typescript
{ recommendation_uid, scenario_uid, policy_uid, policy_version, resource_uid, version, status, generation_state, action, current_configuration, proposed_configuration, estimated_saving, risk, confidence, rationale, evidence_count, created_at, audit_status? }
```

**`BackendJobStatus`:** `{ id, type, status, error?, created_at, finished_at? }`.

**`OptimizationPolicy`:** `{ policy_uid, name, version, objective_weights, constraints, enabled, created_at }`.

**`AnalysisWindow`:** `{ from: string, to: string }`.

**`AnalyticsWorkspace`:** agrega snapshots, cpuPercentiles, ioPercentiles, trends, workload, capacity, costs, des, forecasts, recommendations, policies, errors.

---

---

### 7.7 Funciones de servicio y endpoints (`api-services.ts`)

Todas las funciones envuelven llamadas en `tryBackend()` que, en modo demo, devuelve mock; en modo real llama `apiJson`/`apiFetch` al backend.

**Auth (`auth.ts`):**
- `login(LoginRequest)` → `POST /auth/login` → `LoginResponse`. Guarda en `sessionStorage`: `cco_access_token`, `cco_refresh_token`, `cco_expires_at`, `cco_user_name`, `cco_user_email`.
- `register(RegisterRequest)` → `POST /auth/register`.
- `refreshToken()` → `POST /auth/token/refresh` con `{ refresh_token }`.
- `getToken()`, `getRefreshToken()`, `getExpiresAt()`, `isTokenExpiringSoon()`, `isAuthenticated()`, `logout()`, `getProjectId()`/`setProjectId()` (`cco_project_id`).

**Cloud:**
- `getCloudAccounts()` → `GET /api/v1/cloud-accounts` → `ServiceResult<CloudAccount[]>`.
- `getCloudResources(cloudAccountId)` → `GET /api/v1/cloud-accounts/{id}/resources` → `ServiceResult<CloudResource[]>`.
- `getDashboardResource(cloudAccountId?)` → `ServiceResult<DashboardResource>`.

**Data:**
- `getMetrics(resourceUid, metricCode, from, to)` → `GET /api/v1/data/metrics?resource_uid=&metric_code=&from=&to=` → `MetricsResponse`.
- `getCosts(resourceUid, from, to)` → `GET /api/v1/data/costs?resource_uid=&from=&to=` → `CostRecord[]`.
- `getConfigSnapshots(resourceUid)` → `GET /api/v1/data/config-snapshots?resource_uid=` → `ConfigSnapshot[]`.

**Analytics (lectura GET):**
- `getPercentiles(metricCode, periodType, resourceUid, from, to)` → `GET /api/v1/analytics/percentiles?resource_uid=&metric_code=&period_type=&from=&to=` → `PercentileResult[]`.
- `getTrends()` → `GET /api/v1/analytics/trends?resource_uid=&from=&to=` → `TrendResult[]`.
- `getWorkloadPattern()` → `GET /api/v1/analytics/patterns?...` → `WorkloadPattern|null`.
- `getCapacityAnalysis(periodType)` → `GET /api/v1/analytics/capacity?resource_uid=&period_type=&period_start=` → `CapacityAnalysis|null`.
- `getAnalyticsCosts()` → `GET /api/v1/analytics/costs?...` → `CostAnalysis|null`.
- `getDESComponents(periodType)` → `GET /api/v1/analytics/des?...` → `DESComponents|null`.
- `getAnalyticsForecasts(targetMetric)` → `GET /api/v1/analytics/forecasts?resource_uid=&target_metric=&from=&to=` → `ForecastResponse[]`.

**Analytics (computar POST → resultado síncrono):**
- `computeSnapshots()` → `POST /api/v1/analytics/snapshots` → `{computed, resource_uid}`.
- `computePercentiles(metricCode, periodType)` → `POST /api/v1/analytics/percentiles` → `PercentileResult[]`.
- `computeTrends()` → `POST /api/v1/analytics/trends`.
- `detectPatterns()` → `POST /api/v1/analytics/patterns`.
- `analyzeCapacity(periodType)` → `POST /api/v1/analytics/capacity`.
- `analyzeAnalyticsCosts()` → `POST /api/v1/analytics/costs`.
- `computeDES(periodType)` → `POST /api/v1/analytics/des`.
- `requestForecast(targetMetric, horizonSteps)` → `POST /api/v1/analytics/forecasts`.

Los cálculos por ventana aceptan `from` y `to`; capacidad y DES usan `period_type` y `period_start`. Forecast usa `target_metric`, `horizon_steps`, `step_unit` y `period_start_utc`, sin `from` ni `to`.

**Recommendation:**
- `getRecommendations(resourceUid?)` → `GET /api/v1/recommendations?resource_uid=&status=&limit=&offset=` → `{ items: BackendRecommendation[], count }`.
- `getRecommendation(uid)` → `GET /api/v1/recommendations/{uid}` → `BackendRecommendation|null`.
- `getRecommendationEvidence(uid)` → `GET /api/v1/recommendations/{uid}/evidence`.
- `evaluateRecommendations(resourceUid, policyUid, horizonDays, from, to, currency)` → `POST /api/v1/recommendations/evaluate`. El usuario selecciona una política habilitada; se exige `policy_uid` UUID no nulo.
- `accept/reject/dismiss/applyRecommendation(uid)` → `POST /api/v1/recommendations/{uid}/{action}`.
- `getRecommendationTrace(uid)` → `GET /api/v1/recommendations/{uid}/trace`.

**Audit:**
- `getAuditEvents(params)` → `GET /api/v1/audit/events`. Los filtros explícitos tienen prioridad sobre el rango de sesión. No requiere recurso seleccionado.
- `getAuditEvent(eventId)` → `GET /api/v1/audit/events/{event_id}`.
- `getAuditCorrelationHistory(correlationId)` → `GET /api/v1/audit/correlations/{correlation_id}`.
- `getAuditResourceHistory(entityType, entityId)` → `GET /api/v1/audit/resources/{entity_type}/{entity_id}/history`.

**KPIs / presentación (derivados, no endpoint directo):**
- `getKpis()` → combina `getCosts` + `getRecommendations` + `getAnalyticsCosts`.
- `getCostDaily(resourceUid, from, to)` → `GET /api/v1/data/costs`.
- `getPerfSeries(metricCode, from, to)` → combina percentiles (`p50/p95/p99`) + metrics (`data_io_percent`, `memory_usage_percent`, `sessions_count`).
- `getPerfSummary()`, `getReliabilityEvents()` (mock/empty), `getRecommendationSummary()`, `getScenarios()`, `getPersistedScenarios(resourceUid)`, `getForecastSeries()`, `getForecastMeta()`, `getWorkloadHourly()`, `getWorkloadClassification()`, `getWorkloadPatterns()`, `getTopQueries()`, `getWaitCategories()`, `getHistory()`, `getDataQuality()` (usa `GET /api/v1/data/coverage`).

**Reports:**
- `generateOptimizationReport(request)` → `POST /api/v1/reports/optimization` → `ReportResponse`. Comparte el serializador con `queueOptimizationReport`: `include_trace` se traduce a `include_audit`; una contradicción se rechaza antes de enviar.
- `queueOptimizationReport(request)` → `POST /api/v1/reports` (202) → `ReportJob`.
- `getReport(uid)` → `GET /api/v1/reports/{uid}` → `ReportDocument`.
- `getReportStatus(uid)` → `GET /api/v1/reports/{uid}/status` → `ReportJob`.
- `cancelReport(uid)` → `POST /api/v1/reports/{uid}/cancel`.
- `downloadReportArtifact(uid)` → `GET /api/v1/reports/{uid}/artifact` (binario via `apiFetch`).

**Session state:**
- `getSelectedResourceUid()`/`setSelectedResourceUid(uid)` → `sessionStorage['cco_resource_uid']`.
- `getTimeRange()`/`setTimeRange(from, to)` → `sessionStorage['cco_time_range']` (JSON `{from,to}`).

### 7.8 Funciones de `ai-services.ts`

- `loadAnalyticsWorkspace(resourceUid, window)` → `AnalyticsWorkspace` (llama en paralelo a snapshots, percentiles CPU/I/O, trends, workload, capacity, costs, des, forecasts, recommendations, policies; acumula errores).
- `computeAnalytics(resourceUid, window)` → `Promise<string[]>` (fallos) — POST a snapshots/percentiles/trends/patterns/capacity/costs/des.
- `enqueueBackendRecommendation(input)` → `POST /api/v1/jobs/recommendation` → `BackendJobStatus`. Envía `force_refresh: true`.
- `getBackendJobStatus(jobId)` → `GET /api/v1/jobs/{id}` → `BackendJobStatus`.
- `listBackendRecommendations()` → `GET /api/v1/recommendations?limit=100` → `BackendRecommendation[]`.
- `decideBackendRecommendation(recommendationUid, 'accept'|'reject')` → `POST /api/v1/recommendations/{uid}/{decision}`.

---

---

## 8. Convenciones de nombres, IDs y serialización

| Capa | Convención | Detalle |
|---|---|---|
| Base de datos (`cco_app`/`cco_data`) | `snake_case` | Tablas, columnas, FKs: `resource_uid`, `period_start_utc`, `cloud_account_id`. |
| Modelos GORM (Go) | `PascalCase` campos + tag `gorm:"column:..."` | `UserModel.UserID` → columna `user_id`. |
| DTOs de respuesta HTTP (Go) | `snake_case` en JSON | Tags JSON: `resource_uid`, `period_start_utc`, `recommendation_uid`. |
| Request bodies HTTP (Go) | `snake_case` | `generateRequest`: `resource_uid`, `policy_uid`, `horizon_days`, `force_refresh`. `optimizationReportRequest`: `resource_uid`, `include_audit`, `recommendation_uids`. |
| Tipos TypeScript | `snake_case` en HTTP; `camelCase` en presentación | `analytics-types.ts` comparte los DTO de analítica entre ambos servicios. |
| sessionStorage (frontend) | `snake_case` con prefijo `cco_` | `cco_access_token`, `cco_refresh_token`, `cco_expires_at`, `cco_project_id`, `cco_user_name`, `cco_user_email`, `cco_resource_uid`, `cco_time_range`. |
| Cookies (backend) | `snake_case` | `cco_access`, `cco_refresh`. |
| Headers HTTP | `kebab-case` | `Authorization`, `X-Project-ID`, `X-Request-ID`, `X-Correlation-ID`, `X-Operation-ID`, `Content-Type`. |
| gRPC (proto) | `snake_case` | `resource_uid`, `target`, `horizon_minutes`, `cutoff_time`, `model_version`, `dataset_hash`, `forecast_uid`, `period_start_utc`, `generated_at_utc`, `prediction_interval`, `nominal_coverage`. |
| gRPC Go structs (generados) | `PascalCase` | `ResourceUid`, `Target`, `HorizonMinutes`, `RequestId`, `CutoffTime`, `ModelVersion`, `ForecastUid`, `PeriodStartUtc`, `GeneratedAtUtc`. |
| IDs públicos | `UUID` (versión 4) | `user_id`, `resource_uid`, `recommendation_uid`, `scenario_uid`, `policy_uid`, `forecast_uid`, `job id`, `report uid`. Generados en Go en el límite del repositorio. |
| Surrogate keys (solo `cco_data`, internas) | `serial`/`bigint` | `resource_id`, `policy_id`, `scenario_id`, `candidate_id`, `recommendation_id`, `model_version_id`, `training_run_id`, `forecast_id`. NO se exponen a `cco_app` ni al frontend. |
| Fechas/horas | RFC3339 UTC en HTTP/JSON; `google.protobuf.Timestamp` en gRPC | `from`, `to`, `period_start_utc`, `computed_at`, `generated_at`. |
| Booleanos | JSON `true`/`false`; Go `bool`; proto `bool` | |
| Números decimales | `float64` (Go), `number` (TS), `double`/`numeric` (SQL/Proto) | |
| Errores HTTP | JSON `{ code, message }` | `code` en SCREAMING_SNAKE_CASE. |
| Errores gRPC | `codes.*` + mensaje | Mapeados a `ai.Code*` en el cliente Go. |

### Serialización de timestamps
- HTTP: strings RFC3339 (ej. `"2026-01-15T10:30:00Z"`). El backend parsea con `time.Parse(time.RFC3339, ...)` y devuelve `.UTC()`.
- gRPC: `google.protobuf.Timestamp`.
- `sessionStorage` time_range: JSON `{ "from": "...", "to": "..." }` en ISO string.

---

## 9. Matriz de inconsistencias detectadas (diagnóstico original)

Los hallazgos y números de línea siguientes describen el estado anterior. La revisión se resume en §10.5. En particular, Go emitía PascalCase por defecto, no snake_case como se había supuesto inicialmente.

| # | Capa | Elemento | Problema | Archivo:línea | Impacto | Severidad |
|---|---|---|---|---|---|---|
| 1 | Frontend ↔ Backend | `PercentileResult` | Frontend declara `PeriodStartUTC`, `Percentile`, `Value`, `Method` (PascalCase). Backend `analytics.PercentileResult` serializa `period_start_utc`, `percentile`, `value`, `method` (snake_case). | `frontend/lib/api-services.ts:374` vs `backend/internal/analytics/interfaces.go:94` | Fallo silencioso de tipado; los campos no se mapean automáticamente si se usa `apiJson<PercentileResult[]>` sin transformación. | Alta |
| 2 | Frontend ↔ Backend | `PercentileResult` falta `ResourceUID` | El tipo frontend no incluye `resource_uid` que sí devuelve el backend. | `frontend/lib/api-services.ts:374` | Pérdida de trazabilidad del recurso. | Media |
| 3 | Frontend ↔ Backend | `getAuditEvents` envía `resource_uid` | Backend `/api/v1/audit/events` NO acepta `resource_uid` como filtro (soporta `action`, `entity_type`, `entity_id`, `correlation_id`, `operation_id`, `user_id`, `from`, `to`, `limit`, `offset`). | `frontend/lib/api-services.ts:812` vs `backend/internal/audit/handlers.go:173` | Parámetro ignorado; no filtra por recurso. | Media |
| 4 | Frontend ↔ Backend | `generateOptimizationReport` endpoint | Frontend llama `POST /api/v1/reports/optimization`; `backend/API.md` no lo documenta (sí `/api/v1/jobs/report`). El endpoint existe en `reporting/handlers.go:25`. | `frontend/lib/api-services.ts:1221` vs `backend/API.md` | Documentación desactualizada; riesgo de que el endpoint se elimine sin aviso. | Media |
| 5 | Frontend ↔ Backend | `ReportRequest.include_trace`/`include_parameters` | Frontend envía `include_trace` y `parameters`; el handler de jobs/report usa `optimizationReportRequest` que sí los acepta (`DisallowUnknownFields` los rechazaría si fueran desconocidos, pero están definidos). Verificar que `parameters` se pasa al job. | `frontend/lib/api-services.ts:1189` vs `backend/internal/reporting/handlers.go:160-173` | Posible campo ignorado si el servicio de jobs no lo usa. | Baja |
| 6 | Frontend ↔ Backend | `evaluateRecommendations` `policy_uid` null | Frontend envía `policy_uid: null` (escenarios page pasa `null`). Backend `generateInput` requiere UUID no nulo → 400 `INVALID_POLICY_UID`. | `frontend/app/dashboard/scenarios/page.tsx:73` vs `backend/internal/recommendation/handlers.go:391` | Error 400 al evaluar sin política. | Alta |
| 7 | Frontend ↔ Backend | `TrendResult` forma no coincide | Frontend `{ timestamp_utc, cpu_slope, storage_growth }` vs backend `TrendResult` `{ resource_uid, metric_code, window_start, window_end, slope, r_squared, ... }`. | `frontend/lib/api-services.ts:381` vs `backend/internal/analytics/interfaces.go:108` | Los datos del backend no encajan en el tipo frontend. | Alta |
| 8 | Frontend ↔ Backend | `ForecastResponse` casing | Frontend PascalCase (`ForecastUID`, `YPred`, `GeneratedAt`) vs backend `contract.v_forecast` / `ai.ForecastResponse` snake_case (`forecast_uid`, `y_pred`, `generated_at`). | `frontend/lib/api-services.ts:422` vs `databases/cco_data/...:1227` y `backend/internal/ai/port.go:46` | Fallo de mapeo de respuesta forecast. | Alta |
| 9 | Backend documentado vs real | `API.md` secciones duplicadas/desordenadas | Dos secciones "15. Estructura del repositorio", numeración rota, no documenta endpoints recientes (reports, scenarios, policies, diagnostics, ml/models). | `backend/API.md` | Dificulta la integración y auditoría. | Media |
| 10 | Backend | `jobs:write` permiso no existe en seeds | El handler `DELETE /api/v1/jobs/{id}` usa `jobs:write`, pero el seed `SeedJobsPermissions` solo define `jobs:read` y `jobs:cancel`. No hay rol con `jobs:write`. | `backend/internal/jobs/handlers.go:46` vs `backend/internal/iam/jobs_permissions_seed.go:23-27` | Cancel de job denegado para todos los roles (fail-closed). | Alta |
| 11 | Backend | `include_trace`/`include_audit` validación | `requestedAuditOption` exige que `include_audit` y `include_trace` coincidan si ambos se envían, y que `include_trace` implique `include_audit=true`. Frontend las envía independientemente. | `frontend/lib/api-services.ts:1221` vs `backend/internal/reporting/handlers.go:129-140` | Posible 400 si frontend envía `include_trace=true` sin `include_audit=true`. | Media |
| 12 | Backend | `DisallowUnknownFields` en reportes y recomendaciones | Cualquier campo extra en `POST /api/v1/reports/optimization`, `/api/v1/reports`, `/api/v1/recommendations`, `/api/v1/recommendations/evaluate` provoca 400 `INVALID_REQUEST_BODY`. | `backend/internal/reporting/handlers.go:182` y `backend/internal/recommendation/handlers.go:370` | Frontend debe enviar exactamente los campos definidos. | Media |
| 13 | Backend ↔ cco_data | `CCO_DATA_DSN` ausente → 503 | Sin `CCO_DATA_DSN`, módulos data/analytics/acquisition/recommendation/reporting responden 503. El frontend no distingue claramente 503 de error real. | `backend/README.md:93` | Degradación silenciosa en dev sin DSN. | Media |

---

## 10. Checklist de verificación e integración

Las marcas corresponden a las pruebas locales con datos sintéticos. Las casillas abiertas indican pasos de configuración propios de cada entorno o cobertura pendiente.

### 10.1 Antes de iniciar (entorno)
- [ ] Copiar `.env.example` a `.env` y definir `POSTGRES_PASSWORD`, `SOURCE_DSN` si se usa forecasting local.
- [x] Levantar PostgreSQL `cco_app` y `cco_data` (docker compose o local).
- [x] Aplicar `databases/cco_app/cco_app.sql` y `databases/cco_data/cco_data_schema.sql`.
- [ ] Definir `CCO_DB_DSN`, `CCO_DB_DRIVER`, `CCO_JWT_SIGNING_KEY`, `CCO_HTTP_ADDR`.
- [ ] Definir `CCO_DATA_DSN` (requerido para data/analytics/acquisition/recommendation/reporting; sin él responden 503).
- [ ] (Opcional) Levantar servicio Python forecasting: `FORECAST_MODEL_DIR`, `FORECAST_DATA_DSN`, `FORECAST_GRPC_ADDR=127.0.0.1:50051`, `CCO_ML_MODE=grpc`, `CCO_ML_ENDPOINT=127.0.0.1:50051`.
- [ ] Definir `NEXT_PUBLIC_API_URL=http://localhost:8080` en el frontend.

### 10.2 Backend (Go)
- [x] `go build ./cmd/cco-app/` compila sin errores.
- [x] `go test ./...` pasa (requiere CGO para sqlite).
- [x] Endpoints `/healthz` y `/readyz` responden 200 sin auth.
- [x] El registro devuelve el usuario. Login local y refresh devuelven tokens en JSON. Las cookies `cco_access`/`cco_refresh` corresponden al flujo OIDC.
- [x] `POST /api/v1/can` responde para `jobs:cancel`.
- [ ] Cloud: CRUD de `cloud-accounts` y `resource-bindings` responde según permisos.
- [x] Data: `GET /api/v1/data/metrics|costs|config-snapshots|coverage` responde 200 con `CCO_DATA_DSN`.
- [ ] Analytics: GET y POST de snapshots/percentiles/trends/patterns/capacity/costs/des/datasets/forecasts.
- [ ] Recommendation: `POST /api/v1/recommendations` con `policy_uid` UUID válido → 201; sin policy_uid → 400.
- [x] Reporting: `POST /api/v1/reports/optimization` → 201; `POST /api/v1/reports` → 202; `GET /api/v1/reports/{uid}`; `GET .../status`; `POST .../cancel`; `GET .../artifact`.
- [x] Audit: `GET /api/v1/audit/events` con filtros soportados; sin `resource_uid`.
- [x] Jobs: enqueue/list/get/cancel; permisos `jobs:write` y `jobs:cancel` verificados en pruebas de roles.
- [x] ML (`CCO_ML_MODE=grpc`): `GET /api/v1/ml/models` y `Predict` vía gRPC; `ValidateContract` OK.
- [x] Headers de trazabilidad `X-Request-ID`/`X-Correlation-ID`/`X-Operation-ID` presentes en respuestas.

### 10.3 Frontend (Next.js)
- [x] `pnpm build` y `tsc --noEmit --incremental false` pasan.
- [ ] Login guarda `cco_access_token`/`cco_refresh_token`/`cco_expires_at` en `sessionStorage`.
- [x] Refresh automático en 401 y renovación concurrente con respuestas simuladas.
- [ ] Modo demo (`isDemoMode`) aísla al frontend del backend (no llama `apiFetch` fuera de `/auth/`).
- [ ] Dashboard carga cuentas y recursos; `setSelectedResourceUid` guarda `cco_resource_uid`.
- [x] `getPercentiles` consume la respuesta `snake_case` del backend.
- [x] `getForecastSeries` y `getAnalyticsForecasts` leen los pronósticos persistidos.
- [x] `evaluateRecommendations` rechaza una política nula. Con una política válida, la evidencia sintética limitada produjo `insufficient_information`.
- [x] `getAuditEvents` funciona sin seleccionar recurso.
- [x] `generateOptimizationReport` devuelve el reporte completado.
- [ ] `ServiceResult` se consume con `status === 'ready' | 'empty' | 'error'` y `source === 'backend' | 'mock'`.

### 10.4 Datos y contratos
- [ ] `cco_data.core.resource.resource_uid` inmutable (trigger `trg_resource_uid_immutable`).
- [ ] `cco_data.ml.forecast.forecast_uid` inmutable (trigger `trg_forecast_uid_immutable`).
- [ ] `contract.v_*` vistas read-only expuestas a `cco_app`.
- [ ] Rol `app_mlservice` con lecturas feat/raw/core/catalog y escritura solo ml.*.
- [ ] No hay joins ni FK cross-database entre `cco_app` y `cco_data`.
- [ ] UUIDs públicos generados en Go, no surrogate keys internas expuestas.

### 10.5 Resultado de la revisión

| Hallazgos | Corrección |
|---|---|
| 1, 2, 7, 8 | Etiquetas JSON explícitas en Go y tipos `snake_case` compartidos por el dashboard y la vista de inteligencia. |
| 3 | Auditoría usa filtros de entidad y tiempo, sin `resource_uid`. |
| 4, 9 | `backend/API.md` reordenado, con reportes, políticas, escenarios, modelos y diagnósticos. |
| 5, 11, 12 | Validación compartida de reportes, parámetros aislados, autorización de auditoría y despacho efectivo al worker. |
| 6 | Selección de política habilitada y validación de UUID. |
| 10 | Roles inicializados antes de los permisos. Cancelación mediante `jobs:cancel`; encolado genérico reservado a `platform_admin`. |
| 13 | Los errores 503 de almacenamiento se distinguen de una consulta vacía. |

Pruebas locales con PostgreSQL 17 y datos sintéticos: sesión y renovación, lectura de métricas y percentiles, cancelación de jobs, reportes síncronos y asíncronos con descarga, entrenamiento local e inferencia Go → gRPC Python → `ml.forecast` → `contract.v_forecast`. No se usaron credenciales de Azure ni un proveedor OIDC externo.
