<p align="center">
  <img src="./logo.svg" width="128" height="128" alt="Google CLI Logo"/>
</p>

<h3 align="center">A Google CLI built for AI agents</h3>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.12+-blue.svg"/>
  <img alt="License" src="https://img.shields.io/badge/License-MIT-green.svg"/>
</p>

---

A single command that gives AI agents (or humans) full access to **Gmail**,
**Google Calendar**, and **Google Drive** through a predictable, JSON-first CLI.

One secret in. Fresh tokens out. No SDKs, no long-lived service accounts,
no browser automation at runtime.

## Features

- **Agent-native contract** — JSON on `stdout`, structured errors on `stderr`,
  deterministic exit codes. Designed to be parsed by LLM tool-calling loops.
- **Single credential** — one `token.json` (OAuth refresh token) covers all three services.
- **Transparent auto-refresh** — expired access tokens are silently renewed; the agent never sees a 401.
- **No long-lived secrets** — uses standard OAuth 2.0 refresh tokens, not service-account keys.
- **Zero runtime dependencies beyond `google-api-python-client`** — no Playwright, no headless browser.

## How it works

```
google-cli oauth login  ──(run once, in a browser)──▶  token.json
                                                            │
                              (its content becomes the agent's secret)
                                                            ▼
        GOOGLE_TOKENS  ──▶  google-cli <service> <command>   (auto-refreshes)
```

---

## Install

On macOS or Linux, install `google-cli` from the `main` branch without cloning
the repository.

```sh
curl -fsSL https://raw.githubusercontent.com/dariopalladino/google-cli/main/scripts/install.sh | sh
```

The installer uses `uv` to manage an isolated Python environment and downloads
`uv` temporarily if needed. The command is installed in `~/.local/bin` by
default. If that directory is missing from your `PATH`, add
`export PATH="$HOME/.local/bin:$PATH"` to your shell profile.

Use `--install-dir` to put the command in a different writable directory on your `PATH`.

```sh
curl -fsSL https://raw.githubusercontent.com/dariopalladino/google-cli/main/scripts/install.sh | sh -s -- --install-dir /usr/local/bin
```

From a checkout, `./scripts/install.sh` accepts the same options. Run
`google-cli --help` from any directory to verify the installation. Rerun the
same install command to update.

## Install the agent skill

The portable [Google CLI skill](skills/google-cli/SKILL.md) teaches agents how
to choose commands, use OAuth credentials, and interpret results. From the
repository root, install it for your agent.

### Claude Code

```sh
mkdir -p "$HOME/.claude/skills/google-cli"
cp skills/google-cli/SKILL.md "$HOME/.claude/skills/google-cli/SKILL.md"
```

