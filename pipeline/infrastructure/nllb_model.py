"""Fetch pinned CTranslate2 NLLB-200 weights once into the persistent model volume."""

import hashlib
import os
import time
import uuid
from pathlib import Path

REPO = "JustFrederik/nllb-200-distilled-600M-ct2-int8"
REVISION = "302d78f00e6fdb50a1064059df7c392b735e9d05"
DIGESTS = {
    "config.json": "0c2f6fa2057c7264d052fb4a62ba3476eeae70487acddfa8e779a53a00cbf44c",
    "shared_vocabulary.txt": "a132a83330f45514c2476eb81d1d69b3c41762264d16ce0a7ea982e5d6c728e5",
    "tokenizer.json": "e316b82de11d0f951f370943b3c438311629547285129b0b81dadabd01bca665",
    "model.bin": "ed1beaf75134de7505315a5223162f56acff397eff6b50638a500d3936fe707b",
}


def verified(path, digest):
    if not path.is_file():
        return False
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest() == digest


def download(path, digest):
    import requests

    url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{path.name}"
    temp = path.with_name(uuid.uuid4().hex + ".part")
    print(f"[nllb] Tải {path.name} lần đầu...", flush=True)
    try:
        for attempt in range(3):
            try:
                with requests.get(url, stream=True, timeout=(10, 45)) as response:
                    response.raise_for_status()
                    with temp.open("wb") as dest:
                        for chunk in response.iter_content(1024**2):
                            dest.write(chunk)
                if not verified(temp, digest):
                    raise ValueError("SHA-256")
                temp.replace(path)
                return
            except (requests.RequestException, ValueError) as exc:
                if attempt == 2:
                    raise RuntimeError(
                        f"Không tải được {path.name} cho NLLB ({type(exc).__name__})."
                    ) from None
                time.sleep(2)
    finally:
        temp.unlink(missing_ok=True)


def prepare_model():
    root = (
        Path(os.getenv("HF_HOME") or Path.home() / ".cache" / "huggingface")
        / "vietdub-nllb"
        / REVISION
    )
    root.mkdir(parents=True, exist_ok=True)
    for filename, digest in DIGESTS.items():
        path = root / filename
        if not verified(path, digest):
            if os.getenv("HF_HUB_OFFLINE") == "1":
                raise RuntimeError(f"NLLB thiếu hoặc hỏng {filename}.")
            download(path, digest)
    return root


if __name__ == "__main__":
    prepare_model()
    print("NLLB OK")
