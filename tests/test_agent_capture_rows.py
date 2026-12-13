"""Synthetic transcripts covering native UI rows and adjacent private metadata."""
import unittest

from secondbrain.agent_capture_rows import visible_message


STAMP = "2026-03-14T08:13:59.408Z"


def claude(role, content, **fields):
    return {"type": role, "timestamp": STAMP, "uuid": "entry-1",
            "message": {"role": role, "content": content}, **fields}


def codex(payload):
    return {"type": "event_msg", "timestamp": STAMP, "payload": payload}


class TranscriptRowsTests(unittest.TestCase):
    def test_claude_text_blocks_keep_order_and_exclude_tools(self):
        row = claude("assistant", [
            {"type": "thinking", "thinking": "internal"},
            {"type": "text", "text": "Préface.\n"},
            {"type": "tool_use", "name": "Read", "input": {"value": "private"}},
            {"type": "text", "text": "  Line two  "},
        ])
        self.assertEqual(visible_message("claude-code", row), {
            "role": "assistant", "text": "Préface.\n\n  Line two  ",
            "timestamp": STAMP, "source_id": "entry-1",
        })
        user = claude("user", "  my own words\n")
        self.assertEqual(visible_message("claude-code", user)["text"], "  my own words\n")

    def test_claude_excludes_synthesized_rows_and_attached_context(self):
        user = claude("user", "local data")
        for field in ("isMeta", "isSidechain", "teamName", "isCompactSummary",
                      "isApiErrorMessage", "agentId", "sourceToolAssistantUUID"):
            with self.subTest(field=field):
                self.assertIsNone(visible_message("claude-code", {**user, field: True}))
        mixed = claude("user", [
            {"type": "tool_result", "content": [{"type": "text", "text": "tool text"}]},
            {"type": "text", "text": "tool footer"},
        ])
        self.assertIsNone(visible_message("claude-code", mixed))
        blocked = claude("user", [{"type": "text", "text": "<local-command-stdout>stdout"},
                                  {"type": "image", "source": {"data": "binary"}},
                                  {"type": "text", "text": "my question"}])
        self.assertEqual(visible_message("claude-code", blocked)["text"], "my question")
        self.assertIsNone(visible_message("claude-code", claude("assistant", [
            {"type": "redacted_thinking", "data": "opaque"}])))

    def test_codex_legacy_ui_projection_ignores_duplicate_model_context(self):
        self.assertEqual(visible_message("codex", codex({
            "type": "user_message", "message": "My instruction", "images": ["data"],
        })), {"role": "user", "text": "My instruction", "timestamp": STAMP})
        self.assertEqual(visible_message("codex", codex({
            "type": "agent_message", "message": "Visible reply", "item_id": "item-7",
        })), {"role": "assistant", "text": "Visible reply", "source_id": "item-7",
              "timestamp": STAMP})
        for row in (
            {"type": "response_item", "payload": {"type": "message", "role": "user",
             "content": [{"type": "input_text", "text": "environment or duplicate"}]}},
            codex({"type": "agent_reasoning", "message": "internal"}),
            codex({"type": "agent_message_content_delta", "delta": "duplicate"}),
            codex({"type": "agent_message", "moderated": True, "message": "hidden"}),
        ):
            self.assertIsNone(visible_message("codex", row))

    def test_codex_paginated_turn_items_use_native_case_and_visibility(self):
        event = {"type": "item_completed", "turn_id": "turn-1", "item": {
            "type": "UserMessage", "id": "item-3", "content": [
                {"type": "text", "text": "original", "text_elements": []},
                {"type": "local_image", "path": "local-file"},
            ]}}
        self.assertEqual(visible_message("codex", codex(event)), {
            "role": "user", "source_id": "item-3", "text": "original", "timestamp": STAMP})
        assistant = {"type": "AgentMessage", "id": "item-4", "phase": "final_answer",
                     "content": [{"type": "Text", "text": "reply"}]}
        self.assertEqual(visible_message("codex", codex({**event, "item": assistant}))["text"],
                         "reply")
        for updated in (
            {**event, "type": "item_started"},
            {**event, "item": {**assistant, "type": "Reasoning"}},
            {**event, "item": {**assistant, "type": "HookPrompt"}},
            {**event, "item": {**assistant, "moderation": {"moderated": True}}},
        ):
            self.assertIsNone(visible_message("codex", codex(updated)))

    def test_malformed_and_unsupported_records_fail_closed(self):
        for row in (None, {}, {"type": []}, {"type": "user", "message": 4},
                    claude("user", [{"type": "text", "text": 4}]),
                    claude("assistant", "\ud800"), claude("user", "  ")):
            self.assertIsNone(visible_message("claude-code", row))
        self.assertIsNone(visible_message("codex", codex({"type": "item_completed", "item": 2})))
        with self.assertRaises(ValueError):
            visible_message("unknown", {})
