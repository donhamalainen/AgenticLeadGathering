"""Check which Lehmus models can do a full tool-call round trip on /v1/responses.

    python scripts/check_lehmus.py

For a quick check of your own setup use `python main.py --check` instead; this script tests
every model on Lehmus.

Uses only the standard library. Step 1 asks for a tool call; step 2 sends the tool result
back statelessly (store=false, full history), as the agents do, and expects a final answer.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from leadgather.config import Settings  # noqa: E402  (reads .env, explains setup problems)

_settings = Settings.from_env()
KEY = _settings.api_key
URL = _settings.base_url + "/responses"
MODELS = ["jwwqblcgkizlhxjjbkcp", "ctraxdkjuwfrlivzrhgt", "Qwen3.8-27B", "Qwen3.8-Flash-Next-NVFP4",
          "Muse-Glimmer-30B-NVFP4"]
TOOLS = [{"type": "function", "name": "add", "description": "Add two numbers",
          "parameters": {"type": "object", "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
                         "required": ["a", "b"]}}]


def post(body):
    req = urllib.request.Request(URL, data=json.dumps(body).encode(), method="POST",
                                 headers={"authorization": f"Bearer {KEY}", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"error": e.read().decode()[:300]}


for m in MODELS:
    t0 = time.time()
    user = {"role": "user", "content": "What is 2+3? Use the add tool, then answer with the number."}
    r1 = post({"model": m, "input": [user], "tools": TOOLS, "store": False})
    if r1.get("error"):
        print(f"{m:28} step1 ERROR {str(r1['error'])[:200]}")
        continue
    out = r1.get("output", [])
    types = [o.get("type") for o in out]
    calls = [o for o in out if o.get("type") == "function_call"]
    if not calls:
        text = " ".join(c.get("text", "") for o in out for c in o.get("content", []) or [] if isinstance(c, dict))
        print(f"{m:28} NO TOOL CALL  types={types}  text={text[:80]!r}")
        continue
    c = calls[0]
    history = [user] + [o for o in out if o.get("type") == "function_call"] + [
        {"type": "function_call_output", "call_id": c["call_id"], "output": "5"}]
    r2 = post({"model": m, "input": history, "tools": TOOLS, "store": False})
    if r2.get("error"):
        print(f"{m:28} tool call OK ({c['arguments']}) but step2 ERROR {str(r2['error'])[:200]}")
        continue
    text = " ".join(cc.get("text", "") for o in r2.get("output", []) for cc in (o.get("content") or [])
                    if isinstance(cc, dict) and cc.get("type") == "output_text")
    print(f"{m:28} OK  call={c['arguments']}  answer={text.strip()[:60]!r}  types1={types}  {time.time()-t0:.1f}s")
