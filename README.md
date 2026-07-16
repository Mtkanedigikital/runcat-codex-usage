# RunCat Codex Usage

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

Python標準ライブラリだけを使用します。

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
