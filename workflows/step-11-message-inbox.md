# Step 11: unified Teams + Discord message inbox

**Status: complete locally, tested with a fake Teams/Discord server only. NOT enabled, NEVER run against Microsoft or Discord (UNTESTED-LIVE). Scheduling is built but disabled behind its own approval.** It receives and stores messages and shows them read-only. It does **not** classify, reply, react or act on orders (classification stays in `step11_intake.py`, untouched).

## Requirement and where it stands
"All messages from approved Teams and Discord channels automatically appear in one usable inbox."

| Area | Gap found in the first version | Now |
|---|---|---|
| Viewing | CLI list only: no search, no conversation view, no status page | CLI plus a **read-only loopback web page** (`step11_inbox_web.py`): one list of both platforms, search (text, sender, date), platform/channel filters, paging, a message page with its conversation (Teams parent and replies, Discord thread or forum post), edit history, deleted-at-source flag, a status page. Read-only SQLite connection, GET/HEAD only, 127.0.0.1 only, Host check, escaped output, strict CSP. |
| Automatic incremental sync | One manual pass only | `schedule --live`: a **foreground loop a person starts** (interval 5 min to 24 h, hard cap on runs), single-instance lock, stop file, back-off, halt after 5 failed runs or any 401/403. Installs no service and is disabled until `STEP11_SCHEDULE_APPROVAL`. |
| Teams replies | Read only for messages from the last 72 h, 50 calls | Same incremental rule, plus **recovery sweeps** (up to 200 threads over the recovery window) and a **visible note** when a cap limits the check. |
| Discord threads and forum posts | Not read | Read via Discord's thread listing: active threads, forum posts (forum channels are read only through their posts), archived threads on a first sync and on recovery, and a **last read of a thread that was archived between syncs**. Each thread has its own cursor, fair rotation when there are more than 50 per run. Needs `STEP11_DISCORD_GUILD_ID`. |
| Missed-message recovery | Manual `--recover-days` only | Manual recovery kept; **automatic recovery**: each scheduled run re-reads the last days when a unit errored, is behind, or has been silent much longer than the interval. Recovery also **flags messages deleted at the source** (`deleted_seen_at`, content kept). |
| Secure storage | Outside-repo rule and 0600 only | Adds: read-only database opening for viewers, SQLite `integrity_check` in status, `check-security` (read-only `icacls`/mode check for broad access), a required **statement that the disk is encrypted** (`STEP11_INBOX_DISK_ENCRYPTED=yes`) before any live sync or schedule, and a separate inbox approval. The application still does **not encrypt** (no crypto dependency is installed or invented; U48). |

## What already existed (reused)
`step11_connectors.py` (feeds, read-only allowlist, credential masking, approvals, transport), `step11_intake.check_feed` (feeds must be read-only), `workflows/step-11-connector-setup.md`. No UI, server or database existed before this work.

## Files
`step11_inbox.py` (store, sync engine, scheduler, recovery planning, CLI) · `step11_inbox_web.py` (read-only viewer) · `step11_storage_check.py` (read-only security report) · `step11_connectors.py` (extended: threads, forums, replies) · tests `test_step11_inbox.py` (39), `test_step11_inbox_complete.py` (65), `test_step11_connectors.py` (32).

## What is stored
platform, logical channel (msg, post, packlist, germany), message id, **parent id** (Teams reply), **thread id + thread name** (Discord thread/forum post), sender id and display name, full text (HTML stripped, control characters removed, 20,000 characters max), created/edited time (UTC, milliseconds), attachment count (files are not fetched), received time, revision count, `deleted_seen_at`. Old text of an edited message goes to `revisions`. Also cursors, per-unit status (a unit is a channel or one thread), the thread list, and the sync-run log.

## How sync works
1. **Teams:** newest-first paging; stops at the cursor minus 24 h (catches recent edits); replies for new top-level messages and those of the last 72 h. **Discord:** `after=<id>` forward paging (oldest block first, cursor advances without gaps); each active thread and forum post has its own cursor.
2. Each unit's messages, cursor and status are saved in **one transaction**; a crash rolls back and never advances a cursor past unsaved messages.
3. **Duplicates:** primary key (platform, message id). A repeat is a no-op, an edit keeps the old text.
4. **Gaps:** page cap hit before catching up → `behind` (Teams: cursor not advanced; Discord: advances in contiguous blocks); more history than the cap on a first sync → `partial_history`; `--recover-days N` (or automatic recovery) re-reads the window and flags deletions **only when the read was complete**.
5. **Errors:** a failing unit is recorded and the others continue; 401/403 stops that platform; 429/5xx stops that unit with no retry; messages never contain a body, header or token.
6. **Threads:** active while listed; when no longer listed they are read once more, then closed; a thread that disappeared entirely is closed with a note.

## Commands (`python step11_inbox.py ...`, database in `STEP11_INBOX_DB`)
`status` · `list [--platform] [--channel] [--q] [--sender] [--since] [--limit]` · `show PLATFORM ID` · `export-html FILE` · `serve [--port N]` (http://127.0.0.1 only) · `check-security` · `purge --days N --yes` · `approval` · `schedule-approval SECONDS` · `sync --live [--recover-days N] [--max-pages N]` · `schedule --live --interval SECONDS --max-runs N`.

## Security controls
Database and exports outside the repo (refused otherwise); viewers open the database read-only; no send/reply/react/edit/delete exists and the request allowlist permits only reads (two thread-listing GETs were added: active threads of the guild, public archived threads of a channel; joining a thread or any write is refused); the bot never joins threads; secrets only in environment variables, masked everywhere; message text untrusted (cleaned, escaped, never executed); approvals: connector read approval + `STEP11_INBOX_APPROVAL` + encrypted-disk statement (+ `STEP11_SCHEDULE_APPROVAL` bound to the interval for scheduling).

## Known limits
- **UNTESTED-LIVE:** real Graph/Discord behaviour may differ from the fake (Discord `after=` ordering, Teams time formats and paging, thread listing shape, rate limits). A supervised first run on a test channel is required (U50).
- Discord private archived threads need Manage Threads and are not read; threads the bot cannot view are invisible; a thread archived and deleted between two syncs can be lost; edits older than the last sync need recovery.
- Teams: edits or replies older than the windows are found by recovery only; a reply cap is reported, not silent; private channels depend on the permission (U45); attachments are counted, not downloaded.
- Deletions are detected only by a complete recovery read, and only for top-level messages (Teams replies are not checked).
- The scheduler is a foreground process: it stops when the window or machine closes, and the next run recovers automatically.

## What remains for actual activation (nothing below has been done)
1. Administrator setup from `step-11-connector-setup.md`: Teams permission (U45), Discord bot with View Channel + Read Message History and the Message Content intent (U46), secrets custody (U47).
2. Discord: the guild id and which configured channels are forums (`STEP11_DISCORD_GUILD_ID`, `STEP11_DISCORD_FORUMS`); the bot must be able to view the threads.
3. Owner decisions: retention and who may read the database, encryption (U48), which messages/threads matter (U49), polling interval and approval of scheduling (U51).
4. A database folder outside the repo on an encrypted disk with restricted access; `check-security` must report ok.
5. Environment: connector variables + `STEP11_INBOX_DB`, `STEP11_INBOX_DISK_ENCRYPTED=yes`, the approvals printed by `approval`/`schedule-approval`.
6. A supervised first `sync --live` on a test channel, then a short supervised `schedule --live` window (e.g. `--max-runs 3`), then real channels.
