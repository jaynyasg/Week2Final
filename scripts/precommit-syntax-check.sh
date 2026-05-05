#!/usr/bin/env bash
# Pre-commit hook: catch silent .py truncations before they reach a commit.
#
# Why this exists: editing .py files on a OneDrive-synced path occasionally
# truncates them mid-statement (the sync layer reads a partial file during an
# active write). The Edit tool from any agent / IDE can also clip large files.
# The resulting .py looks fine in a casual diff but won't run.
#
# What this catches:
#   1. ``ast.parse`` failures -- mid-statement clips that break Python syntax
#   2. Files ending in a bare-Name expression statement (e.g. 'r' alone) --
#      parses fine but is almost always the leftover head of a truncated word
#   3. Files ending in an attribute access or call whose tail looks suspicious
#
# Install (one-time per clone):
#   bash scripts/precommit-syntax-check.sh --install
#
# Run on demand:
#   bash scripts/precommit-syntax-check.sh
#
# Skipped: __pycache__, .venv, node_modules.

set -uo pipefail

if [[ "${1:-}" == "--install" ]]; then
    if [[ ! -d .git ]]; then
        echo "error: must be run from repo root (no .git/ here)" >&2
        exit 1
    fi
    cat > .git/hooks/pre-commit <<'HOOK_EOF'
#!/usr/bin/env bash
# Auto-installed by scripts/precommit-syntax-check.sh --install
exec bash "$(git rev-parse --show-toplevel)/scripts/precommit-syntax-check.sh"
HOOK_EOF
    chmod +x .git/hooks/pre-commit
    echo "installed: .git/hooks/pre-commit -> scripts/precommit-syntax-check.sh"
    exit 0
fi

PY=$(command -v python3 || command -v python || true)
if [[ -z "$PY" ]]; then
    echo "error: no python on PATH; cannot run syntax check" >&2
    exit 1
fi

ROOTS=(agent eval scripts deploy)
EXISTING=()
for r in "${ROOTS[@]}"; do
    [[ -d "$r" ]] && EXISTING+=("$r")
done

if [[ ${#EXISTING[@]} -eq 0 ]]; then
    exit 0
fi

# Pass the roots as JSON to avoid heredoc-quoting hazards.
ROOTS_JSON=$(printf '%s\n' "${EXISTING[@]}" | "$PY" -c 'import json,sys; print(json.dumps([l.strip() for l in sys.stdin if l.strip()]))')

ROOTS_JSON="$ROOTS_JSON" "$PY" - <<'PYTHON_EOF'
"""Two-stage check:
  1. ast.parse every .py -> catches obvious mid-statement clips.
  2. For files that parse, walk the AST tail looking for "suspicious endings":
     - module-level bare-Name expression as the last top-level stmt
     - class body whose last stmt is an annotation-only AnnAssign that lives
       on the very last source line of the file
"""
import ast
import json
import os
import sys
from pathlib import Path

roots = json.loads(os.environ["ROOTS_JSON"])

SKIP_PARTS = {"__pycache__", ".venv", "node_modules", ".pytest_cache"}

bad_parse = []     # (path, lineno, msg)
suspicious = []    # (path, lineno, why)


def is_suspicious_tail(tree: ast.Module, source: str) -> tuple[int, str] | None:
    body = tree.body
    if not body:
        return None
    last = body[-1]

    # 1. Bare-Name expression as the last top-level stmt.
    #    e.g. file ends with just 'r' -- parses, but is almost certainly the
    #    head of a truncated word.
    if isinstance(last, ast.Expr) and isinstance(last.value, ast.Name):
        return last.lineno, f"file ends with a bare-name expression: {last.value.id!r}"

    # 2. Bare-Attribute or bare-Call as the very last stmt + ends near EOF
    #    without a trailing newline or with a single short identifier.
    #    Tightened so legit __all__-style modules don't false-positive.
    if isinstance(last, ast.Expr) and isinstance(last.value, (ast.Attribute, ast.Call)):
        # only flag if the file contains nothing after this stmt
        last_line = source.rstrip().splitlines()[-1].strip()
        if last_line and not last_line.endswith((")", "]", "}", '"', "'")):
            return last.lineno, f"file ends with bare expr stmt that doesn't close cleanly: {last_line!r}"

    # 3. Class/function body that ends with an annotation-only AnnAssign
    #    AND that AnnAssign sits on the very last non-blank line of the file
    #    (a real class body wouldn't normally end on an annotation with no
    #    following methods/attrs at the very last line of the file).
    file_last_line = len(source.rstrip().splitlines())
    for node in ast.walk(tree):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if not node.body:
                continue
            tail = node.body[-1]
            if isinstance(tail, ast.AnnAssign) and tail.value is None:
                # Only flag if this annotation is on the final line of the file.
                if getattr(tail, "end_lineno", tail.lineno) == file_last_line:
                    return tail.lineno, (
                        f"{type(node).__name__} {node.name!r} body ends with an "
                        f"annotation-only stmt at end-of-file"
                    )
    return None


for root in roots:
    for p in Path(root).rglob("*.py"):
        if any(part in SKIP_PARTS for part in p.parts):
            continue
        try:
            src = p.read_text(encoding="utf-8")
        except OSError as e:
            bad_parse.append((str(p), 0, f"read error: {e}"))
            continue
        try:
            tree = ast.parse(src)
        except SyntaxError as e:
            bad_parse.append((str(p), e.lineno or 0, e.msg))
            continue
        hit = is_suspicious_tail(tree, src)
        if hit is not None:
            line, why = hit
            suspicious.append((str(p), line, why))

if bad_parse:
    print("[pre-commit] FAIL -- Python syntax errors:", file=sys.stderr)
    for path, line, msg in bad_parse:
        print(f"  {path}:{line}  {msg}", file=sys.stderr)
if suspicious:
    print("[pre-commit] FAIL -- suspicious file endings (likely truncation):", file=sys.stderr)
    for path, line, why in suspicious:
        print(f"  {path}:{line}  {why}", file=sys.stderr)

if bad_parse or suspicious:
    print("", file=sys.stderr)
    print("Likely a OneDrive sync / editor truncation. Inspect with:", file=sys.stderr)
    print("    tail -20 <file>     # see if the body is cut off mid-statement", file=sys.stderr)
    print("    git diff <file>     # see what diverged from HEAD", file=sys.stderr)
    print("To bypass intentionally:  git commit --no-verify", file=sys.stderr)
    sys.exit(1)

print("[pre-commit] OK -- all .py compile cleanly and have well-formed tails")
PYTHON_EOF
