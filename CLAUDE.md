# T162 — Order Booking Workflow Automation: Safety Policy

Target: a shared LIVE Order Management System (OMS). We have login access only, no source code.
Mistakes can create, alter or ship real orders and cost real money.

## 1. Hard prohibitions (explicit approval needed every time, per action)
Approval covers one named action and does not carry over to later actions.
1. No live system changes: do not create, edit, submit, cancel, delete, hold, ship or label anything on the live site.
2. No browser actions: do not use Claude in Chrome, the built-in browser or computer-use to open, navigate, click, type or read the live site.
3. No deployment: do not deploy, schedule, publish or run any automation against the live system.
4. No Git push: do not push, force-push, open PRs or change remotes. Commit only when asked.
5. No external sending: do not upload site content, screenshots or data to external services, docs, artifacts or APIs.

## 2. Mock data only
1. All initial development and testing use fabricated mock data and a local mock (static HTML or localhost stub).
2. Mock data has no real customers or order IDs. Mark it clearly: `MOCK-` prefixes, `example.test` domains.
3. Tests never reach the live URL. The live base URL is an explicit opt-in setting, off by default.
4. Moving from mock to live needs an approved test plan (section 5).

## 3. Credentials and data
1. Never write credentials, cookies, tokens or sessions to files, logs, commits or output. Passwords are entered by a person only.
2. Use environment variables or a git-ignored `.env`.
3. Real data (screenshots, exports, GLS/Emptyall CSVs, zips, HTML dumps) is sensitive. Keep it out of the repo; redact before using as a fixture.
4. Do not read credential files (e.g. in Downloads). Do not use other connected systems (databases, MCP servers) for this project unless asked.

## 4. Operating rules
1. Read-only first. If live access is ever approved, start with read-only observation of one named page.
2. Dry-run by default: every script has a `--dry-run` mode, on by default, that sends nothing.
3. Single-threaded, with delays and a small cap on actions per run. No bulk or looped live actions.
4. Stop on any unexpected page, error or login prompt. Never retry a submit blindly. Avoid duplicate orders and labels.
5. Safety gate before any data-changing action: read, compare, screenshot, approve, press once, confirm.
6. If a step is blocked or a permission is denied, stop and ask. No workarounds.
7. Confirm automation is allowed by the site owner and shared-system policy.
8. Edit only files inside this project directory.

## 5. Approval gate for going live
Before any live step, present: the exact action and URL; the data involved (mock or real); expected side effects and how to undo them; the passing mock test. Proceed only on an explicit "approved" for that step.

## 6. Reporting
State what was done, skipped and failed, with real output. Never claim live verification when only mock data was tested.

## 7. Step labels
Every booking step is labelled Automate, Assist or Manual (see `workflows/step-map.md`). "Automate" still means act only after the approval gate. Steps that cost money (label printing) or cannot be undone (rule run, Shipped update) are never auto-approved.

## Scope (confirmed)
All 59 booking steps are in scope: UK, DE, Avasam, Faire, GLS and Dropbox. Scope does not change any safety rule above. Logins and uploads to external services remain person-only.

## 8. Open questions
Unclear rules are recorded in `documentation/unclear-rules.md`. Do not automate a step with an open question until it is settled.

## Folder layout
evidence/, documentation/, handover/, closure/, validation/, workflows/, sql/, capability/, prompts/, data-maps/, query-packs/, duplicate-risk-reports/ — each has a README.md.
