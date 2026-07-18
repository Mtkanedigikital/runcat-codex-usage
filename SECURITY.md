# Security Policy

## Supported Versions

Only the latest commit on `main` is supported.

## Private Vulnerability Reports

Do not disclose vulnerability details in a public issue or pull request. Use GitHub Security Advisories private vulnerability reporting when it is available. If no private channel is available, open only a minimal issue asking the maintainer to establish private contact; do not include reproducible security details.

Never post tokens, `auth.json`, email addresses, session IDs, raw AccountUsage payloads, `$HOME/.codex` contents, live logs, or a live `runcat-usage.json`.

## Safe Reproduction Information

Provide the affected commit, macOS and Python versions, fictional inputs, the smallest safe reproduction steps, the expected behavior, and the observed behavior. Remove credentials, personal paths, account values, identifiers, exception text containing user data, and raw app-server responses.

## Response Policy

The maintainer will acknowledge a private report when practical, assess the supported `main` branch, coordinate a fix, and disclose details only after a safe update is available. Response and remediation times are not guaranteed.

Report vulnerabilities in OpenAI, Codex, or RunCat Neo through their respective official security channels. This repository is an independent, unofficial integration and is not affiliated with, endorsed by, or officially supported by OpenAI or the RunCat Neo developers.
