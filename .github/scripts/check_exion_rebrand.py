#!/usr/bin/env python3
"""CI guard ensuring Exion PMS branding, theme, and assets remain intact."""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE_PATH = ROOT / ".github/scripts/exion_rebrand_baseline.json"
BRAND_SCAN_RE = re.compile(r"Kamra|kamrapms\.com")
OLD_GREEN_RE = re.compile(r"#(?:0f6b54|0b5442|189776)\b", re.IGNORECASE)
HARDCODED_VERSION_RE = re.compile(r"Kamra(?: PMS)? v(?:\d|\{)")

BLUE_HEXES = (
    "#eff6ff", "#dbeafe", "#2563eb", "#1d4ed8", "#1e3a8a",
    "#162441", "#1e335c", "#3b82f6", "#60a5fa",
)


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


def _strip_comment(line: str, is_py: bool) -> str:
    stripped = line.lstrip()
    if is_py:
        if stripped.startswith("#"):
            return ""
        return line.split(" #", 1)[0]
    if stripped.startswith("//") or stripped.startswith("*"):
        return ""
    return line


def _scan_brand_entries() -> list[str]:
    entries: set[str] = set()

    def scan_file(path: Path, is_py: bool = False) -> None:
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8", errors="ignore")
        doc_lines = _docstring_lines(text) if is_py else set()
        for lineno, raw in enumerate(text.splitlines(), 1):
            if lineno in doc_lines:
                continue
            code = _strip_comment(raw, is_py)
            if BRAND_SCAN_RE.search(code):
                entries.add(f"{rel}::{raw.strip()}")

    for path in sorted((ROOT / "kamra").rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith("kamra/tests/"):
            continue
        scan_file(path, is_py=True)

    for path in sorted((ROOT / "frontend/src").rglob("*")):
        if not path.is_file() or path.suffix not in (".ts", ".tsx", ".css"):
            continue
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith("frontend/src/i18n/locales/"):
            continue
        scan_file(path, is_py=False)

    idx = ROOT / "frontend/index.html"
    if idx.is_file():
        scan_file(idx, is_py=False)

    for path in sorted((ROOT / "frontend/public").rglob("*")):
        if path.is_file() and path.suffix in (".webmanifest", ".json", ".svg", ".html"):
            scan_file(path, is_py=False)

    return sorted(entries)


def check_metadata(errors: list[str]) -> None:
    hooks = (ROOT / "kamra/hooks.py").read_text(encoding="utf-8")
    for expected in (
        'app_name = "kamra"',
        'app_title = "Exion PMS"',
        'app_publisher = "Exion Labs"',
        'app_email = "hello@exionlabs.dev"',
        "exion-mark.svg",
    ):
        if expected not in hooks:
            errors.append(f"kamra/hooks.py missing: {expected}")

    index_html = (ROOT / "frontend/index.html").read_text(encoding="utf-8")
    for expected in ("Exion PMS", "#0F2744"):
        if expected not in index_html:
            errors.append(f"frontend/index.html missing: {expected}")

    manifest = (ROOT / "frontend/public/manifest.webmanifest").read_text(encoding="utf-8")
    for expected in ("Exion PMS", "Exion", "#0F2744", "exion-mark.svg"):
        if expected not in manifest:
            errors.append(f"frontend/public/manifest.webmanifest missing: {expected}")

    if not (ROOT / "NOTICE").is_file():
        errors.append("NOTICE is missing")

    patches_txt = (ROOT / "kamra/patches.txt").read_text(encoding="utf-8")
    if "kamra.patches.exion.rebrand_site_defaults" not in patches_txt:
        errors.append("kamra/patches.txt missing kamra.patches.exion.rebrand_site_defaults")

    for rel in ("kamra/install.py", "kamra/scripts/first_boot.py"):
        if "exion-mark.svg" not in (ROOT / rel).read_text(encoding="utf-8"):
            errors.append(f"{rel} missing exion-mark.svg")

    for rel in ("frontend/public/exion-mark.svg", "kamra/public/exion-mark.svg"):
        if not (ROOT / rel).is_file():
            errors.append(f"Missing SVG mark: {rel}")


def check_theme_and_lockups(errors: list[str]) -> None:
    css = (ROOT / "frontend/src/index.css").read_text(encoding="utf-8")
    lower = css.lower()
    for hx in BLUE_HEXES:
        if hx not in lower:
            errors.append(f"frontend/src/index.css missing Exion color {hx}")
    if OLD_GREEN_RE.search(css):
        errors.append("frontend/src/index.css still contains old green brand shade")

    brand_ts = (ROOT / "frontend/src/exion/brand.ts").read_text(encoding="utf-8")
    for expected in ('BRAND_SHORT = "Exion"', 'BRAND_NAME = "Exion PMS"'):
        if expected not in brand_ts:
            errors.append(f"frontend/src/exion/brand.ts missing: {expected}")

    for rel in (
        "frontend/src/AppShell.tsx",
        "frontend/src/screens/Login.tsx",
        "frontend/src/screens/UpdatePassword.tsx",
        "frontend/src/screens/HkApp.tsx",
        "frontend/src/screens/SystemHealth.tsx",
        "frontend/src/main.tsx",
    ):
        text = (ROOT / rel).read_text(encoding="utf-8")
        if "exion/brand" not in text:
            errors.append(f"{rel} does not import exion/brand")
        if HARDCODED_VERSION_RE.search(text):
            errors.append(f"{rel} contains hardcoded Kamra version label")

    i18n_ts = (ROOT / "frontend/src/lib/i18n.ts").read_text(encoding="utf-8")
    if "applyBrandText(" not in i18n_ts:
        errors.append("frontend/src/lib/i18n.ts does not call applyBrandText()")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--update", action="store_true", help="Write baseline JSON")
    args = parser.parse_args()

    current = _scan_brand_entries()
    if args.update:
        BASELINE_PATH.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Updated baseline with {len(current)} entries: {BASELINE_PATH}")
        return 0

    errors: list[str] = []
    check_metadata(errors)
    check_theme_and_lockups(errors)

    if not BASELINE_PATH.is_file():
        errors.append(f"Missing baseline file: {BASELINE_PATH}")
    else:
        baseline = set(json.loads(BASELINE_PATH.read_text(encoding="utf-8")))
        new_entries = [e for e in current if e not in baseline]
        for entry in new_entries:
            errors.append(f"New unbaselined Kamra reference: {entry}")

    if errors:
        for err in errors:
            print(f"ERROR: {err}")
        return 1

    print(f"OK: Exion rebrand guard passed ({len(current)} baselined entries).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
