"""ci-radar: CI reliability radar for GitHub Actions."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("ci-radar")
except PackageNotFoundError:  # pragma: no cover - only when running from an uninstalled tree
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
