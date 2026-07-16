# RunCat Codex Usage

[日本語](#日本語) | [English](#english)

# 日本語

RunCat NeoへCodex CLIの利用状況を表示するための、macOS向けStopフックおよびlaunchd定期更新実装です。Stopフックは操作直後に全項目を更新し、LaunchAgentはCodexを操作していない間も10分ごとにAccountUsageだけを更新します。

これは非公式プロジェクトであり、OpenAI、Codex、RunCat Neoの公式プロジェクトではありません。Codex CLI `v0.144.5`で動作確認していますが、app-serverやトランスクリプトの内部形式変更により動作しなくなる可能性があります。利用は自己責任でお願いします。

表示する主な情報は次のとおりです。

- `Model`: Codex Stopフックの入力に含まれるモデル名
- `Context`: Stopフックから渡されたトランスクリプト末尾の`token_count`イベントから算出したコンテキスト使用率。トランスクリプト由来のため、`/status`と完全一致しない場合があります
- `7d`: `codex app-server`の`account/rateLimits/read`から取得したCodex週次枠の残量。使用量ではなく残量を表示します
- `Reset`: 週次枠のリセット日時（JST）
- `Source`: `app-server`または`transcript fallback`の取得元

## ドキュメント

- [MIT License](LICENSE)
- [コントリビューションガイド](CONTRIBUTING.md)
- [セキュリティポリシー](SECURITY.md)

## ファイル構成

- `runcat-account-usage.py`: Codex app-serverをJSON-RPC/JSONLで起動し、`account/rateLimits/read`からCodexの7日枠だけを選択するhelper
- `runcat-hook.py`: Stopフック入力とトランスクリプトを読み、RunCat Neo用JSONを安全に更新するhook本体
- `runcat-refresh.py`: 既存JSONのModelとContextを保持し、AccountUsage由来の7d、Reset、Sourceだけを定期更新するlaunchd用処理
- `test_runcat_usage.py`: 正常系、timeout、プロセス回収、FIFO、巨大トランスクリプト、並列更新、symlink、JSON-RPC検証などのテスト
- `test_runcat_refresh.py`: Model/Context保持、foreign JSON、障害時不変、Stopフックとの並列更新などのテスト
- `scripts/install.sh`: テスト、既存ファイルのバックアップ、原子的なインストール、配置後検証
- `scripts/verify.sh`: 実装、実行コピー、hooks、RunCat JSON、残存プロセスのread-only検証
- `scripts/uninstall.sh`: 実行コピーのバックアップと削除。明示指定時のみRunCatデータも削除
- `scripts/install-launchd.sh`: 現在ユーザー用plistの生成、lint、bootstrap、kickstart、初回更新確認
- `scripts/verify-launchd.sh`: plist、登録状態、10分間隔、最終終了状態、JSON、残存プロセスの検証
- `scripts/uninstall-launchd.sh`: LaunchAgentのbootoutとplist削除。RunCatデータと実行コピーは保持
- `launchd/com.mtkanedigikital.runcat-codex-usage.plist.template`: ユーザー固有パスを含まないLaunchAgentテンプレート
- `tests/test-install-scripts.sh`: 空白を含む一時HOMEを使った配置スクリプト統合テスト
- `tests/test-launchd-scripts.sh`: plistテンプレート、生成lint、dry-run非変更の統合テスト
- `AGENTS.md`: このworkspaceで作業するエージェント向けの言語指定
- `LICENSE`: MIT License
- `CONTRIBUTING.md`: 開発・テスト・機密情報の取り扱い
- `SECURITY.md`: 脆弱性報告時の注意事項

このworkspaceを実装の正本とします。`$HOME/.codex`配下のファイルは実行用コピーであり、Git管理しません。

## 必要環境

- macOS
- Python 3.9以降
- Codex CLI（ログイン済みであること）
- RunCat Neo
- Git

Python標準ライブラリだけを使用します。

## 最短インストール

### 1. リポジトリをclone

```sh
git clone https://github.com/Mtkanedigikital/runcat-codex-usage.git
cd runcat-codex-usage
```

### 2. `hooks.json`へStopフックを追加

> [!WARNING]
> `$HOME/.codex/hooks.json`全体を上書きしないでください。既存の設定を保持したまま、次のStopフックを`hooks`へmergeしてください。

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

### 4. Codex CLIで通常の応答を1回完了

通常のプロンプトを1回完了させ、Stopフックを実行します。`/status`だけではStopフックが実行されない場合があります。Stopフックの完了後に`$HOME/.codex/runcat-usage.json`が生成されます。

### 5. RunCat NeoへJSONを登録

RunCat NeoのCustom Metricsで、次のファイルをローカルJSONのCustom Metricsとして登録します。

```text
$HOME/.codex/runcat-usage.json
```

### 6. 動作確認

```sh
./scripts/verify.sh
```

### 7. 10分ごとの更新を有効化する（任意）

```sh
./scripts/install-launchd.sh
./scripts/verify-launchd.sh
```

StopフックだけでもCodexの応答終了時に全項目が更新されます。LaunchAgentは、Codexを操作していない間のAccountUsage更新を10分ごとに補完します。LaunchAgentの導入は任意です。

### 8. RunCatで表示を確認

- `Model`: Stopフックが受け取ったモデル名
- `Context`: トランスクリプト由来のコンテキスト使用率
- `7d`: 週次枠の残量
- `Reset`: 週次枠のリセット日時（JST）
- `Source`: 利用率の取得元

詳しい手順は、[詳細なインストールと更新](#インストールと更新)、[実運用検証](#実運用検証)、[LaunchAgent](#10分ごとのaccountusage更新)、[アンインストール](#アンインストール)、[バックアップからの復旧](#バックアップからの復旧)を参照してください。

## 設計と安全性

この実装は認証トークンや`$HOME/.codex/auth.json`を直接読みません。ログイン済みCodex CLIのapp-serverをstdioで起動し、必要な利用率だけを取り出します。app-serverのstderr、認証情報、AccountUsageの生payloadはRunCat JSONやログへ出力せず、AccountUsageのpayloadを外部サービスへ送信しません。

主な保護機構は次のとおりです。

- Stopフック全体に`time.monotonic()`による絶対deadlineを設定し、5秒の外側timeoutより前に終了
- トランスクリプトは通常ファイルだけを対象にし、末尾の有界範囲だけを解析
- helperとapp-serverを隔離プロセスグループで管理し、正常終了・異常終了・timeoutのいずれでも終了と回収を実施
- 出力先と同じディレクトリに一時ファイルを作り、`os.replace`で原子的にJSONを更新
- 別inodeのlockファイルと`fcntl.flock`で書込み直前だけ排他制御
- `app-server > transcript fallback > 情報なし`の品質順位と取得時刻を比較し、古い値や低品質値による上書きを防止
- launchd refreshも同じlock、品質順位、取得時刻判定を使い、書込み直前の最新JSONからModelとContextを引き継ぐ
- `producer`と`producerVersion`で出力ファイルを識別し、別用途JSONを上書きしない
- ログと出力ファイルで通常ファイル、所有者、権限、symlinkを検証

## RunCat JSON形式

現在の出力形式は`producerVersion=2`です。RunCat Neoが使用するフィールドに、所有識別・品質・観測時刻を加えています。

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
    {"title": "Context", "formattedValue": "25%", "normalizedValue": 0.25},
    {"title": "7d", "formattedValue": "80%", "normalizedValue": 0.8},
    {"title": "Reset", "formattedValue": "2026-01-01 00:00 JST"},
    {"title": "Source", "formattedValue": "app-server"}
  ],
  "metricsBarValue": "7d 80%",
  "lastUpdatedDate": "2026-01-01T00:00:00Z"
}
```

## テスト

Homebrew Pythonなど、通常の`python3`で実行します。

```sh
python3 -m py_compile runcat-account-usage.py runcat-hook.py runcat-refresh.py \
  test_runcat_usage.py test_runcat_refresh.py
