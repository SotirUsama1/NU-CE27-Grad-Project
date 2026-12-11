"""C6 constitution §2: no Python file over 100 lines in src/, benchmarks/ or regression_tests/.

Files that were over the limit when C6 started are listed in c6_size_allowlist.txt with their size then. A listed
file may only shrink, and its entry must go once the file fits.
"""

from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
LIMIT = 100
SCOPE = ("src", "benchmarks", "regression_tests")
EXEMPT = {"regression_tests/test_stress_failures.py"}  # protected: must stay byte-identical
ALLOWLIST = Path(__file__).with_name("c6_size_allowlist.txt")


def sizes() -> dict[str, int]:
    found = {}
    for folder in SCOPE:
        for path in (BACKEND / folder).rglob("*.py"):
            name = path.relative_to(BACKEND).as_posix()
            if name not in EXEMPT:
                found[name] = len(path.read_text(encoding="utf-8").splitlines())
    return found


def allowlist() -> dict[str, int]:
    entries = {}
    for line in ALLOWLIST.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            lines, name = line.split()
            entries[name] = int(lines)
    return entries


def test_no_new_file_over_the_limit():
    allowed = allowlist()
    over = {name: n for name, n in sizes().items() if n > LIMIT and name not in allowed}
    assert not over, f"over {LIMIT} lines (split them): {over}"


def test_listed_files_only_shrink():
    current = sizes()
    grown = {
        name: (was, current[name])
        for name, was in allowlist().items()
        if current.get(name, 0) > was
    }
    assert not grown, f"allow-listed files grew (was, now): {grown}"


def test_allowlist_has_no_stale_entries():
    current = sizes()
    stale = [name for name in allowlist() if current.get(name, 0) <= LIMIT]
    assert not stale, f"remove these from {ALLOWLIST.name}, they fit now or are gone: {stale}"
