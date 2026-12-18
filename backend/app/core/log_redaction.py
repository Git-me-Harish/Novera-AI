"""Keep email addresses out of the logs.

Code logs user and organization ids, not addresses. This filter is the
backstop for everything else: messages built from exceptions, provider
errors or third-party libraries. It runs on every record before any
handler formats it, and tracebacks are printed from a redacted copy.
Handlers are added with diagnose off, so variable values never appear.
"""
from __future__ import annotations

import re
import traceback
from typing import Any, Callable

from loguru import logger

REDACTED = "[email]"
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")


def redact(text: str) -> str:
    return EMAIL.sub(REDACTED, text)


def _patch(record: dict[str, Any]) -> None:
    record["message"] = redact(record["message"])
    for key, value in list(record["extra"].items()):
        if isinstance(value, str):
            record["extra"][key] = redact(value)
    exception = record.get("exception")
    record["extra"]["redacted_exception"] = ""
    if exception is not None and exception.type is not None:
        text = "".join(traceback.format_exception(exception.type, exception.value, exception.traceback))
        record["extra"]["redacted_exception"] = redact(text).rstrip("\n")


def formatter(line: str) -> Callable[[dict[str, Any]], str]:
    """A loguru format that prints the redacted traceback instead of the raw one.

    A callable format stops loguru appending ``{exception}`` itself.
    """
    def _format(record: dict[str, Any]) -> str:
        if record["extra"].get("redacted_exception"):
            # A field, not inlined text: loguru substitutes it verbatim, so
            # braces or <tags> in a traceback are never read as markup.
            return line + "\n{extra[redacted_exception]}\n"
        return line + "\n"
    return _format


def install() -> None:
    """Apply the filter to every handler, current and future."""
    logger.configure(patcher=_patch)


def configure_logging(*, log_file: str | None = None) -> None:
    """The one logging setup, for the web app and the document worker.

    diagnose and backtrace are off: diagnose prints the value of every
    variable in a traceback, which would put passwords and tokens in logs.
    """
    import sys

    from app.core.config import settings

    install()
    logger.remove()
    logger.add(
        sys.stdout,
        format=formatter(
            "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
            "<level>{level: <8}</level> | "
            "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
            "<level>{message}</level>"
        ),
        level=settings.log_level,
        colorize=True,
        backtrace=False,
        diagnose=False,
    )
    if log_file:
        logger.add(
            log_file,
            format=formatter("{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{function}:{line} - {message}"),
            level=settings.log_level,
            rotation=settings.log_rotation,
            retention=settings.log_retention,
            compression="zip",
            enqueue=True,  # non-blocking file writes
            backtrace=False,
            diagnose=False,
        )
