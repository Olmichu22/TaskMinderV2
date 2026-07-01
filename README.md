# TaskMinder v2

Bot de Telegram para **asignar tareas a miembros de grupos**, con recordatorios automáticos y
un mensaje fijado por grupo que muestra el estado de las tareas en tiempo real. Interfaz basada
en **botones inline** (los comandos se mantienen como atajo).

Es una reescritura de la primera versión de TaskMinder, con una UI orientada a botones y una
gestión de roles más completa.

---

## Características

- 🗂️ **Tareas por grupo**: creación, asignación a miembros, cierre y eliminación.
- 🔘 **UI por botones inline**: menú raíz según el rol del usuario (`/start` o `/menu`).
- 📌 **Mensaje fijado por grupo**: se actualiza automáticamente con las tareas pendientes.
- ⏰ **Recordatorios configurables por tarea**: nº de avisos y antelación (`lead`) a medida.
  Destino del aviso al grupo (mención) o por privado (DM a cada asignado).
- 👥 **Roles**: usuario, admin de grupo y super-admin (con panel propio).
- ✅ **Registro controlado**: sin altas automáticas; el super-admin habilita el registro por grupo.

---

## Arquitectura

```
main.py → bot.py (registra handlers + job de recordatorios) → handlers/ → services.py (CRUD) → models.py
```

| Módulo | Responsabilidad |
|---|---|
| `handlers/user.py` | `/start`, `/help`, `/mytasks` |
| `handlers/menu.py` | Router central de la UI por botones (`menu:*`) |
| `handlers/groupadmin.py` | Admin de grupo: comandos y equivalentes por botones |
| `handlers/superadmin.py` | Super-admin: panel de botones + conversación `/newtask` |
| `handlers/group.py` | Eventos de grupo, mensaje fijado y job `check_reminders` |
| `handlers/_common.py` | Decoradores de acceso (`@require_approved`, etc.) |
| `keyboards.py` | Todos los `InlineKeyboardMarkup` |
| `renderers.py` | Formato de los mensajes |

Estado persistente en PostgreSQL (SQLite por defecto en local); el estado efímero de la
conversación `/newtask` vive en `context.user_data` y se pierde al reiniciar.

**Stack:** Python 3.11+, [python-telegram-bot](https://python-telegram-bot.org) v21+,
SQLAlchemy 2, PostgreSQL, Docker.

---

## Configuración

Copia el fichero de ejemplo y rellena tus valores:

```bash
cp .env.example .env
```

| Variable | Descripción | Por defecto |
|---|---|---|
| `BOT_TOKEN` | Token del bot de Telegram (de [@BotFather](https://t.me/BotFather)) | — (obligatorio) |
| `ADMIN_TELEGRAM_ID` | ID de Telegram del super-admin (bootstrap) | — (obligatorio) |
| `DATABASE_URL` | URL de conexión a la base de datos | `sqlite:///taskminder_v2.db` |
| `POSTGRES_PASSWORD` | Contraseña de Postgres (usada por docker-compose) | `changeme` |
| `DEFAULT_REMINDER_HOURS` | Antelación por defecto de los recordatorios | `12` |
| `TZ` | Zona horaria | `Europe/Madrid` |

> Tu ID de Telegram lo puedes obtener escribiendo a [@userinfobot](https://t.me/userinfobot).

---

## Despliegue con Docker (recomendado)

Requiere Docker y Docker Compose. Levanta la base de datos y el bot:

```bash
cp .env.example .env      # rellena BOT_TOKEN, ADMIN_TELEGRAM_ID y POSTGRES_PASSWORD
docker compose up -d --build
docker compose logs -f bot
```

Para aplicar cambios de código:

```bash
docker compose up -d --build bot
```

Parar:

```bash
docker compose down       # añade -v para borrar también el volumen de datos
```

El `docker-compose.yml` incluye Postgres 16 con healthcheck; el bot arranca solo cuando la base
de datos está lista.

---

## Ejecución local (sin Docker)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env      # BOT_TOKEN y ADMIN_TELEGRAM_ID; sin DATABASE_URL usa SQLite
python -m taskminder_v2.main
```

---

## Primeros pasos tras el despliegue

1. Añade el bot a un grupo de Telegram → el bot avisa al super-admin con el `chat_id`.
2. Como super-admin: `/registergroup <chat_id> <nombre>` → publica un mensaje con botón
   **✅ Registrarme** en el grupo.
3. Cada miembro que pulse **Registrarme** queda registrado, aprobado y añadido al grupo.
4. Los admins de grupo ya pueden crear tareas (`/newtask` o desde el menú de botones).

---

## Base de datos y migraciones

El esquema se crea con `Base.metadata.create_all` al arrancar. Las migraciones incrementales se
aplican de forma idempotente como `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` dentro de
`db.init_db()`. Existe una carpeta `alembic/` preparada, pero sin versiones activas.

---

## Licencia

MIT.
