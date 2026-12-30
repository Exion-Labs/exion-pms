#!/usr/bin/env python3
"""CI guard ensuring upstream Kamra services remain blocked in Exion PMS."""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

REQUIRED_DEPLOY_TOKENS = (
    "kamra_managed_updates",
    "kamra_telemetry",
    "rollback",
)

GATED_BACKEND_FILES = (
    "kamra/health.py",
    "kamra/telemetry.py",
    "kamra/marketplace.py",
    "kamra/apps.py",
    "kamra/connect/client.py",
    "kamra/localization/__init__.py",
    "kamra/public_api.py",
)

HIDDEN_UI_FILES = (
    "frontend/src/lib/siteInfo.ts",
    "frontend/src/screens/Marketplace.tsx",
    "frontend/src/screens/settings/SettingsHub.tsx",
    "frontend/src/screens/Setup.tsx",
    "frontend/src/screens/FinishSetup.tsx",
    "frontend/src/screens/SystemHealth.tsx",
    "frontend/src/screens/Forecast.tsx",
)

# Files that legitimately contain upstream URLs (either gated or inactive/doc references).
ALLOWLISTED_URL_FILES = {
    "kamra/api.py",  # CLOUD_ACCOUNT_URL only used when kamra_allowed_modules is set
    "kamra/apps.py",
    "kamra/assistant.py",
    "kamra/connect/client.py",
    "kamra/forecast.py",
    "kamra/health.py",
    "kamra/hooks.py",  # updated to hello@exionlabs.dev in PR #2B
    "kamra/marketplace.py",
    "kamra/mcp_oauth.py",
    "kamra/public_api.py",
    "kamra/push.py",
    "kamra/scripts/reset_demo.py",
    "kamra/scripts/seed_showcase.py",
    "kamra/telemetry.py",
    "frontend/src/AppShell.tsx",  # demo banner link removed in PR #2B
    "frontend/src/components/InfoTip.tsx",
    "frontend/src/screens/Developers.tsx",
    "frontend/src/screens/Marketplace.tsx",
    "frontend/src/screens/SystemHealth.tsx",
    "frontend/src/screens/settings/SettingsHub.tsx",
    "frontend/src/screens/settings/UsageReportingPage.tsx",
    "frontend/src/screens/settings/WebhooksPage.tsx",
}

URL_RE = re.compile(r"kamrapms\.com|github\.com/Kamra-PMS/kamra-pms", re.IGNORECASE)


def fail(errors: list[str]) -> int:
    for err in errors:
        print(f"ERROR: {err}")
    return 1


def _docstring_lines(text: str) -> set[int]:
    lines: set[int] = set()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return lines
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and isinstance(node.body[0], ast.Expr):
                val = node.body[0].value
                if isinstance(val, ast.Constant) and isinstance(val.value, str):
                    for ln in range(val.lineno, (val.end_lineno or val.lineno) + 1):
                        lines.add(ln)
    return lines


def strip_comment(line: str, is_py: bool) -> str:
    if is_py:
        stripped = line.lstrip()
        if stripped.startswith("#"):
            return ""
        return line.split(" #", 1)[0]
    stripped = line.lstrip()
    if stripped.startswith("//") or stripped.startswith("*"):
        return ""
    return line


def main() -> int:
    errors: list[str] = []

    deploy = ROOT / "deploy/exion-deploy.sh"
    if not deploy.is_file():
        errors.append("deploy/exion-deploy.sh is missing")
    else:
        text = deploy.read_text(encoding="utf-8")
        for tok in REQUIRED_DEPLOY_TOKENS:
            if tok not in text:
                errors.append(f"deploy/exion-deploy.sh missing required guard token: {tok}")

    upstream = ROOT / "kamra/upstream.py"
    if not upstream.is_file() or "def upstream_blocked(" not in upstream.read_text(encoding="utf-8"):
        errors.append("kamra/upstream.py must define upstream_blocked()")

    ci_yml = ROOT / ".github/workflows/ci.yml"
    if not ci_yml.is_file() or "test_upstream_blocked" not in ci_yml.read_text(encoding="utf-8"):
        errors.append(".github/workflows/ci.yml must run test_upstream_blocked")

    for rel in GATED_BACKEND_FILES:
        p = ROOT / rel
        if not p.is_file():
            errors.append(f"Missing gated backend file: {rel}")
            continue
        if "upstream_blocked" not in p.read_text(encoding="utf-8"):
            errors.append(f"{rel} does not reference upstream_blocked")

    for rel in HIDDEN_UI_FILES:
        p = ROOT / rel
        if not p.is_file():
            errors.append(f"Missing hidden UI file: {rel}")
            continue
        content = p.read_text(encoding="utf-8")
        if "upstream_blocked" not in content and "managed_updates" not in content:
            errors.append(f"{rel} does not gate UI on upstream_blocked/managed_updates")

    for base_dir, globs in (
        (ROOT / "kamra", ("*.py",)),
        (ROOT / "frontend/src", ("*.ts", "*.tsx")),
    ):
        for pattern in globs:
            for path in sorted(base_dir.rglob(pattern)):
                rel = path.relative_to(ROOT).as_posix()
                if rel.startswith("kamra/tests/"):
                    continue
                is_py = path.suffix == ".py"
                text = path.read_text(encoding="utf-8", errors="ignore")
                doc_lines = _docstring_lines(text) if is_py else set()
                for lineno, raw in enumerate(text.splitlines(), 1):
                    if lineno in doc_lines:
                        continue
                    code = strip_comment(raw, is_py)
                    if URL_RE.search(code) and rel not in ALLOWLISTED_URL_FILES:
                        errors.append(f"Unallowlisted upstream URL in {rel}:{lineno}: {raw.strip()[:120]}")

    if errors:
        return fail(errors)

    print("OK: Exion upstream-blocking guard passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
