"""Benchmark reading identity documents: OCR + MRZ parsing vs Gemma 4 structured output vs both.

Configs, per image:

- `mrz`: Indra OCR, then `pyiddoc.find` (MRZ fields only, repaired, every check kept)
- `rules`: Indra OCR, then `pyiddoc.read_printed` (printed captions → values; no model)
- `rules_mrz`: `rules`, with the checked MRZ fields overriding (below); no model
- `llm`: Gemma 4 on the image alone (pyprompt `identity_document` pack, JSON schema)
- `llm_ocr`: Gemma 4 on the image plus the OCR text
- `llm_ocr_mrz`: Gemma 4 on the image, the OCR text and the checked MRZ fields
- `merged`: `llm_ocr`, with the checked MRZ fields overriding
- `merged_mrz`: `llm_ocr_mrz`, with the checked MRZ fields overriding

Checked MRZ fields: document number and dates where their check digit passes, codes / sex where every
check passes. Names stay the printed ones (the MRZ drops accents) and fall back to the MRZ's.

Ground truth is DocXPand-25k's test split (text_fields_recognition). An image shows one side of a
document, so a field is scored when that side has it, either printed or (for MRZ-only sides) in the
labelled MRZ. RP_CARD_TD2's MRZ is not a real layout (11-character number, both-line check), so its MRZ
is not used as ground truth. Values are compared case-, accent- and punctuation-folded; CER is edit
distance over the ground truth's length.

    set -a && . ./.env && set +a
    uv run --no-sync python scripts/benchmarks/eval_identity_documents.py --per-template 10 --out ~/data/cipher/benchmarks/identity-documents/runs/first
"""

import argparse
import asyncio
import base64
import io
import json
import random
import re
import statistics
import time
import unicodedata
from collections import defaultdict
from html import unescape
from pathlib import Path

from PIL import Image
from pyiddoc import MrzResult, find, parse
from pyiddoc.printed import PrintedFields, read_printed
from pyocr.indra import IndraOcr
from pyocr.schemas import OcrRequest
from pyprompt.runner import PromptRunner
from pyprompt.schemas import LlmIdentityDocument
from pyprompt.settings import Settings

DATA = Path.home() / "data/cipher/benchmarks/identity-documents/docxpand-25k/DocXPand-25k"
CONFIGS = ("mrz", "rules", "rules_mrz", "llm", "llm_ocr", "llm_ocr_mrz", "merged", "merged_mrz")
LLM_CONFIGS = ("llm", "llm_ocr", "llm_ocr_mrz")
LABEL_FIELDS = {
    "family_name": "surname",
    "given_name": "given_names",
    "birth_date": "date_of_birth",
    "expires": "date_of_expiry",
    "date_issued": "date_of_issue",
    "document_number": "document_number",
    "nationality": "nationality",
    "gender": "sex",
    "birth_place": "place_of_birth",
    "authority": "issuing_authority",
    "personal_number": "personal_number",
    "address": "address",
    "country_code": "issuing_country",
}
DOCUMENT_TYPES = {"PP": "passport", "ID": "identity_card", "RP": "residence_permit"}
NOT_ICAO_MRZ = {"RP_CARD_TD2-front"}
MAX_IMAGE_SIDE = 2048


def fold(value: object) -> str:
    """Case, accents, punctuation and spacing folded away."""
    text = " ".join(value) if isinstance(value, list) else str(value)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    return " ".join(re.sub(r"[^\w]+", " ", text).split())


def label_date(value: str) -> str:
    """`dd.mm.yyyy` → ISO."""
    day, month, year = value.split(".")
    return f"{year}-{month}-{day}"


def edit_distance(a: str, b: str) -> int:
    """Levenshtein distance."""
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def mrz_fields(result: MrzResult, *, require_checks: bool) -> dict[str, str]:
    """Fields an MRZ gives; with `require_checks`, only those its checks vouch for."""
    if require_checks:
        return result.checked_fields()
    fields: dict[str, str] = {"surname": result.surname, "given_names": result.given_names}
    if result.document_number:
        fields["document_number"] = result.document_number
    for name in ("date_of_birth", "date_of_expiry"):
        value = getattr(result, name)
        if value and value.to_date():
            fields[name] = value.to_date().isoformat()
    for name in ("issuing_country", "nationality", "personal_number"):
        if getattr(result, name):
            fields[name] = getattr(result, name)
    if result.sex:
        fields["sex"] = result.sex.value
    return fields


