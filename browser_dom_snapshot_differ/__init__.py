"""Browser DOM Snapshot Differ: semantic change detection for browser agents."""
from .core import (
    DiffEvent,
    DomSnapshotDiffer,
    SnapshotDiff,
)

__version__ = "0.1.0"
__all__ = [
    "DiffEvent",
    "DomSnapshotDiffer",
    "SnapshotDiff",
]
