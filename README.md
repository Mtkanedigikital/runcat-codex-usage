# RunCat Codex Usage

English | [日本語](#日本語)

# English

This project provides a macOS Stop hook and periodic launchd refresh that display Codex CLI usage information in RunCat Neo. The Stop hook updates all available fields after a Codex response; the optional LaunchAgent refreshes AccountUsage every 10 minutes while Codex is idle.

This is an independent, unofficial project. It is not affiliated with, endorsed by, or officially supported by OpenAI, Codex, RunCat Neo, or the RunCat Neo developers. It has been tested with Codex CLI `v0.144.5`, but internal app-server or transcript changes may break it. Use it at your own risk.

This is not a replacement for the [official Codex sample](https://github.com/runcat-dev/RunCatNeo/tree/main/docs/samples/codex). It is an unofficial extended integration that adds weekly remaining capacity, reset times, background refresh, a configuration UI, and operational safety controls.

The default card shows every available row:

- `Model`: model name from the Codex Stop hook input
- `Context Used`: context usage calculated from the final transcript `token_count`; it may not exactly match `/status`
- `5h Remaining`: remaining capacity in the Codex approximately five-hour window
- `5h Reset`: five-hour reset time in JST
- `7d Remaining`: remaining capacity in the Codex approximately seven-day window
- `7d Reset`: weekly reset time in JST
- `Source`: `app-server` or `transcript fallback`

Both 5h and 7d values are remaining capacity, not consumed usage. Unavailable values are omitted instead of being fabricated.

## Documentation

- [MIT License](LICENSE)
- [Contributing Guide](CONTRIBUTING.md)
- [Security Policy](SECURITY.md)

## File Layout

- `runcat-account-usage.py`: securely queries `account/rateLimits/read`, selects only the Codex bucket, and identifies 5h and 7d windows by duration
- `runcat_config.py`: validates, reads, atomically saves, and applies settings; it also implements the settings CLI and macOS dialog flow
- `runcat-configure`: installed launcher for the external settings UI
- `runcat-hook.py`: reads the Stop hook input and transcript, then safely updates RunCat JSON
- `runcat-refresh.py`: periodically refreshes AccountUsage while preserving the latest Model and Context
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
- Codex CLI, already signed in
- RunCat Neo
- Git

Only the Python standard library and built-in macOS tools are used. Xcode, third-party Python packages, and a local web server are not required.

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

The English-only external UI supports Metrics Bar selection, visibility toggles, Apply, Reset to Defaults, Refresh Now, Open RunCat JSON, and Cancel. The RunCat Neo Custom Metrics schema does not currently define `actions`, `button`, or `url` fields for opening this UI, so there is no in-card Settings button.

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

The format remains `producerVersion=2`. The new rows are additive, existing owned version 2 snapshots migrate safely on the next hook or refresh, and foreign JSON is still rejected; no version increase is required.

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
    {"title": "5h Reset", "formattedValue": "20:15 JST"},
    {"title": "7d Remaining", "formattedValue": "46%", "normalizedValue": 0.46},
    {"title": "7d Reset", "formattedValue": "Jul 23 14:37 JST"},
    {"title": "Source", "formattedValue": "app-server"}
  ],
  "metricsBarValue": "Ctx 54%",
  "lastUpdatedDate": "2026-01-01T00:00:00Z"
}
```

## Settings

The optional settings file is `$HOME/.codex/runcat-codex-usage-config.json`. If it is absent, broken, unsafe, or contains invalid known values, safe defaults are used. Unknown keys are ignored for forward compatibility. Saves use mode `0600`, a dedicated lock, and atomic replacement.

```json
{
  "metricsBar": "context",
  "showFiveHour": true,
  "showWeekly": true,
  "showResetTimes": true
}
```

`metricsBar` accepts only `context`, `five_hour`, or `weekly`. The short bar values are `Ctx 54%`, `5h 82%`, and `7d 46%`; automatic switching and language settings are not implemented.

If the selected value is unavailable, fallback order is:

1. selected value
2. Context
3. 5h
4. 7d
5. omit `metricsBarValue` when none is available

Every fallback retains its `Ctx`, `5h`, or `7d` prefix so its meaning never changes silently. Hidden windows are not eligible until shown again.

The UI saves through `runcat_config.py`, never constructs JSON in shell or AppleScript, and runs one safe refresh after Apply or Reset to Defaults. Cancel makes no change. Open RunCat JSON accepts only an existing user-owned regular file. The UI does not listen on a network port, start HTTP, evaluate user input as shell, or provide arbitrary command execution.

The same settings can be applied non-interactively:

```sh
$HOME/.codex/runcat_config.py set \
  --metrics-bar context \
  --show-five-hour true \
  --show-weekly true \
  --show-reset-times true