PYTHONDONTWRITEBYTECODE=1 PYTHONWARNINGS=error::ResourceWarning \
  python3 -m unittest -v test_runcat_usage.py test_runcat_refresh.py
```

macOS標準Python 3.9でも確認します。`PYTHONPYCACHEPREFIX`はworkspace外への不要なキャッシュ生成を避けるために指定しています。

```sh
PYTHONPYCACHEPREFIX=/private/tmp/runcat-pycache39 \
  /usr/bin/python3 -m py_compile \
  runcat-account-usage.py runcat-hook.py runcat-refresh.py \
  test_runcat_usage.py test_runcat_refresh.py

PYTHONPYCACHEPREFIX=/private/tmp/runcat-pycache39 \
PYTHONWARNINGS=error::ResourceWarning \
  /usr/bin/python3 -m unittest -v test_runcat_usage.py test_runcat_refresh.py
```

配置スクリプトの統合テストも実行します。`verify.sh`がプロセス一覧を確認するため、実行環境によっては`ps`の許可が必要です。

```sh
/bin/bash -n scripts/install.sh scripts/verify.sh scripts/uninstall.sh \
  scripts/install-launchd.sh scripts/verify-launchd.sh \
  scripts/uninstall-launchd.sh tests/test-install-scripts.sh \
  tests/test-launchd-scripts.sh
