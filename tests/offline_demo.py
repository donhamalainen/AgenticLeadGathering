"""One-command offline demo: scripted model server + fake websites, then main.py.

    python -m tests.offline_demo

The answers are canned (the mock is not a language model), but the agents, tools,
guardrails, web fetching and exported files are all real.
"""

import os
import subprocess
import sys
from pathlib import Path

from tests import mock_lehmus_server, mock_web_server

ROOT = Path(__file__).resolve().parent.parent

if __name__ == "__main__":
    llm, web = mock_lehmus_server.start(port=8765), mock_web_server.start(port=8766)
    env = dict(os.environ, LEHMUS_BASE_URL="http://127.0.0.1:8765/v1", LEHMUS_API_KEY="test",
               LEHMUS_API_MODE="responses", LEADS_ALLOW_LOCAL_URLS="1",
               LEADS_TEST_WEB_BASE="http://127.0.0.1:8766",
               PRH_BASE_URL="http://127.0.0.1:8766/opendata-ytj-api/v3",
               TAX_DATA_URL="http://127.0.0.1:8766/avoindata")
    try:
        code = subprocess.call([sys.executable, str(ROOT / "main.py"), "--max-leads", "3", "--no-input"], env=env, cwd=ROOT)
    finally:
        llm.shutdown()
        web.shutdown()
    sys.exit(code)
