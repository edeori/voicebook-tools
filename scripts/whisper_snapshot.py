"""Resolve the pinned MLX snapshot for packaging, including clones without Git LFS."""
from hashlib import file_digest
from pathlib import Path
import os

REVISION = "49e6aa286ad60c14352c404340ded53710378a11"
HASHES = {
    "config.json": "34982ce6ae286095000f82ae9583b3431639e8b092bf60c961f203745e6500e3",
    "weights.npz": "05ff791ce3630fae47e7c51004e9666204d786246ec07cac6110af768099b40d",
}


def snapshot():
    checkout = Path(__file__).resolve().parents[1] / "models" / "whisper"
    weights = checkout / "weights.npz"
    if os.environ.get("WHISPER_SNAPSHOT"):
        return Path(os.environ["WHISPER_SNAPSHOT"]).resolve()
    if weights.is_file() and weights.stat().st_size > 1024:
        return checkout
    from huggingface_hub import snapshot_download
    options = dict(repo_id="mlx-community/whisper-large-v3-mlx",
                   revision=REVISION, allow_patterns=list(HASHES))
    try:
        cached = Path(snapshot_download(**options, local_files_only=True))
        if all((cached / name).is_file() for name in HASHES):
            return cached
    except FileNotFoundError:
        pass
    return Path(snapshot_download(**options))


if __name__ == "__main__":
    root = snapshot()
    for name, expected in HASHES.items():
        with (root / name).open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != expected:
                raise SystemExit(f"Wrong Whisper snapshot: {root / name}")
    print(root)
