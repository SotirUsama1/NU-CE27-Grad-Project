# AGENTS.md

## Verification Commands
- Lint & format: `ruff check --fix . && ruff format .`
- Type check: `pyright`
- Tests: `pytest`

## Code Rules
- Never leave unused imports or dead code after edits.
- Every code change must pass lint, type check, and relevant tests before finishing.