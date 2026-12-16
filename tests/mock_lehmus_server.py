"""A scripted stand-in for the Lehmus AI /v1/responses endpoint, for offline tests.

It is NOT a language model. It recognises which agent is calling (from its instructions)
and replays a fixed plan with real tool calls: the supervisor delegates to the four
specialists, the ContactResearcher fetches pages (served by tests/mock_web_server.py) and
first tries to record a made-up e-mail address, which the record_contact guardrail must
reject. This exercises everything except the model itself: HTTP, streaming, tool loops,
agents-as-tools, parallel calls, guardrails and the exported files.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

REQUEST_LOG: list[dict] = []
DUMP_FILE = os.getenv("MOCK_DUMP_FILE")
BID = re.compile(r"\b\d{7}-\d\b")


DOWN_MODELS = {"azsydsttjnlbfjbgqnwd"}  # gpt-oss-120b was not available on Lehmus in December 2026


def _id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def _text(content) -> str:
    if isinstance(content, str):
        return content
    return "".join((c.get("text") or "") for c in content or [] if isinstance(c, dict))


def _system_text(body: dict) -> str:
    text = body.get("instructions") or ""
    for item in body.get("input", []):
        if isinstance(item, dict) and item.get("role") in ("system", "developer"):
            text += "\n" + _text(item.get("content"))
    return text


def _turn(body: dict) -> tuple[str, list[dict]]:
    """(last user message, [{name, args, output}] for the tool calls made since it)."""
    items = body.get("input", [])
    last_user = max((i for i, it in enumerate(items) if isinstance(it, dict) and it.get("role") == "user"), default=-1)
    user_text = _text(items[last_user].get("content")) if last_user >= 0 else ""
    calls, outputs = {}, {}
    for it in items[last_user + 1:]:
        if not isinstance(it, dict):
            continue
        if it.get("type") == "function_call":
            calls[it["call_id"]] = {"name": it["name"], "args": json.loads(it.get("arguments") or "{}")}
        elif it.get("type") == "function_call_output":
            out = it.get("output")
            outputs[it["call_id"]] = out if isinstance(out, str) else json.dumps(out)
    done = []
    for cid, c in calls.items():
        raw = outputs.get(cid, "")
        try:
            parsed = json.loads(raw)
        except Exception:  # noqa: BLE001
            parsed = raw
        done.append({**c, "output": parsed})
    return user_text, done


def _call(_tool: str, **arguments) -> dict:
    return {"type": "function_call", "id": _id("fc"), "call_id": _id("call"), "name": _tool,
            "arguments": json.dumps(arguments), "status": "completed"}


def _msg(text: str) -> dict:
    return {"type": "message", "id": _id("msg"), "role": "assistant", "status": "completed",
            "content": [{"type": "output_text", "text": text, "annotations": []}]}


def _reasoning(text: str) -> dict:
    return {"type": "reasoning", "id": _id("rs"), "summary": [],
            "content": [{"type": "reasoning_text", "text": text}]}


def _named(done: list[dict], name: str) -> list[dict]:
    return [d for d in done if d["name"] == name]


def supervisor(task: str, done: list[dict]) -> list[dict]:
    progress = _named(done, "get_progress")
    if not _named(done, "CompanyFinder"):
        return [_reasoning("Start by shortlisting."), _call("CompanyFinder", task=f"Shortlist leads. {task}")]
    if len(progress) == 0:
        return [_call("get_progress")]
    if not _named(done, "ContactResearcher"):
        leads = progress[0]["output"]["leads"]
        calls = [_call("ContactResearcher", task=f"Research {l['business_id']} {l['name']}") for l in leads]
        ids = " ".join(l["business_id"] for l in leads)
        return calls + [_call("FinanceAnalyst", task=f"Record financials for {ids}")]
    if len(progress) == 1:
        return [_call("get_progress")]
    if not _named(done, "LeadScorer"):
        ids = " ".join(l["business_id"] for l in progress[1]["output"]["leads"])
        return [_call("LeadScorer", task=f"Score {ids}")]
    if not _named(done, "export_leads"):
        return [_call("export_leads")]
    out = _named(done, "export_leads")[0]["output"]
    ranking = ", ".join(f"{r['name']} ({r['score']})" for r in out.get("ranking", []))
    return [_msg(f"Done. Ranked leads: {ranking}. Files: {', '.join(out.get('files', []))}.")]


def finder(task: str, done: list[dict]) -> list[dict]:
    search = _named(done, "search_companies")
    if not search:
        return [_call("search_companies", sort="taxable_income", limit=10)]
    ids = [c["business_id"] for c in search[0]["output"]["companies"][:4]]
    if not _named(done, "check_prh"):
        return [_call("check_prh", business_ids=ids)]
    if not _named(done, "shortlist_companies"):
        # one id outside the search definition and one bankrupt company: the tool must reject both
        return [_call("shortlist_companies", business_ids=["1829541-7", "2754539-3"] + ids,
                      reason="Largest by taxable income")]
    out = _named(done, "shortlist_companies")[0]["output"]
    return [_msg("Shortlisted: " + ", ".join(out["added"]))]


def contact(task: str, done: list[dict]) -> list[dict]:
    bid = BID.search(task).group(0)
    company = _named(done, "get_company")
    if not company:
        return [_call("get_company", business_id=bid)]
    website = company[0]["output"].get("website")
    prh = _named(done, "check_prh")
    if not website and not prh:
        return [_call("check_prh", business_ids=[bid])]
    if not website and prh:
        website = (prh[0]["output"]["results"] or [{}])[0].get("website")
    pages = _named(done, "fetch_page")
    records = _named(done, "record_contact")
    if not website:
        if not _named(done, "record_no_contact"):
            return [_call("record_no_contact", business_id=bid, reason="No website in the registry")]
        return [_msg(f"{bid} - not found - no website")]
    if not pages:
        return [_call("fetch_page", url=website)]
    if len(pages) == 1:
        hinted = [l["url"] for l in pages[0]["output"].get("links", []) if l["contact_hint"]]
        if hinted:
            return [_call("fetch_page", url=hinted[0])]
    page = pages[-1]["output"]
    host = re.sub(r"^https?://", "", website).split("/")[0]
    if not records:  # a made-up address first: the guardrail must reject it
        return [_call("record_contact", business_id=bid, source_url=page["url"], level="decision_maker",
                      name="Testi Esimerkki", role="toimitusjohtaja", email=f"ceo@{host}")]
    if len(records) == 1:
        m = re.search(r"Toimitusjohtaja:?\s*([^\n]+?)\s*(?:\n|Puh)", page["text"])
        return [_call("record_contact", business_id=bid, source_url=page["url"], level="decision_maker",
                      name=m.group(1).strip() if m else None, role="toimitusjohtaja",
                      email=(page["emails"] or [None])[0], phone=(page["phones"] or [None])[0])]
    return [_msg(f"{bid} - found - decision maker")]


def finance(task: str, done: list[dict]) -> list[dict]:
    ids = BID.findall(task)
    got = _named(done, "get_registry_financials")
    if not got:
        return [_call("get_registry_financials", business_id=b) for b in ids]
    if not _named(done, "record_financials"):
        return [_call("record_financials", business_id=g["output"]["business_id"],
                      taxable_income_eur=g["output"]["taxable_income_eur"], revenue_eur=g["output"]["revenue_eur"],
                      revenue_year=g["output"]["revenue_year"], note="from registry") for g in got]
    return [_msg("Financials recorded for " + ", ".join(ids))]


def scorer(task: str, done: list[dict]) -> list[dict]:
    ids = BID.findall(task)
    if not _named(done, "get_criteria"):
        return [_call("get_criteria")]
    scored = _named(done, "score_lead")
    if not scored:
        return [_call("score_lead", business_id=b) for b in ids]
    if not _named(done, "record_rationale"):
        return [_call("record_rationale", business_id=s["output"]["business_id"],
                      rationale=f"Score {s['output']['score']} from the criteria.") for s in scored]
    return [_msg("; ".join(f"{s['output']['business_id']} - {s['output']['score']}" for s in scored))]


SCRIPTS = {"You are the LeadSupervisor": supervisor, "You are the CompanyFinder": finder,
           "You are the ContactResearcher": contact, "You are the FinanceAnalyst": finance,
           "You are the LeadScorer": scorer}


def script(body: dict) -> list[dict]:
    system = _system_text(body)
    task, done = _turn(body)
    for marker, fn in SCRIPTS.items():
        if marker in system:
            return fn(task, done)
    return [_msg("Mock model: unknown agent.")]


def build_response(body: dict, output: list[dict]) -> dict:
    return {
        "id": _id("resp"), "object": "response", "created_at": int(time.time()), "status": "completed",
        "model": body.get("model", "mock"), "output": output, "parallel_tool_calls": True,
        "tool_choice": body.get("tool_choice", "auto"), "tools": body.get("tools", []),
        "usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120,
                  "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}},
        "error": None, "incomplete_details": None, "instructions": None, "metadata": {},
        "temperature": None, "top_p": None, "text": {"format": {"type": "text"}}, "store": False,
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # silence default logging
        pass

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("content-length", 0))
        body = json.loads(self.rfile.read(length) or b"{}")
        if self.path.rstrip("/") != "/v1/responses":
            self.send_response(404)
            self.end_headers()
            return
        if self.headers.get("authorization", "") != "Bearer test":
            self.send_response(401)
            self.end_headers()
            return
        if body.get("model") in DOWN_MODELS:  # like Lehmus when a model is not loaded
            self._json(404, {"error": {"message": f"model \"{body['model']}\" not found or not ready",
                                       "type": "invalid_request_error"}})
            return
        if body.get("previous_response_id") or body.get("conversation"):
            # Like many self-hosted gateways, this mock keeps no server-side state.
            self._json(400, {"error": {"message": "previous_response_id is not supported"}})
            return
        REQUEST_LOG.append(body)
        if DUMP_FILE:
            with open(DUMP_FILE, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(body) + "\n")
        output = script(body)
        resp = build_response(body, output)
        if body.get("stream"):
            self._sse(resp)
        else:
            self._json(200, resp)

    def _json(self, status: int, payload: dict) -> None:
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _sse(self, resp: dict) -> None:
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        seq = 0

        def send(event: dict) -> None:
            nonlocal seq
            event["sequence_number"] = seq
            seq += 1
            self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())

        in_progress = dict(resp, status="in_progress", output=[])
        send({"type": "response.created", "response": in_progress})
        for i, item in enumerate(resp["output"]):
            send({"type": "response.output_item.added", "output_index": i, "item": item})
            if item["type"] == "message":
                text = item["content"][0]["text"]
                send({"type": "response.content_part.added", "item_id": item["id"], "output_index": i,
                      "content_index": 0, "part": {"type": "output_text", "text": "", "annotations": []}})
                for chunk in re.findall(r".{1,40}", text, flags=re.S):
                    send({"type": "response.output_text.delta", "item_id": item["id"], "output_index": i,
                          "content_index": 0, "delta": chunk, "logprobs": []})
                send({"type": "response.output_text.done", "item_id": item["id"], "output_index": i,
                      "content_index": 0, "text": text, "logprobs": []})
                send({"type": "response.content_part.done", "item_id": item["id"], "output_index": i,
                      "content_index": 0, "part": item["content"][0]})
            elif item["type"] == "function_call":
                send({"type": "response.function_call_arguments.delta", "item_id": item["id"],
                      "output_index": i, "delta": item["arguments"]})
                send({"type": "response.function_call_arguments.done", "item_id": item["id"],
                      "output_index": i, "arguments": item["arguments"], "name": item["name"]})
            send({"type": "response.output_item.done", "output_index": i, "item": item})
        send({"type": "response.completed", "response": resp})
        self.wfile.flush()


def start(port: int = 8765) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    srv = start(a.port)
    print(f"Mock Lehmus /v1/responses listening on http://127.0.0.1:{a.port}/v1 (API key: 'test')")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        srv.shutdown()
