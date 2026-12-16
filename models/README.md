# Auto Cut model inventory

The app consumes one portable model.json. Each export contains the dense pause
network, pause margin regression, BiGRU selector, normalization and thresholds.
Models 3 and 4 include pause.keras, selector.keras and params.json.

| Directory | Recordings | Labelled pauses | Repetition groups | Use |
|---|---:|---:|---:|---|
| Model-3 | 56 | 30,372 | 2,994 | Default, before Önharckép |
| Model-4 | 65 | 32,297 | 3,095 | Experimental, includes Önharckép 1–9 |

Model-5e is opt-in. It combines Model-3's selector.keras with timing.keras
trained on 53 recordings (27,475 pauses), calibrated on seven and compared
on eight. To revert, select Default · Model-3 in Auto Cut and export again.
Existing Studio One projects are unaffected.

For another local experiment run audiobook-editor/scripts/timing_round.sh
with absolute paths to the indexed training directory (data/index.json and
Onharckep/), the original kor-3 directory and the Hoseg cache. This uses
the local .venv and .venv-tf environments and creates a fresh timestamped
directory with a progress window, version hashes, control projects and
Visszameres.csv. No training run replaces bundled versions.

Whisper large-v3 is an unchanged upstream model. The whisper submodule pins the
MLX Git revision. A regular clone is sufficient. The packager reads the full
submodule weights when available, otherwise it uses the matching Hugging Face
cache or downloads that revision. The script verifies both SHA-256 digests.
For offline builds set WHISPER_SNAPSHOT to a folder containing config.json
and the actual weights.npz, not the Git LFS pointer. When changing the submodule,
update the revision and hashes in scripts/whisper_snapshot.py as well.
