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
#   3. Class/function bodies ending with annotation-only stmt at end-of-file
#
# Cross-platform Python discovery:
#   - tries `py -3` (Windows Python launcher)
#   - tries `python3` and `python` -- but probes each first to skip the
#     Microsoft Store stub on Windows (which prints "Python was not found"
#     when invoked, blocking commits without giving us a working interpreter)
#   - probes common Windows install locations (C:\Python3xx\python.exe,
#     %LOCALAPPDATA%\Programs\Python\Python3xx\python.exe)
#   - if NO usable Python is found, prints a one-line warning and exits 0
#     (commits should never be blocked just because Python isn't reachable)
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

# ---- Find a working Python interpreter ----------------------------------
#
# A "working" interpreter is one whose `--version` prints something starting
# with "Python " on stdout (the MS-Store stub prints "Python was not found..."
# on stderr, exits non-zero, AND is missing the "Python X.Y.Z" magic line).
probe_python() {
    local cmd="$1"
    shift  # remaining args are passed to the interpreter
    # Run with all args plus --version. Capture stdout only; ignore stderr.
    local out
    out=$("$cmd" "$@" --version 2>/dev/null) || return 1
    [[ "$out" =~ ^Python\ [0-9] ]]
}

PY=""
PY_ARGS=()

# 1. Windows Python launcher (preferred when present)
if command -v py >/dev/null 2>&1 && probe_python py -3; then
    PY="py"
    PY_ARGS=("-3")
fi

# 2. python3 on PATH
if [[ -z "$PY" ]] && command -v python3 >/dev/null 2>&1 && probe_python python3; then
    PY="python3"
fi

# 3. python on PATH -- but specifically NOT the MS-Store stub
if [[ -z "$PY" ]] && command -v python >/dev/null 2>&1 && probe_python python; then
    PY="python"
fi

# 4. Windows-specific install locations
if [[ -z "$PY" ]]; then
    for candidate in \
        "/c/Python314/python.exe" \
        "/c/Python313/python.exe" \
        "/c/Python312/python.exe" \
        "/c/Python311/python.exe" \
        "/c/Python310/python.exe" \
        "${LOCALAPPDATA:-}/Programs/Python/Python314/python.exe" \
        "${LOCALAPPDATA:-}/Programs/Python/Python313/python.exe" \
        "${LOCALAPPDATA:-}/Programs/Python/Python312/python.exe"
    do
        [[ -z "$candidate" ]] && continue
        if [[ -x "$candidate" ]] && probe_python "$candidate"; then
            PY="$candidate"
            break
        fi
    done
fi

# Fall back: warn (don't block) if we can't find Python at all.
if [[ -z "$PY" ]]; then
    echo "[pre-commit] WARN: no working Python interpreter found." >&2
    echo "[pre-commit]       Skipping syntax check. To enable, ensure 'py -3'," >&2
    echo "[pre-commit]       'python3', or 'python' resolves to a real Python." >&2
    echo "[pre-commit]       (On Windows, disable the Microsoft Store alias under" >&2
    echo "[pre-commit]        Settings -> Apps -> App execution aliases.)" >&2
    exit 0
fi

ROOTS=(agent eval scripts deploy)
EXISTING=()
for r in "${ROOTS[@]}"; do
    [[ -d "$r" ]] && EXISTING+=("$r")
done
[[ ${#EXISTING[@]} -eq 0 ]] && exit 0

# Pass roots to Python via JSON env var to avoid heredoc quoting hazards.
ROOTS_JSON=$(printf '%s\n' "${EXISTING[@]}" | "$PY" "${PY_ARGS[@]}" -c 'import json,sys; print(json.dumps([l.strip() for l in sys.stdin if l.strip()]))')

ROOTS_JSON="$ROOTS_JSON" "$PY" "${PY_ARGS[@]}" - <<'PYTHON_EOF'
"""Two-stage check:
  1. ast.parse every .py -> catches obvious mid-statement clips.
  2. For files that parse, walk the AST tail looking for "suspicious endings":
     - module-level bare-Name expression as the last top-level stmt
     - class/function body whose last stmt is an annotation-only AnnAssign
       sitting on the very last line of the file
"""
import ast
import json
import os
import sys
from pathlib import Path

roots = json.loads(os.environ["ROOTS_JSON"])
SKIP_PARTS = {"__pycache__", ".venv", "node_modules", ".pytest_cache"}

bad_parse = []
suspicious = []

def is_suspicious_tail(tree, source):
    body = tree.body
    if not body:
        return None
    last = body[-1]
    if isinstance(last, ast.Expr) and isinstance(last.value, ast.Name):
        return last.lineno, f"file ends with a bare-name expression: {last.value.id!r}"
    if isinstance(last, ast.Expr) and isinstance(last.value, (ast.Attribute, ast.Call)):
        last_line = source.rstrip().splitlines()[-1].strip()
        if last_line and not last_line.endswith((")", "]", "}", '"', "'")):
            return last.lineno, f"file ends with bare expr stmt that doesn't close cleanly: {last_line!r}"
    file_last_line = len(source.rstrip().splitlines())
    for node in ast.walk(tree):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if not node.body:
                continue
            tail = node.body[-1]
            if isinstance(tail, ast.AnnAssign) and tail.value is None:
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
