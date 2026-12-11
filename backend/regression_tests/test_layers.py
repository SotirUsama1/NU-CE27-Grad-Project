"""C6 constitution §1: imports between the MVC layers of src/ go one way.

Imports that broke the rule when C6 started are listed in c6_layer_allowlist.txt ("<file> <layer>"). The list
may only shrink, and an entry must go once the import is gone. Imports under `if TYPE_CHECKING:` do not count.
"""

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
LAYERS = {"routes", "controllers", "models", "stores", "tasks", "helpers", "utils"}
ALLOWED = {
    "routes": {"routes", "controllers", "helpers", "utils", "models.enums"},
    "controllers": {"controllers", "models", "stores", "helpers", "utils"},
    "models": {"models", "helpers", "utils"},
    "stores": {"stores", "models", "helpers", "utils"},
    "tasks": {"tasks", "controllers", "stores", "helpers", "utils"},
    "helpers": {"helpers", "utils"},
    "utils": {"utils"},
}
ROOTS = {"main.py", "helpers/dependencies.py"}  # wiring: may import every layer
ALLOWLIST = Path(__file__).with_name("c6_layer_allowlist.txt")


def type_checking_nodes(tree: ast.Module) -> set[int]:
    hidden = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and getattr(node.test, "id", None) == "TYPE_CHECKING":
            hidden |= {id(child) for child in ast.walk(node)}
    return hidden


def imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    hidden = type_checking_nodes(tree)
    names = set()
    for node in ast.walk(tree):
        if id(node) in hidden:
            continue
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module)
    return names


def allowed(layer: str, module: str) -> bool:
    return any(module == rule or module.startswith(rule + ".") for rule in ALLOWED[layer])


def violations() -> set[str]:
    found = set()
    for path in SRC.rglob("*.py"):
        name = path.relative_to(SRC).as_posix()
        layer = name.split("/")[0]
        if name in ROOTS or layer not in LAYERS:
            continue
        for module in imported_modules(path):
            top = module.split(".")[0]
            if top in LAYERS and not allowed(layer, module):
                found.add(f"{name} {top}")
    return found


def allowlist() -> set[str]:
    lines = ALLOWLIST.read_text(encoding="utf-8").splitlines()
    return {line.strip() for line in lines if line.strip() and not line.startswith("#")}


def test_no_new_layer_violations():
    new = violations() - allowlist()
    assert not new, f"imports against the layer rules (constitution §1): {sorted(new)}"


def test_allowlist_has_no_stale_entries():
    stale = allowlist() - violations()
    assert not stale, f"remove these from {ALLOWLIST.name}, the import is gone: {sorted(stale)}"
