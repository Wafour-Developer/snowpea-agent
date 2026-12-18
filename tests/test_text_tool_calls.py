"""Text tool-call recovery when the vendor returns markup instead of tool_calls."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from _support import Recorder, make_daemon

from snowpea_core.agent import loop as agent_loop
from snowpea_core.providers.base import ChatMessage, StreamEvent, ToolCall, ToolSpec, Usage
from snowpea_core.providers.normalize import OpenAIStreamNormalizer, messages_to_openai
from snowpea_core.providers.presets import PRESETS
from snowpea_core.providers.text_tool_calls import _split_prose_tail, recover_from_text
from snowpea_core.tools.registry import Tool, ToolResult

PROCESS_OUTPUT = ToolSpec(
    name="process_output",
    description="read background output",
    input_schema={
        "type": "object",
        "properties": {"id": {"type": "string"}},
        "required": ["id"],
    },
)

SHELL = ToolSpec(
    name="shell",
    description="run shell",
    input_schema={
        "type": "object",
        "properties": {
            "command": {"type": "string"},
            "background": {"type": "boolean"},
        },
        "required": ["command"],
    },
)

WRITE_FILE = ToolSpec(
    name="write_file",
    description="write file",
    input_schema={
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "content": {"type": "string"},
        },
        "required": ["path", "content"],
    },
)

QWEN_TAIL = """
<tool_call>
<function=process_output>
<parameter=id>
bg-1
</parameter>
</function>
</tool_call>
"""

HERMES_TAIL = (
    '<tool_call>{"name": "shell", "arguments": {"command": "ls", "background": false}}'
    "</tool_call>"
)

FENCED_QWEN = f"```\n{QWEN_TAIL.strip()}\n```"


def drain_chunks(
    chunks: list[dict[str, Any]], tools: list[ToolSpec] | None = None
) -> list[StreamEvent]:
    normalizer = OpenAIStreamNormalizer(PRESETS["local"], tools)
    events: list[StreamEvent] = []
    for chunk in chunks:
        events.extend(normalizer.feed(chunk))
    events.extend(normalizer.finish())
    return events


def stream_chunks(text: str, tools: list[ToolSpec]) -> list[StreamEvent]:
    pieces = [text[i : i + 8] for i in range(0, len(text), 8)] or [""]
    normalizer = OpenAIStreamNormalizer(PRESETS["local"], tools)
    events: list[StreamEvent] = []
    for piece in pieces:
        events.extend(
            normalizer.feed({"choices": [{"delta": {"content": piece}, "finish_reason": None}]})
        )
    events.extend(
        normalizer.feed({"choices": [{"delta": {}, "finish_reason": "stop"}]})
    )
    events.extend(normalizer.finish())
    return events


def test_qwen_markup_non_streaming() -> None:
    events = drain_chunks(
        [
            {
                "choices": [
                    {
                        "message": {"role": "assistant", "content": QWEN_TAIL},
                        "finish_reason": "stop",
                    }
                ]
            }
        ],
        [PROCESS_OUTPUT],
    )
    kinds = [e.kind for e in events if e.kind in ("text_delta", "tool_call", "done")]
    assert kinds[-2:] == ["tool_call", "done"]
    call = next(e.tool_call for e in events if e.kind == "tool_call")
    assert call.name == "process_output" and call.arguments == {"id": "bg-1"}
    assert call.id.startswith("call_txt_")
    assert call.meta == {"recovered_from_text": True}
    assert events[-1].stop_reason == "tool_use"


def test_hermes_json_non_streaming() -> None:
    events = drain_chunks(
        [
            {
                "choices": [
                    {
                        "message": {"role": "assistant", "content": HERMES_TAIL},
                        "finish_reason": "stop",
                    }
                ]
            }
        ],
        [SHELL],
    )
    call = next(e.tool_call for e in events if e.kind == "tool_call")
    assert call.arguments == {"command": "ls", "background": False}


def test_fenced_markup() -> None:
    text = f"Checking status.\n{FENCED_QWEN}"
    events = drain_chunks(
        [{"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}],
        [PROCESS_OUTPUT],
    )
    assert not any(e.kind == "text_delta" and "<tool_call>" in e.text for e in events)
    call = next(e.tool_call for e in events if e.kind == "tool_call")
    assert call.arguments == {"id": "bg-1"}


def test_prose_before_markup() -> None:
    text = f"Let me check.\n{QWEN_TAIL}"
    events = drain_chunks(
        [{"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}],
        [PROCESS_OUTPUT],
    )
    deltas = [e.text for e in events if e.kind == "text_delta"]
    assert "".join(deltas).strip() == "Let me check."
    assert next(e.tool_call for e in events if e.kind == "tool_call").name == "process_output"


def test_unknown_tool_leaves_text() -> None:
    text = f"note\n{QWEN_TAIL}"
    events = drain_chunks(
        [{"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}],
        [SHELL],
    )
    assert not any(e.kind == "tool_call" for e in events)
    assert events[-1].stop_reason == "end_turn"
    body = "".join(e.text for e in events if e.kind == "text_delta")
    assert "<tool_call>" in body


def test_markup_mid_explanation_not_run() -> None:
    text = f"Example:\n{QWEN_TAIL}\nSo do not copy that."
    events = drain_chunks(
        [{"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}],
        [PROCESS_OUTPUT],
    )
    assert not any(e.kind == "tool_call" for e in events)


def test_bad_args_not_run() -> None:
    bad = """
