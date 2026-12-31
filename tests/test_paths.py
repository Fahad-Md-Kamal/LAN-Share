from lan_file_share.core.paths import is_shareable, is_within, resolve_within, sanitize_filename, unique_destination


def test_resolve_within_allows_children(tmp_path):
    (tmp_path / "sub").mkdir()
    assert resolve_within(tmp_path, "/sub") == (tmp_path / "sub").resolve()
    assert resolve_within(tmp_path, "/") == tmp_path.resolve()


def test_resolve_within_blocks_traversal(tmp_path):
    assert resolve_within(tmp_path, "/../etc") is None
    assert resolve_within(tmp_path, "/sub/../../etc") is None


def test_resolve_within_blocks_symlink_escape(tmp_path):
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    (tmp_path / "link").symlink_to(outside)
    assert resolve_within(tmp_path, "/link") is None


def test_sanitize_filename_strips_directories():
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("C:\\Users\\me\\photo.jpg") == "photo.jpg"


def test_sanitize_filename_rejects_unusable_names():
    for raw in ("", ".", "..", "   ", "/"):
        assert sanitize_filename(raw) is None


def test_sanitize_filename_removes_control_characters():
    assert sanitize_filename("a\x00b\nc.txt") == "abc.txt"


def test_sanitize_filename_truncates_long_names_keeping_extension():
    name = sanitize_filename("x" * 400 + ".jpg")
    assert name is not None and name.endswith(".jpg")
    assert len(name.encode()) <= 255


def test_unique_destination_never_overwrites(tmp_path):
    assert unique_destination(tmp_path, "a.txt") == tmp_path / "a.txt"
    (tmp_path / "a.txt").write_text("x")
    assert unique_destination(tmp_path, "a.txt") == tmp_path / "a (1).txt"
    (tmp_path / "a (1).txt").write_text("x")
    assert unique_destination(tmp_path, "a.txt") == tmp_path / "a (2).txt"


def test_unusable_paths_count_as_outside(tmp_path):
    (tmp_path / "loop").symlink_to(tmp_path / "loop")
    assert not is_within(tmp_path, tmp_path / "loop")
    assert resolve_within(tmp_path, "/a\x00b") is None


def test_hidden_files_are_not_shareable(tmp_path):
    (tmp_path / ".ssh").mkdir()
    (tmp_path / ".ssh" / "key").write_text("private")
    (tmp_path / "innocent").symlink_to(tmp_path / ".ssh" / "key")
    (tmp_path / "ok.txt").write_text("x")
    assert is_shareable(tmp_path, tmp_path / "ok.txt")
    for hidden in (".ssh", ".ssh/key", "innocent"):
        assert not is_shareable(tmp_path, tmp_path / hidden), hidden
