"""Filesystem locations shared by the application."""

from pathlib import Path


def repo_root() -> Path:
    """Repository root (contains alembic.ini, migrations/, master-plan/)."""
    return Path(__file__).resolve().parents[2]
