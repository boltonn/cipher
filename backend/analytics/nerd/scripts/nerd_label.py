"""Label texts with a nerd checkpoint, in the shape ``llm_label.py`` writes (plus each span's score).

Used to add a checkpoint's confident spans to LLM labels (``synth.py swap --extra-labels``) and to compare
labellers with ``gold.py score --predictions``::

    uv run --no-sync python analytics/nerd/scripts/nerd_label.py ~/data/ner/rag/texts.jsonl \
        --model-dir ~/models/nerd/nerd-canon-v3 --device cuda --out ~/data/ner/rag/v3.jsonl
"""

import argparse
import json
from pathlib import Path

from nerd.model import NerdModel
from tqdm import tqdm

from cipher.schemas._base.common import ModelDevice


def main() -> None:
    """Parse arguments and label."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path)
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--device", type=ModelDevice, default=ModelDevice.CPU)
    parser.add_argument("--batch", type=int, default=64)
    args = parser.parse_args()
    model = NerdModel(model_dir=args.model_dir, device=args.device)
    rows = [json.loads(line) for line in args.source.read_text().split("\n") if line.strip()]
    with args.out.open("w") as f:
        for i in tqdm(range(0, len(rows), args.batch), mininterval=30):
            batch = rows[i : i + args.batch]
            for row, spans in zip(batch, model.infer_batch([r["text"] for r in batch]), strict=True):
                out = [
                    {"start": s.start_offset, "end": s.end_offset, "label": s.label, "score": round(s.score, 3)}
                    for s in spans
                ]
                f.write(json.dumps({"doc_id": row["doc_id"], "model": args.model_dir, "spans": out}) + "\n")
    print(f"{len(rows)} texts -> {args.out}")


if __name__ == "__main__":
    main()
