# RunCat Codex Usage

RunCat NeoへCodex CLIの利用状況を表示するための、macOS向けStopフック実装です。

表示する主な情報は次のとおりです。

- `Model`: Codex Stopフックの入力に含まれるモデル名
- `Context`: Stopフックから渡されたトランスクリプト末尾の`token_count`イベントから算出したコンテキスト使用率
- `7d`: `codex app-server`の`account/rateLimits/read`から取得したCodex週次枠の残量。使用量ではなく残量を表示します
- `Reset`: 週次枠のリセット日時（JST）
- `Source`: `app-server`または`transcript fallback`の取得元

## ファイル構成

- `runcat-account-usage.py`: Codex app-serverをJSON-RPC/JSONLで起動し、`account/rateLimits/read`からCodexの7日枠だけを選択するhelper
- `runcat-hook.py`: Stopフック入力とトランスクリプトを読み、RunCat Neo用JSONを安全に更新するhook本体
- `test_runcat_usage.py`: 正常系、timeout、プロセス回収、FIFO、巨大トランスクリプト、並列更新、symlink、JSON-RPC検証などのテスト
- `AGENTS.md`: このworkspaceで作業するエージェント向けの言語指定

このworkspaceを実装の正本とします。`~/.codex`配下のファイルは実行用コピーであり、Git管理しません。

## 必要環境

- macOS
- Python 3.9以降
- Codex CLI（ログイン済みであること）
- RunCat Neo

Python標準ライブラリだけを使用します。

## 設計と安全性

この実装は認証トークンや`~/.codex/auth.json`を直接読みません。ログイン済みCodex CLIのapp-serverを公式のstdioインターフェースで起動し、必要な利用率だけを取り出します。app-serverのstderr、認証情報、AccountUsageの生payloadはRunCat JSONやログへ出力しません。

主な保護機構は次のとおりです。

- Stopフック全体に`time.monotonic()`による絶対deadlineを設定し、5秒の外側timeoutより前に終了
- トランスクリプトは通常ファイルだけを対象にし、末尾の有界範囲だけを解析
- helperとapp-serverを隔離プロセスグループで管理し、正常終了・異常終了・timeoutのいずれでも終了と回収を実施
- 出力先と同じディレクトリに一時ファイルを作り、`os.replace`で原子的にJSONを更新
- 別inodeのlockファイルと`fcntl.flock`で書込み直前だけ排他制御
- `app-server > transcript fallback > 情報なし`の品質順位と取得時刻を比較し、古い値や低品質値による上書きを防止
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
python3 -m py_compile runcat-account-usage.py runcat-hook.py test_runcat_usage.py
PYTHONDONTWRITEBYTECODE=1 PYTHONWARNINGS=error::ResourceWarning \
  python3 -m unittest -v test_runcat_usage.py
```

macOS標準Python 3.9でも確認します。`PYTHONPYCACHEPREFIX`はworkspace外への不要なキャッシュ生成を避けるために指定しています。

```sh
PYTHONPYCACHEPREFIX=/private/tmp/runcat-pycache39 \
  /usr/bin/python3 -m py_compile \
  runcat-account-usage.py runcat-hook.py test_runcat_usage.py

PYTHONPYCACHEPREFIX=/private/tmp/runcat-pycache39 \
PYTHONWARNINGS=error::ResourceWarning \
  /usr/bin/python3 -m unittest -v test_runcat_usage.py
```

## 手動インストール

workspaceの検証済みファイルを`~/.codex`へコピーし、実行権限を設定します。

```sh
install -m 700 runcat-account-usage.py ~/.codex/runcat-account-usage.py
install -m 700 runcat-hook.py ~/.codex/runcat-hook.py
```

`~/.codex/hooks.json`へStopフックを設定します。

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "/Users/your-name/.codex/runcat-hook.py",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

RunCat Neoには、デフォルト出力先の`~/.codex/runcat-usage.json`をカスタムメトリクスとして指定します。

## 互換性上の注意

Codex app-serverとトランスクリプト形式は将来変更される可能性があります。Codex CLI更新後は、生成schema、`account/rateLimits/read`のresponse、Stopフック入力、全テストを再検証してください。取得不能時は、既存の正常な高品質JSONを保持する設計です。

launchdによる自動配置・監視は未実装です。LICENSEも今回は作成していません。
