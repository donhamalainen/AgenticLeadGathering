"""Console output and a JSONL trace of everything the agents do (tool calls, messages, routing)."""

from __future__ import annotations

import json
import shutil
import textwrap
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from agent_framework import FunctionInvocationContext, function_middleware

COLORS = {
    "LeadSupervisor": "\033[95m",
    "CompanyFinder": "\033[94m",
    "ContactResearcher": "\033[92m",
    "FinanceAnalyst": "\033[96m",
    "LeadScorer": "\033[93m",
    "user": "\033[97m",
}
RESET, DIM = "\033[0m", "\033[2m"


def _short(text: str, limit: int) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


class Tracer:
    def __init__(self, output_dir: Path, verbose: bool = True) -> None:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        self.path = Path(output_dir) / f"trace_{stamp}.jsonl"
        self.verbose = verbose
        self.tool_calls = 0
        self.turns = 0
        self._t0 = time.perf_counter()
        self.width = min(shutil.get_terminal_size((100, 20)).columns, 110)
        self.subagents: set[str] = set()  # tool names that are really sub-agents

    def _write(self, kind: str, **data: Any) -> None:
        record = {"t": round(time.perf_counter() - self._t0, 2), "kind": kind, **data}
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

    def _print(self, text: str) -> None:
        if self.verbose:
            print(text, flush=True)

    # -- events ---------------------------------------------------------------------------
    def task(self, question: str) -> None:
        self._write("task", text=question)
        self._print(f"\n{COLORS['user']}USER TASK:{RESET} {question}\n")

    def delegated(self, agent: str, task: str) -> None:
        self._write("delegate", to=agent, task=task)
        color = COLORS.get(agent, "")
        self._print(f"{COLORS['LeadSupervisor']}LeadSupervisor{RESET} → {color}{agent}{RESET}: {_short(task, 160)}")

    def message(self, agent: str, text: str) -> None:
        if not text.strip():
            return
        self.turns += 1
        self._write("message", agent=agent, text=text)
        color = COLORS.get(agent, "")
        clipped = text.strip() if len(text) <= 1500 else text.strip()[:1500] + " ..."
        lines = [textwrap.fill(ln, self.width - 4) if ln.strip() else "" for ln in clipped.splitlines()]
        body = textwrap.indent("\n".join(lines), "    ")
        self._print(f"{color}{agent}:{RESET}\n{body}\n")

    def final(self, text: str) -> None:
        self._write("final", text=text)
        self._print(f"\n{COLORS['LeadSupervisor']}FINAL SUMMARY (LeadSupervisor):{RESET}\n{text.strip()}\n")

    def error(self, where: str, detail: str) -> None:
        self._write("error", where=where, detail=detail)
        self._print(f"\033[91m[error in {where}] {detail}{RESET}")

    def summary(self) -> dict:
        info = {"seconds": round(time.perf_counter() - self._t0, 1), "agent_turns": self.turns,
                "tool_calls": self.tool_calls, "trace_file": str(self.path)}
        self._write("summary", **info)
        return info

    # -- middleware ----------------------------------------------------------------------
    def for_agent(self, agent_name: str):
        """Function-call middleware that records each tool call made by `agent_name`."""

        @function_middleware
        async def trace_tool_calls(context: FunctionInvocationContext, call_next) -> None:
            args = context.arguments
            args = args.model_dump(exclude_none=True) if hasattr(args, "model_dump") else dict(args or {})
            started = time.perf_counter()
            is_agent = context.function.name in self.subagents
            if is_agent:
                self.delegated(context.function.name, str(args.get("task", "")))
            await call_next()
            self.tool_calls += 1
            result = context.result
            if isinstance(result, list):
                result_text = " ".join(str(getattr(c, "text", None) or c) for c in result)
            else:
                result_text = result if isinstance(result, str) else str(result)
            self._write("tool_call", agent=agent_name, tool=context.function.name, arguments=args,
                        result=result_text[:4000], ms=round((time.perf_counter() - started) * 1000))
            if is_agent:
                self.message(context.function.name, result_text)
                return
            color = COLORS.get(agent_name, "")
            self._print(
                f"  {color}{agent_name}{RESET} {DIM}⚙ {context.function.name}"
                f"({_short(json.dumps(args, ensure_ascii=False), 110)}) → {_short(result_text, 120)}{RESET}"
            )

        return trace_tool_calls
