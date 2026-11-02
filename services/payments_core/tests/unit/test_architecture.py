"""payments_core modules interact only through each module's `service.py` (SPEC 7.3)."""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "payments_core"
APPLICATION = SRC / "application"


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            out.append(node.module)
        elif isinstance(node, ast.Import):
            out.extend(a.name for a in node.names)
    return out


def test_cross_module_application_imports_go_through_service() -> None:
    violations = []
    for module_dir in (d for d in APPLICATION.iterdir() if d.is_dir() and d.name != "__pycache__"):
        for py in module_dir.rglob("*.py"):
            for imp in _imports(py):
                if not imp.startswith("payments_core.application."):
                    continue
                target = imp.split(".")[2]
                if target != module_dir.name and not imp.endswith(".service"):
                    violations.append(f"{py.relative_to(SRC)} imports {imp}")
    assert not violations, "\n".join(violations)


def test_domain_has_no_infrastructure_imports() -> None:
    bad = []
    for py in (SRC / "domain").rglob("*.py"):
        for imp in _imports(py):
            if imp.startswith(
                (
                    "payments_core.infrastructure",
                    "payments_core.application",
                    "payments_core.api",
                    "sqlalchemy",
                    "fastapi",
                    "redis",
                    "httpx",
                )
            ):
                bad.append(f"{py.relative_to(SRC)} imports {imp}")
    assert not bad, "\n".join(bad)
