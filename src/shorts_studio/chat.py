"""Keeps the conversations with Claude, so that the owner can follow them beside the page.

The worker says where the conversations of a step are saved, and the Claude module writes what it
sends and receives. This is only information: a problem here never stops a step.
"""

import json
import logging
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

FILE = "chat.jsonl"
LONGEST = 40_000  # characters of a message
LONGEST_RESULT = 3_000  # characters that a tool gave back
MOST = 300  # messages sent to the page at once
HIDDEN_TOOLS = {"StructuredOutput"}  # it only carries the answer, which is shown by itself
# What each tool is told that is worth showing.
TOOL_TEXTS = ("command", "file_path", "pattern", "url", "query", "path")

_folder: ContextVar[Path | None] = ContextVar("chat_folder", default=None)
_task: ContextVar[str] = ContextVar("chat_task", default="")


def save_in(folder: Path | None) -> None:
    """The conversations from now on belong to this attempt, or are not kept."""
    _folder.set(folder)


@contextmanager
def about(task: str) -> Iterator[None]:
    """What Claude does in the block, as the title of its conversations."""
    before = _task.set(task)
    try:
        yield
    finally:
        _task.reset(before)


class Talk:
    """One conversation, from the question to the answer."""

    def __init__(self, question: str):
        folder = _folder.get()
        self._file = folder / FILE if folder else None
        self._write("start", _task.get())
        self._write("question", question)

    def event(self, event: Mapping[str, Any]) -> None:
        """Something that Claude Code reported: a text, a tool, or what the tool gave back."""
        message = event.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        for part in content if isinstance(content, list) else []:
            if not isinstance(part, dict):
                continue
            match part.get("type"):
                case "text":
                    self._write("text", part.get("text"))
                case "thinking":
                    self._write("thinking", part.get("thinking"))
                case "tool_use" if part.get("name") not in HIDDEN_TOOLS:
                    self._write("tool", _tool_text(part.get("input")), name=str(part.get("name")))
                case "tool_result":
                    self._write("result", _result_text(part.get("content")), LONGEST_RESULT)

    def answer(self, answer: Any) -> None:
        self._write("answer", json.dumps(answer, indent=2, ensure_ascii=False))

    def stopped(self, error: BaseException) -> None:
        self._write("stopped", str(error) or type(error).__name__)

    def _write(self, kind: str, text: Any, longest: int = LONGEST, **more: str) -> None:
        if self._file is None or not isinstance(text, str) or not (text.strip() or kind == "start"):
            return
        if len(text) > longest:
            text = f"{text[:longest]}\n… ({len(text) - longest:,} more characters are not shown)"
        now = datetime.now(UTC).isoformat(timespec="seconds")
        line = json.dumps({"kind": kind, "text": text, "at": now} | more, ensure_ascii=False)
        try:
            with self._file.open("a", encoding="utf-8", errors="replace", newline="\n") as file:
                file.write(line + "\n")
        except OSError as error:
            log.warning("A message of Claude could not be saved: %s", error)


def read(folder: Path, after: int | None = None) -> tuple[list[dict[str, Any]], int, int]:
    """The messages after a position in the file, the next position, and how many were left out.

    Without a position, it gives the newest ones.
    """
    try:
        data = (folder / FILE).read_bytes()
    except OSError:
        return [], 0, 0
    start = after if after is not None and 0 <= after <= len(data) else 0
    end = data.rfind(b"\n") + 1  # the last line may still be half written
    lines = data[start:end].splitlines(keepends=True) if end > start else []
    skipped = 0
    if after is None:
        skipped = max(0, len(lines) - MOST)
        lines = lines[skipped:]
    else:
        end = start + sum(len(line) for line in lines[:MOST])
        lines = lines[:MOST]
    messages = []
    for line in lines:
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if isinstance(message, dict):
            messages.append(message)
    return messages, max(start, end), skipped


def _tool_text(given: Any) -> str:
    if not isinstance(given, dict):
        return "…"
    texts = [given[name] for name in TOOL_TEXTS if isinstance(given.get(name), str)]
    return texts[0] if texts else json.dumps(given, ensure_ascii=False)


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    parts: Sequence[Any] = content if isinstance(content, list) else []
    texts = []
    for part in parts:
        if isinstance(part, dict):
            picture = part.get("type") == "image"
            texts.append("(a picture)" if picture else str(part.get("text", "")))
    return "\n".join(texts)
