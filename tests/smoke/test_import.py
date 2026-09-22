"""Smoke: installed package imports and exposes its public surface (PS-211).

Subprocess-driven (``sys.executable -c ...``) so this proves the installed
distribution resolves — an in-process import would not. Hermetic: no
network, no credentials, no writes outside tmp dirs.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

pytestmark = pytest.mark.smoke


def test_import_and_surface_subprocess() -> None:
    # Arrange
    argv = [
        sys.executable,
        "-c",
        "import scitex_web as web; "
        "print(hasattr(web, 'get_urls') and hasattr(web, 'search_pubmed'))",
    ]
    # Act
    completed = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    # Assert
    assert (completed.returncode, completed.stdout.strip()) == (0, "True")
