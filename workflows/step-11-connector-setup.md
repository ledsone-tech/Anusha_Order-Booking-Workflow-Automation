# Step 11: read-only Teams and Discord connectors (administrator setup)

**Status: built, tested with fake transports only, NOT enabled, NEVER run against Microsoft or Discord (UNTESTED-LIVE).** Nothing below has been done. The code (`workflows/step11_connectors.py`) refuses to read anything until every gate in section 4 is satisfied. It never sends, replies, reacts, edits, deletes or pins, and the code cannot: every request passes `check_request`, which allows only `GET` on the two list-messages endpoints and one token `POST`.

## 1. What access is needed (and what is missing)
| Item | Teams | Discord | Have it? |
|---|---|---|---|
| Tenant / server owner decision on the access model | See 2.1 (A or B) | n/a | No (U45) |
| App registration | Entra app (client id + tenant id) | Discord application + bot | No |
| Credential | Client secret (Secret value) | Bot token | No (person-only, never given to Claude, never in files) |
| Permission | One Graph **application** permission (2.1) | View Channel + Read Message History, plus the **Message Content** intent | No |
| Where it is installed | The team (RSC option) | The server, limited to 4 channels | No |
| IDs | Team id (GUID) + 4 channel ids (`19:...@thread.tacv2`) | 4 channel ids (snowflakes) | No (U42) |
| Approval string | Printed by `approval`, set by the owner | same | Not set |
| Queue file | A local path outside the repo | same | Not chosen |

The four logical channels are `msg`, `post`, `packlist` (Packlist label issue) and `germany` (Germany not sending). They are mapped to the intake groups by `GROUP_MAP`.

## 2. Microsoft Teams (administrator: Entra ID / Teams admin)
### 2.1 Choose the permission (U45). Microsoft's Graph "List channel messages" reference lists, for application (app-only) calls:
- **Option A (recommended): `ChannelMessage.Read.Group`** with resource-specific consent (RSC). It reads only teams where the app is installed, and it does **not** cover private channels. It needs a Teams app package (manifest with the RSC permission) installed into the team by a team owner.
- **Option B: `ChannelMessage.Read.All`**. Tenant-wide read of all channel messages: it cannot be limited to specific channels (the code filters to the four channels, but the credential can read everything). App-only use is a Microsoft *protected API*: it also needs Microsoft's approval request. Use only if A cannot work (for example the channels are private), and record the risk.
- Check Microsoft's current pages before relying on this (rules change): "List channel messages" and "Protected APIs in Microsoft Teams" on learn.microsoft.com.

### 2.2 Steps
1. Entra admin center, App registrations, New registration: single tenant, no redirect URI. Note the **Application (client) ID** and **Directory (tenant) ID**.
2. Certificates & secrets, New client secret, shortest practical expiry. Copy the **Value** once. Give it to the person who runs the poll (never email or chat it, never put it in the repo).
3. API permissions: add exactly ONE Microsoft Graph **Application** permission from 2.1 and grant admin consent. Add nothing else. Never add any `*.Send`, `*.ReadWrite*`, `Chat.*`, `Teamwork.*` or `Group.ReadWrite.*` permission.
4. Option A only: build the Teams app package with the RSC permission and have a team owner install it into the team.
5. Team id: the `groupId` in the team's link ("Get link to team"). Channel ids: "Get link to channel", take the `19:...@thread.tacv2` part from the URL and URL-decode it.

## 3. Discord (administrator: server owner or admin)
1. Developer Portal, New Application, Bot. Turn **Public Bot** off. **Reset Token** and copy it once; give it to the person who runs the poll (same rules as above).
2. Bot, Privileged Gateway Intents: enable **MESSAGE CONTENT INTENT**. Without it Discord returns empty message text (the connector warns "is the Message Content intent enabled?"). Small bots (under 100 servers) need no verification. Per Discord's documentation the list-messages endpoint needs View Channel, and Read Message History decides whether messages are returned.
3. Invite the bot with scope `bot` only and permissions integer **66560** = View Channels (1024) + Read Message History (65536):
   `https://discord.com/oauth2/authorize?client_id=<APPLICATION_ID>&scope=bot&permissions=66560`
   Do not grant Send Messages, Add Reactions, Manage Messages, Manage Webhooks or Administrator.
4. In the server, give the bot role access to the four channels only (deny View Channel elsewhere through channel overrides).
5. Channel ids: User Settings, Advanced, Developer Mode, then right-click each channel, Copy Channel ID.