/bin/bash tests/test-install-scripts.sh
/bin/bash tests/test-launchd-scripts.sh
```

## インストールと更新

workspaceが常に実装の正本です。`install.sh`はworkspace側の構文チェックと全Pythonテストを先に実行し、成功した場合だけ`$HOME/.codex`の実行コピーを更新します。

```sh
./scripts/install.sh
```

既存の実行コピーは、更新前に次の形式でバックアップされます。

```text
$HOME/.codex/backups/runcat-codex-usage/YYYYmmdd-HHMMSS/
```

`runcat-account-usage.py`、`runcat-hook.py`、`runcat-refresh.py`は`0700`で配置されます。同じディレクトリ内の一時ファイルを経由して置換し、配置後にworkspaceとのSHA-256一致を確認します。同じ内容・権限での再実行は安全に終了します。通常の`install.sh`はLaunchAgentの登録やlaunchctl操作を行いません。

変更予定だけを確認する場合は`--dry-run`を使います。事前テストとhooks検証はdry-runでも実行されます。

```sh
./scripts/install.sh --dry-run
```

`hooks.json`は自動変更しません。次のStopフックが存在しない場合、`install.sh`は設定例を表示し、実行コピーを変更せず終了します。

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

RunCat Neoには、デフォルト出力先の`$HOME/.codex/runcat-usage.json`をカスタムメトリクスとして指定します。

## 実運用検証

```sh
./scripts/verify.sh
```

`verify.sh`はread-onlyで次を確認し、認証情報やJSON全体は表示しません。

- workspaceと実行コピーのSHA-256一致
- 実行コピーの`0700`権限
- Stopフックのcommandと5秒timeout
- RunCat JSONの構文、`producerVersion=2`、品質、表示値、更新日時
- app-server、helper、hook、refreshの残存プロセスがないこと

LaunchAgentの未登録は通常の`verify.sh`ではエラーにしません。

## 10分ごとのAccountUsage更新

実行コピーとStopフックを検証した後、LaunchAgentをインストールします。

```sh
./scripts/install-launchd.sh
```

次の設定が生成されます。

- Label: `com.mtkanedigikital.runcat-codex-usage`
- 配置先: `$HOME/Library/LaunchAgents/com.mtkanedigikital.runcat-codex-usage.plist`
- `RunAtLoad=true`
- `StartInterval=600`
- Python: `/usr/bin/python3`
- refresh: `$HOME/.codex/runcat-refresh.py`の絶対パス
- Codex CLI: インストール時に検出した`codex`の絶対パス
- stdout/stderr: `/dev/null`

Git管理するplistテンプレートにはユーザー固有パスを含めません。`install-launchd.sh`が現在ユーザーの絶対パスを埋め、`plutil -lint`、原子的配置、`launchctl bootstrap`、`launchctl kickstart -k`、初回更新確認を行います。再実行時は既存登録を安全にbootoutして再登録します。

定期refreshはトランスクリプトやStop payloadを読みません。有効な既存の`producerVersion=2` JSONがある場合だけ、app-serverのAccountUsageから7d、Reset、Source、`lastUpdatedDate`、`metricsBarValue`と競合制御用メタデータを更新します。ModelとContextは書込み直前の既存JSONから保持します。既存JSONがない、foreign JSONである、またはapp-server取得に失敗した場合は新規作成・上書きしません。

登録状態をread-onlyで確認します。

```sh
./scripts/verify-launchd.sh
```

plist生成とlaunchctl操作の予定だけを確認する場合は次を使います。

```sh
./scripts/install-launchd.sh --dry-run
./scripts/uninstall-launchd.sh --dry-run
```

LaunchAgentだけを停止・削除し、RunCat JSON、ログ、実行Pythonを保持する場合は次を実行します。

```sh
./scripts/uninstall-launchd.sh
```

## アンインストール

実行コピーだけをバックアップして削除します。workspace、`hooks.json`、RunCat JSON、ログは保持されます。

LaunchAgentが登録済みの場合は、先に`./scripts/uninstall-launchd.sh`を実行してください。通常の`uninstall.sh`は勝手にlaunchctl操作を行わず、登録またはplistを検出すると案内して停止します。

```sh
./scripts/uninstall.sh
```

RunCat JSON、lock、account helperログも削除する場合だけ`--purge-data`を明示します。

```sh
./scripts/uninstall.sh --purge-data
```

削除予定だけを確認する場合は次のように実行します。

```sh
./scripts/uninstall.sh --dry-run
./scripts/uninstall.sh --dry-run --purge-data
```

## バックアップからの復旧

各スクリプトが表示したtimestampのバックアップを指定し、実行コピーを戻します。`CODEX_HOME`を設定していない通常環境では、先に次を設定します。

```sh
CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
BACKUP_TIMESTAMP="YYYYmmdd-HHMMSS"

