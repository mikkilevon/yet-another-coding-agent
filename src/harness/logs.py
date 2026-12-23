"""Logging for the programs that start a worker."""

import logging


def show_harness_logs() -> None:
    """Show the harness's own INFO lines on stderr, and only warnings from libraries."""
    logging.basicConfig(format="%(message)s", level=logging.WARNING)
    logging.getLogger("harness").setLevel(logging.INFO)
