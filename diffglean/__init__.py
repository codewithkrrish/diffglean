"""diffglean: a plain-English summary of a unified diff."""

from .parser import DiffParseError, DiffSummary, FileDiff, parse_diff

__version__ = "1.0.0"
__all__ = ["DiffParseError", "DiffSummary", "FileDiff", "parse_diff", "__version__"]
