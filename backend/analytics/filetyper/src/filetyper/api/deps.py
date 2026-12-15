import io
import tempfile
from typing import Annotated, BinaryIO

from fastapi import Depends, UploadFile
from fastapi.concurrency import run_in_threadpool
from loguru import logger

from filetyper.models.main import FileTyper
from filetyper.schemas import FileTypeInfo, FilteTyperStrategy


class AsyncFileTyper(FileTyper):
    async def infer_async(
        self,
        file: UploadFile,
        strategy: FilteTyperStrategy = FilteTyperStrategy.DEFAULT,
    ) -> FileTypeInfo:
        """Infer the file type information from an uploaded file."""
        stream = file.file
        file_buffer: BinaryIO = stream
        if isinstance(stream, tempfile.SpooledTemporaryFile):
            file_buffer = io.BytesIO(stream.read())
            stream.seek(0)
        # UploadFile.file is a file-like object. Magika can seek() within it.
        # We run this in a threadpool because Magika's sync call is CPU-bound.
        info = await run_in_threadpool(self.infer_stream, file_buffer, strategy)
        # Reset stream position so other parts of your app can still read the file
        stream.seek(0)
        return info


async def filetyper_model() -> AsyncFileTyper:
    """Lifespan dependency: load Magika once at startup."""
    model = AsyncFileTyper()
    logger.info("✅ Magika loaded.")
    return model


FileTyperDep = Annotated[AsyncFileTyper, Depends(filetyper_model, scope="lifespan")]
