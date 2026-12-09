import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import os
import uvicorn
uvicorn.run("server.app:app", host="127.0.0.1", port=int(os.environ.get("SHW_PORT", "8890")), log_level="warning")   # SHW_PORT : instance de test