install -m 700 \
  "$CODEX_HOME/backups/runcat-codex-usage/$BACKUP_TIMESTAMP/runcat-account-usage.py" \
  "$CODEX_HOME/runcat-account-usage.py"
install -m 700 \
  "$CODEX_HOME/backups/runcat-codex-usage/$BACKUP_TIMESTAMP/runcat-hook.py" \
  "$CODEX_HOME/runcat-hook.py"
install -m 700 \
  "$CODEX_HOME/backups/runcat-codex-usage/$BACKUP_TIMESTAMP/runcat-refresh.py" \
  "$CODEX_HOME/runcat-refresh.py"
```

`--purge-data`のバックアップからJSONやログを戻す場合は、元の相対位置へ`cp -p`で戻してください。スクリプトが失敗した場合は表示されたバックアップを使い、復旧後に`./scripts/verify.sh`を実行します。

## 互換性上の注意

Codex app-serverとトランスクリプト形式は将来変更される可能性があります。Codex CLI更新後は、生成schema、`account/rateLimits/read`のresponse、Stopフック入力、全テストを再検証してください。取得不能時は、既存の正常な高品質JSONを保持する設計です。

LaunchAgentはログイン中ユーザーのGUIドメインで動作します。ログアウト中やMacのスリープ中には10分間隔どおりに実行されない場合があります。Codex CLIやapp-serverの形式変更後は、Stopフックと定期refreshの両方を再検証してください。

## 謝辞

このプロジェクトは、[RunCat Neo](https://github.com/runcat-dev/RunCatNeo)のCustom Metrics機能を利用しています。RunCat Neoと、公開されたCustom Metricsの仕組みを提供している作者・開発者の皆さまに感謝します。

RunCat NeoはApache License 2.0の下で提供される別プロジェクトです。このリポジトリは独立した非公式連携であり、RunCat Neo開発者による公式サポート、承認、推奨を示すものではありません。また、OpenAIやCodexの公式プロジェクトでもありません。

---

# English

This project provides a macOS Stop hook and a periodic launchd refresh that display Codex CLI usage information in RunCat Neo. The Stop hook refreshes every metric immediately after a Codex response completes, while the LaunchAgent refreshes AccountUsage every 10 minutes even when Codex is idle.

This is an unofficial project. It is not an official project of OpenAI, Codex, or RunCat Neo, and it is not affiliated with, endorsed by, or officially supported by them or by the RunCat Neo developers. It has been tested with Codex CLI `v0.144.5`, but changes to the internal app-server or transcript formats may break it. Use it at your own risk.

The main displayed metrics are:

- `Model`: The model name included in the Codex Stop hook input
- `Context`: The context usage percentage calculated from the final `token_count` event in the transcript passed to the Stop hook. Because it is transcript-derived, it may not exactly match `/status`
- `7d`: The remaining percentage of the Codex weekly limit obtained from `account/rateLimits/read` through `codex app-server`. This is remaining capacity, not consumed usage
- `Reset`: The weekly limit reset time in JST
- `Source`: The source of the usage data, either `app-server` or `transcript fallback`

## Documentation

- [MIT License](LICENSE)
- [Contributing Guide](CONTRIBUTING.md)
- [Security Policy](SECURITY.md)

## File Layout

- `runcat-account-usage.py`: A helper that starts Codex app-server over JSON-RPC/JSONL and selects only the Codex 7-day window from `account/rateLimits/read`
- `runcat-hook.py`: The main hook that reads the Stop hook input and transcript, then safely updates the RunCat Neo JSON
- `runcat-refresh.py`: The launchd task that preserves Model and Context from the existing JSON while periodically updating only 7d, Reset, and Source from AccountUsage
- `test_runcat_usage.py`: Tests for normal operation, timeouts, process reaping, FIFOs, large transcripts, concurrent updates, symlinks, JSON-RPC validation, and related behavior
- `test_runcat_refresh.py`: Tests for Model/Context preservation, foreign JSON, failure-safe behavior, and concurrent updates with the Stop hook
- `scripts/install.sh`: Tests, backup of existing files, atomic installation, and post-installation verification
- `scripts/verify.sh`: Read-only verification of the implementation, installed copies, hooks, RunCat JSON, and residual processes
- `scripts/uninstall.sh`: Backup and removal of installed copies; RunCat data is removed only when explicitly requested
- `scripts/install-launchd.sh`: Generation, linting, bootstrap, kickstart, and initial refresh verification of the current user's plist
- `scripts/verify-launchd.sh`: Verification of the plist, registration, 10-minute interval, last exit status, JSON, and residual processes
- `scripts/uninstall-launchd.sh`: LaunchAgent bootout and plist removal while preserving RunCat data and installed Python files
- `launchd/com.mtkanedigikital.runcat-codex-usage.plist.template`: LaunchAgent template without user-specific paths
- `tests/test-install-scripts.sh`: Installation-script integration tests using a temporary HOME containing spaces
- `tests/test-launchd-scripts.sh`: Integration tests for the plist template, generated plist linting, and non-mutating dry runs
- `AGENTS.md`: Language instructions for agents working in this workspace
- `LICENSE`: MIT License
- `CONTRIBUTING.md`: Development, testing, and handling of sensitive information
- `SECURITY.md`: Guidance for reporting vulnerabilities

This workspace is the source of truth for the implementation. Files under `$HOME/.codex` are runtime copies and are not tracked by Git.

## Requirements

- macOS
- Python 3.9 or later
- Codex CLI, already signed in
- RunCat Neo
- Git

Only the Python standard library is used.

## Quick Installation

### 1. Clone the repository

```sh
git clone https://github.com/Mtkanedigikital/runcat-codex-usage.git
cd runcat-codex-usage
```

### 2. Add the Stop hook to `hooks.json`

> [!WARNING]
> Do not overwrite the entire `$HOME/.codex/hooks.json` file. Preserve the existing configuration and merge the following Stop hook into `hooks`.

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

### 3. Install the runtime files

```sh
./scripts/install.sh
```

### 4. Complete one normal Codex CLI response

Complete one normal prompt so that the Stop hook runs. Using `/status` alone may not trigger the Stop hook. After the Stop hook completes, `$HOME/.codex/runcat-usage.json` is created.

### 5. Register the JSON with RunCat Neo

In RunCat Neo Custom Metrics, register the following file as a local JSON Custom Metric:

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

The Stop hook alone updates all metrics whenever a Codex response completes. The LaunchAgent supplements this by refreshing AccountUsage every 10 minutes while Codex is idle. Installing the LaunchAgent is optional.

### 8. Check the RunCat display

- `Model`: Model name received by the Stop hook
- `Context`: Transcript-derived context usage percentage
- `7d`: Remaining percentage of the weekly limit
- `Reset`: Weekly limit reset time in JST
- `Source`: Source of the usage data

For more information, see [Detailed Installation and Updates](#installation-and-updates), [Runtime Verification](#runtime-verification), [LaunchAgent](#10-minute-accountusage-refresh), [Uninstallation](#uninstallation), and [Restoring from a Backup](#restoring-from-a-backup).

## Design and Security

This implementation does not directly read authentication tokens or `$HOME/.codex/auth.json`. It starts the signed-in Codex CLI app-server over stdio and extracts only the required usage values. It does not write app-server stderr, credentials, or raw AccountUsage payloads to the RunCat JSON or logs, and it does not send AccountUsage payloads to external services.

The main safeguards are:

- An absolute deadline based on `time.monotonic()` covers the entire Stop hook and finishes before the outer 5-second timeout
- Only regular transcript files are accepted, and only a bounded tail section is parsed
- The helper and app-server run in isolated process groups and are terminated and reaped after success, failure, or timeout
- A temporary file is created in the output directory and atomically replaces the JSON with `os.replace`
- A lock file on a separate inode and `fcntl.flock` provide exclusive access only immediately before writing
- Quality ordering (`app-server > transcript fallback > no data`) and observation times prevent older or lower-quality values from overwriting better data
- The launchd refresh uses the same lock, quality ordering, and observation-time checks, and it preserves Model and Context from the latest JSON immediately before writing
- `producer` and `producerVersion` identify the output so that unrelated JSON files are not overwritten
- Logs and output files are checked for regular-file type, owner, permissions, and symlinks

## RunCat JSON Format

The current output format uses `producerVersion=2`. It adds producer identity, data quality, and observation time to the fields consumed by RunCat Neo.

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
    {"title": "Context", "formattedValue": "25%", "normalizedValue": 0.25},
    {"title": "7d", "formattedValue": "80%", "normalizedValue": 0.8},
    {"title": "Reset", "formattedValue": "2026-01-01 00:00 JST"},
    {"title": "Source", "formattedValue": "app-server"}
  ],
  "metricsBarValue": "7d 80%",
  "lastUpdatedDate": "2026-01-01T00:00:00Z"
}
```

