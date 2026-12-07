"""Errors raised by the property engines on the compute nodes."""


class ToolMissing(RuntimeError):
    """A program, file or Python package that a property needs is not installed; the message says what and
    where (only the stage that needs it fails)."""
