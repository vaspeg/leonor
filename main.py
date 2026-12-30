#!/usr/bin/env python3
"""Leonor — GNU/Linux Audio Optimizer — application entry point.

Run directly:  python3 main.py
"""
from __future__ import annotations

import sys
import traceback


def _install_excepthook() -> None:
    """Redirect uncaught exceptions to stderr so GTK callback errors are visible.

    By default, exceptions raised inside GTK signal handlers are printed to
    stderr and otherwise ignored, which makes it look like "the button does
    nothing".  This hook logs a full traceback so failures are diagnosable.
    """
    def hook(exc_type, exc_value, exc_tb):
        if exc_type is SystemExit:
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        sys.stderr.write("".join(traceback.format_exception(exc_type, exc_value, exc_tb)))

    sys.excepthook = hook


def main() -> int:
    _install_excepthook()
    from ui.application import Application

    app = Application()
    return app.run(sys.argv)


if __name__ == "__main__":
    raise SystemExit(main())