## Tests

Run the tests with the normal `python3`, such as a Homebrew Python installation.

```sh
python3 -m py_compile runcat-account-usage.py runcat-hook.py runcat-refresh.py \
  test_runcat_usage.py test_runcat_refresh.py
PYTHONDONTWRITEBYTECODE=1 PYTHONWARNINGS=error::ResourceWarning \
  python3 -m unittest -v test_runcat_usage.py test_runcat_refresh.py
```

Also verify with the macOS system Python 3.9. `PYTHONPYCACHEPREFIX` keeps unnecessary cache files outside the workspace.

```sh
PYTHONPYCACHEPREFIX=/private/tmp/runcat-pycache39 \
  /usr/bin/python3 -m py_compile \
  runcat-account-usage.py runcat-hook.py runcat-refresh.py \
  test_runcat_usage.py test_runcat_refresh.py

PYTHONPYCACHEPREFIX=/private/tmp/runcat-pycache39 \
PYTHONWARNINGS=error::ResourceWarning \
  /usr/bin/python3 -m unittest -v test_runcat_usage.py test_runcat_refresh.py
```

Run the installation-script integration tests as well. Because `verify.sh` inspects the process list, some environments may require permission to run `ps`.

```sh
/bin/bash -n scripts/install.sh scripts/verify.sh scripts/uninstall.sh \
  scripts/install-launchd.sh scripts/verify-launchd.sh \
  scripts/uninstall-launchd.sh tests/test-install-scripts.sh \
  tests/test-launchd-scripts.sh
/bin/bash tests/test-install-scripts.sh
/bin/bash tests/test-launchd-scripts.sh
```

