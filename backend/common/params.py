"""Parsing of query-string parameters shared by the API views and services."""

from __future__ import annotations


def int_param(value, default: int) -> int:
    """``value`` as an int, or ``default`` when it is missing or not a whole number
    (``?page=abc``)."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def page_params(params, default_size: int, max_size: int) -> tuple[int, int]:
    """(page >= 1, page_size in 1..max_size) from ``page`` and ``page_size`` query
    parameters."""
    page = max(1, int_param(params.get("page"), 1))
    page_size = max(1, min(int_param(params.get("page_size"), default_size), max_size))
    return page, page_size
