"""Bounded static hints. Files are parsed, never imported."""

import ast
import os
import re
from pathlib import Path
from typing import Any

FRAMEWORKS = ("fastapi", "flask", "django")
SEGMENT = r"[A-Za-z0-9_-]+"
ROUTE = re.compile(rf"/(?:{SEGMENT}(?:/{SEGMENT})*/?)?")


def scan(root: Path) -> dict[str, Any]:
    frameworks: set[str] = set()
    stripe_files = []
    routes: set[str] = set()
    functions = []
    tests = []
    visited = 0
    for directory, dirs, files in os.walk(root, followlinks=False):
        path = Path(directory)
        depth = len(path.relative_to(root).parts)
        dirs[:] = sorted(
            name
            for name in dirs
            if not name.startswith(".")
            and name not in {"venv", "node_modules", "__pycache__", "dist", "build"}
            and not (path / name).is_symlink()
            and depth < 4
        )[:60]
        for name in sorted(files):
            if visited >= 320:
                break
            visited += 1
            child = path / name
            if name.startswith(".") or child.is_symlink() or not child.is_file():
                continue
            relative = child.relative_to(root).as_posix()
            if name in {"conftest.py", "pytest.ini", "tox.ini"} or name.startswith("test_"):
                tests.append(relative)
            if not (
                name.endswith(".py")
                or name in {"pyproject.toml", "Pipfile", "setup.cfg"}
                or name.startswith("requirements")
                and name.endswith(".txt")
            ):
                continue
            try:
                with child.open("rb") as handle:
                    raw = handle.read(65537)
                if len(raw) > 65536:
                    continue
                source = raw.decode()
            except (OSError, UnicodeError):
                continue
            if name.endswith(".py"):
                try:
                    nodes = list(ast.walk(ast.parse(source)))
                except (SyntaxError, RecursionError):
                    continue
                imports = {
                    module.split(".")[0]
                    for node in nodes
                    for module in (
                        [alias.name for alias in node.names]
                        if isinstance(node, ast.Import)
                        else [node.module or ""]
                        if isinstance(node, ast.ImportFrom)
                        else []
                    )
                }
                for node in nodes:
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and re.search(
                        "payment|stripe|refund|webhook|checkout", node.name, re.IGNORECASE
                    ):
                        functions.append(f"{relative}:{node.name}")
                        for decorator in node.decorator_list:
                            if (
                                isinstance(decorator, ast.Call)
                                and isinstance(decorator.func, ast.Attribute)
                                and decorator.func.attr in {"post", "route", "api_route"}
                                and decorator.args
                            ):
                                arg = decorator.args[0]
                                if (
                                    isinstance(arg, ast.Constant)
                                    and isinstance(arg.value, str)
                                    and "webhook" in node.name.lower()
                                    and ROUTE.fullmatch(arg.value)
                                ):
                                    routes.add(arg.value)
                    if (
                        isinstance(node, ast.Call)
                        and isinstance(node.func, ast.Name)
                        and node.func.id == "path"
                        and node.args
                        and isinstance(node.args[0], ast.Constant)
                    ):
                        arg_value = node.args[0].value
                        if isinstance(arg_value, str) and "webhook" in arg_value.lower():
                            candidate = "/" + arg_value.lstrip("/")
                            if ROUTE.fullmatch(candidate):
                                routes.add(candidate)
            else:
                imports = set(re.findall(r"\b(?:fastapi|flask|django|stripe)\b", source.lower()))
                if "[tool.pytest" in source or "[pytest]" in source:
                    tests.append(relative)
            frameworks.update(imports.intersection(FRAMEWORKS))
            if "stripe" in imports:
                stripe_files.append(relative)
        if visited >= 320:
            break
    return {
        "frameworks": sorted(frameworks),
        "stripe_files": stripe_files[:20],
        "webhook_candidates": sorted(routes)[:12],
        "payment_functions": functions[:30],
        "test_files": list(dict.fromkeys(tests))[:20],
        "verified": False,
    }