<tool_call>
<function=process_output>
<parameter=extra>only</parameter>
</function>
</tool_call>
"""
    events = drain_chunks(
        [{"choices": [{"message": {"content": bad}, "finish_reason": "stop"}]}],
        [PROCESS_OUTPUT],
    )
    assert not any(e.kind == "tool_call" for e in events)


def test_schema_coercion_int_bool() -> None:
    markup = """
<tool_call>
<function=shell>
<parameter=command>echo</parameter>
<parameter=background>true</parameter>
</function>
</tool_call>
"""
    recovered = recover_from_text(markup, [SHELL])
    assert recovered is not None
    _, calls = recovered
    assert calls[0].arguments == {"command": "echo", "background": True}


def test_several_calls() -> None:
    text = (
        "<tool_call>{\"name\": \"shell\", \"arguments\": {\"command\": \"a\"}}</tool_call>"
        "<tool_call>{\"name\": \"shell\", \"arguments\": {\"command\": \"b\"}}</tool_call>"
    )
    events = drain_chunks(
        [{"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}],
        [SHELL],
    )
    calls = [e.tool_call for e in events if e.kind == "tool_call"]
    assert [c.arguments["command"] for c in calls] == ["a", "b"]


def test_structured_plus_echoed_markup_one_call() -> None:
    text = f"ok\n{QWEN_TAIL}"
    events = drain_chunks(
        [
            {
                "choices": [
                    {
                        "delta": {
                            "content": text,
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call_srv_1",
                                    "type": "function",
                                    "function": {
                                        "name": "process_output",
                                        "arguments": '{"id": "bg-1"}',
                                    },
                                }
                            ],
                        }
                    }
                ]
            }
        ],
        [PROCESS_OUTPUT],
    )
    calls = [e for e in events if e.kind == "tool_call"]
    assert len(calls) == 1
    assert calls[0].tool_call.id == "call_srv_1"
    assert calls[0].tool_call.meta != {"recovered_from_text": True}


def test_split_prose_tail_large_plain_fast() -> None:
    big = "word " * 40_000
    started = time.perf_counter()
    assert _split_prose_tail(big) is None
    assert time.perf_counter() - started < 0.1


def test_split_prose_tail_large_with_tail_fast() -> None:
    big = ("word " * 40_000).rstrip() + QWEN_TAIL
    started = time.perf_counter()
    split = _split_prose_tail(big)
    assert split is not None
    assert time.perf_counter() - started < 0.1


def test_param_value_keeps_indent_and_trailing_newlines() -> None:
    inner = "    indented\n\n"
    markup = f"""