## Installation and Updates

The workspace is always the source of truth. `install.sh` first runs syntax checks and all Python tests in the workspace. Only after they pass does it update the runtime copies under `$HOME/.codex`.

```sh
./scripts/install.sh
```

Existing runtime copies are backed up in this format before an update:

```text
$HOME/.codex/backups/runcat-codex-usage/YYYYmmdd-HHMMSS/
```

`runcat-account-usage.py`, `runcat-hook.py`, and `runcat-refresh.py` are installed with mode `0700`. Each file is written through a temporary file in the same directory and then verified against the workspace SHA-256. Re-running the installer with identical content and permissions exits safely. The normal `install.sh` does not register a LaunchAgent or run launchctl commands.

Use `--dry-run` to preview planned changes. Preflight tests and hook verification still run during a dry run.

```sh
./scripts/install.sh --dry-run
```

`hooks.json` is never modified automatically. If the following Stop hook is missing, `install.sh` prints this example and exits without modifying the runtime copies.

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

Configure RunCat Neo Custom Metrics to use the default output file at `$HOME/.codex/runcat-usage.json`.

## Runtime Verification

```sh
./scripts/verify.sh
```

`verify.sh` performs these read-only checks without displaying credentials or the complete JSON:

- SHA-256 equality between the workspace and runtime copies
- Mode `0700` on the runtime copies
- Stop hook command and 5-second timeout
- RunCat JSON syntax, `producerVersion=2`, quality, display values, and update time
- No residual app-server, helper, hook, or refresh process

