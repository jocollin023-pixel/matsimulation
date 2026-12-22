"""Errors raised by the property engines on the compute nodes."""


class ToolMissing(RuntimeError):
    """A program, file or Python package that a property needs is not installed; the
    message says what and where (only the stage that needs it fails)."""


def log_tail(path, lines: int = 40) -> str:
    """The last ``lines`` lines of a program's log (for error messages), or "(no
    output)"."""
    from pathlib import Path

    path = Path(path)
    if not path.exists():
        return "(no output)"
    return "\n".join(path.read_text(errors="replace").splitlines()[-lines:])
