"""Which computer this is, by the hardware that decides how fast a step runs."""

import os
import subprocess
from functools import cache
from pathlib import Path


def _gpus() -> list[str]:
    command = ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]
    try:
        output = subprocess.run(command, capture_output=True, text=True, timeout=10, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    rows = [line.rsplit(",", 1) for line in output.strip().splitlines() if "," in line]
    return [f"{name.strip()} {round(int(mib) / 1024)} GB" for name, mib in rows if mib.strip().isdigit()]


def _read(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def _field(path: str, name: str) -> str | None:
    try:
        lines = Path(path).read_text().splitlines()
    except OSError:
        return None
    return next((line.split(":", 1)[1].strip() for line in lines if line.startswith(name)), None)


@cache
def has_gpu() -> bool:
    """Whether an NVIDIA GPU with a working driver was found."""
    return bool(_gpus())


def is_on_battery(power_supplies: Path = Path("/sys/class/power_supply")) -> bool:
    """Whether a battery is powering it; a laptop GPU then runs at a fraction of its speed."""
    return any(_read(status) == "Discharging" for status in power_supplies.glob("BAT*/status"))


def computer_name() -> str:
    """`_hardware()`, marked when on battery: timings taken that way say nothing about it plugged in."""
    return f"{_hardware()} · on battery" if is_on_battery() else _hardware()


@cache
def _hardware() -> str:
    """Its GPUs, processor and memory, e.g. `NVIDIA RTX 4080 12 GB · Intel Core i9 · 24 threads · 32 GB`.

    Two computers with the same hardware share a name: a rate measured on one holds on the other.
    """
    memory_kib = (_field("/proc/meminfo", "MemTotal") or "0").split()[0]
    processor = _field("/proc/cpuinfo", "model name") or "unknown processor"
    return " · ".join(
        [*(_gpus() or ["no GPU"]), processor, f"{os.cpu_count()} threads", f"{round(int(memory_kib) / 1024**2)} GB"]
    )
