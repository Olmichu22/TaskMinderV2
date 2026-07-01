# CLAUDE.md — TaskMinder v2

Bot de Telegram para asignar tareas a miembros de grupos, con recordatorios y mensaje fijado
por grupo. Reescritura de `taskminder-telegram-bot` con interfaz por botones inline.

## Ejecutar

```bash
pip install -e ".[dev]"
python -m taskminder_v2.main

docker compose up -d --build bot     # tras cambios de código
docker compose logs -f bot
docker compose down
```

**Variables de entorno:** `BOT_TOKEN`, `ADMIN_TELEGRAM_ID` (super-admin bootstrap),
`DATABASE_URL` (Postgres; por defecto SQLite en local), `DEFAULT_REMINDER_HOURS` (12),
`TZ` (Europe/Madrid).

## Arquitectura

`main.py` → `bot.py` (registra handlers + job de recordatorios) → `handlers/` → `services.py`
(CRUD sobre SQLAlchemy) → `models.py`.

- `handlers/user.py` — `/start` (perfil + menú), `/help`, `/mytasks`.
- `handlers/menu.py` — **router central de la UI por botones** (`menu:*`), navegación entre
  pantallas vía `edit_message_text`, toggle de tareas propias (`utask:`).
- `handlers/groupadmin.py` — admin de grupo: comandos (`/tasks`, `/closetask`, `/members`,
  `/settaskreminder`) **y** sus equivalentes por botones (`tsel/close/trem/tremset/memrm`).
- `handlers/superadmin.py` — super-admin: comandos + panel por botones (`sa:*`, aprobar/suspender)
  + la conversación `/newtask`.
- `handlers/group.py` — eventos de grupo, mensaje fijado (`refresh_pinned_message`), botón de
  registro (`post_register_message` / `handle_register_callback`) y job `check_reminders`.
- `handlers/_common.py` — decoradores de acceso: `@private_only`, `@require_approved`,
  `@require_superadmin`, `@require_group_admin`. **Nota:** `private_only` asume `update.message`,
  así que **no** sirve para handlers de callback; en esos se comprueba el rol a mano.
- `keyboards.py` — todos los `InlineKeyboardMarkup`. `renderers.py` — formato de mensajes.

Estado: persistente en Postgres; estado efímero de la conversación `/newtask` en
`context.user_data["newtask"]` (se pierde al reiniciar).

## Interfaz: comandos + botones

La vía principal para **usuarios y admins de grupo** son botones inline (`/start` o `/menu`
abren el menú raíz según rol). Los comandos se mantienen como atajo. El **super-admin** tiene un
panel básico de botones y conserva comandos para lo avanzado (`/linkgroup`, `/groupadmin`,
`/alltasks`).

### Convención de callbacks
| Prefijo | Acción |
|---|---|
| `menu:<sección>` | navegación (home/mytasks/mygroups/newtask/tasksmgr/members/rmode/admin) |
| `tmgr:` / `mempick:` / `rmodepick:` | elegir grupo antes de gestionar tareas/miembros/modo aviso |
| `utask:<id>` | usuario marca/desmarca su tarea (vista privada) |
| `mark:<id>` | marcar tarea desde el mensaje fijado del grupo |
| `tsel:<id>` | abrir panel de tarea (admin) |
| `close:` / `deltask:` / `forceclose:<id>` | cerrar / eliminar / cerrar forzado |
| `trem:<id>` / `tremset:<id>:<lead>:<count>` | recordatorio de tarea existente |
| `dpre:<preset>` / `nrem:<lead>:<count>` | fecha y recordatorio dentro de `/newtask` |
| `memrm:<gid>:<uid>` | quitar miembro |
| `reg:<group_id>` | auto-registro vía botón publicado en el grupo |
| `sa:<pending\|groups\|reg>` / `sareg:<gid>` | panel super-admin |
| `sapp:<uid>` / `sasp:<uid>` | aprobar / suspender usuario |
| `rmode:<gid>:<mode>` | destino del recordatorio (al grupo / por privado) |

Al registrar handlers en `bot.py`, el `ConversationHandler` de `/newtask` va **antes** del
handler genérico `^menu:` para que `menu:newtask` inicie la conversación (PTB para en el primer
handler que casa dentro del grupo).

## Registro de usuarios (NO automático)

No hay alta automática. Flujo:
1. El bot se añade al grupo → `on_bot_added_to_group` avisa al super-admin con el `chat_id`.
2. Super-admin: `/registergroup <chat_id> <nombre>` → crea el grupo y `post_register_message`
   publica en el chat un mensaje con botón **✅ Registrarme**.
3. Quien pulsa **Registrarme** (`handle_register_callback`) queda registrado, **aprobado al
   instante** y añadido como miembro de ese grupo.
4. El super-admin puede reenviar ese botón desde el panel (`sa:reg` → `sareg:<gid>`).

## Recordatorios

Job `check_reminders` cada hora (`bot.py`, `run_repeating(interval=3600, first=60)`).
Cada tarea (`models.Task`) define su pauta:
- `reminder_lead_hours` — horas antes del vencimiento en que empieza el ciclo (si es `NULL`,
  usa `DEFAULT_REMINDER_HOURS`).
- `reminder_total` — nº de avisos equiespaciados (`0` = sin avisos).
- `reminders_sent` — contador que se incrementa (evita el reenvío en cada tick).

El aviso `i` se dispara en `vencimiento − lead + i·(lead/total)`. El destino depende de
`group.reminder_mode` (`GROUP` = mención en el chat / `PRIVATE` = DM a cada asignado), configurable
con el botón **🔔 Modo aviso** o `/setremindermode`. Se configura por tarea con el botón
**⏰ Recordatorio** o `/settaskreminder <id> <lead> <cantidad>` (`lead` admite `12h`, `2d`, `48`).

## Migraciones de esquema

Hay carpeta `alembic/` pero **sin versiones**. Las migraciones reales se aplican como
`ALTER TABLE ... ADD COLUMN IF NOT EXISTS` dentro de `db.init_db()` (idempotentes en Postgres),
además de `Base.metadata.create_all`.
