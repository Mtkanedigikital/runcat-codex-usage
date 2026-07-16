# コントリビューションガイド

IssueとPull Requestを歓迎します。大きな変更は、実装前にIssueで方針を相談してください。作業にはfeature branchを使用してください。

## 開発とテスト

- Python 3.9以降との互換性を維持してください。
- macOS標準PythonとHomebrew Pythonの両方でテストしてください。
- `codex app-server`やトランスクリプト形式への依存を変更する場合は、正常系・異常系・互換性のテストを追加してください。
- `$HOME/.codex`や実運用環境を変更するテストは慎重に扱い、一時ディレクトリで代替できる場合はそちらを使用してください。

Pythonテスト:

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONWARNINGS=error::ResourceWarning \
  python3 -m unittest -v test_runcat_usage.py test_runcat_refresh.py
```

shell統合テスト:

```sh
/bin/bash -n scripts/*.sh tests/*.sh
/bin/bash tests/test-install-scripts.sh
/bin/bash tests/test-launchd-scripts.sh
git diff --check
```

## 機密情報

認証情報、`auth.json`、AccountUsageの生payload、メールアドレス、ログ、`runcat-usage.json`をIssue、Pull Request、テストfixtureへ添付しないでください。必要な例は必ず架空の値へ置き換えてください。

本リポジトリのコードは[MIT License](LICENSE)で提供されます。
