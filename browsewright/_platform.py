"""
Browsewright — Platform compatibility helpers.

Centralizes the Windows asyncio pipe-cleanup noise suppression that was
previously duplicated across main.py and batch_test.py. This overrides a
global hook, so it is only called from entry points (CLI, MCP server, batch
runner) — never on library import.
"""
from __future__ import annotations

import sys
import warnings

_INSTALLED = False


def suppress_pipe_errors() -> None:
    """Silence the harmless 'I/O operation on closed pipe' noise that Windows
    emits when the Chrome subprocess exits. Safe no-op on other platforms."""
    global _INSTALLED
    if _INSTALLED:
        return
    _INSTALLED = True

    warnings.filterwarnings("ignore", category=ResourceWarning)

    previous = sys.unraisablehook

    def _hook(exc_info: "sys.UnraisableHookArgs") -> None:
        if exc_info.exc_type is ValueError and "I/O operation on closed pipe" in str(
            exc_info.exc_value
        ):
            return
        previous(exc_info)

    sys.unraisablehook = _hook
