"""Amber Computer — crash-safe, approval-gated construction procurement operations agent."""
from importlib.metadata import PackageNotFoundError, version as _pkg_version

try:
    __version__ = _pkg_version("amber-computer")
except PackageNotFoundError:  # pragma: no cover - editable fallback when metadata absent
    __version__ = "0.2.0"

__all__ = ["__version__"]
