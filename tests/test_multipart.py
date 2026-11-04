import pytest

from lan_file_share.core.multipart import MultipartError, MultipartParser

BOUNDARY = "XBOUNDARYX"


class Collector:
    def __init__(self):
        self.parts: list[dict] = []

    def on_part(self, headers):
        part = {"filename": headers.filename, "name": headers.name, "data": b"", "closed": False}
        self.parts.append(part)
        if headers.filename is None:
            return None
        collector = self

        class Sink:
            def write(self, data):
                part["data"] += data

            def close(self):
                part["closed"] = True

            def abort(self):
                part["aborted"] = True

        return Sink()


def body(*parts: tuple[str, bytes]) -> bytes:
    out = b""
    for disposition, data in parts:
        out += f"--{BOUNDARY}\r\nContent-Disposition: {disposition}\r\n\r\n".encode() + data + b"\r\n"
    return out + f"--{BOUNDARY}--\r\n".encode()


def parse(payload: bytes, chunk_size: int):
    collector = Collector()
    parser = MultipartParser(BOUNDARY, collector.on_part)
    for i in range(0, len(payload), chunk_size):
        parser.feed(payload[i : i + chunk_size])
    parser.finish()
    return collector.parts


@pytest.mark.parametrize("chunk_size", [1, 3, 7, 64, 100_000])
def test_extracts_file_regardless_of_chunking(chunk_size):
    data = bytes(range(256)) * 20 + b"\r\n--XBOUNDARY not a delimiter"
    parts = parse(body(('form-data; name="file"; filename="a.bin"', data)), chunk_size)
    assert len(parts) == 1
    assert parts[0]["filename"] == "a.bin"
    assert parts[0]["data"] == data
    assert parts[0]["closed"]


@pytest.mark.parametrize("chunk_size", [1, 5, 100_000])
def test_multiple_files_and_plain_fields(chunk_size):
    payload = body(
        ('form-data; name="note"', b"hello"),
        ('form-data; name="file"; filename="one.txt"', b"first"),
        ('form-data; name="file"; filename="two.txt"', b"second"),
    )
    parts = parse(payload, chunk_size)
    files = [p for p in parts if p["filename"]]
    assert [(p["filename"], p["data"]) for p in files] == [("one.txt", b"first"), ("two.txt", b"second")]
    assert parts[0]["filename"] is None  # plain field is skipped, not written anywhere


def test_empty_file_part():
    parts = parse(body(('form-data; name="file"; filename="empty.txt"', b"")), 4)
    assert parts[0]["data"] == b"" and parts[0]["closed"]


def test_truncated_body_raises_and_aborts_sink():
    collector = Collector()
    parser = MultipartParser(BOUNDARY, collector.on_part)
    payload = body(('form-data; name="file"; filename="a.txt"', b"x" * 100))
    parser.feed(payload[: len(payload) // 2])
    with pytest.raises(MultipartError):
        parser.finish()
    assert collector.parts[0].get("aborted")


def test_missing_boundary_rejected():
    with pytest.raises(MultipartError):
        MultipartParser("", lambda h: None)
