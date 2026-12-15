import asyncio
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from agents.tool_context import ToolContext

from backend.app.agent import (
    AgentFinal,
    _agent_input,
    _enforce_confirmed_success,
    _enforce_session_scope,
    _operation_tool_events,
    _tool_result_value,
    run_filepilot_request,
)


def call_item(name, call_id):
    return SimpleNamespace(
        type="tool_call_item",
        raw_item=SimpleNamespace(name=name, call_id=call_id),
    )


def output_item(call_id, output):
    return SimpleNamespace(
        type="tool_call_output_item",
        raw_item=SimpleNamespace(call_id=call_id),
        output=output,
    )


class AgentWorkflowTests(unittest.TestCase):
    def test_tool_arguments_cannot_switch_application_sessions(self):
        def guardrail(arguments):
            context = ToolContext(
                context={"session_id": "session_for_tests_123456"},
                tool_name="inspect_image",
                tool_call_id="c1",
                tool_arguments=json.dumps(arguments),
            )
            data = SimpleNamespace(context=context)
            return _enforce_session_scope.guardrail_function(data)

        allowed = guardrail({"session_id": "session_for_tests_123456"})
        rejected = guardrail({"session_id": "other_session_tests_123456"})
        allow_type = allowed.behavior.get("type") if isinstance(allowed.behavior, dict) else allowed.behavior.type
        reject_type = rejected.behavior.get("type") if isinstance(rejected.behavior, dict) else rejected.behavior.type
        self.assertEqual(allow_type, "allow")
        self.assertEqual(reject_type, "reject_content")

    def test_success_requires_confirmed_tool_result(self):
        events = _operation_tool_events([
            call_item("convert_image", "c1"),
            output_item("c1", json.dumps({
                "success": True,
                "output_file_id": "file_" + "a" * 32,
                "filename": "photo.webp",
                "message": "File processed successfully.",
            })),
        ])
        result = _enforce_confirmed_success(
            AgentFinal(status="completed", message="Converted photo to WebP."),
            events,
        )
        self.assertEqual(result.status, "completed")
        self.assertEqual(result.operation_results[0]["filename"], "photo.webp")

    def test_missing_tool_output_cannot_be_reported_as_success(self):
        events = _operation_tool_events([call_item("resize_image", "c1")])
        result = _enforce_confirmed_success(
            AgentFinal(status="completed", message="The image was resized."),
            events,
        )
        self.assertEqual(result.status, "failed")
        self.assertIn("not confirmed", result.message)

    def test_tool_failure_overrides_model_completion_claim(self):
        events = _operation_tool_events([
            call_item("format_json", "c1"),
            output_item("c1", json.dumps({
                "success": False,
                "error_code": "invalid_json",
                "message": "Invalid JSON input.",
            })),
        ])
        result = _enforce_confirmed_success(
            AgentFinal(status="completed", message="JSON formatted."),
            events,
        )
        self.assertEqual(result.status, "failed")
        self.assertIn("Invalid JSON input.", result.message)

    def test_a_failed_step_blocks_success_for_a_chain(self):
        events = _operation_tool_events([
            call_item("convert_image", "c1"),
            output_item("c1", json.dumps({"success": True, "filename": "photo.webp"})),
            call_item("compress_image", "c2"),
            output_item("c2", json.dumps({"success": False, "message": "Bad quality."})),
        ])
        result = _enforce_confirmed_success(
            AgentFinal(status="completed", message="Converted and compressed."),
            events,
        )
        self.assertEqual(result.status, "failed")

    def test_graftcode_structured_content_and_text_are_supported(self):
        payload = {"success": True, "filename": "output.csv"}
        serialized = json.dumps(payload)
        self.assertEqual(_tool_result_value({"value": serialized}), payload)
        self.assertEqual(_tool_result_value({
            "content": [{"type": "text", "text": serialized}],
            "isError": False,
        }), payload)
        self.assertEqual(_tool_result_value({
            "structuredContent": {"value": serialized},
        }), payload)
        self.assertEqual(_tool_result_value([SimpleNamespace(text=serialized)]), payload)

    def test_tool_events_pair_dictionary_shaped_sdk_items(self):
        payload = {"success": True, "filename": "pretty.json"}
        events = _operation_tool_events([
            SimpleNamespace(
                type="tool_call_item",
                raw_item={"name": "format_json", "call_id": "dict-call"},
            ),
            SimpleNamespace(
                type="tool_call_output_item",
                raw_item={"call_id": "dict-call"},
                output=[{"type": "text", "text": json.dumps(payload)}],
            ),
        ])
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0]["confirmed"])
        self.assertEqual(events[0]["result"], payload)

    def test_no_tool_completion_is_rejected_but_clarification_is_allowed(self):
        completed = _enforce_confirmed_success(
            AgentFinal(status="completed", message="Done."), []
        )
        clarify = _enforce_confirmed_success(
            AgentFinal(status="needs_input", message="What dimensions?"), []
        )
        self.assertEqual(completed.status, "failed")
        self.assertEqual(clarify.status, "needs_input")

    def test_model_context_includes_ids_without_file_contents(self):
        body = json.loads(_agent_input(
            "Convert this image",
            "session_for_tests_123456",
            [{
                "file_id": "file_" + "b" * 32,
                "filename": "photo.png",
                "mime_type": "image/png",
                "size_bytes": 12,
                "content": "must not be sent",
            }],
        ))
        self.assertEqual(body["files"][0]["filename"], "photo.png")
        self.assertNotIn("content", body["files"][0])

    def test_missing_gemini_key_fails_closed(self):
        with patch.dict(os.environ, {}, clear=True):
            result = asyncio.run(run_filepilot_request(
                "Convert photo.png to WebP",
                "session_for_tests_123456",
                [],
                model="test-model",
                mcp_url="http://127.0.0.1:1/mcp",
            ))
        self.assertEqual(result.status, "failed")
        self.assertIn("GEMINI_API_KEY", result.message)

    def test_agent_runner_uses_graftcode_and_validates_its_tool_results(self):
        from agents.mcp import MCPServerStreamableHttp

        server = MCPServerStreamableHttp(
            name="test FilePilot Receiver",
            params={"url": "http://localhost:18080/mcp"},
        )
        fake_run = SimpleNamespace(
            final_output=AgentFinal(status="completed", message="Converted."),
            new_items=[
                call_item("convert_image", "c1"),
                output_item("c1", json.dumps({
                    "success": True,
                    "output_file_id": "file_" + "c" * 32,
                    "filename": "photo.webp",
                })),
            ],
        )

        async def fake_enter(_self):
            return server

        async def fake_exit(_self, *_args):
            return False

        with (
            patch.dict(os.environ, {"GEMINI_API_KEY": "test-gemini-key"}),
            patch("backend.app.agent.AsyncOpenAI"),
            patch("backend.app.agent.MCPServerStreamableHttp", return_value=server),
            patch.object(MCPServerStreamableHttp, "__aenter__", fake_enter),
            patch.object(MCPServerStreamableHttp, "__aexit__", fake_exit),
            patch("backend.app.agent.Runner.run", new=AsyncMock(return_value=fake_run)),
        ):
            result = asyncio.run(run_filepilot_request(
                "Convert photo.png to WebP",
                "session_for_tests_123456",
                [{"file_id": "file_" + "d" * 32, "filename": "photo.png"}],
                model="test-model",
            ))

        self.assertEqual(result.status, "completed")
        self.assertEqual(result.operation_results[0]["filename"], "photo.webp")


if __name__ == "__main__":
    unittest.main()