## 4. Gates before anything is read (all required)
1. A person sets these **environment variables** in their own shell (PowerShell: `$env:NAME = "value"`). No file holds them, and the connector opens no file.

   | Variable | Value |
   |---|---|
   | `STEP11_TEAMS_TENANT_ID`, `STEP11_TEAMS_CLIENT_ID`, `STEP11_TEAMS_TEAM_ID` | GUIDs |
   | `STEP11_TEAMS_CLIENT_SECRET` | the secret Value (person only) |
   | `STEP11_TEAMS_CHANNELS` | `msg=<id>,post=<id>,packlist=<id>,germany=<id>` |
   | `STEP11_DISCORD_BOT_TOKEN` | the bot token (person only) |
   | `STEP11_DISCORD_CHANNELS` | `msg=<id>,post=<id>,packlist=<id>,germany=<id>` |
   | `STEP11_QUEUE_FILE` | a local path OUTSIDE the repo (it holds ids, refs, fingerprints, never text) |
   | `STEP11_FEEDS_APPROVAL` | the exact string printed by `approval` |

   A platform is used only if all of its variables are present; a missing or malformed one stops with its NAME (never a value).
2. `python step11_connectors.py check-config` (masked summary, no network).
3. `python step11_connectors.py approval` prints `APPROVED-STEP11-READONLY-FEEDS:<12 hex>`. It is bound to the platform, tenant, team and channel ids (not secrets). The owner sets it as `STEP11_FEEDS_APPROVAL`. Any change of channel list invalidates it; rotating a secret does not.
4. `python step11_connectors.py poll --live` performs ONE read of every configured channel (Teams: 50 newest per channel; Discord: 100 newest) into the review queue. No loop, no schedule: scheduling needs its own approval (CLAUDE.md 1.3). Poll often enough that a channel never gets a full page between polls (a full page produces a warning).
5. First run against a TEST channel with fabricated messages, then the real channels.

## 5. Safety properties (tested)
- Only `GET` on `graph.microsoft.com/v1.0/teams/<guid>/channels/<19:...@thread...>/messages` and `discord.com/api/v10/channels/<snowflake>/messages`, plus `POST` to `login.microsoftonline.com/<tenant guid>/oauth2/v2.0/token`. Everything else (sending, replies, reactions, edits, deletes, pins, webhooks, other hosts, `http`, look-alike hosts) is refused before the network is touched.
- No retry (401/403/429/5xx stop the feed, and the other platform still runs), no redirects, 15 s timeout, 2 MB response cap.
- Secrets are wrapped, never in repr, errors, CLI output or the queue; message text is never stored or echoed; everything lands in the existing `ReviewQueue` with duplicate merging across Teams and Discord, and nothing is executed.
- Not covered: how a token expires or is rotated, Graph throttling behaviour, attachments, threads/replies on Teams (only top-level channel messages are listed), and real message shapes. These need the first supervised run.

## 6. Message inbox additions (see `step-11-message-inbox.md`)
- Extra variables: `STEP11_INBOX_DB` (a database file OUTSIDE the repo, on an encrypted disk) and `STEP11_INBOX_APPROVAL` (printed by `python step11_inbox.py approval`; bound to the same platforms and channels).
- Teams: the inbox also reads thread replies (`GET .../messages/<id>/replies`), which the same read permission covers. Discord: the same bot and permissions (66560).
- `python step11_inbox.py sync --live` needs both `STEP11_FEEDS_APPROVAL` and `STEP11_INBOX_APPROVAL`. First run on a test channel.

## 7. Threads, forums, scheduling and storage additions (see `step-11-message-inbox.md`)
- **Discord threads and forum posts:** set `STEP11_DISCORD_GUILD_ID` (the server id; Developer Mode, right-click the server, Copy Server ID) and, if some configured channels are forums, `STEP11_DISCORD_FORUMS=post` (logical names). The same bot and permissions (66560) are enough for public threads; the bot never joins a thread. Private archived threads need Manage Threads and are not read. Both settings change the approval string (re-run `approval`).
- **Teams replies:** covered by the same read permission; no change.
- **Storage gate:** `STEP11_INBOX_DISK_ENCRYPTED=yes` is required, set by a person who has confirmed the database folder is on an encrypted disk with restricted access. Run `python step11_inbox.py check-security` first; it must report `ok: true`.
- **Scheduling (disabled):** `python step11_inbox.py schedule-approval 300` prints the approval for a 300 second interval; the owner sets it as `STEP11_SCHEDULE_APPROVAL`; then `python step11_inbox.py schedule --live --interval 300 --max-runs 3` runs a supervised window in the foreground. Create a file named `<database>.stop` to end it. Nothing is installed as a service or a timed task.

