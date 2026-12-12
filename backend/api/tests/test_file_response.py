import asyncio
from pathlib import Path

import pytest
from fastapi import HTTPException

from cipher.api.utils import content_disposition, file_response, parse_range


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (None, None),
        ("bytes=0-99", (0, 99)),
        ("bytes=100-", (100, 999)),
        ("bytes=-200", (800, 999)),
        ("bytes=900-5000", (900, 999)),
        ("bytes=0-1,5-9", None),
        ("items=0-1", None),
    ],
)
def test_parse_range(header: str | None, expected: tuple[int, int] | None) -> None:
    assert parse_range(header=header, size=1000) == expected


def test_parse_range_outside_file() -> None:
    with pytest.raises(HTTPException) as raised:
        parse_range(header="bytes=1000-", size=1000)
    assert raised.value.status_code == 416
    assert raised.value.headers == {"Content-Range": "bytes */1000"}


def test_content_disposition_non_ascii() -> None:
    header = content_disposition(filename='résumé "final".pdf', disposition="inline")
    assert header.startswith('inline; filename="r_sum_ \'final\'.pdf"')
    assert "filename*=UTF-8''r%C3%A9sum%C3%A9%20%22final%22.pdf" in header


async def _body(response) -> bytes:
    return b"".join([chunk async for chunk in response.body_iterator])


def test_file_response_ranges(tmp_path: Path) -> None:
    path = tmp_path / "doc.pdf"
    path.write_bytes(bytes(range(256)) * 40)

    whole = file_response(uri=str(path), media_type="application/pdf", filename="doc.pdf", range_header=None)
    assert whole.status_code == 200
    assert whole.headers["accept-ranges"] == "bytes"
    assert whole.headers["content-length"] == "10240"
    assert asyncio.run(_body(whole)) == path.read_bytes()

    part = file_response(uri=str(path), media_type="application/pdf", filename="doc.pdf", range_header="bytes=10-19")
    assert part.status_code == 206
    assert part.headers["content-range"] == "bytes 10-19/10240"
    assert part.headers["content-length"] == "10"
    assert asyncio.run(_body(part)) == bytes(range(10, 20))

    tail = file_response(uri=str(path), media_type="application/pdf", filename="doc.pdf", range_header="bytes=-5")
    assert asyncio.run(_body(tail)) == bytes(range(251, 256))


def test_file_response_local_ignores_presign(tmp_path: Path) -> None:
    path = tmp_path / "a.txt"
    path.write_bytes(b"hello")
    response = file_response(
        uri=str(path), media_type="text/plain", filename="a.txt", range_header=None, presign_seconds=60
    )
    assert response.status_code == 200
