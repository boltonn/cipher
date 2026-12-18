"""A base `cipher` install (no stage extras) imports every orchestration module but the stage-only ones.

Stage extras load after `ensure_stage_env`, so a module-level import of one -- direct or through another
package -- breaks `cipher` in the base install. The packages only the extras bring are hidden from a fresh
interpreter, which then imports each module.
"""

import json
import re
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, distribution, packages_distributions
from pathlib import Path

from packaging.requirements import Requirement

import cipher.orchestration

# imported by `cipher` only after `ensure_stage_env("ocr")`
STAGE_ONLY_MODULES = {"cipher.orchestration.ocr", "cipher.orchestration.read_identity_documents"}

_IMPORT_UNDER_BLOCK = """
import importlib, importlib.abc, json, sys
blocked, modules = json.loads(sys.argv[1]), json.loads(sys.argv[2])

class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in blocked:
            raise ModuleNotFoundError(f"No module named {name!r} (stage extra)", name=name)
        return None

sys.meta_path.insert(0, Block())
failures = {}
for module in modules:
    try:
        importlib.import_module(module)
    except ImportError as error:
        failures[module] = str(error)
print(json.dumps(failures))
"""


def _normalize(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _closure(name: str, *, extras: frozenset[str] = frozenset(), seen: set[str] | None = None) -> set[str]:
    seen = set() if seen is None else seen
    key = _normalize(name)
    if key in seen and not extras:
        return seen
    seen.add(key)
    try:
        requires = distribution(name).requires or []
    except PackageNotFoundError:
        return seen
    for line in requires:
        requirement = Requirement(line)
        if requirement.marker and not any(requirement.marker.evaluate({"extra": e}) for e in extras or {""}):
            continue
        _closure(requirement.name, extras=frozenset(requirement.extras), seen=seen)
    return seen


def _extra_only_import_names() -> set[str]:
    """Top-level import names of the distributions only the extras install."""
    extras = frozenset(distribution("cipher-orchestration").metadata.get_all("Provides-Extra") or [])
    extra_only = _closure("cipher-orchestration", extras=extras) - _closure("cipher-orchestration")
    names = {top for top, dists in packages_distributions().items() if {_normalize(d) for d in dists} & extra_only}
    # workspace packages are editable installs, which packages_distributions doesn't map
    return names | {dist.replace("-", "_") for dist in extra_only}


def _failures_without_extras(modules: list[str]) -> dict[str, str]:
    """Module -> import error, importing each in one interpreter that can't see the extras' packages."""
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            _IMPORT_UNDER_BLOCK,
            json.dumps(sorted(_extra_only_import_names())),
            json.dumps(modules),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout.strip().splitlines()[-1])


def _orchestration_modules() -> list[str]:
    root = Path(next(iter(cipher.orchestration.__path__)))
    return sorted(
        ".".join(("cipher", "orchestration", *path.relative_to(root).with_suffix("").parts)).removesuffix(".__init__")
        for path in root.rglob("*.py")
    )


def test_base_install_imports_every_module():
    assert {"PIL", "pyocr", "setfitcv"} <= _extra_only_import_names()
    modules = [m for m in _orchestration_modules() if m not in STAGE_ONLY_MODULES]
    assert _failures_without_extras(modules) == {}


def test_stage_only_modules_do_need_their_extra():
    assert set(_failures_without_extras(sorted(STAGE_ONLY_MODULES))) == STAGE_ONLY_MODULES