```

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

これは独立した非公式プロジェクトです。OpenAI、Codex、RunCat Neo、RunCat Neo開発者との提携、承認、公式サポートはありません。Codex CLI `v0.144.5`で動作確認していますが、app-serverやトランスクリプトの内部変更により動作しなくなる可能性があります。利用は自己責任でお願いします。

これは[公式Codexサンプル](https://github.com/runcat-dev/RunCatNeo/tree/main/docs/samples/codex)の置換ではなく、weekly remaining（週次残量）、reset time（リセット時刻）、background refresh（バックグラウンド更新）、configuration UI（設定UI）、operational safety（運用上の安全対策）を追加するunofficial extended integrationです。

初期設定のカードは、取得できた次の行を表示します。

- `Model`: Codex Stopフック入力のモデル名
- `Context Used`: トランスクリプト最後の`token_count`から算出するコンテキスト使用率。`/status`と完全に一致しない場合があります
- `5h Remaining`: Codexの約5時間枠の残量
- `5h Reset`: 5時間枠のリセット時刻（JST）
- `7d Remaining`: Codexの約7日間枠の残量
- `7d Reset`: 週次枠のリセット時刻（JST）
- `Source`: `app-server`または`transcript fallback`

5hと7dはどちらも使用済み率ではなく残量です。取得できない値は虚偽の値を表示せず、行自体を省略します。

## ドキュメント

- [MIT License](LICENSE)
- [Contributing Guide](CONTRIBUTING.md)
- [Security Policy](SECURITY.md)

## ファイル構成

- `runcat-account-usage.py`: `account/rateLimits/read`を安全に呼び出し、Codex bucketだけを対象にdurationから5hと7dを識別
- `runcat_config.py`: 設定の検証、読込み、原子的保存、適用、設定CLI、macOSダイアログを実装
- `runcat-configure`: 外部設定UIのインストール済みランチャー
- `runcat-hook.py`: Stopフック入力とトランスクリプトを読み、RunCat JSONを安全に更新
- `runcat-refresh.py`: 最新のModelとContextを保持してAccountUsageを定期更新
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
- ログイン済みCodex CLI
- RunCat Neo
- Git

Python標準ライブラリとmacOS標準ツールだけを使用します。Xcode、外部Pythonパッケージ、ローカルWebサーバーは不要です。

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

英語のみの外部UIで、Metrics Bar選択、表示切替、Apply、Reset to Defaults、Refresh Now、Open RunCat JSON、Cancelを操作できます。現行のRunCat Neo Custom Metrics schemaには、このUIを開く`actions`、`button`、`url` fieldが定義されていないため、カード内Settingsボタンはありません。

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

形式は`producerVersion=2`のままです。新しい行は追加的で、既存の所有済みversion 2 snapshotは次のhookまたはrefreshで安全に移行でき、foreign JSONは引き続き拒否するため、version増加は不要です。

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
    {"title": "5h Reset", "formattedValue": "20:15 JST"},
    {"title": "7d Remaining", "formattedValue": "46%", "normalizedValue": 0.46},
    {"title": "7d Reset", "formattedValue": "Jul 23 14:37 JST"},
    {"title": "Source", "formattedValue": "app-server"}
  ],
  "metricsBarValue": "Ctx 54%",
  "lastUpdatedDate": "2026-01-01T00:00:00Z"
}
```

## 設定

任意の設定ファイルは`$HOME/.codex/runcat-codex-usage-config.json`です。未作成、破損、危険なファイル、または既知キーの不正値の場合は、安全な初期値を使います。未知キーは将来互換性のため無視します。保存はmode `0600`、専用lock、原子的置換を使います。

```json
{
  "metricsBar": "context",
  "showFiveHour": true,
  "showWeekly": true,
  "showResetTimes": true
}
```

`metricsBar`は`context`、`five_hour`、`weekly`のみを受け付けます。短い表示は`Ctx 54%`、`5h 82%`、`7d 46%`です。自動切替と言語設定は実装しません。

選択した値が取得できない場合のfallback順は次のとおりです。

1. 選択した値
2. Context
3. 5h
4. 7d
5. 利用できる値がなければ`metricsBarValue`を省略

fallback後も`Ctx`、`5h`、`7d`のprefixを保ち、意味が無言で変わらないようにします。非表示のwindowは再表示するまfallback対象になりません。

UIは`runcat_config.py`を通じて保存し、shellやAppleScriptでJSONを組み立てません。ApplyまたはReset to Defaults後に安全なrefreshを1回実行します。Cancelは変更しません。Open RunCat JSONは既存のユーザー所有通常ファイルだけを対象にします。外部listen、HTTP起動、ユーザー入力のshell評価、任意コマンド実行は行いません。

同じ設定を非対話で適用できます。

```sh
$HOME/.codex/runcat_config.py set \
  --metrics-bar context \
  --show-five-hour true \
  --show-weekly true \
  --show-reset-times true
```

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
