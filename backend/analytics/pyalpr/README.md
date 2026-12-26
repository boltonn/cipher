# pyalpr

License plates on vehicles in photos. Used by `cipher detect-plates`; the same models as the
blackbox video tool (which reads plates inside tracked vehicle crops), applied to single photos.

## How a photo is read

Cheapest check first:

1. **Vehicle gate.** A COCO detector (Ultralytics YOLO26, `car` / `motorcycle` / `bus` / `truck`).
   Signs, posters, screenshots and documents stop here. One exception: with no vehicle in frame, a
   plate filling at least `close_up_fraction` of the photo's width (a close-up of a car's rear) is
   read, but only ever as a suggestion.
2. **Plate detector inside each vehicle crop** (open-image-models YOLOv9-t, 384 px).
3. **Plate on the vehicle:** the plate's centre is inside the vehicle box and in its lower part
   (`lower_fraction`), where bumpers are.
4. **Plate shape:** at least `min_plate_width` pixels wide, width / height between `min_aspect` and
   `max_aspect`.
5. **OCR** (fast-plate-ocr `cct-s-v2-global`, Latin plates, with a region guess). The mean
   per-character confidence decides: at or above `confident` the read is `is_confident`; below it,
   it is a suggestion.

Text checks (normalizing, "has letters and digits") are pyselectors', applied by the pipeline step.
pyselectors has no per-country plate formats yet; the OCR's region guess is kept on each read for that.

```python
from PIL import Image
from pyalpr.reader import PlateFinder

finder = PlateFinder()  # loads the three models once
for read in finder.find(Image.open("street.jpg")):
    print(read.text, round(read.confidence, 2), read.is_confident, read.vehicle_class, read.region)
```

## Models and settings

| Step | Model (name to fetch it by) | Library | Files |
|---|---|---|---|
| Vehicle gate | Ultralytics **YOLO26s** (COCO) | `ultralytics` | `yolo26s.pt` |
| Plate detector | **`yolo-v9-t-384-license-plate-end2end`** | `open-image-models` | `yolo-v9-t-384-license-plates-end2end.onnx` |
| Plate OCR | **`cct-s-v2-global-model`** | `fast-plate-ocr` | `cct_s_v2_global.onnx`, `cct_s_v2_global_plate_config.yaml` |

Download (the same URLs each library fetches from; all checked 2026-12-06):

- `yolo26s.pt`: https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo26s.pt
- `yolo-v9-t-384-license-plates-end2end.onnx`:
  https://github.com/ankandrew/open-image-models/releases/download/assets/yolo-v9-t-384-license-plates-end2end.onnx
- `cct_s_v2_global.onnx`: https://github.com/ankandrew/cnn-ocr-lp/releases/download/arg-plates/cct_s_v2_global.onnx
- `cct_s_v2_global_plate_config.yaml`:
  https://github.com/ankandrew/cnn-ocr-lp/releases/download/arg-plates/cct_s_v2_global_plate_config.yaml

The models are in `PLATE_MODEL_DIR` (default `$MODEL_DIR/plates`, filled by `cipher download-models --only plates`).
`PYALPR__*` environment variables set the rest:

| Setting | Default |
|---|---|
| `VEHICLE_MODEL` | `yolo26s.pt` |
| `PLATE_DETECTOR` | `yolo-v9-t-384-license-plates-end2end.onnx` |
| `PLATE_OCR`, `PLATE_OCR_CONFIG` | `cct_s_v2_global.onnx` + `_plate_config.yaml` |
| `DEVICE` | `cpu`; a CUDA index such as `0` for GPU |
| `VEHICLE_CONFIDENCE`, `PLATE_CONFIDENCE` | 0.35, 0.4 |
| `MIN_PLATE_WIDTH`, `MIN_ASPECT`, `MAX_ASPECT`, `LOWER_FRACTION` | 16, 1.3, 6.5, 0.35 |
| `CLOSE_UP_FRACTION` | 0.2 |
| `CONFIDENT` | 0.85 |

Install: `uv sync --extra plate-detection` from `libs/cipher-orchestration` (the `cuda` extra
adds onnxruntime-gpu).

## Precision

Not measured yet. Before running over a whole dataset, label a sample of reads (right plate, wrong
text, not a plate) and tune `CONFIDENT` and the gate; `cipher detect-plates --limit` runs on a sample.
