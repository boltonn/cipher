from fastapi import APIRouter, UploadFile
from pyparse.parsers.email import parse_email as parse_email_file

router = APIRouter(
    prefix="/emails",
    tags=["emails"],
    responses={418: {"description": "I'm a teapot"}},
)


@router.post(
    "/parse",
    summary="Parse an email file",
)
async def parse_email(
    file: UploadFile,
):
    """Parse an email file and return its structured representation for display."""
    return parse_email_file(source=await file.read(), filetype="eml")
