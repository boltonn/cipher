from pathlib import Path
from typing import Annotated

import typer
from filetyper.aiml import MagikaFileTyper

app = typer.Typer()

DEFAULT_REGISTRY_PATH = (
    Path(__file__).parent / "src" / "filetyper" / "data" / "registry.json"
)


@app.command()
def export_registry(
    path: Annotated[
        Path,
        typer.Option(
            "--output",
            "-o",
            show_default=True,
            help="Path to save the sorted registry JSON",
        ),
    ] = DEFAULT_REGISTRY_PATH,
):
    """Export Magika's knowledge base into a sorted JSON format."""
    if path.exists():
        typer.confirm(
            f"{path} already exists. Do you want to overwrite it?", abort=True
        )
    model = MagikaFileTyper()
    model.export_filetype_info(path=path)


if __name__ == "__main__":
    app()