Invoke it with `/google-cli`. To upload it to Claude on the web, run
`(cd skills && zip ../google-cli-skill.zip google-cli/SKILL.md)` and upload the
ZIP under **Customize → Skills**. [Claude skills guide](https://support.claude.com/en/articles/12512180-use-skills-in-claude)

### Codex

```sh
mkdir -p "$HOME/.agents/skills/google-cli"
cp skills/google-cli/SKILL.md "$HOME/.agents/skills/google-cli/SKILL.md"
```

Mention `$google-cli` in your prompt or select it from `/skills`.
[Codex skills guide](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills)

### Other AI agents

Load `skills/google-cli/SKILL.md` as an Agent Skill, or give the file to your
agent as instructions. To run commands, the agent's environment needs
`google-cli` on `PATH`, network access to Google, and the credentials described
below. The skill can also provide commands for you to run locally.

## 1. One-time setup (human, in a browser)

You need an OAuth **client secret** file from the [Google Cloud Console](https://console.cloud.google.com/apis/credentials)
(Desktop app type, `http://localhost` redirect). Then run:

```bash
google-cli oauth login path/to/client_secret_XXXX.apps.googleusercontent.com.json
```

A browser opens; log in and consent. This grants **Gmail + Calendar + Drive**
in one go (see `SCOPES` in `auth.py`). It writes `token.json` next to the
client-secret file (or wherever you point it with `--token-out`):

> **Alternative:** the standalone script `src/authenticate.py <client_secret.json>`
> does the same thing. `google-cli oauth login` is the built-in equivalent.

The resulting file:

```json
{
  "token": "...",
  "refresh_token": "1//0gXyz...",
  "token_uri": "https://oauth2.googleapis.com/token",
  "client_id": "...",
  "client_secret": "...",
  "expiry": "2026-12-01T23:32:00Z"
}
```

> The **access token** (`token`) expires in ~1 hour. The **refresh token**
> does not expire as long as it is used regularly — which google-cli keeps doing.

---

## 2. Giving the secret to an agent

The **content** of `token.json` is the single secret. An agent supplies it one
of two ways:

| Method | How | Notes |
|---|---|---|
| `GOOGLE_TOKENS` (recommended) | env var = the JSON string of `token.json` | Agent owns the value; nothing is written to disk. |
| `GOOGLE_TOKENS_FILE` | env var = a **path** to a file containing that JSON | google-cli writes the refreshed token back to this path, keeping it current. |

```bash
# Option A — inline (agent holds the secret)
export GOOGLE_TOKENS="$(cat token.json)"

# Option B — file (google-cli keeps it fresh on disk)
export GOOGLE_TOKENS_FILE="$HOME/.secrets/google/token.json"

google-cli gmail list          # works; access token auto-refreshes when expired
```

---

## 3. Token commands

| Command | What it does |
|---|---|
| `google-cli oauth login <client_secret.json>` | One-time browser sign-in → writes `token.json` (the refresh token). Run manually. `--token-out <path>` to choose where it lands; or set `GOOGLE_CLIENT_SECRET` and omit the argument. |
| `google-cli token status` | Show whether the current access token is valid or expired. **No** refresh, no network. |
| `google-cli token refresh` | Ensure a valid access token (refreshes from the refresh token if expired) and print the new expiry. |

```bash
$ google-cli token status
{ "source": "GOOGLE_TOKENS", "has_refresh_token": true,
  "expiry": "2026-12-01T23:32:00Z", "expired": false, "valid": true }
```

---

## 4. Gmail

| Command | Purpose |
|---|---|
| `gmail list` | List messages (newest first). `--query`, `--max-results`, `--page-token` |
| `gmail get <id>` | Message metadata + headers (no body) |
| `gmail read <id>` | Decoded body text (handles multipart + attachments noted) |
| `gmail search <query>` | Search by Gmail query; returns id + subject + from |
| `gmail send` | Send a new email. `--to` (repeatable), `--cc`, `--subject`, `--body` |
| `gmail reply <id>` | Reply within the same thread. `--body` |
| `gmail modify <id>` | Add/remove labels (mark read, archive). `--add-labels`, `--remove-labels` |
| `gmail trash <id>` | Move to Trash (recoverable) |
| `gmail delete <id>` | Permanently delete |
| `gmail labels` | List all account labels |

```bash
google-cli gmail list --query "is:unread" --max-results 5
google-cli gmail read <MESSAGE_ID>
google-cli gmail search "from:boss@x.com newer_than:1d"
google-cli gmail send --to a@b.com --subject "Hi" --body "Hello there"
google-cli gmail reply <MESSAGE_ID> --body "Thanks, on it."
# Mark read: remove the UNREAD label. Archive: add ARCHIVE, remove INBOX.
google-cli gmail modify <MESSAGE_ID> --remove-labels "UNREAD"
```

Common label IDs: `INBOX`, `SENT`, `DRAFT`, `SPAM`, `TRASH`, `UNREAD`,
`ARCHIVE`, `IMPORTANT`.

---

## 5. Calendar

| Command | Purpose |
|---|---|
| `calendar calendars list` | List calendars on the account |
| `calendar calendars get <id>` | Calendar metadata |
| `calendar events list` | List events. `--calendar-id`, `--time-min`, `--time-max`, `--max-results` |
| `calendar events get <id>` | Full event details |
| `calendar events create` | Create an event. `--summary`, `--start`, `--end`, `--description`, `--location`, `--attendees` |
| `calendar events update <id>` | Update fields (only those provided). Same flags as create minus required ones |
| `calendar events delete <id>` | Delete an event |
| `calendar freebusy` | Free/busy for a window. `--time-min`, `--time-max`, `--calendar-id` (repeatable) |

Times are **ISO 8601** with a timezone, e.g. `2026-12-01T09:00:00Z`.

```bash
google-cli calendar events list --time-min 2026-12-01T00:00:00Z --time-max 2026-12-08T00:00:00Z
google-cli calendar events create --summary "1:1" \
    --start 2026-12-03T15:00:00Z --end 2026-12-03T15:30:00Z \
    --attendees "a@b.com"
google-cli calendar freebusy --time-min 2026-12-03T09:00:00Z --time-max 2026-12-03T17:00:00Z
```

---

## 6. Drive

| Command | Purpose |
|---|---|
| `drive files list` | List files. `--folder-id`, `--query`, `--max-results` |
| `drive files get <id>` | File metadata |
| `drive files create` | Create a file. `--name`, `--folder-id`, `--content` (text), `--mimeType` |
| `drive files update <id>` | Rename and/or move. `--name`, `--folder-id` |
| `drive files delete <id>` | Permanently delete |
| `drive folders create` | Create a folder. `--name`, `--parent-id` |
| `drive folders list` | List folders. `--parent-id` |
| `drive download <id>` | Download to a new file in the working directory. `--out` (default: Drive filename) |

```bash
google-cli drive files list --query "name contains 'report'"
google-cli drive folders create --name "Q4" 
google-cli drive files create --name "notes.txt" --content "hello" --folder-id <FOLDER_ID>
google-cli drive download <FILE_ID> --out ./report.pdf
```

Downloads must stay inside the current working directory. `--out` can specify
a filename or a path into an existing subdirectory, including an absolute path
inside the working directory. Paths containing `..`, symbolic links, and
existing destination files are refused. If the Drive filename contains path
separators, supply a safe local filename with `--out`. To save elsewhere, run
the command from the intended download directory.

---

## 7. Output & errors (for agents)

- **Success** → pretty JSON on `stdout`, exit code `0`.
- **Error** → a single line `error: <message>` on `stderr`, exit code `1`.
  - Missing credentials → `error: No credentials found. Set GOOGLE_TOKENS ...`
  - Expired + refresh failed → `error: Failed to refresh access token: <reason>`
  - API error (e.g. permission) → `error: Gmail API error 403: <reason>`

Parse `stdout` as JSON on success; treat a non-zero exit + the `stderr` line as
the failure reason.

---

## Development

```bash
uv pip install -e .            # editable install (adds the `google-cli` command)
python -m google_cli.cli --help   # run without relying on the installed entry point
```

Layout:

```
src/
  authenticate.py        # standalone one-time browser OAuth → token.json (human-run)
  google_cli/
    cli.py               # entry point + `oauth login` / `token` commands
    auth.py              # credential loading, auto-refresh, and the login flow
    gmail.py             # Gmail commands
    calendar.py          # Calendar commands
    drive.py             # Drive commands
    output.py            # JSON emit / error helpers
```
