#!/usr/bin/env python3
"""Backwards-compatible entrypoint alias forwarding to nrl_app.py."""

from nrl_app import main, render_save_widget

__all__ = ["main", "render_save_widget"]

if __name__ == "__main__":
    main()