def truth(document: dict) -> tuple[dict[str, str], list[str] | None, str]:
    """Ground-truth fields of the side this image shows, its MRZ lines, and its template."""
    annotation = document["annotations"][0]
    template = annotation["template"]
    (side_fields,) = annotation["fields"].values()
    fields: dict[str, str] = {}
    for label, name in LABEL_FIELDS.items():
        entry = side_fields.get(label)
        if not entry or entry.get("value") in (None, "", []):
            continue
        value = entry["value"]
        if name.startswith("date_"):
            value = label_date(value)
        elif name == "sex":
            value = {"F": "female", "M": "male"}.get(value, "unspecified")
        fields[name] = " ".join(value) if isinstance(value, list) else value
    mrz_lines = side_fields.get("mrz", {}).get("value")
    if mrz_lines and template not in NOT_ICAO_MRZ:
        for name, value in mrz_fields(parse(mrz_lines), require_checks=False).items():
            fields.setdefault(name, value)
    else:
        mrz_lines = None
    return fields, mrz_lines, template


def image_url(path: Path) -> str:
    """The image as a JPEG data URL, longest side capped."""
    image = Image.open(path).convert("RGB")
    image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=92)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()


def rules_fields(printed: PrintedFields) -> dict[str, str]:
    """Printed values in the scored form: ISO dates, sex as a word."""
    fields = {name: value for name, value in printed.values.items() if not name.startswith("date_")}
    if "sex" in fields:
        fields["sex"] = {"F": "female", "M": "male"}.get(fields["sex"], "unspecified")
    return fields | printed.dates


def llm_fields(reading: LlmIdentityDocument | None) -> dict[str, str]:
    """The non-empty scored fields of a model reading."""
    if reading is None:
        return {}
    return {
        name: value
        for name, value in reading.model_dump(exclude={"is_identity_document", "is_specimen", "document_type"}).items()
        if value not in (None, "")
    }


async def read_one(document: dict, *, ocr: IndraOcr, runner: PromptRunner, llm_slots: asyncio.Semaphore) -> dict:
    """Run every config on one image and return its scored row."""
    path = DATA / "documents" / document["filename"]
    fields, mrz_lines, template = truth(document)
    started = time.perf_counter()
    response = await ocr.ocr(path, OcrRequest())
    page = response.pages[0] if response.pages else None
    line_text = "\n".join(line.text for block in (page.blocks if page else []) for line in block.lines)
    ocr_text = unescape(page.markdown) if page else ""
    zones = find(line_text) or find(ocr_text)
    zone = zones[0] if zones else None
    ocr_lines = (
        line_text.splitlines() if line_text else [cell for row in ocr_text.splitlines() for cell in row.split("|")]
    )
    printed = read_printed(ocr_lines)
    ocr_seconds = time.perf_counter() - started
    checked = mrz_fields(zone, require_checks=True) if zone else {}

    url = image_url(path)
    readings: dict[str, LlmIdentityDocument | None] = {}
    seconds: dict[str, float] = {"mrz": ocr_seconds, "rules": ocr_seconds, "rules_mrz": ocr_seconds}
    for config, text, hints in (
        ("llm", None, None),
        ("llm_ocr", ocr_text, None),
        ("llm_ocr_mrz", ocr_text, checked or None),
    ):
        async with llm_slots:
            started = time.perf_counter()
            try:
                readings[config] = await runner.read_identity_document(url, ocr_text=text, mrz_fields=hints)
            except Exception as exc:  # noqa: BLE001 -- a failed read is scored as empty, and reported
                print(f"{document['filename']} {config}: {exc}")
                readings[config] = None
            seconds[config] = time.perf_counter() - started + (ocr_seconds if text else 0)
    seconds["merged"], seconds["merged_mrz"] = seconds["llm_ocr"], seconds["llm_ocr_mrz"]

    def with_mrz(fields: dict[str, str]) -> dict[str, str]:
        combined = fields | checked
        if zone:
            for name in ("surname", "given_names"):
                combined.setdefault(name, getattr(zone, name))
        return combined

    predictions = {
        "mrz": mrz_fields(zone, require_checks=False) if zone else {},
        "rules": rules_fields(printed),
        **{config: llm_fields(readings[config]) for config in LLM_CONFIGS},
    }
    predictions["rules_mrz"] = with_mrz(predictions["rules"])
    predictions["merged"] = with_mrz(predictions["llm_ocr"])
    predictions["merged_mrz"] = with_mrz(predictions["llm_ocr_mrz"])

    expected_type = DOCUMENT_TYPES[template[:2]]
    return {
        "filename": document["filename"],
        "template": template,
        "truth": fields,
        "predictions": predictions,
        "document_type": {
            config: (readings[config].document_type if readings.get(config) else None) for config in LLM_CONFIGS
        },
        "ocr_lines": ocr_lines,
        "expected_type": expected_type,
        "mrz": {
            "expected": mrz_lines,
            "found": zone.lines if zone else None,
            "is_valid": zone.is_valid if zone else None,
            "failed_checks": [c.check for c in zone.checks if not c.is_valid] if zone else None,
            "repairs": len(zone.repairs) if zone else None,
        },
        "seconds": seconds,
    }