An unregistered LaunchAgent is not an error for the normal `verify.sh`.

## 10-Minute AccountUsage Refresh

After verifying the runtime copies and Stop hook, install the LaunchAgent:

```sh
./scripts/install-launchd.sh
```

The generated configuration contains:

- Label: `com.mtkanedigikital.runcat-codex-usage`
- Location: `$HOME/Library/LaunchAgents/com.mtkanedigikital.runcat-codex-usage.plist`
- `RunAtLoad=true`
- `StartInterval=600`
- Python: `/usr/bin/python3`
- Refresh script: the absolute path to `$HOME/.codex/runcat-refresh.py`
- Codex CLI: the absolute path to `codex` detected during installation
- stdout/stderr: `/dev/null`

The tracked plist template contains no user-specific paths. `install-launchd.sh` fills in the current user's absolute paths, runs `plutil -lint`, installs the plist atomically, runs `launchctl bootstrap` and `launchctl kickstart -k`, and verifies the initial refresh. When re-run, it safely boots out the existing registration before registering it again.

The periodic refresh does not read transcripts or Stop payloads. Only when a valid existing `producerVersion=2` JSON is present does it update 7d, Reset, Source, `lastUpdatedDate`, `metricsBarValue`, and concurrency-control metadata from app-server AccountUsage. It preserves Model and Context from the existing JSON immediately before writing. If the JSON is missing, belongs to another producer, or app-server retrieval fails, it does not create or overwrite the file.

