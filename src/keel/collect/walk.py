"""Gitignore- and foretopignore-aware, streaming file discovery with binary/size filtering.

Extracted in Session 10 (CLAUDE_CODE_PLAN.md — "the extraction session") from
apps/ebb/src/ebb/walk.py, which apps/telltale/src/telltale/walk.py had copied verbatim in
Session 9 (marked `# DUPLICATED-FROM-EBB`). Only the byte-identical pieces moved here — each
app's own logic built on top (ebb's detector-dispatching scan_repo, telltale's
iter_readable_text_files) stayed where it was; see packages/keel/README.md.
"""

from collections.abc import Iterator
from pathlib import Path

import pathspec
from pathspec.pattern import Pattern

_GitignoreSpec = pathspec.PathSpec[Pattern]

MAX_FILE_SIZE_BYTES = 2 * 1024 * 1024  # 2 MB, per CLAUDE_CODE_PLAN.md Session 3
_SNIFF_BYTES = 8192

# Common binary format signatures. This plus the null-byte fallback in is_binary() below is
# the same heuristic git itself uses to decide "is this file binary" — real magic-byte
# sniffing (libmagic) would need a system dependency this repo doesn't otherwise need.
_BINARY_SIGNATURES: tuple[bytes, ...] = (
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",  # JPEG
    b"GIF87a",
    b"GIF89a",
    b"PK\x03\x04",  # ZIP / JAR / DOCX / XLSX / ...
    b"PK\x05\x06",  # empty ZIP
    b"%PDF-",
    b"\x7fELF",
    b"\x1f\x8b\x08",  # gzip
    b"\xca\xfe\xba\xbe",  # Mach-O fat binary / Java class
    b"\x00\x00\x01\x00",  # ICO
)


def is_binary(sample: bytes) -> bool:
    if any(sample.startswith(sig) for sig in _BINARY_SIGNATURES):
        return True
    return b"\x00" in sample


# Checked in this order in every directory, in addition to .gitignore — a hand-editable,
# gitignore-syntax file for excluding paths that ARE tracked by git (committed test fixtures,
# vendored dirs) and so can never be excluded via .gitignore itself. Reproduced live scanning
# this monorepo: committed test fixtures produced 3,782 of the resulting findings.
_IGNORE_FILENAMES: tuple[str, ...] = (".gitignore", ".foretopignore")


def _load_ignore_file(path: Path) -> _GitignoreSpec | None:
    if not path.is_file():
        return None
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return None
    return pathspec.PathSpec.from_lines("gitignore", lines)


def _is_ignored(entry: Path, is_dir: bool, specs: list[tuple[Path, _GitignoreSpec]]) -> bool:
    # Deepest (nearest-ancestor) gitignore checked first, matching git's own precedence: a
    # nested .gitignore's rules for paths under it win over an outer one's.
    for base, spec in reversed(specs):
        rel = str(entry.relative_to(base))
        if is_dir:
            rel += "/"
        if spec.match_file(rel):
            return True
    return False


def iter_files(root: Path) -> Iterator[Path]:
    """Streaming, gitignore-aware file discovery. Yields one path at a time — never builds a
    list of the whole tree. `.git/` is always skipped; nested `.gitignore` and `.foretopignore`
    files are honoured with rules scoped to their own subtree. `.foretopignore` uses the same
    gitignore pattern syntax and excludes paths `.gitignore` cannot reach — e.g. committed test
    fixtures, which are tracked by git and so never gitignorable."""
    root = root.resolve()

    def walk(directory: Path, specs: list[tuple[Path, _GitignoreSpec]]) -> Iterator[Path]:
        own_specs = [_load_ignore_file(directory / name) for name in _IGNORE_FILENAMES]
        new_specs = [(directory, spec) for spec in own_specs if spec is not None]
        if new_specs:
            specs = [*specs, *new_specs]

        try:
            entries = sorted(directory.iterdir())
        except OSError:
            return

        for entry in entries:
            if entry.name == ".git":
                continue
            is_dir = entry.is_dir()
            if _is_ignored(entry, is_dir, specs):
                continue
            if is_dir:
                yield from walk(entry, specs)
            elif entry.is_file():
                yield entry

    yield from walk(root, [])
