from collections.abc import Iterator
from pathlib import Path

from keel.collect.walk import MAX_FILE_SIZE_BYTES, is_binary, iter_files

_SNIFF_BYTES = 8192

__all__ = ["MAX_FILE_SIZE_BYTES", "is_binary", "iter_files", "iter_readable_text_files"]


def iter_readable_text_files(root: Path) -> Iterator[tuple[Path, str]]:
    """telltale's own thin layer on top of keel.collect.walk: yields (path, decoded text) for
    every non-binary, size-capped file, so parsers never have to repeat the size/binary-
    sniffing dance inline. is_binary/iter_files/MAX_FILE_SIZE_BYTES moved to keel in Session 10
    (the extraction session) — this file had copied them verbatim from ebb in Session 9,
    marked `# DUPLICATED-FROM-EBB`; that marker is gone now that there's one real source."""
    for path in iter_files(root):
        try:
            if path.stat().st_size > MAX_FILE_SIZE_BYTES:
                continue
            raw = path.read_bytes()
        except OSError:
            continue
        if is_binary(raw[:_SNIFF_BYTES]):
            continue
        yield path, raw.decode("utf-8", errors="replace")
