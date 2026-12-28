"""Install vLLM into this analytic's own venv, outside the workspace lock.

PyPI's vllm wheel targets CUDA 13; CUDA 12.x drivers need the build and torch for their own CUDA version.
"""

import os
import subprocess
from pathlib import Path

VLLM_VERSION = "0.30.0"
VLLM_CUDA = "cu129"
VENV = Path(__file__).resolve().parents[2] / ".venv-vllm"

_RELEASES = "https://github.com/vllm-project/vllm/releases/download"


def _run(*command: str) -> None:
    subprocess.run(command, check=True, env={**os.environ, "VIRTUAL_ENV": str(VENV)})


def install_vllm(*, cuda: str = VLLM_CUDA) -> None:
    """Create the venv, or bring it up to `VLLM_VERSION`.

    Args:
        cuda: The CUDA build, e.g. `cu129`.
    """
    wheel = f"vllm-{VLLM_VERSION}+{cuda}-cp38-abi3-manylinux_2_28_x86_64.whl"
    _run("uv", "venv", "--allow-existing", "--python", "3.12", str(VENV))
    _run(
        "uv", "pip", "install", f"--torch-backend={cuda}",
        f"vllm @ {_RELEASES}/v{VLLM_VERSION}/{wheel}", "-e", str(VENV.parent),
    )  # fmt: skip
    version = subprocess.run(
        [VENV / "bin/python", "-c", "import torch; print(torch.__version__.split('+')[0])"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()  # fmt: skip
    # the resolver can leave the default build of these in place, so take all three from the CUDA index
    _run(
        "uv", "pip", "install",
        "--reinstall-package", "torch", "--reinstall-package", "torchvision", "--reinstall-package", "torchcodec",
        f"torch=={version}", "torchvision", "torchcodec",
        "--index-url", f"https://download.pytorch.org/whl/{cuda}",
    )  # fmt: skip
