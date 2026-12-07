# Model registry

Each published model lives in its own folder. **Weights are never committed** (see root `.gitignore`);
only the model card and checksum are. Upload `weights.pt` to the lab drive / GitHub Release assets and
put the link in the model card.

```text
models/
└── <version>/                  e.g. yolov8n-sku-v1
    ├── MODEL_CARD.md           # data, training config, metrics, limits, license, download link
    ├── SHA256SUMS              # checksum verified at load time
    └── weights.pt              # downloaded locally, git-ignored
```

| Version | Base | Data | mAP@0.5 (split) | mAP@0.5:0.95 (split) | Download |
|---|---|---|---|---|---|
| `yolov8n-pretrained` | YOLOv8n COCO | — | _baseline_ | | Ultralytics release |
| `yolov8n-sku-v1` | YOLOv8n | sku110k-subset-v1 | | | |
| `yolo26s-sku110k-stage2-ep20` | `yolo26s.pt` | `sku110k-shelf-v2` | `0.9335` (`val` only; `test` pending) | `0.6002` (`val` only; `test` pending) | [Model Card](yolo26s-sku110k-stage2-ep20/MODEL_CARD.md) · [weights.pt](https://drive.google.com/uc?export=download&id=1FLq5jok2dyV3uDyCWFtu3GIctFTlSy_t) |

Verify downloaded weights against `SHA256SUMS` before starting the API (`load_detector` enforces the checksum automatically before deserialization):

```bash
(cd models/yolo26s-sku110k-stage2-ep20 && sha256sum -c SHA256SUMS)
```

Select the model served by the API with `MODEL_VERSION` and runtime profile variables in `.env` (see `.env.example`).
