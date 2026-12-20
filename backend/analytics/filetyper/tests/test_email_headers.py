from pathlib import Path

import pytest
from filetyper.models.magic import MagicNumberFilterTyper

ALL_STAFF = b"""Message-ID: <31962847.1075853164592.JavaMail.evans@thyme>
Date: Wed, 24 Oct 2001 13:50:19 -0700 (PDT)
From: no.address@enron.com
Subject: New chief financial officer

Today we announced
"""
MANY_RECIPIENTS = (
    b"Message-ID: <1.2@thyme>\nDate: Thu, 15 Nov 2001 14:12:24 -0800\nFrom: a@enron.com\nTo: "
    + b"person@enron.com, \n\t" * 900
    + b"last@enron.com\nSubject: hi\n\nbody\n"
)


@pytest.mark.parametrize("data", [ALL_STAFF, ALL_STAFF.replace(b"\n", b"\r\n"), MANY_RECIPIENTS])
def test_email_without_extension_is_an_email(tmp_path: Path, data: bytes):
    """Maildir files are named `159.`; mail to everyone has no To line, or one longer than the part we read."""
    path = tmp_path / "159."
    path.write_bytes(data)
    typer = MagicNumberFilterTyper()
    for info in (typer.infer_path(path), typer.infer_bytes(data)):
        assert info and info["filetype"] == "eml"


@pytest.mark.parametrize(
    "data",
    [
        b"Notes on headers\nMessage-ID: <1@x>\nDate: today\n",
        b"Date: 3 May\nFrom: the editor\n\nDear all\n",
        b"HTTP/1.1 200 OK\nDate: Wed, 24 Oct 2001\n\n",
        b"name: deploy\nfrom: main\non: push\n",
    ],
)
def test_text_that_only_resembles_headers_is_not_an_email(data: bytes):
    assert MagicNumberFilterTyper().infer_bytes(data) is None


def test_saved_web_page_keeps_its_type(tmp_path: Path):
    path = tmp_path / "page.mht"
    path.write_bytes(ALL_STAFF)
    info = MagicNumberFilterTyper().infer_path(path)
    assert info and info["filetype"] == "mht"
