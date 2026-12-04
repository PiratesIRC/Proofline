# Configuration

Everything in the Settings window is stored in one JSON file. You normally change settings in
the app; this page is for administrators, scripted deployment and troubleshooting.

## Files and registry

| What | Where |
|---|---|
| Settings | `%LOCALAPPDATA%\Proofline\config.json` (portable copy: `data\config.json` next to `Proofline.exe`; every path in this table moves there too) |
| Logs | `%LOCALAPPDATA%\Proofline\logs\app.log` (rotates at 2 MB, 3 backups) |
| Single-instance lock | `%LOCALAPPDATA%\Proofline\app.lock` |
| Update check result | `%LOCALAPPDATA%\Proofline\version_check.json` |
| Settings before a failed load | `%LOCALAPPDATA%\Proofline\config.json.bak` (written only when `config.json` could not be loaded as it was) |
| Usage count ledger | `%LOCALAPPDATA%\Proofline\usage_counts.jsonl` (one line per applied correction) |
| AI rephrase count ledger | `%LOCALAPPDATA%\Proofline\usage_ai_rephrases.jsonl` (one line per applied AI change) |
| Usage client state | `%LOCALAPPDATA%\Proofline\usage\proofline\` and `usage\proofline-ai\` (random install id, report timing) |
| AI spending ledger | `%LOCALAPPDATA%\Proofline\ai_usage.jsonl` (token counts and cost per AI request, never the text) |
| Notification icon | `%LOCALAPPDATA%\Proofline\app-icon.png` |
| Start with Windows | `HKCU\Software\Microsoft\Windows\CurrentVersion\Run`, value `Proofline` |
| Notification name and icon | `HKCU\Software\Classes\AppUserModelId\PiratesIRC.Proofline` |

No administrator rights are needed; nothing is written under `HKEY_LOCAL_MACHINE`.

`config.json` is written atomically (temp file flushed to disk, then rename). If it is missing
or unreadable, the app starts with defaults and logs a warning. If one setting has an invalid
value, only that setting takes its default; the others are kept, and a warning names the setting.
In both cases the file as it was is first copied to `config.json.bak` beside it, because the next
settings change overwrites `config.json`. Unknown keys are ignored. Keys that are
absent take their defaults, so a file containing only `server_url` is valid.

## Settings reference

| Key | Type | Default | Settings location | Notes |
|---|---|---|---|---|
| `server_url` | string | `http://127.0.0.1:8010/v2/check` | General › LanguageTool server | `http://` or `https://`; a bare host or `/v2` gets `/v2/check` appended. Credentials (`user:pass@`) are redacted in logs and are not written to this file: they are kept in Windows Credential Manager under `Proofline/server-login/<host>` and put back for that host at start (the file keeps them only if Credential Manager cannot be written). A `/`, `?` or `#` in the user name or password must be written as `%2F`, `%3F` or `%23`; an address with one unencoded is refused. A server that answers with a redirect is reported as an error. |
| `server_timeout_s` | int | `10` | General › Wait for the server to answer for | 2 to 120 seconds. A check that gets no answer in this time counts as failed. |
| `server_failures_before_alert` | int | `1` | General › Show the server as unreachable after | 1 to 10. Failed checks in a row before the tray icon turns red and the "can't reach the server" notification appears. Below this count, Proofline probes the server again after 5 seconds; one successful check resets the count. |
| `language` | string | `auto` | General › Language; quick settings | A LanguageTool code such as `en-US`, `en-GB`, `es`, `de-DE`. |
| `english_variant` | string | `en-US` | General › English spelling when auto-detecting | One of `en-US`, `en-GB`, `en-CA`, `en-AU`, `en-NZ`, `en-ZA`. Sent to the server as `preferredVariants` only while `language` is `auto`; a fixed language ignores it. |
| `enabled` | bool | `true` | Tray › Checking enabled; quick settings | Pausing for 1 hour sets this to `false` and back. |
| `start_with_windows` | bool | `false` | General | Kept in sync with the Run registry value. |
| `debounce_ms` | int | `1000` | Checking › Check after I stop typing for | 200 to 10000. |
| `min_words` | int | `2` | Checking › Only check text with at least | 1 to 10. `Ctrl+Alt+L` ignores it. |
| `picky` | bool | `false` | Checking › Picky mode | Sends `level=picky`. |
| `flag_hidden_characters` | bool | `true` | Checking › Flag hidden characters | Flags a zero-width space, soft hyphen, direction mark, Mongolian vowel separator (U+180E) or invisible math operator (U+2061 to U+2064) inside a word, text-direction controls (U+202A to U+202E, U+2066 to U+2069) anywhere, and unusual spaces (thin, em, narrow no-break, ideographic and similar). Checked by Proofline itself, not the server. Never flagged, because web editors insert them as placeholders or browsers add them: U+FEFF, U+2060, U+00A0, U+200C, U+200D. |
| `skip_quoted_replies` | bool | `true` | Checking › Skip quoted email text | In a reply or forward, the earlier messages are not checked and, when they run to the end of the text, not sent to the server. They start at a `From:` line followed within four non-empty lines by `Sent:` or `Date:` (also the German, French, Spanish, Dutch, Italian and Portuguese words), at a line such as `-----Original Message-----` or `---------- Forwarded message ---------`, or at an `On ... wrote:` line with text typed above it. With nothing typed above an `On ... wrote:` line, only that line and the lines starting with `>` are left out. Find more issues, Rewrite for clarity and Change tone likewise send the AI provider only the text before earlier messages that run to the end. |
| `personal_dictionary` | list of strings | `[]` | Checking › Personal dictionary; popup › Add to dictionary | Spelling matches only; case-insensitive. |
| `disabled_rules` | list of strings | `[]` | Checking › Turned-off rules; popup › Turn off this rule | LanguageTool rule IDs, sent as `disabledRules`. |
| `ignored_matches` | list of strings | `[]` | Checking › Ignored issues; popup and card › Ignore | `RULE_ID\|flagged text`: an issue of that rule on exactly that text (case-sensitive) stays hidden. Flagged text over 100 characters is ignored for the session only and never saved. The entries hold the words you typed that were flagged, so treat this list like the personal dictionary. |
| `disabled_categories` | list of strings | `[]` | Checking › Turned-off categories | Category IDs (upper-cased), sent as `disabledCategories`. |
| `disabled_apps` | list of strings | see below | Apps & fields › Don't check in › Apps | Process names, exact match, case-insensitive. |
| `disabled_windows` | list of strings | see below | Apps & fields › Window titles containing | Matches if the window title *contains* the text, case-insensitive. |
| `always_check_apps` | list of strings | `[]` | Apps & fields › Always check › Apps | Overrides the two lists above. |
| `custom_fields` | list of strings | `[]` | Apps & fields › Custom text fields; Add a text field… | `app.exe\|ControlType\|ClassName`; `*` as the class matches any class. Checked even when the control doesn't look like a text box, and overrides exclusions and field filters (never password fields). |
| `theme` | string | `auto` | Appearance › Theme | `auto` (follow Windows), `light`, `dark`. |
| `tray_color` | string | `#2e7d32` | Appearance › Accent and tray icon colour | `#rrggbb`; also the accent colour of Settings and quick settings. |
| `show_underlines` | bool | `true` | Appearance › Underline issues in the text | Draws a wavy line under each flagged word in a click-through window over the field. Needs an app that reports word positions through UI Automation (TextPattern); classic Win32 edit boxes keep only the badge. At most 50 issues per field are underlined. |
| `badge_always_visible` | bool | `true` | Appearance › Show the badge in every text field | When `false`, the badge appears only when there are issues. Either way, the grey checking badge appears only after you type in the field and once it holds `min_words` words; a field you just clicked into shows nothing until its result arrives. A badge you dragged to a new spot (`badge_positions`) goes there whenever it is shown; with this off, a clean field shows no badge, so only Appearance › Badge positions › Reset all can clear that field's spot. |
| `badge_positions` | list | `[]` | Drag the badge; Appearance › Badge positions › Reset all | Where you dragged the badge, one entry per text box: a hash identifying the box (program, control type, class, AutomationId, and in browsers the page title without the browser name and unread counters), the nearest corner of the box and the offset from it in logical pixels, so the spot follows the box when the window is resized or the resolution or scaling changes. Titles are never stored, only a keyed hash (HMAC-SHA256) whose key is a random secret in Windows Credential Manager under `Proofline/badge-position-key`; without it a guessed title cannot be checked against the entries. Deleting that credential makes every saved spot unfindable. The spot may be on another monitor than the box; it is kept fully on the screen it lands on. At most 200 entries; the oldest saved is dropped first. Malformed entries are ignored. |
| `hotkey_toggle` | string | `ctrl+alt+p` | Shortcuts | `""` turns the shortcut off. Modifiers: `ctrl`, `alt`, `shift`, `win`; keys: letters, digits, `f1` to `f24`, `space`, `enter`, `tab`, `esc`, … |
| `hotkey_check_now` | string | `ctrl+alt+l` | Shortcuts | Must differ from the other shortcuts. |
| `hotkey_fix_first` | string | `ctrl+alt+j` | Shortcuts | Applies the first suggestion for the focused text box. `""` turns it off. |
| `hotkey_ai_rephrase` | string | `""` | Shortcuts | Rephrases the sentence at the caret with the selected AI provider. Works only while AI is on and that provider's key is saved (Ollama and Other need none). `""` (the default) turns it off. |
| `ai_enabled` | bool | `false` | AI › Use AI suggestions | Nothing is sent to any AI provider while this is `false`, or while the selected provider needs a key and none is saved. Each provider's key is kept in Windows Credential Manager (`Proofline/<provider>-api-key`, for example `Proofline/anthropic-api-key` for Claude), never in this file. |
| `ai_provider` | string | `anthropic` | AI › Provider | The one provider that receives AI requests: `anthropic` (Claude), `openai`, `gemini`, `grok`, `mistral`, `deepseek`, `groq`, `openrouter`, `ollama` or `other`. An unknown value loads as `anthropic`, with a warning in the log. Each provider keeps its own key, model and address, so switching back loses nothing. |
| `ai_model` | string | `claude-haiku-5-5` | AI › Model (Claude) | Claude's model only: `claude-haiku-5-5`, `claude-sonnet-5-5` or `claude-opus-5-5` from the settings page. A value loaded from the file must be a model name of 1 to 200 letters, digits, `.`, `-`, `_`, `:` or `/`; it is not checked against the list, and a bad value loads as the default. Other providers' models are in `ai_models`. |
| `ai_models` | list of strings | `[]` | AI › Model | One `provider=model` entry per non-Claude provider that has a chosen model, for example `["groq=openai/gpt-oss-120b", "ollama=llama3.2"]`. A provider with no entry uses its cheapest built-in model (Ollama and Other have none; their models come from the server's list). Typed names are allowed. Entries for `anthropic`, unknown providers, repeated providers or bad names are dropped on load. |
| `ai_ollama_url` | string | `http://localhost:11434` | AI › Server address (Ollama) | The Ollama server: `http://` or `https://`, a host, an optional port and path, with no user name or password, query or fragment. A trailing slash is removed. A bad value loads as the default. |
| `ai_other_url` | string | `""` | AI › Server address (Other server) | The address of an OpenAI-compatible server (LM Studio, llama.cpp, Jan, Together AI and similar), in the same format as `ai_ollama_url`. `""` when none is set. Changing it on the settings page deletes the key saved for the old address. A bad value loads as `""`. |
| `ai_other_key_address` | string | `""` | (set by the settings page; not shown) | The address the Other server's saved key was saved for. Saving that key stores the current `ai_other_url` here, and the key is sent only while `ai_other_url` equals it, so a key is never sent to another address, even after a restart. Empty when no key is bound. If the old key could not be deleted when the address changed, this is cleared and the key waits for a new Save. Same format as `ai_other_url`; a bad value loads as `""`. Redacted in logs like the other addresses. |
| `ai_monthly_cap_cents` | int | `100` | AI › Monthly spending limit | 10 to 10000 (US cents, $0.10 to $100). A request is refused when this calendar month's recorded cost plus the request's worst-case cost would pass it. Usage is recorded in `ai_usage.jsonl` beside this file (token counts and cost, never the text). |
| `debug_mode` | bool | `false` | Advanced › Debug mode | Adds short text samples to the log. |
| `check_for_updates` | bool | `true` | Advanced › Check for updates | Asks GitHub whether a newer release exists (see below). Sends no text. |
| `share_usage_counts` | bool | `true` | Advanced › Share anonymous usage counts | Sends the Corrections Applied and AI Rephrases totals, each with its own random id, to plugin-stats.dpas.workers.dev for the README badges. Turning it off asks the server to delete this install's figures. See README › Anonymous usage counts. |
| `paused_until` | string | `""` | Quick settings › Pause for 1 hour | Local time the pause ends, e.g. `2026-10-23T14:00:00`. Restored at startup; checking turns back on once it has passed. `""` when not paused. |
| `rule_labels` | list of strings | `[]` | (none) | `RULE_ID=Name` for rules turned off from the popup, so Settings can show their names. |
| `welcome_shown` | bool | `false` | (none) | Set when the first-run welcome window is finished or closed. Only fresh installs (no settings file) see it. |
| `defaults_version` | int | `3` | (none) | Which recommended exclusions this file already received. A file without it is treated as `1`. Each load adds, once, the apps recommended after its version: `explorer.exe` (version 2) and `LastPass for Desktop.exe` (version 3). |
| `shown_hints` | list of strings | `[]` | (none) | Setup tips already shown (`google-docs`, `java-access-bridge`, `firefox-update`) and releases already announced (`update-<version>`). Remove an entry to see that tip or announcement again. |

### Default exclusions

`disabled_apps`: `KeePass.exe`, `KeePassXC.exe`, `1Password.exe`, `Bitwarden.exe`,
`LastPass for Desktop.exe` (added in 0.4.3), `WindowsTerminal.exe`, `cmd.exe`, `powershell.exe`, `pwsh.exe`, `conhost.exe`, `putty.exe`,
`mstsc.exe`, `vmconnect.exe`, `RDCMan.exe`, `Code.exe`, `devenv.exe`, `Ssms.exe`, `EXCEL.EXE`,
`explorer.exe` (File Explorer, added in 0.4.1).

`disabled_windows`: `Password`, `Sign in`, `Log in`, `Login`, `Windows Security`,
`Command Prompt`, `PowerShell`, `Remote Desktop`.

These apply to new installs and to config files that never saved these lists. **Add recommended
exclusions** (Apps & fields › Apps) adds any that are missing without touching your own entries.
A settings file from 0.4.0 or earlier gets `explorer.exe` added once on load, and one from 0.4.2 or
earlier gets `LastPass for Desktop.exe` (see `defaults_version`), unless the app is already listed or
in `always_check_apps`; if you remove one afterwards, it stays removed.

### Built-in field filters (not configurable)

Independently of the lists above, the app never checks password fields, read-only fields,
dropdowns (combo boxes, including ones you can type into, such as the Outlook reminder snooze
box), browser address bars, search boxes (the word *search* in the field's label, help text or
type, or a *Search* part in its automation ID or class), numeric/spinner fields, fields whose text
has digits and no letters (IP addresses, amounts, dates, phone numbers), fields whose text is only
a date, a time or both, at most 40 characters, where every word is an English day or month name,
AM or PM, or one of *at*, *to*, *UTC*, *GMT* (`Mon 11/23/2026`, `8:00 AM`), user name and email
fields (*user name*, *user ID*, *login ID* or *email* in the label, help text, automation ID or
class; *email body*, *email message* and similar are still checked), or fields whose label,
placeholder or automation ID mentions one-time, verification or entry codes (*Enter code*,
*Secure code*), card numbers, CVV, SSN, PIN, routing or account numbers, IBAN, API/secret keys or
tokens. In an automation ID or class, a capital letter after a lower-case one starts a word, so
`txtPassword`, `myApiKey` and `txtUserName` are skipped too. For a document, such as an Outlook message body, the label rules ignore its name,
which is the message subject, and still use its help text, automation ID and class: a reply to
an email titled "Password changes" is still checked. A
`custom_fields` entry overrides these filters except for passwords.

### Example

```json
{
  "server_url": "https://languagetool.example.org/v2/check",
  "language": "en-US",
  "start_with_windows": true,
  "personal_dictionary": ["Dispatcharr", "Laserfiche"],
  "disabled_categories": ["TYPOGRAPHY"],
  "always_check_apps": ["erp.exe"]
}
```

## Environment variables

| Variable | Effect |
|---|---|
| `PROOFLINE_LOG_LEVEL` | Console log level (`DEBUG`, `INFO`, …). Default `INFO`; the file always records `DEBUG`. Invalid values fall back to `INFO` with a warning. |
| `PROOFLINE_LOG_TEXT=1` | Same as Debug mode: include short text samples, window titles and the words in list settings in logs. |
| `LT_TEST_SERVER_URL` | Development only: enables the live-server integration tests. |

The names from before the rename, `LT_DESKTOP_LOG_LEVEL` and `LT_DESKTOP_LOG_TEXT`, still work when
the new name is not set.

**Upgrading from LanguageTool Desktop:** on start, if `%LOCALAPPDATA%\LanguageToolDesktop` exists
and `%LOCALAPPDATA%\Proofline` does not, the folder is moved (or, if a file in it is in use, only
`config.json` is copied). The old Run value `LanguageToolDesktop` and the key
`HKCU\Software\Classes\AppUserModelId\PiratesIRC.LanguageToolDesktop` are deleted.

## Limits

- At most 20,000 characters of a field are read and sent per check (the public API's request
  limit).
- The focused element is polled every 300 ms.
- When the server is unreachable, it is re-tested every 60 seconds.
- Update check: one anonymous request to
  `https://api.github.com/repos/PiratesIRC/Proofline/releases/latest` on a background thread at
  start, then again only when the cached result is stale (24 hours after a success, 2 hours after
  a failure, or after the installed version changed). Settings only reads the cached result. A new
  release is announced once by a tray notification.
- "Can't reach the server" is notified once per outage and at most once every 30 minutes.
