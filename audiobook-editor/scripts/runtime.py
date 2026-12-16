"""Entrypoint run by the packaged macOS application in isolated Python mode."""
import os
from pathlib import Path
import sys
root=Path(__file__).resolve().parent
os.environ.update(HF_HUB_OFFLINE="1",HF_HUB_DISABLE_TELEMETRY="1",
                  PATH=str(root.parent/"bin")+":/usr/bin:/bin")
from audiobook_editor import asr
from audiobook_editor.cli import main
asr.MODELS["large-v3"]=str(root/"whisper")
if __name__=="__main__":
    main()