def compare(name: str, expected: str, predicted: str | None) -> tuple[bool, float]:
    """Exact match and character error rate of one field."""
    if predicted is None:
        return False, 1.0
    if name in ("document_number", "personal_number"):
        expected, predicted = re.sub(r"\s", "", expected).upper(), re.sub(r"\s", "", predicted).upper()
    elif not name.startswith("date_") and name != "sex":
        expected, predicted = fold(expected), fold(predicted)
    distance = edit_distance(expected, predicted)
    return expected == predicted, min(1.0, distance / max(1, len(expected)))


def summarize(rows: list[dict]) -> dict:
    """Per-field exact match and CER per config, MRZ finding, document type and timing."""
    per_field: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        for name, expected in row["truth"].items():
            for config in CONFIGS:
                per_field[name][config].append(compare(name, expected, row["predictions"][config].get(name)))
    fields = {
        name: {
            config: {
                "n": len(scores),
                "exact": round(sum(s[0] for s in scores) / len(scores), 3),
                "cer": round(statistics.mean(s[1] for s in scores), 3),
            }
            for config, scores in configs.items()
        }
        for name, configs in sorted(per_field.items())
    }
    with_mrz = [row for row in rows if row["mrz"]["expected"]]
    mrz = {
        "images": len(with_mrz),
        "found": sum(bool(row["mrz"]["found"]) for row in with_mrz),
        "lines_exact": sum(row["mrz"]["found"] == row["mrz"]["expected"] for row in with_mrz),
        "all_checks_pass": sum(bool(row["mrz"]["is_valid"]) for row in with_mrz),
        "repaired": sum(bool(row["mrz"]["repairs"]) for row in with_mrz),
        "found_where_none": sum(
            bool(row["mrz"]["found"])
            for row in rows
            if not row["mrz"]["expected"] and row["template"] not in NOT_ICAO_MRZ
        ),
    }
    document_type = {
        config: round(sum(row["document_type"][config] == row["expected_type"] for row in rows) / len(rows), 3)
        for config in LLM_CONFIGS
    }
    seconds = {config: round(statistics.median(row["seconds"][config] for row in rows), 2) for config in CONFIGS}
    return {
        "images": len(rows),
        "fields": fields,
        "mrz": mrz,
        "document_type": document_type,
        "median_seconds": seconds,
    }


def print_summary(summary: dict) -> None:
    """Print the summary as a table."""
    print(f"\n{summary['images']} images; median seconds per image {summary['median_seconds']}")
    print(f"document type correct: {summary['document_type']}")
    print(f"MRZ: {summary['mrz']}\n")
    print("exact match (CER in summary.json)")
    print(f"{'field':<18}{'n':>5}" + "".join(f"{c:>13}" for c in CONFIGS))
    for name, configs in summary["fields"].items():
        n = next(iter(configs.values()))["n"]
        print(f"{name:<18}{n:>5}" + "".join(f"{configs[c]['exact']:>13.0%}" for c in CONFIGS))


def sample(per_template: int, seed: int) -> list[dict]:
    """`per_template` test images of each template side, the same ones for the same seed."""
    split = json.loads((DATA / "labels/splits/text_fields_recognition/DocXPand-25k_test.json").read_text())
    by_template: dict[str, list[dict]] = defaultdict(list)
    for document in split["documents"]:
        by_template[document["annotations"][0]["template"]].append(document)
    rng = random.Random(seed)
    return [doc for template in sorted(by_template) for doc in rng.sample(by_template[template], per_template)]


async def main() -> None:
    """Run the benchmark."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--per-template", type=int, default=10, help="Images per template side (18 template sides)")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--concurrency", type=int, default=4, help="LLM requests at once")
    parser.add_argument("--ocr-workers", type=int, default=8)
    parser.add_argument("--out", type=Path, required=True, help="Folder for rows.jsonl and summary.json")
    args = parser.parse_args()

    documents = sample(args.per_template, args.seed)
    args.out.mkdir(parents=True, exist_ok=True)
    ocr = IndraOcr(workers=args.ocr_workers)
    runner = PromptRunner(Settings())
    llm_slots = asyncio.Semaphore(args.concurrency)
    rows = []
    try:
        with (args.out / "rows.jsonl").open("w") as out:
            tasks = [read_one(doc, ocr=ocr, runner=runner, llm_slots=llm_slots) for doc in documents]
            for done, task in enumerate(asyncio.as_completed(tasks), 1):
                row = await task
                rows.append(row)
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
                print(f"\r{done}/{len(documents)}", end="", flush=True)
    finally:
        await ocr.aclose()
        await runner.aclose()
    summary = summarize(rows)
    summary["model"] = runner.model_name
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2))
    print_summary(summary)


if __name__ == "__main__":
    asyncio.run(main())