<tool_call>
<function=write_file>
<parameter=path>/tmp/a.txt</parameter>
<parameter=content>
{inner}
</parameter>
</function>
</tool_call>
"""
    recovered = recover_from_text(markup.strip(), [WRITE_FILE])
    assert recovered is not None
    _, calls = recovered
    assert calls[0].arguments["content"] == inner


def test_streaming_quoted_example_streams_after() -> None:
    text = f"Example:\n{QWEN_TAIL}\nSo do not copy that."
    events = stream_chunks(text, [PROCESS_OUTPUT])
    before_done = []
    for event in events:
        if event.kind == "done":
            break
        if event.kind == "text_delta":
            before_done.append(event.text)
    streamed = "".join(before_done)
    assert "So do not copy that." in streamed
    assert not any(e.kind == "tool_call" for e in events)


def test_streaming_holds_markup() -> None:
    text = f"Hi.\n{QWEN_TAIL}"
    events = stream_chunks(text, [PROCESS_OUTPUT])
    streamed = "".join(e.text for e in events if e.kind == "text_delta")
    assert "<tool_call>" not in streamed
    assert any(e.kind == "tool_call" for e in events)


def test_replay_shape_on_next_request() -> None:
    prose, calls = recover_from_text(f"ok\n{QWEN_TAIL}", [PROCESS_OUTPUT]) or ("", [])
    history = [
        ChatMessage(role="user", content="go"),
        ChatMessage(role="assistant", content=prose, tool_calls=calls),
        ChatMessage(role="tool", content="done", tool_call_id=calls[0].id, name=calls[0].name),
    ]
    wire = messages_to_openai(history)
    assistant = wire[1]
    assert "<tool_call>" not in json.dumps(wire)
    assert assistant["tool_calls"][0]["function"]["name"] == "process_output"


async def test_loop_search_exposes_tool_for_text_recovery_on_local_provider(tmp_path: Any) -> None:
    markup = f"Fetching.\n{QWEN_TAIL}"

    class _MarkupProvider:
        vendor = "local"
        model = "fake-1"

        def __init__(self) -> None:
            self.n = 0

        async def stream(self, messages: list[ChatMessage], tools: list[Any], **_: Any) -> Any:
            self.n += 1
            if self.n == 1:
                assert "process_output" not in {tool.name for tool in tools}
                yield StreamEvent(
                    kind="tool_call",
                    tool_call=ToolCall(
                        id="call_search",
                        name="tool_search",
                        arguments={"query": "select:process_output"},
                    ),
                )
                yield StreamEvent(kind="done", stop_reason="tool_use")
                return
            if self.n == 2:
                assert "process_output" in {tool.name for tool in tools}
                for event in drain_chunks(
                    [{"choices": [{"message": {"content": markup}, "finish_reason": "stop"}]}],
                    tools,
                ):
                    yield event
                return
            yield StreamEvent(kind="text_delta", text="finished")
            yield StreamEvent(kind="usage", usage=Usage(input_tokens=10, output_tokens=3))
            yield StreamEvent(kind="done", stop_reason="end_turn")

    async def _process_output(_ctx: Any, args: dict[str, Any]) -> ToolResult:
        return ToolResult(ok=True, output=f"saw {args.get('id')}")

    daemon = await make_daemon(tmp_path / "home")
    try:
        core = daemon.core
        core.providers.get = lambda _p, _m: _MarkupProvider()
        core.tools.register(
            Tool(
                name="process_output",
                category="terminal",
                description="x",
                input_schema=PROCESS_OUTPUT.input_schema,
                permission="read",
                run=_process_output,
            )
        )
        workdir = tmp_path / "w"
        workdir.mkdir()
        session = await core.sessions.create(workdir, mode="auto", provider="local", model="fake-1")
        recorder = Recorder()
        core.hub.subscribe(recorder, session.id)
        agent_loop.start_turn(core, session, "check bg-1")
        await asyncio.wait_for(session.turn_task, timeout=60)

        called = recorder.of_kind("tool.call")
        assert [event["payload"]["name"] for event in called] == ["tool_search", "process_output"]
        results = recorder.of_kind("tool.result")
        assert "saw bg-1" in results[1]["payload"].get("output", "")
        assert recorder.of_kind("message.done")[-1]["payload"]["text"] == "finished"
    finally:
        await daemon.stop()
