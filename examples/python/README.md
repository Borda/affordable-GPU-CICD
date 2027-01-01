# Example: a Python project

A small package with tests. The GPU workflows of this repository run them on a rented GPU.

Without a GPU, in this folder:

```bash
uv venv && uv pip install -e . --group tests
uv run --no-sync pytest
```
