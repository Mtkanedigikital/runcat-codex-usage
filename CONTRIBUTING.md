# Contributing Guide

Issues and pull requests are welcome after this repository is made public. Discuss large changes before implementation and use a feature branch for development.

## Development Environment

- Use macOS for launchd and AppleScript integration work.
- Maintain compatibility with Python 3.9 and later.
- Use only the Python standard library unless a dependency change is discussed first.
- Prefer temporary directories for tests instead of modifying `$HOME/.codex` or a live RunCat installation.
- Add normal, failure, security, and compatibility tests when changing `codex app-server`, transcript parsing, settings, or process management.

## Tests

Run syntax checks and the complete Python suite:

```sh
python3 -m py_compile runcat-account-usage.py runcat_config.py \
  runcat-hook.py runcat-refresh.py test_runcat_usage.py \
  test_runcat_refresh.py test_runcat_config.py test_readme.py
PYTHONDONTWRITEBYTECODE=1 PYTHONWARNINGS=error::ResourceWarning \
  python3 -m unittest -v test_runcat_usage.py test_runcat_refresh.py \
  test_runcat_config.py test_readme.py
```

Run the shell checks and integration tests:

```sh
/bin/bash -n scripts/*.sh tests/*.sh runcat-configure
/bin/bash tests/test-install-scripts.sh
/bin/bash tests/test-launchd-scripts.sh
git diff --check
```

Also run the Python suite with the macOS system Python 3.9 and keep `PYTHONPYCACHEPREFIX` outside the workspace.

## Language and Documentation

- Keep code, comments, UI text, CLI output, shell output, and public documentation other than `README.md` in English.
- Keep the English section first and the Japanese section second in `README.md`.
- Update both README languages together whenever behavior, commands, paths, labels, JSON keys, defaults, or safety guidance changes.
- Do not translate code identifiers, commands, paths, JSON keys, labels, or configuration values.
- Do not create language-specific copies such as `CONTRIBUTING.ja.md` or `SECURITY.ja.md`.

## Security Rules

Never commit or post credentials, tokens, `auth.json`, email addresses, session IDs, raw AccountUsage payloads, live logs, or a live `runcat-usage.json`. Do not include them in public issues, pull requests, screenshots, or test fixtures. Replace all examples with clearly fictional values.

Follow the private reporting guidance in [SECURITY.md](SECURITY.md). Contributions are provided under the [MIT License](LICENSE).
