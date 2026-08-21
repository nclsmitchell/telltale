from pathlib import Path

from telltale.walk import MAX_FILE_SIZE_BYTES, iter_readable_text_files

# is_binary/iter_files themselves are tested at their real home now:
# packages/keel/tests/unit/test_walk.py (Session 10, the extraction session). These tests stay
# here because they're about iter_readable_text_files' own wiring on top of keel.collect.walk,
# not a retest of that logic itself.


def test_iter_readable_text_files_skips_oversized_files(tmp_path: Path) -> None:
    small = tmp_path / "small.yaml"
    small.write_text("groups: []\n")

    big = tmp_path / "big.yaml"
    big.write_text("# " + ("x" * (MAX_FILE_SIZE_BYTES + 1)))
    assert big.stat().st_size > MAX_FILE_SIZE_BYTES

    found = {p.name for p, _content in iter_readable_text_files(tmp_path)}

    assert found == {"small.yaml"}


def test_iter_readable_text_files_skips_binary_files(tmp_path: Path) -> None:
    (tmp_path / "fake.yaml").write_bytes(b"\x89PNG\r\n\x1a\ngroups: []")

    assert list(iter_readable_text_files(tmp_path)) == []


def test_iter_readable_text_files_decodes_content(tmp_path: Path) -> None:
    (tmp_path / "rules.yaml").write_text("groups: []\n")

    found = list(iter_readable_text_files(tmp_path))

    assert found == [(tmp_path / "rules.yaml", "groups: []\n")]
