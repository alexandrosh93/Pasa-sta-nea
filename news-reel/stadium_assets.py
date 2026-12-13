"""Optional helpers for Stadium examples and local photo masks. Never called by build.py."""

import argparse
import json
import urllib.parse
import urllib.request
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent
SAMPLES = ROOT / "examples" / "stadium"


def under_photos(name):
    target = (ROOT / name).resolve()
    if not target.is_relative_to((ROOT / "photos").resolve()):
        raise ValueError(f"Expected a local path in photos/: {name}")
    return target


def fetch_examples(script):
    """Only download known public media in the selected historical sample. Never replace local files."""
    if script.resolve().parent != SAMPLES or script.stem not in ("derby", "preview", "results"):
        raise ValueError("--fetch is for the three archived scripts only")
    manifest = json.loads((SAMPLES / "images.json").read_text(encoding="utf-8"))
    script_text = script.read_text(encoding="utf-8")
    for path, source in manifest.items():
        dest = under_photos(path)
        if json.dumps(path) not in script_text or dest.exists():
            continue
        url = urllib.parse.urlsplit(source["url"])
        if url.scheme != "https" or url.hostname not in ("www.kerkida.net", "www.24sports.com.cy"):
            raise ValueError(f"Unexpected source for {path}")
        request = urllib.request.Request(source["url"], headers={"User-Agent": "PasaStadium/1.0"})
        with urllib.request.urlopen(request, timeout=30) as response:
            data = response.read(16 * 1024 * 1024)
        if sha256(data).hexdigest() != source["sha256"]:
            raise ValueError(f"Source has changed for {path}. Inspect the new image before using it.")
        with Image.open(BytesIO(data)) as decoded:
            decoded.verify()
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as file:
            file.write(data)
        print(path)


def mask(session, subject):
    """Keep the original coordinates, including when two players share a source photo."""
    dest = under_photos(subject["matte"])
    if dest.exists():
        return
    with Image.open(under_photos(subject["image"])) as raw:
        photo = ImageOps.exif_transpose(raw).convert("RGB")
    left, right = subject.get("mask_span", [0, 1])
    if not 0 <= left < right <= 1:
        raise ValueError("mask_span is [left, right] within 0..1")
    width, height = 1600, round(1600 * photo.height / photo.width)
    result = np.zeros((height, width), np.float32)
    crops = [(0.0, 1.0)] if (left, right) == (0, 1) else [(0.0, 1.0), (0.01, 0.63)]
    for top, bottom in crops:
        box = (left * photo.width, top * photo.height, right * photo.width, bottom * photo.height)
        square = photo.resize((320, 320), Image.Resampling.LANCZOS, box=box)
        x = np.asarray(square, np.float32) / 255
        x = (x - np.array([0.485, 0.456, 0.406], np.float32)) / np.array([0.229, 0.224, 0.225], np.float32)
        y = session.run(None, {session.get_inputs()[0].name: x.transpose(2, 0, 1)[None]})[0][0, 0]
        matte = np.clip((y - 0.085) / 0.83, 0, 1)
        x1, x2, y1, y2 = (
            round(left * width),
            round(right * width),
            round(top * height),
            round(bottom * height),
        )
        area = result[y1:y2, x1:x2]
        values = np.asarray(Image.fromarray(matte).resize((x2 - x1, y2 - y1), Image.Resampling.BICUBIC)).clip(
            0, 1
        )
        if top:
            # Refine the upper body while feathering the edge of the second crop.
            j = np.arange(y2 - y1)
            alpha = 0.85 * np.clip(np.minimum(j, j[::-1]) / 75, 0, 1)[:, None]
            area[:] = area * (1 - alpha) + values * alpha
        else:
            area[:] = values
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("xb") as file:
        Image.fromarray((255 * result).astype("uint8")).save(file, format="PNG")
    print(dest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("script", type=Path)
    parser.add_argument("--fetch", action="store_true", help="Fetch the referenced historical example photos")
    parser.add_argument("--model", type=Path, help="Local u2net_human_seg.onnx, for missing matte files")
    args = parser.parse_args()
    if not args.fetch and not args.model:
        parser.error("Choose --fetch or --model, or both")
    config = json.loads(args.script.read_text(encoding="utf-8"))
    if args.fetch:
        fetch_examples(args.script)
    if args.model:
        import onnxruntime as rt

        opts = rt.SessionOptions()
        opts.intra_op_num_threads = 3
        session = rt.InferenceSession(str(args.model), sess_options=opts, providers=["CPUExecutionProvider"])
        for subject in [config["hook"], *config["stadium"].get("teams", [])]:
            if subject.get("matte"):
                mask(session, subject)


if __name__ == "__main__":
    main()
