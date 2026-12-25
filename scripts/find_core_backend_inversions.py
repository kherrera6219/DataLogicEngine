"""Report core-to-backend imports and audit inline CR-D4 test references.

A resolvable reference is only a pointer. Run its test before accepting it.
The archived simulation package remains in scope for comment accounting.
"""

from __future__ import annotations

import ast
import io
import re
import tokenize
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    statement: str
    status: str
    comment_line: int | None = None
    reference: str | None = None


_MARKER = re.compile(r"\binversion[:]ok\b")
_REFERENCE = re.compile(
    r"^# inversion[:]ok \(see (tests/[\w/]+\.py)::(test_\w+)\)(?:\s|$)"
)


def _reference(comment: str, root: Path) -> str | None:
    match = _REFERENCE.match(comment)
    if match is None:
        return None
    path, name = match.groups()
    source = (root / path).resolve()
    if not source.is_relative_to((root / "tests").resolve()) or not source.is_file():
        return None
    definitions = ast.parse(source.read_text(encoding="utf-8-sig"), filename=path).body
    if not any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
        for node in definitions
    ):
        return None
    return f"{path}::{name}"


def _backend_import(node: ast.AST) -> bool:
    if isinstance(node, ast.Import):
        return any(alias.name.split(".")[0] == "backend" for alias in node.names)
    return (
        isinstance(node, ast.ImportFrom)
        and node.level == 0
        and (node.module or "").split(".")[0] == "backend"
    )


def inspect_file(path: Path, root: Path) -> list[Finding]:
    relative = path.relative_to(root).as_posix()
    text = path.read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    comments = {
        token.start[0]: token.string
        for token in tokenize.generate_tokens(io.StringIO(text).readline)
        if token.type == tokenize.COMMENT and _MARKER.search(token.string)
    }
    findings = []
    for node in ast.walk(ast.parse(text, filename=relative)):
        if not isinstance(node, (ast.ImportFrom, ast.Import)) or not _backend_import(
            node
        ):
            continue
        inline = [
            number
            for number in range(node.lineno, (node.end_lineno or node.lineno) + 1)
            if number in comments and not lines[number - 1].lstrip().startswith("#")
        ]
        statement = ast.unparse(node)
        if not inline:
            findings.append(Finding(relative, node.lineno, statement, "unmarked"))
        for number in inline:
            reference = _reference(comments.pop(number), root)
            status = "referenced" if reference and len(inline) == 1 else "invalid"
            findings.append(
                Finding(relative, node.lineno, statement, status, number, reference)
            )
    findings.extend(Finding(relative, n, "", "orphan", n) for n in comments)
    return sorted(findings, key=lambda item: item.line)


def scan(root: Path) -> list[Finding]:
    return [
        item
        for directory in (root / "core", root / "archive/core_simulation")
        for path in sorted(directory.rglob("*.py"))
        for item in inspect_file(path, root)
    ]


def main() -> int:
    findings = scan(Path.cwd())
    lines = [
        f"{item.path}:{item.line} [{item.status}] {item.statement} {item.reference or ''}".rstrip()
        for item in findings
    ]
    imports = sum(item.status != "orphan" for item in findings)
    referenced = sum(item.status == "referenced" for item in findings)
    invalid = sum(item.status in {"invalid", "orphan"} for item in findings)
    lines.append(
        f"TOTAL: {imports} imports, {referenced} test references, {invalid} invalid annotations"
    )
    report = "\n".join(lines)
    Path("core_backend_inversions.txt").write_text(report + "\n", encoding="utf-8")
    print(report)
    return int(bool(invalid))


if __name__ == "__main__":
    raise SystemExit(main())
