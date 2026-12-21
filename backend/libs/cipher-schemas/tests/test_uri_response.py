from pathlib import Path

from cipher.schemas._base.common import UriResponse
from cipher.utils.uri import read_bytes


def test_uri_response_keeps_escaped_file_uri_readable(tmp_path: Path):
    """A stored file URI escapes spaces (`%20`); stripping `file://` left a path no reader decodes."""
    photo = tmp_path / "photo 2018 PM"
    photo.write_bytes(b"\xff\xd8\xff")
    response = UriResponse(uri=photo.as_uri(), mime_type="image/jpeg")
    assert read_bytes(response.uri) == b"\xff\xd8\xff"
