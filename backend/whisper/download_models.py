"""Install the immutable public model artifacts and check their SHA-256 before use."""

import argparse
import hashlib
import tempfile
import urllib.request
from pathlib import Path


MODELS = {
    "ggml-small-q5_1.bin": (
        "https://huggingface.co/ggerganov/whisper.cpp/resolve/"
        "5359861c739e955e79d9a303bcbc70fb988958b1/ggml-small-q5_1.bin",
        "ae85e4a935d7a567bd102fe55afc16bb595bdb618e11b2fc7591bc08120411bb",
    ),
    "ggml-silero-v5.1.2.bin": (
        "https://huggingface.co/ggml-org/whisper-vad/resolve/"
        "9ffd54a1e1ee413ddf265af9913beaf518d1639b/ggml-silero-v5.1.2.bin",
        "29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf",
    ),
}


def fetch(root: Path, vad_only: bool = False) -> None:
    root.mkdir(parents=True, exist_ok=True)
    for name, (url, checksum) in MODELS.items():
        if vad_only and "silero" not in name:
            continue
        target = root / name
        if target.exists():
            with target.open("rb") as existing:
                if hashlib.file_digest(existing, "sha256").hexdigest() == checksum:
                    continue
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as tmp:
            path = Path(tmp.name)
        try:
            digest = hashlib.sha256()
            with urllib.request.urlopen(url, timeout=90) as response, path.open("wb") as out:
                while chunk := response.read(1024 * 1024):
                    digest.update(chunk)
                    out.write(chunk)
            if digest.hexdigest() != checksum:
                raise ValueError(f"Checksum mismatch for {name}")
            path.chmod(0o644)
            path.replace(target)
            print(f"Verified {name} {checksum}", flush=True)
        finally:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--vad-only", action="store_true")
    args = parser.parse_args()
    fetch(args.directory, args.vad_only)
