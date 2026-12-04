"""Errors raised by book readers and writers."""

from __future__ import annotations


class BookError(Exception):
    """Base class for problems with an input book."""


class InvalidBookError(BookError):
    """The file is malformed: not a zip, missing container or OPF, unparsable XML, ..."""


class UnsupportedBookError(BookError):
    """The book cannot be processed, e.g. ``UnsupportedBookError("encrypted")`` for DRM."""

    def __init__(self, reason: str, detail: str = "") -> None:
        self.reason = reason
        self.detail = detail
        super().__init__(f"{reason}: {detail}" if detail else reason)


class MissingExtraError(UnsupportedBookError):
    """Reading this format needs an optional extra, e.g. ``openbooktranslation[pdf]``.

    The ``reason`` is ``"install openbooktranslation[<extra>]"``, the hint shown to the user.
    """

    def __init__(self, extra: str, detail: str = "") -> None:
        self.extra = extra
        super().__init__(f"install openbooktranslation[{extra}]", detail)


class UnsafeBookError(BookError):
    """The archive contains unsafe paths (zip-slip: absolute paths, ``..`` components)."""


class BookTooLargeError(BookError):
    """The archive exceeds the configured size limits (zip-bomb protection)."""


class BookMismatchError(BookError):
    """The :class:`~openbooktranslation.model.Book` given to a writer does not match the source
    file (it was changed, or segmented with different options)."""