Verify the registration with this read-only command:

```sh
./scripts/verify-launchd.sh
```

Preview plist generation and launchctl operations without applying them:

```sh
./scripts/install-launchd.sh --dry-run
./scripts/uninstall-launchd.sh --dry-run
```

To stop and remove only the LaunchAgent while preserving the RunCat JSON, logs, and installed Python files, run:

```sh
./scripts/uninstall-launchd.sh
```

## Uninstallation

This backs up and removes only the runtime copies. The workspace, `hooks.json`, RunCat JSON, and logs are preserved.

If the LaunchAgent is registered, run `./scripts/uninstall-launchd.sh` first. The normal `uninstall.sh` does not run launchctl commands automatically; it detects the registration or plist, prints guidance, and stops.

```sh
./scripts/uninstall.sh
```

Specify `--purge-data` only when you also want to remove the RunCat JSON, lock, and account helper log.

```sh
./scripts/uninstall.sh --purge-data
```

Preview removal with:

```sh
./scripts/uninstall.sh --dry-run
./scripts/uninstall.sh --dry-run --purge-data
```

## Restoring from a Backup

Use the timestamp printed by the scripts to restore the runtime copies. In a normal environment where `CODEX_HOME` is not already set, define it first:

```sh
CODEX_HOME="${CODEX_HOME:-$HOME/.codex}"
BACKUP_TIMESTAMP="YYYYmmdd-HHMMSS"

install -m 700 \
  "$CODEX_HOME/backups/runcat-codex-usage/$BACKUP_TIMESTAMP/runcat-account-usage.py" \
  "$CODEX_HOME/runcat-account-usage.py"
install -m 700 \
  "$CODEX_HOME/backups/runcat-codex-usage/$BACKUP_TIMESTAMP/runcat-hook.py" \
  "$CODEX_HOME/runcat-hook.py"
install -m 700 \
  "$CODEX_HOME/backups/runcat-codex-usage/$BACKUP_TIMESTAMP/runcat-refresh.py" \
  "$CODEX_HOME/runcat-refresh.py"
```

To restore JSON or logs from a `--purge-data` backup, copy them back to their original relative locations with `cp -p`. If a script fails, use the backup path it printed and run `./scripts/verify.sh` after restoring.

## Compatibility Notes

The Codex app-server and transcript formats may change in the future. After a Codex CLI update, revalidate the generated schema, the `account/rateLimits/read` response, the Stop hook input, and all tests. If retrieval fails, the implementation preserves the existing valid, higher-quality JSON.

The LaunchAgent runs in the GUI domain of the signed-in user. It may not run at exact 10-minute intervals while the user is signed out or the Mac is asleep. After Codex CLI or app-server format changes, revalidate both the Stop hook and periodic refresh.

## Acknowledgements

This project uses the Custom Metrics feature provided by [RunCat Neo](https://github.com/runcat-dev/RunCatNeo). Thanks to the RunCat Neo developers for providing RunCat Neo and its documented Custom Metrics interface.

RunCat Neo is a separate project distributed under the Apache License 2.0. This repository is an independent, unofficial integration and is not affiliated with, endorsed by, recommended by, or officially supported by the RunCat Neo developers. It is also not an official OpenAI or Codex project.
