# RunCat Codex Usage

English | [日本語](#日本語)

# English

This project provides a macOS Stop hook and periodic launchd refresh that display Codex CLI usage information in RunCat Neo. The Stop hook updates all available fields after a Codex response; the optional LaunchAgent refreshes AccountUsage every 10 minutes while Codex is idle.

This is an independent, unofficial project. It is not affiliated with, endorsed by, or officially supported by OpenAI, Codex, RunCat Neo, or the RunCat Neo developers. This integration depends on Codex CLI app-server and transcript behavior that may change between releases. Use it at your own risk.

This is not a replacement for the [official Codex sample](https://github.com/runcat-dev/RunCatNeo/tree/main/docs/samples/codex). It is an unofficial extended integration that adds 7d remaining capacity, reset times, background refresh, a configuration UI, and operational safety controls.

The default card shows every available row:

- `Model`: model name from the Codex Stop hook input
- `Context Used`: context usage calculated from the final transcript `token_count`; it may not exactly match `/status`
- `5h Remaining`: remaining capacity in the Codex approximately five-hour window
- `5h Reset`: five-hour reset time in the macOS system timezone
- `7d Remaining`: remaining capacity in the Codex approximately seven-day window
- `7d Reset`: 7d reset time in the macOS system timezone
- `Source`: `app-server` or `transcript fallback`

Both 5h and 7d values are remaining capacity, not consumed usage. Unavailable values are omitted instead of being fabricated.

## Documentation

- [MIT License](LICENSE)
- [Contributing Guide](CONTRIBUTING.md)
- [Security Policy](SECURITY.md)
- [Release version](VERSION)

## File Layout

- `runcat-account-usage.py`: securely queries `account/rateLimits/read`, selects only the Codex bucket, and identifies 5h and 7d windows by duration
- `runcat_config.py`: validates, reads, atomically saves, and applies settings; it also implements the settings CLI and macOS dialog flow
- `runcat-configure`: installed launcher for the external settings UI
- `runcat-hook.py`: reads the Stop hook input and transcript, then safely updates RunCat JSON
- `runcat-refresh.py`: periodically refreshes AccountUsage while preserving the latest Model and Context
- `VERSION`: single source of truth for the RunCat Codex Usage release version
- `scripts/configure.sh`: launches the installed or workspace settings UI
- `scripts/install.sh`: tests, backs up, atomically installs, and verifies runtime files
- `scripts/verify.sh`: read-only verification of runtime copies, settings, hooks, RunCat JSON, and residual processes
- `scripts/uninstall.sh`: backs up and removes runtime files while preserving user data unless `--purge-data` is explicit
- `scripts/install-launchd.sh`, `scripts/verify-launchd.sh`, `scripts/uninstall-launchd.sh`: dedicated LaunchAgent lifecycle tools
- `launchd/com.mtkanedigikital.runcat-codex-usage.plist.template`: LaunchAgent template without user-specific paths
- `test_runcat_usage.py`, `test_runcat_refresh.py`, `test_runcat_config.py`: Python tests
- `tests/test-install-scripts.sh`, `tests/test-launchd-scripts.sh`: shell integration tests
- `AGENTS.md`, `CONTRIBUTING.md`, `SECURITY.md`: English-only public project guidance

The repository workspace is the source of truth. Files under `$HOME/.codex` are runtime copies and are not tracked by Git.

## Requirements

- macOS
- Python 3.9 or later
- Codex CLI, installed and signed in
- RunCat Neo
- Git

Only the Python standard library and built-in macOS tools are used. Xcode, third-party Python packages, and a local web server are not required.

## Tested Environment

The initial `1.0.0` release was validated in the following environment:

| Component | Tested environment |
|---|---|
| Hardware | MacBook Pro (14-inch, Nov 2023) |
| Chip | Apple M3 Pro |
| Memory | 18 GB |
| Architecture | arm64 |
| macOS | macOS Tahoe 26.5.2 |
| System language | Japanese |
| System timezone | Asia/Tokyo during initial validation |
| Python | 3.13.7 and Apple system Python 3.9.6 |
| Codex CLI | 0.144.5 |
| RunCat Neo | 1.0 (1.0.3) |
| RunCat Codex Usage | 1.0.0 |

Codex CLI 0.144.5 is the version used for initial validation. It is not a pinned requirement; a compatible installed and signed-in Codex CLI is required. Other compatible environment combinations may work but have not necessarily been validated together.

Reset times are rendered using the current macOS system timezone, including daylight-saving changes.

## Quick Installation

### 1. Clone the repository

```sh
git clone https://github.com/Mtkanedigikital/runcat-codex-usage.git
cd runcat-codex-usage
```

### 2. Add the Stop hook to `hooks.json`

> [!WARNING]
> Do not overwrite all of `$HOME/.codex/hooks.json`. Preserve existing settings and merge this Stop hook into `hooks`.

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "$HOME/.codex/runcat-hook.py",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

### 3. Install runtime files

```sh
./scripts/install.sh
```

The installer does not modify `hooks.json` or overwrite the settings file.

### 4. Complete one normal Codex CLI response

Complete a normal prompt so the Stop hook runs. `/status` alone may not run the Stop hook. The hook creates `$HOME/.codex/runcat-usage.json`.

### 5. Register the JSON with RunCat Neo

In RunCat Neo, open `Settings → Metrics → Custom Metrics`, select `Add Custom Metrics Source`, and register this path:

```text
$HOME/.codex/runcat-usage.json
```

### 6. Verify the installation

```sh
./scripts/verify.sh
```

### 7. Enable 10-minute refreshes (optional)

```sh
./scripts/install-launchd.sh
./scripts/verify-launchd.sh
```

The LaunchAgent label is `com.mtkanedigikital.runcat-codex-usage`; `RunAtLoad=true` and `StartInterval=600` remain fixed.

### 8. Open settings (optional)

```sh
./scripts/configure.sh
```

This opens the current English-only external settings UI. The complete dialog flow and verification steps are documented in Settings UI below; it cannot currently be opened from the RunCat Neo card.

## AccountUsage Selection and Safety

The helper starts the signed-in `codex app-server` over stdio and calls `account/rateLimits/read`. It never directly reads tokens or `$HOME/.codex/auth.json`.

Only the Codex bucket is eligible. `primary` and `secondary` do not define the period: each valid window is classified by `windowDurationMins`, `window_duration_mins`, or the compatible snake-case value. The closest 5h candidate within 300 +/- 30 minutes and the closest 7d candidate within 10080 +/- 1440 minutes are selected independently. This keeps the existing 6-to-8-day weekly compatibility range while preventing unrelated periods from being selected. If one period is invalid or unavailable, the other remains usable.

Boolean, non-numeric, NaN, Infinity, out-of-range `usedPercent`, invalid duration, and invalid `resetsAt` values are rejected. An invalid reset omits only its Reset row. Raw AccountUsage payloads, app-server stderr, credentials, email addresses, session IDs, and exception text are not saved or logged.

The implementation also preserves:

- absolute hook deadlines and helper/app-server process-group cleanup
- bounded regular-file transcript parsing
- atomic JSON replacement and `fcntl.flock` coordination
- quality ordering (`app-server > transcript fallback > no data`) and observation-time checks
- protection against foreign JSON, symlinks, incorrect owners, and unsafe permissions
- settings re-read while holding the output lock so stale hook or refresh work cannot roll back a newer setting

## RunCat JSON Format

The format remains `producerVersion=2`. This is the output JSON compatibility generation, not the RunCat Codex Usage release version. The project release version is stored in `VERSION` and is currently `1.0.0`. The new rows are additive, existing owned version 2 snapshots migrate safely on the next hook or refresh, and foreign JSON is still rejected; no compatibility-version increase is required.

Reset strings use the current macOS system timezone. The example below assumes that the system timezone is UTC.

```json
{
  "title": "Codex",
  "symbol": "camera.aperture",
  "producer": "runcat-codex-usage",
  "producerVersion": 2,
  "dataQuality": "app-server",
  "observedAt": 1700000000.0,
  "metrics": [
    {"title": "Model", "formattedValue": "gpt-example"},
    {"title": "Context Used", "formattedValue": "54%", "normalizedValue": 0.54},
    {"title": "5h Remaining", "formattedValue": "82%", "normalizedValue": 0.82},
    {"title": "5h Reset", "formattedValue": "20:15 UTC"},
    {"title": "7d Remaining", "formattedValue": "46%", "normalizedValue": 0.46},
    {"title": "7d Reset", "formattedValue": "Jul 23 14:37 UTC"},
    {"title": "Source", "formattedValue": "app-server"}
  ],
  "metricsBarValue": "Ctx 54%",
  "lastUpdatedDate": "2026-01-01T00:00:00Z"
}
```

## Settings

The optional settings file is `$HOME/.codex/runcat-codex-usage-config.json`. If it is absent, broken, unsafe, or contains invalid known values, safe defaults are used. Unknown keys are ignored for forward compatibility. Saves use mode `0600`, a dedicated lock, and atomic replacement after checking the file type, symlink status, owner, and permissions.

```json
{
  "metricsBar": "context",
  "showFiveHour": true,
  "showWeekly": true,
  "showResetTimes": true
}
```

`metricsBar` accepts only `context`, `five_hour`, or `weekly`, and its default is `context`. The internal configuration value `weekly` is retained for backward compatibility and represents the 7d metric. There is no language setting and no `language` key. Available values use `Ctx 54%`, `5h 82%`, or `7d 46%`; unavailable selected data uses `Ctx N/A`, `5h N/A`, or `7d N/A` without changing the setting.

The same settings can be applied non-interactively:

```sh
$HOME/.codex/runcat_config.py set \
  --metrics-bar context \
  --show-five-hour true \
  --show-weekly true \
  --show-reset-times true
```

## Settings UI

### How to Open the Settings UI

From the repository, run:

```sh
cd runcat-codex-usage
./scripts/configure.sh
```

You can also run the installed launcher directly:

```sh
$HOME/.codex/runcat-configure
```

`scripts/configure.sh` prefers the installed launcher when it and the installed Python module are available; otherwise it starts the workspace UI. No Xcode, external Python package, or local web server is required. The UI uses standard macOS AppKit and AppleScript dialogs, is English-only, and presents several dialogs in sequence rather than one persistent settings window. Its opening screen uses native buttons, so each action starts with one click and no `Continue` step. It cannot currently be opened from an in-card Settings button.

### Available Actions

The opening screen provides native buttons for `Edit Settings`, `Reset to Defaults`, `Refresh Now`, `Open RunCat JSON`, and `Cancel`. Each action starts with one click; the opening screen has no selection list and no `Continue` button. `Edit Settings` opens Visible Metrics directly and then shows Metrics Bar:

- Visible Metrics: native checkboxes for `Show 5h metrics`, `Show 7d metrics`, and `Show reset times`
- Metrics Bar: `Context` is always listed; `5h Remaining` and `7d Remaining` are listed only when their metric groups are visible
- confirmation: `Apply` or `Cancel`

Visible Metrics uses native checkboxes. You can enable multiple metric groups at the same time; Command-click is not required, and each checked state is visually explicit. Reset times are shown only for enabled 5h or 7d metrics.

Metrics Bar availability has three UI states: available, unavailable, and unknown. The UI reads only a safe, owned RunCat snapshot and treats it as fresh for at most 1,260 seconds (`2 * StartInterval + 60`). A valid metric in a fresh snapshot is available. A metric that was enabled in the saved settings but is absent from a fresh snapshot is unavailable and remains selectable, for example, `5h Remaining — unavailable in latest refresh`. A stale snapshot, a metric that was previously hidden, or a missing, malformed, foreign, future-dated, or unsafe snapshot is unknown and is labeled, for example, `7d Remaining — availability unknown until refresh`. Unknown does not mean unavailable; Apply runs a refresh to determine the actual state. The UI never starts app-server merely to populate this list.

`Apply` saves through the dedicated Python settings logic and runs one safe refresh. `Cancel` does not save settings. `Reset to Defaults` asks for confirmation, restores the documented defaults, and runs one safe refresh. `Refresh Now` runs one AccountUsage refresh without saving settings. `Open RunCat JSON` opens only an existing, mode-`0600`, user-owned regular file; symlinks and unsafe files are rejected.

Neither shell nor AppleScript constructs the settings JSON. The UI does not listen on an external port, start an HTTP server, evaluate user input as a shell command, or provide arbitrary command execution.

### Editing Settings

1. Run `./scripts/configure.sh`.
2. Click the native `Edit Settings` button once; Visible Metrics opens directly.
3. In Visible Metrics, select the metric groups and Reset rows to display, then select `Continue`.
4. Select the Metrics Bar value from the candidates allowed by those visible groups. A recent explicit failure is labeled unavailable; stale or previously hidden data is labeled `availability unknown until refresh`.
5. Select `Apply` in the confirmation dialog. For unavailable data, the dialog explains the exact `N/A` value. For unknown data, it explains that availability will be checked by the refresh after Apply.
6. Confirm the refresh completion message.
7. Check the RunCat card and Metrics Bar.

On success, the UI shows:

```text
Settings applied and refresh completed.
```

If settings were saved but refresh failed, the existing RunCat JSON is preserved and the UI shows:

```text
Settings were saved, but refresh failed. The existing RunCat JSON was preserved.
```

If saving itself fails, existing settings and RunCat JSON remain intact and the safe error is:

```text
RunCat Codex Usage settings failed safely. Existing data was preserved.
```

Choosing the opening-screen `Cancel` button, or `Cancel` in Visible Metrics, Metrics Bar, the Apply confirmation, or the Reset confirmation, writes no settings and runs no refresh. With the periodic LaunchAgent paused during a manual comparison, config and RunCat JSON contents and modification times remain unchanged.

### Unavailable Metrics Bar Data

The configured Metrics Bar identity is stable. It never switches to another metric merely because runtime data is unavailable:

- available selected data: the selected prefix and percentage, such as `Ctx 34.9%`, `5h 82%`, or `7d 58%`
- unavailable or malformed selected data: `Ctx N/A`, `5h N/A`, or `7d N/A`
- data available again: the same saved selection automatically returns to its percentage display on a later hook or background refresh

For example, this is a valid configuration even when the current snapshot has no 5h window:

```json
{
  "metricsBar": "five_hour",
  "showFiveHour": true
}
```

It shows `5h N/A` while 5h data is unavailable and automatically returns to `5h xx%` when that data becomes available. The setting remains `five_hour`; Context or 7d data does not replace it.

Visibility, pre-Apply availability, and runtime availability are separate. With `Show 5h metrics` off, 5h is hidden and cannot be selected; an inconsistent stored selection is safely normalized to Context, and an inconsistent CLI update is rejected. If 5h was enabled in the saved settings and a fresh refresh explicitly lacks it, the UI marks it `unavailable in latest refresh`; selecting it produces `5h N/A` until data returns. If 5h was previously hidden, the snapshot is older than 1,260 seconds, or the snapshot cannot be safely trusted, the UI marks it `availability unknown until refresh` and does not predict `N/A`. Apply then refreshes and produces either `5h xx%` or `5h N/A`. The same rules apply to 7d. Context is always a configuration candidate and uses `Ctx N/A` only when a runtime refresh cannot produce valid Context data.

Unavailable 5h or 7d rows are still omitted from the card rather than fabricated. An invalid Reset omits only its Reset row. If an official or account response does not provide a 5h window, this does not assert that the 5h limit was discontinued.

### Manual Verification

**A. Initial state:** record the current settings without changing them:

```sh
$HOME/.codex/runcat_config.py show
```

**B. Context:** in `Edit Settings`, enable all three Visible Metrics checkboxes, select `Context`, and Apply. Confirm a `Ctx xx%` Metrics Bar value, `Context Used` on the card, and any available 5h or 7d rows.

**C. 7d:** enable `Show 7d metrics`, select `7d Remaining`, and Apply. If 7d data is available, confirm a `7d xx%` Metrics Bar value.

**D. Availability states:** with 5h enabled in the saved settings and absent from a fresh snapshot, confirm `5h Remaining — unavailable in latest refresh`, select it, confirm the Apply warning mentions `5h N/A`, and Apply. Confirm `5h N/A` rather than another metric. Then hide 7d and generate a snapshot, reopen the UI, enable 7d, and confirm `7d Remaining — availability unknown until refresh`; the Apply message must say `Current status: Unknown until refresh` without predicting `7d N/A`. After Apply, confirm either `7d xx%` or `7d N/A` from the new refresh. When unavailable data later returns, confirm automatic recovery to its percentage without changing settings.

**E. Visibility and candidates:** turn `Show 5h metrics` off and leave `Show 7d metrics` on; confirm Metrics Bar offers only `Context` and `7d Remaining`. Enable both groups and confirm all three candidates. Disable both groups and confirm only `Context`. Turn `Show reset times` off and confirm only Reset rows disappear. Re-enable all options afterward.

**F. Hidden current selection:** select `7d Remaining`, reopen the UI, turn `Show 7d metrics` off, and confirm that 7d is absent from Metrics Bar and `Context` is the default. Apply and confirm `metricsBar` is `context`; repeat for 5h.

**G. Cancel:** in Visible Metrics, Metrics Bar, and the Apply confirmation, select `Cancel` in turn. Compare `show` output and file modification times before and after; settings and RunCat JSON must not change, and no refresh runs.

**H. Reset to Defaults:** select `Reset to Defaults`, select `Reset to Defaults` again in the confirmation dialog, and verify these settings with `show`:

```json
{
  "metricsBar": "context",
  "showFiveHour": true,
  "showWeekly": true,
  "showResetTimes": true
}
```

Successful and refresh-failure messages are:

```text
Defaults restored and refresh completed.
```

```text
Defaults were restored, but refresh failed. The existing RunCat JSON was preserved.
```

**I. Refresh Now:** confirm settings are unchanged and one AccountUsage refresh runs. The messages are:

```text
Refresh completed.
```

```text
Refresh failed. Existing settings and RunCat JSON were not changed.
```

**J. Open RunCat JSON:** confirm this existing file is a safe, mode-`0600`, user-owned regular file, then select `Open RunCat JSON`:

```text
$HOME/.codex/runcat-usage.json
```

It opens in the default application on success. Symlinks, missing files, wrong owners, and unsafe modes are rejected. The messages are:

```text
RunCat JSON opened.
```

```text
RunCat JSON is unavailable or unsafe.
```

**K. Final verification:** run:

```sh
./scripts/verify.sh
./scripts/verify-launchd.sh
git status --short
```

Both verification scripts are read-only. `launchd.state=notrunning` is normal while the periodic job is idle; confirm `launchd.lastExitStatus=0`. Runtime JSON updates occur under `$HOME/.codex` and are not Git changes, so `git status --short` is normally empty during ordinary use.

### RunCat Neo-owned Footer Localization

The card footer, including the `Last updated` label and relative time, is rendered and localized by RunCat Neo itself. These strings are not metrics read from this project's JSON. Their language follows the RunCat Neo application language or the macOS per-app language setting and cannot be controlled by this JSON producer. Changing RunCat Neo to English changes the rest of RunCat Neo's localized interface as well. A footer such as the following on a Japanese-configured Mac is expected behavior, not a failure of runcat-codex-usage:

```text
最終更新日: 10秒前
```

### Future In-Card Settings Button

**Currently available:** the external UI can be opened with `./scripts/configure.sh` or `$HOME/.codex/runcat-configure` and provides the actions documented above through macOS dialogs.

**Currently unavailable:** an in-card gear button is not implemented. The current Custom Metrics schema has no supported `actions`, `button`, `settingsURL`, project-defined control, or equivalent action field. The card renders only its title, symbol, metrics, progress bars, and footer. It cannot launch this settings UI from RunCat Neo, and the custom URL scheme below is not currently installed or available.

**Future proposal:** a backward-compatible RunCat Neo schema and UI extension could add one optional settings action, displayed as a gear-shaped SF Symbol button, that only opens an allowlisted URL such as:

```text
runcat-codex-usage://settings
```

RunCat Neo would open the URL rather than execute an arbitrary shell command. The proposal has no `command` field, and existing JSON without an action would continue to work unchanged. A single settings action is sufficient initially; multiple actions are not required. This proposal requires a future RunCat Neo change and a corresponding safe URL handler, and is not implemented by this repository today.

## Tests

Run the normal Python checks:

```sh
python3 -m py_compile runcat-account-usage.py runcat_config.py \
  runcat-hook.py runcat-refresh.py test_runcat_usage.py \
  test_runcat_refresh.py test_runcat_config.py test_readme.py
PYTHONDONTWRITEBYTECODE=1 PYTHONWARNINGS=error::ResourceWarning \
  python3 -m unittest -v test_runcat_usage.py test_runcat_refresh.py \
  test_runcat_config.py test_readme.py
```

Verify with macOS system Python 3.9 while keeping cache outside the workspace:

```sh
PYTHONPYCACHEPREFIX=/private/tmp/runcat-pycache39 \
  /usr/bin/python3 -m py_compile \
  runcat-account-usage.py runcat_config.py runcat-hook.py \
  runcat-refresh.py test_runcat_usage.py test_runcat_refresh.py \
  test_runcat_config.py test_readme.py

PYTHONPYCACHEPREFIX=/private/tmp/runcat-pycache39 \
PYTHONWARNINGS=error::ResourceWarning \
  /usr/bin/python3 -m unittest -v test_runcat_usage.py \
  test_runcat_refresh.py test_runcat_config.py test_readme.py
```

Run shell checks and integration tests:

```sh
/bin/bash -n scripts/*.sh tests/*.sh runcat-configure
/bin/bash tests/test-install-scripts.sh
/bin/bash tests/test-launchd-scripts.sh
git diff --check
```

## Installation, Verification, and Updates

`install.sh` runs all preflight tests before changing `$HOME/.codex`. It atomically installs five mode-`0700` runtime files, backs up replaced files and an existing settings file, verifies SHA-256 equality, supports spaces in `HOME`, and is idempotent. It neither creates nor overwrites the settings file.

```sh
./scripts/install.sh --dry-run
./scripts/install.sh
./scripts/verify.sh
```

Backups use this location:

```text
$HOME/.codex/backups/runcat-codex-usage/YYYYmmdd-HHMMSS/
```

`verify.sh` is read-only. It validates runtime SHA-256 and mode, the Stop hook command and 5-second timeout, safe settings, RunCat schema and version, and absence of residual processes without printing credentials, complete JSON, or usage values. `hooks.json` is never changed automatically.

## 10-Minute AccountUsage Refresh

Install or verify the LaunchAgent only with the dedicated scripts:

```sh
./scripts/install-launchd.sh
./scripts/verify-launchd.sh
```

The tracked plist template contains no user-specific paths. Installation fills the current absolute paths, runs `plutil -lint`, atomically installs the plist, and uses `launchctl bootstrap` and `launchctl kickstart -k`. The refresh reads neither transcripts nor Stop payloads; it updates available AccountUsage rows and preserves the latest Model and Context. It does not create a missing RunCat JSON or overwrite foreign JSON.

Preview LaunchAgent operations without changes:

```sh
./scripts/install-launchd.sh --dry-run
./scripts/uninstall-launchd.sh --dry-run
```

Remove only the LaunchAgent while preserving runtime files and user data:

```sh
./scripts/uninstall-launchd.sh
```

## Uninstallation

If the LaunchAgent is installed, remove it first. Normal uninstall backs up and removes the five runtime files and installed settings launcher, but retains settings, RunCat JSON, locks, logs, `hooks.json`, and the workspace.

```sh
./scripts/uninstall-launchd.sh
./scripts/uninstall.sh
```

Use `--purge-data` only to back up and then remove settings, RunCat JSON, their locks, and the account helper log as well:

```sh
./scripts/uninstall.sh --purge-data
```

Preview either mode:

```sh
./scripts/uninstall.sh --dry-run
./scripts/uninstall.sh --dry-run --purge-data
```

## Restoring from a Backup

Use the timestamp reported by the scripts. In a normal environment where `CODEX_HOME` is not set:

```sh
CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
BACKUP_TIMESTAMP="YYYYmmdd-HHMMSS"

install -m 700 \
  "$CODEX_HOME/backups/runcat-codex-usage/$BACKUP_TIMESTAMP/runcat-account-usage.py" \
  "$CODEX_HOME/runcat-account-usage.py"
install -m 700 \
  "$CODEX_HOME/backups/runcat-codex-usage/$BACKUP_TIMESTAMP/runcat_config.py" \
  "$CODEX_HOME/runcat_config.py"
install -m 700 \
  "$CODEX_HOME/backups/runcat-codex-usage/$BACKUP_TIMESTAMP/runcat-configure" \
  "$CODEX_HOME/runcat-configure"
install -m 700 \
  "$CODEX_HOME/backups/runcat-codex-usage/$BACKUP_TIMESTAMP/runcat-hook.py" \
  "$CODEX_HOME/runcat-hook.py"
install -m 700 \
  "$CODEX_HOME/backups/runcat-codex-usage/$BACKUP_TIMESTAMP/runcat-refresh.py" \
  "$CODEX_HOME/runcat-refresh.py"
```

Restore settings or other purged data to the original relative location with `cp -p`. Run `./scripts/verify.sh` after recovery.

## Compatibility Notes

Codex app-server, `account/rateLimits/read`, Stop hook input, and transcript formats may change. Revalidate the generated schema and all tests after a Codex CLI update. Retrieval failure preserves an existing valid higher-quality JSON.

The LaunchAgent runs in the signed-in user's GUI domain and may not run exactly every 10 minutes during sleep or logout. The external settings UI depends on standard macOS AppleScript dialogs. An in-card Settings button remains deferred because the RunCat Neo Custom Metrics schema has no `actions`, `button`, or `url` field; implementing one requires a future RunCat Neo change and is not claimed here.

## Acknowledgements

This project uses the Custom Metrics feature provided by [RunCat Neo](https://github.com/runcat-dev/RunCatNeo). Thanks to its authors and developers for RunCat Neo and the documented Custom Metrics interface.

RunCat Neo is a separate project distributed under the Apache License 2.0. This repository is an independent, unofficial integration and does not imply support, approval, or recommendation by the RunCat Neo developers, OpenAI, or Codex.

---

# 日本語

[English](#english) | 日本語

このプロジェクトは、Codex CLIの利用状況をRunCat Neoに表示するmacOS向けStopフックとlaunchd定期更新を提供します。StopフックはCodexの応答後に取得できる全項目を更新し、任意のLaunchAgentはCodex未操作中も10分ごとにAccountUsageを更新します。

これは独立した非公式プロジェクトです。OpenAI、Codex、RunCat Neo、RunCat Neo開発者との提携、承認、公式サポートはありません。この連携はCodex CLIのapp-serverおよびトランスクリプトの動作に依存しており、Codex CLIの更新によって動作しなくなる可能性があります。利用は自己責任でお願いします。

これは[公式Codexサンプル](https://github.com/runcat-dev/RunCatNeo/tree/main/docs/samples/codex)の置換ではなく、7d remaining（7日間残量）、reset time（リセット時刻）、background refresh（バックグラウンド更新）、configuration UI（設定UI）、operational safety（運用上の安全対策）を追加するunofficial extended integrationです。

初期設定のカードは、取得できた次の行を表示します。

- `Model`: Codex Stopフック入力のモデル名
- `Context Used`: トランスクリプト最後の`token_count`から算出するコンテキスト使用率。`/status`と完全に一致しない場合があります
- `5h Remaining`: Codexの約5時間枠の残量
- `5h Reset`: macOSのシステムタイムゾーンで表示する5時間枠のリセット時刻
- `7d Remaining`: Codexの約7日間枠の残量
- `7d Reset`: macOSのシステムタイムゾーンで表示する週次枠のリセット時刻
- `Source`: `app-server`または`transcript fallback`

5hと7dはどちらも使用済み率ではなく残量です。取得できない値は虚偽の値を表示せず、行自体を省略します。

## ドキュメント

- [MIT License](LICENSE)
- [Contributing Guide](CONTRIBUTING.md)
- [Security Policy](SECURITY.md)
- [リリースバージョン](VERSION)

## ファイル構成

- `runcat-account-usage.py`: `account/rateLimits/read`を安全に呼び出し、Codex bucketだけを対象にdurationから5hと7dを識別
- `runcat_config.py`: 設定の検証、読込み、原子的保存、適用、設定CLI、macOSダイアログを実装
- `runcat-configure`: 外部設定UIのインストール済みランチャー
- `runcat-hook.py`: Stopフック入力とトランスクリプトを読み、RunCat JSONを安全に更新
- `runcat-refresh.py`: 最新のModelとContextを保持してAccountUsageを定期更新
- `VERSION`: RunCat Codex Usageのリリースバージョンを管理する唯一の正本
- `scripts/configure.sh`: インストール済みまたはworkspaceの設定UIを起動
- `scripts/install.sh`: テスト、バックアップ、原子的配置、検証
- `scripts/verify.sh`: 実行コピー、設定、hooks、RunCat JSON、残存プロセスのread-only検証
- `scripts/uninstall.sh`: バックアップ後に実行ファイルを削除。`--purge-data`明示時以外はユーザーデータを保持
- `scripts/install-launchd.sh`, `scripts/verify-launchd.sh`, `scripts/uninstall-launchd.sh`: LaunchAgent専用ライフサイクルツール
- `launchd/com.mtkanedigikital.runcat-codex-usage.plist.template`: ユーザー固有パスを含まないLaunchAgentテンプレート
- `test_runcat_usage.py`, `test_runcat_refresh.py`, `test_runcat_config.py`: Pythonテスト
- `tests/test-install-scripts.sh`, `tests/test-launchd-scripts.sh`: shell統合テスト
- `AGENTS.md`, `CONTRIBUTING.md`, `SECURITY.md`: 英語のみの公開プロジェクトガイド

リポジトリworkspaceを正本とします。`$HOME/.codex`配下は実行コピーであり、Git管理しません。

## 必要環境

- macOS
- Python 3.9以降
- インストール済み・ログイン済みのCodex CLI
- RunCat Neo
- Git

Python標準ライブラリとmacOS標準ツールだけを使用します。Xcode、外部Pythonパッケージ、ローカルWebサーバーは不要です。

## 動作確認環境

初回リリース`1.0.0`は、次の環境で動作確認しました。

| 項目 | 動作確認環境 |
|---|---|
| ハードウェア | MacBook Pro 14インチ、2023年11月モデル |
| チップ | Apple M3 Pro |
| メモリ | 18 GB |
| アーキテクチャ | arm64 |
| macOS | macOS Tahoe 26.5.2 |
| システム言語 | 日本語 |
| システムタイムゾーン | 初期検証時はAsia/Tokyo |
| Python | 3.13.7およびAppleシステムPython 3.9.6 |
| Codex CLI | 0.144.5 |
| RunCat Neo | 1.0 (1.0.3) |
| RunCat Codex Usage | 1.0.0 |

Codex CLI 0.144.5は初期動作確認に使用したバージョンです。0.144.5への固定要件ではなく、互換性のあるインストール済み・ログイン済みのCodex CLIが必要です。これ以外の互換環境でも動作する可能性がありますが、すべての組み合わせを検証したものではありません。

リセット時刻は、夏時間の変更を含め、現在のmacOSシステムタイムゾーンを使用して表示します。

## 最短インストール

### 1. リポジトリをclone

```sh
git clone https://github.com/Mtkanedigikital/runcat-codex-usage.git
cd runcat-codex-usage
```

### 2. `hooks.json`へStopフックを追加

> [!WARNING]
> `$HOME/.codex/hooks.json`全体を上書きしないでください。既存設定を保持し、次のStopフックを`hooks`へmergeします。

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "$HOME/.codex/runcat-hook.py",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

### 3. 実行ファイルをインストール

```sh
./scripts/install.sh
```

インストーラーは`hooks.json`を変更せず、設定ファイルも上書きしません。

### 4. Codex CLIで通常の応答を1回完了

通常のプロンプトを完了し、Stopフックを実行します。`/status`だけではStopフックが実行されない場合があります。フックは`$HOME/.codex/runcat-usage.json`を作成します。

### 5. RunCat NeoへJSONを登録

RunCat Neoで`Settings → Metrics → Custom Metrics`を開き、`Add Custom Metrics Source`を選択して、次のパスを登録します。

```text
$HOME/.codex/runcat-usage.json
```

### 6. インストールを検証

```sh
./scripts/verify.sh
```

### 7. 10分ごとの更新を有効化（任意）

```sh
./scripts/install-launchd.sh
./scripts/verify-launchd.sh
```

LaunchAgent Labelは`com.mtkanedigikital.runcat-codex-usage`で、`RunAtLoad=true`と`StartInterval=600`は固定のままです。

### 8. 設定画面を開く（任意）

```sh
./scripts/configure.sh
```

これは現在利用できる英語のみの外部設定UIを開きます。ダイアログの流れと検証手順は、後述の設定UIで説明します。現時点ではRunCat Neoカード内から起動できません。

## AccountUsageの選択と安全性

helperはログイン済み`codex app-server`をstdioで起動し、`account/rateLimits/read`を呼び出します。tokenや`$HOME/.codex/auth.json`は直接読みません。

Codex bucketだけを対象にします。`primary`と`secondary`は期間を決める名前として使わず、各windowを`windowDurationMins`、`window_duration_mins`、または互換snake-case値から分類します。300 +/- 30分の範囲で5hに最も近い候補、10080 +/- 1440分の範囲で7dに最も近い候補を独立して選びます。これにより、既存の6〜8日の週次互換範囲を保ちながら、無関係の期間を選ぶことを防ぎます。一方が不正または取得不能でも、もう一方は利用できます。

bool、非数値、NaN、Infinity、範囲外の`usedPercent`、不正duration、不正`resetsAt`は拒否します。Resetだけが不正な場合はそのReset行だけを省略します。AccountUsage生payload、app-server stderr、認証情報、email、session ID、exception本文は保存・ログ出力しません。

次の保護機構も維持します。

- 絶対hook deadlineとhelper/app-serverプロセスグループの終了・回収
- 通常ファイルのトランスクリプトを有界領域だけ解析
- 原子的JSON置換と`fcntl.flock`の競合制御
- 品質順位（`app-server > transcript fallback > no data`）と観測時刻の比較
- foreign JSON、symlink、所有者不一致、危険な権限の拒否
- 出力lock保持中の設定再読込みにより、古いhookやrefreshが新しい設定を巻き戻すことを防止

## RunCat JSON形式

形式は`producerVersion=2`のままです。これはRunCat Codex Usage本体のリリースバージョンではなく、出力JSONの互換性世代です。本体のリリースバージョンは`VERSION`で管理し、現在は`1.0.0`です。新しい行は追加的で、既存の所有済みversion 2 snapshotは次のhookまたはrefreshで安全に移行でき、foreign JSONは引き続き拒否するため、互換性番号の増加は不要です。

Reset文字列には現在のmacOSシステムタイムゾーンを使用します。次の例はシステムタイムゾーンをUTCにした場合です。

```json
{
  "title": "Codex",
  "symbol": "camera.aperture",
  "producer": "runcat-codex-usage",
  "producerVersion": 2,
  "dataQuality": "app-server",
  "observedAt": 1700000000.0,
  "metrics": [
    {"title": "Model", "formattedValue": "gpt-example"},
    {"title": "Context Used", "formattedValue": "54%", "normalizedValue": 0.54},
    {"title": "5h Remaining", "formattedValue": "82%", "normalizedValue": 0.82},
    {"title": "5h Reset", "formattedValue": "20:15 UTC"},
    {"title": "7d Remaining", "formattedValue": "46%", "normalizedValue": 0.46},
    {"title": "7d Reset", "formattedValue": "Jul 23 14:37 UTC"},
    {"title": "Source", "formattedValue": "app-server"}
  ],
  "metricsBarValue": "Ctx 54%",
  "lastUpdatedDate": "2026-01-01T00:00:00Z"
}
```

## 設定

任意の設定ファイルは`$HOME/.codex/runcat-codex-usage-config.json`です。未作成、破損、危険なファイル、または既知キーの不正値の場合は、安全な初期値を使います。未知キーは将来互換性のため無視します。ファイル種別、symlink、所有者、権限を確認したうえで、mode `0600`、専用lock、原子的置換を使って保存します。

```json
{
  "metricsBar": "context",
  "showFiveHour": true,
  "showWeekly": true,
  "showResetTimes": true
}
```

`metricsBar`は`context`、`five_hour`、`weekly`のみを受け付け、初期値は`context`です。内部設定値`weekly`は後方互換のため維持し、7d metricを表します。言語設定と`language`キーは存在しません。取得可能な値は`Ctx 54%`、`5h 82%`、`7d 46%`、選択値を取得できない場合は設定を変えずに`Ctx N/A`、`5h N/A`、`7d N/A`と表示します。

同じ設定を非対話で適用できます。

```sh
$HOME/.codex/runcat_config.py set \
  --metrics-bar context \
  --show-five-hour true \
  --show-weekly true \
  --show-reset-times true
```

## 設定UI

### 設定UIの起動方法

リポジトリから次を実行します。

```sh
cd runcat-codex-usage
./scripts/configure.sh
```

インストール済みランチャーを直接実行することもできます。

```sh
$HOME/.codex/runcat-configure
```

`scripts/configure.sh`は、インストール済みランチャーとPython moduleが利用できる場合はそちらを優先し、なければworkspaceのUIを起動します。Xcode、外部Python package、local web serverは不要です。UIはmacOS標準AppKitとAppleScript dialogを使用する英語のみの画面で、1枚の常駐設定windowではなく複数のdialogを順番に操作します。起動直後はnative button画面で、各操作を1クリックで開始でき、`Continue`操作はありません。現時点ではカード内Settingsボタンから起動できません。

### 利用できる操作

起動画面には`Edit Settings`、`Reset to Defaults`、`Refresh Now`、`Open RunCat JSON`、`Cancel`のnative buttonがあります。各操作は1クリックで始まり、起動画面に選択リストや`Continue`ボタンはありません。`Edit Settings`を押すとVisible Metricsが直接開き、その後にMetrics Barを操作します。

- Visible Metrics: `Show 5h metrics`、`Show 7d metrics`、`Show reset times`のnative checkbox
- Metrics Bar: `Context`は常に候補で、`5h Remaining`と`7d Remaining`は対応metric groupが表示中の場合だけ候補
- 確認: `Apply`または`Cancel`

Visible Metricsはネイティブのチェックボックスを使用します。複数のmetric groupを同時に有効化でき、Command-clickは不要で、各チェック状態を明確に確認できます。Reset timeは有効な5hまたは7d metricにだけ表示します。

Metrics BarのApply前availabilityはavailable、unavailable、unknownの3状態です。UIは安全で所有済みのRunCat snapshotだけを読み、最大1,260秒（`2 * StartInterval + 60`）までfreshとして扱います。fresh snapshotに有効なmetricがあればavailable、保存済み設定で表示対象だったmetricがfresh snapshotに無ければunavailableとして、たとえば`5h Remaining — unavailable in latest refresh`と表示します。stale snapshot、直前まで非表示だったmetric、未作成・破損・foreign・未来時刻・危険なsnapshotはunknownとして、たとえば`7d Remaining — availability unknown until refresh`と表示します。unknownはunavailableを意味せず、Apply後のrefreshで実際の状態を判定します。候補表示だけのためにapp-serverを起動しません。

`Apply`は専用Python設定ロジックを通じて保存し、安全なrefreshを1回実行します。`Cancel`は設定を保存しません。`Reset to Defaults`は確認後に文書化された初期値へ戻し、安全なrefreshを1回実行します。`Refresh Now`は設定を保存せず、AccountUsage refreshを1回実行します。`Open RunCat JSON`は、既存のmode `0600`かつ現在ユーザー所有の通常ファイルだけを開き、symlinkや危険なファイルを拒否します。

shellやAppleScriptは設定JSONを組み立てません。外部portのlisten、HTTP server起動、ユーザー入力のshell command評価、任意command実行機能はありません。

### 設定変更の流れ

1. `./scripts/configure.sh`を実行します。
2. native `Edit Settings`ボタンを1回クリックすると、Visible Metricsが直接開きます。
3. Visible Metricsで表示するmetric groupとReset行を選び、`Continue`を選択します。
4. 表示中groupに応じた候補からMetrics Bar値を選択します。freshな明示的取得不能はunavailable、staleまたは直前まで非表示だったdataは`availability unknown until refresh`と表示します。
5. 確認dialogで`Apply`を選択します。unavailableなら正確な`N/A`値を説明し、unknownならApply後refreshで判定することを説明します。
6. refresh完了messageを確認します。
7. RunCatカードとMetrics Barを確認します。

成功時は次を表示します。

```text
Settings applied and refresh completed.
```

設定保存後にrefreshが失敗した場合は既存RunCat JSONを保持し、次を表示します。

```text
Settings were saved, but refresh failed. The existing RunCat JSON was preserved.
```

設定保存自体が失敗した場合は既存設定とRunCat JSONを壊さず、安全なerrorだけを表示します。

```text
RunCat Codex Usage settings failed safely. Existing data was preserved.
```

起動画面の`Cancel`ボタン、またはVisible Metrics、Metrics Bar、Apply確認、Reset確認の`Cancel`を選ぶと、設定を書き込まずrefreshも実行しません。手動比較時に定期LaunchAgentを一時停止すれば、configとRunCat JSONの内容・mtimeも不変です。

### Metrics Barデータを取得できない場合

設定したMetrics Barの種類は維持します。runtime dataを取得できないだけで別metricへ切り替えません。

- 選択dataを取得可能: `Ctx 34.9%`、`5h 82%`、`7d 58%`のように選択prefixとpercentageを表示
- 選択dataが取得不能または不正: `Ctx N/A`、`5h N/A`、`7d N/A`
- dataが復活: 保存した選択のまま、後続hookまたはbackground refreshでpercentage表示へ自動回復

たとえば、現在snapshotに5h windowがなくても次は有効な設定です。

```json
{
  "metricsBar": "five_hour",
  "showFiveHour": true
}
```

5h dataを取得できない間は`5h N/A`と表示し、dataが復活すると`5h xx%`へ自動的に戻ります。設定値は`five_hour`のままで、Contextや7dに置き換えません。

非表示、Apply前availability、runtime unavailableは別です。`Show 5h metrics`がOFFなら5hは非表示で選択できず、保存済みの矛盾選択は安全にContextへ正規化し、CLIの矛盾更新は拒否します。保存済み設定で5hが表示対象であり、freshな最新refreshに5hが無ければ`unavailable in latest refresh`と表示し、選択時はdata復活まで`5h N/A`を使います。直前まで非表示、snapshotが1,260秒より古い、または安全に信頼できない場合は`availability unknown until refresh`と表示し、`N/A`を断定しません。Apply後refreshで`5h xx%`または`5h N/A`になります。7dにも同じ規則を適用します。Contextは常に設定候補で、runtime refreshが有効なContext dataを生成できない場合だけ`Ctx N/A`を使います。

取得できない5hまたは7d行はカード上で捏造せず、引き続き省略します。Resetだけが不正ならそのReset行だけを省略します。公式またはaccount応答が5h windowを返さなくても、5h制限が廃止されたとは断定しません。

### 手動確認

**A. 初期状態:** 変更せず現在の設定を記録します。

```sh
$HOME/.codex/runcat_config.py show
```

**B. Context:** `Edit Settings`で3つのVisible Metrics checkboxをすべて有効にし、`Context`を選択してApplyします。Metrics Barの`Ctx xx%`、カードの`Context Used`、利用可能な5hまたは7d行を確認します。

**C. 7d:** `Show 7d metrics`を有効にし、`7d Remaining`を選択してApplyします。7d dataが利用できる場合、Metrics Barの`7d xx%`を確認します。

**D. availabilityの3状態:** 保存済み設定で5hを表示対象にしたfresh snapshotに5hが無い場合、`5h Remaining — unavailable in latest refresh`を確認し、Apply警告が`5h N/A`に言及することを確認してApplyします。別metricではなく`5h N/A`になることを確認します。次に7dを非表示にしてsnapshotを生成し、UIを開き直して7dを有効にし、`7d Remaining — availability unknown until refresh`を確認します。Apply確認は`Current status: Unknown until refresh`と表示し、`7d N/A`を断定してはいけません。Apply後の新しいrefreshに応じて`7d xx%`または`7d N/A`になることを確認します。data復活後は設定変更なしでpercentageへ自動回復することも確認します。

**E. 表示切替と候補:** `Show 5h metrics`をOFF、`Show 7d metrics`をONにし、Metrics Bar候補が`Context`と`7d Remaining`だけであることを確認します。両groupをONにして3候補、両groupをOFFにして`Context`だけになることを確認します。`Show reset times`をOFFにしてReset行だけが消えることを確認し、最後にすべて再度有効にします。

**F. 現在選択値の非表示:** `7d Remaining`を選択し、UIを開き直して`Show 7d metrics`をOFFにします。Metrics Barから7dが消え、`Context`がdefaultになることを確認します。Apply後に`metricsBar`が`context`であることを確認し、5hでも繰り返します。

**G. Cancel:** Visible Metrics、Metrics Bar、Apply確認で順番に`Cancel`を選択します。操作前後の`show`出力とfile mtimeを比較し、設定とRunCat JSONが変わらず、refreshが実行されないことを確認します。

**H. Reset to Defaults:** `Reset to Defaults`を選択し、確認dialogでも`Reset to Defaults`を選択して、`show`で次を確認します。

```json
{
  "metricsBar": "context",
  "showFiveHour": true,
  "showWeekly": true,
  "showResetTimes": true
}
```

成功時とrefresh失敗時のmessageは次です。

```text
Defaults restored and refresh completed.
```

```text
Defaults were restored, but refresh failed. The existing RunCat JSON was preserved.
```

**I. Refresh Now:** 設定が変わらず、AccountUsage refreshが1回実行されることを確認します。messageは次です。

```text
Refresh completed.
```

```text
Refresh failed. Existing settings and RunCat JSON were not changed.
```

**J. Open RunCat JSON:** 次の既存fileが安全なmode `0600`かつ現在ユーザー所有の通常fileであることを確認し、`Open RunCat JSON`を選択します。

```text
$HOME/.codex/runcat-usage.json
```

成功時は既定applicationで開きます。symlink、不在file、所有者不一致、危険なmodeは拒否します。messageは次です。

```text
RunCat JSON opened.
```

```text
RunCat JSON is unavailable or unsafe.
```

**K. 最終確認:** 次を実行します。

```sh
./scripts/verify.sh
./scripts/verify-launchd.sh
git status --short
```

両verify scriptはread-onlyです。定期jobの待機中は`launchd.state=notrunning`でも正常であり、`launchd.lastExitStatus=0`を確認します。Runtime JSON更新は`$HOME/.codex`配下で行われ、Git変更ではないため、通常利用中の`git status --short`は空です。

### RunCat Neo本体が所有するフッター表示

カードフッターの`最終更新日`／`Last updated`と相対時刻は、RunCat Neo本体が描画・localizeします。これらは本プロジェクトのJSONから読むmetric文字列ではありません。表示言語はRunCat Neo application languageまたはmacOSのapplication別language設定に従い、本JSON producerから制御できません。RunCat Neoを英語にすると、他のRunCat Neo UIも英語になります。日本語設定のMacで次のように表示されることは、runcat-codex-usageの不具合ではなく正常動作です。

```text
最終更新日: 10秒前
```

### 将来のカード内設定ボタン

**現在利用可能:** `./scripts/configure.sh`または`$HOME/.codex/runcat-configure`から外部UIを開き、macOS dialogで上記の操作を利用できます。

**現在利用不可:** カード内gear button（歯車ボタン）は未実装です。現行Custom Metrics schemaには、対応する`actions`、`button`、`settingsURL`、project-defined control、または同等のaction fieldがありません。カードはtitle、symbol、metrics、progress bars、footerだけを描画します。RunCat Neo内から本設定UIを起動できず、後述のcustom URL schemeも現在はinstall・利用できません。

**将来候補:** RunCat Neo側の後方互換なschema／UI拡張により、gear-shaped SF Symbol buttonとして表示する任意の単一settings actionを追加し、次のようなallowlisted URLだけを開く方式が候補です。

```text
runcat-codex-usage://settings
```

RunCat Neoは`arbitrary shell command`（任意shell command）を実行せず、URLを開くだけにします。この案に`command` fieldはなく、actionなしの既存JSONは従来どおり動作します。最初は複数actionではなく単一settings actionで十分です。この案には将来のRunCat Neo側変更と対応する安全なURL handlerが必要であり、本リポジトリでは現在未実装です。

## テスト

通常のPython検証を実行します。

```sh
python3 -m py_compile runcat-account-usage.py runcat_config.py \
  runcat-hook.py runcat-refresh.py test_runcat_usage.py \
  test_runcat_refresh.py test_runcat_config.py test_readme.py
PYTHONDONTWRITEBYTECODE=1 PYTHONWARNINGS=error::ResourceWarning \
  python3 -m unittest -v test_runcat_usage.py test_runcat_refresh.py \
  test_runcat_config.py test_readme.py
```

cacheをworkspace外に置き、macOS標準Python 3.9でも確認します。

```sh
PYTHONPYCACHEPREFIX=/private/tmp/runcat-pycache39 \
  /usr/bin/python3 -m py_compile \
  runcat-account-usage.py runcat_config.py runcat-hook.py \
  runcat-refresh.py test_runcat_usage.py test_runcat_refresh.py \
  test_runcat_config.py test_readme.py

PYTHONPYCACHEPREFIX=/private/tmp/runcat-pycache39 \
PYTHONWARNINGS=error::ResourceWarning \
  /usr/bin/python3 -m unittest -v test_runcat_usage.py \
  test_runcat_refresh.py test_runcat_config.py test_readme.py
```

shell検証と統合テスも実行します。

```sh
/bin/bash -n scripts/*.sh tests/*.sh runcat-configure
/bin/bash tests/test-install-scripts.sh
/bin/bash tests/test-launchd-scripts.sh
git diff --check
```

## インストール、検証、更新

`install.sh`は`$HOME/.codex`を変更する前に全preflight testを実行します。mode `0700`の5つの実行ファイルを原子的に配置し、置換対象と既存設定をバックアップし、SHA-256一致を検証します。空白を含む`HOME`に対応し、同じ内容の再実行は変更しません。設定ファイルは作成・上書きしません。

```sh
./scripts/install.sh --dry-run
./scripts/install.sh
./scripts/verify.sh
```

バックアップ先は次です。

```text
$HOME/.codex/backups/runcat-codex-usage/YYYYmmdd-HHMMSS/
```

`verify.sh`はread-onlyで、実行ファイルのSHA-256とmode、Stopフックのcommandと5秒timeout、設定の安全性、RunCat schemaとversion、残存プロセスがないことを確認します。認証情報、JSON全体、利用率の実値は表示しません。`hooks.json`は自動変更しません。

## 10分ごとのAccountUsage更新

LaunchAgentのインストールと検証は専用scriptだけで行います。

```sh
./scripts/install-launchd.sh
./scripts/verify-launchd.sh
```

Git管理のplistテンプレートはユーザー固有パスを含みません。インストール時に現在の絶対パスを入れ、`plutil -lint`、plistの原子的配置、`launchctl bootstrap`、`launchctl kickstart -k`を実行します。refreshはトランスクリプトとStop payloadを読まず、取得できたAccountUsage行を更新し、最新のModelとContextを保持します。RunCat JSONがない場合は作成せず、foreign JSONを上書きしません。

LaunchAgent操作を変更なしで確認します。

```sh
./scripts/install-launchd.sh --dry-run
./scripts/uninstall-launchd.sh --dry-run
```

実行ファイルとユーザーデータを保持し、LaunchAgentだけを削除します。

```sh
./scripts/uninstall-launchd.sh
```

## アンインストール

LaunchAgentがある場合は先に削除します。通常uninstallは5つの実行ファイルとインストール済み設定ランチャーをバックアップ後に削除し、設定、RunCat JSON、lock、log、`hooks.json`、workspaceを保持します。

```sh
./scripts/uninstall-launchd.sh
./scripts/uninstall.sh
```

`--purge-data`を指定した場合だけ、設定、RunCat JSON、それぞれのlock、account helper logもバックアップ後に削除します。

```sh
./scripts/uninstall.sh --purge-data
```

どちらの動作も変更なしで確認できます。

```sh
./scripts/uninstall.sh --dry-run
./scripts/uninstall.sh --dry-run --purge-data
```

## バックアップからの復旧

scriptが表示したtimestampを使います。`CODEX_HOME`未設定の通常環境では次を実行します。

```sh
CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
BACKUP_TIMESTAMP="YYYYmmdd-HHMMSS"

install -m 700 \
  "$CODEX_HOME/backups/runcat-codex-usage/$BACKUP_TIMESTAMP/runcat-account-usage.py" \
  "$CODEX_HOME/runcat-account-usage.py"
install -m 700 \
  "$CODEX_HOME/backups/runcat-codex-usage/$BACKUP_TIMESTAMP/runcat_config.py" \
  "$CODEX_HOME/runcat_config.py"
install -m 700 \
  "$CODEX_HOME/backups/runcat-codex-usage/$BACKUP_TIMESTAMP/runcat-configure" \
  "$CODEX_HOME/runcat-configure"
install -m 700 \
  "$CODEX_HOME/backups/runcat-codex-usage/$BACKUP_TIMESTAMP/runcat-hook.py" \
  "$CODEX_HOME/runcat-hook.py"
install -m 700 \
  "$CODEX_HOME/backups/runcat-codex-usage/$BACKUP_TIMESTAMP/runcat-refresh.py" \
  "$CODEX_HOME/runcat-refresh.py"
```

設定やその他のpurge済みデータは、`cp -p`で元の相対位置へ戻します。復旧後に`./scripts/verify.sh`を実行します。

## 互換性上の注意

Codex app-server、`account/rateLimits/read`、Stopフック入力、トランスクリプト形式は変更される可能性があります。Codex CLI更新後は生成schemaと全テストを再検証してください。取得失敗時は、既存の正常な高品質JSONを保持します。

LaunchAgentはログイン中ユーザーのGUI domainで動作し、スリープ中やログアウト中は正確な10分間隔で動作しない場合があります。外部設定UIはmacOS標準AppleScript dialogに依存します。RunCat Neo Custom Metrics schemaに`actions`、`button`、`url` fieldがないため、カード内Settingsボタンは保留中です。実装には将来のRunCat Neo側変更が必要であり、現時点で実装済みとは記載しません。

## 謝辞

このプロジェクトは[RunCat Neo](https://github.com/runcat-dev/RunCatNeo)のCustom Metrics機能を利用しています。RunCat Neoと公開されたCustom Metrics interfaceを提供している作者・開発者の皆さまに感謝します。

RunCat NeoはApache License 2.0の下で提供される別プロジェクトです。このリポジトリは独立した非公式連携であり、RunCat Neo開発者、OpenAI、Codexによるサポート、承認、推奨を示すものではありません。
