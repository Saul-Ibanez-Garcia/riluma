#!/usr/bin/env python3
"""Run the CPU CLIP inference check only when the model/dependency module changes."""
from __future__ import annotations

import math
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) != 2:
        print(f"Uso: {Path(sys.argv[0]).name} /ruta/modelo", file=sys.stderr)
        return 2
    model_path = Path(sys.argv[1])
    try:
        import torch
        from PIL import Image
        from transformers import CLIPModel, CLIPProcessor
        if torch.version.cuda is not None:
            raise RuntimeError("Se esperaba PyTorch CPU, pero se detectó CUDA.")
        torch.set_num_threads(1)
        processor = CLIPProcessor.from_pretrained(str(model_path), local_files_only=True)
        model = CLIPModel.from_pretrained(str(model_path), local_files_only=True)
        model.to("cpu")
        model.eval()
        image = Image.new("RGB", (224, 224), (96, 112, 128))
        inputs = processor(text=["a video frame"], images=image, return_tensors="pt", padding=True)
        with torch.inference_mode():
            result = model(**inputs)
        score = float(result.logits_per_image[0, 0].item())
        if not math.isfinite(score):
            raise RuntimeError("La inferencia CLIP devolvió un valor no finito.")
        print(f"CLIP_SELF_TEST_OK: torch={torch.__version__}, inferencia CPU válida (score={score:.4f}).")
        return 0
    except Exception as exc:
        print(f"CLIP_SELF_TEST_FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
