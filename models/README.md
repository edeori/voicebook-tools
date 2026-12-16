# Auto Cut model inventory

The app consumes one portable model.json. Each export contains the dense pause
network, pause margin regression, BiGRU selector, normalization and thresholds.
The matching pause.keras, selector.keras and params.json are included for further training.

| Directory | Recordings | Labelled pauses | Repetition groups | Use |
|---|---:|---:|---:|---|
| Model-3 | 56 | 30,372 | 2,994 | Default, before Önharckép |
| Model-4 | 65 | 32,297 | 3,095 | Experimental, includes Önharckép 1–9 |

Whisper large-v3 is an unchanged upstream model. The whisper submodule pins the
MLX Git revision. A regular clone is sufficient. The packager reads the full
submodule weights when available, otherwise it uses the matching Hugging Face
cache or downloads that revision. The script verifies both SHA-256 digests.
For offline builds set WHISPER_SNAPSHOT to a folder containing config.json
and the actual weights.npz, not the Git LFS pointer. When changing the submodule,
update the revision and hashes in scripts/whisper_snapshot.py as well.
