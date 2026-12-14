from __future__ import annotations

import asyncio
import inspect
import logging
import sys
import types
import unittest
from types import SimpleNamespace

try:
    from .package_bootstrap import bootstrap_package
except ImportError:
    from package_bootstrap import bootstrap_package


bootstrap_package()


def _install_astrbot_stubs() -> None:
    if "astrbot.api" in sys.modules:
        return
    astrbot = types.ModuleType("astrbot")
    api = types.ModuleType("astrbot.api")
    event = types.ModuleType("astrbot.api.event")
    event_filter = types.ModuleType("astrbot.api.event.filter")
    provider = types.ModuleType("astrbot.api.provider")
    star = types.ModuleType("astrbot.api.star")

    api.logger = logging.getLogger("MemoryCompanion.Tests")
    event.AstrMessageEvent = type("AstrMessageEvent", (), {})
    event.MessageEventResult = type("MessageEventResult", (), {})
    event_filter.EventMessageType = type(
        "EventMessageType",
        (),
        {"GROUP_MESSAGE": "group", "PRIVATE_MESSAGE": "private"},
    )
    event_filter.PermissionType = type("PermissionType", (), {"ADMIN": "admin"})

    def decorator_factory(*args, **kwargs):
        return lambda target: target

    def command_group(*args, **kwargs):
        def decorate(target):
            target.command = decorator_factory
            return target
        return decorate

    event_filter.command_group = command_group
    event_filter.__getattr__ = lambda name: decorator_factory
    event.filter = event_filter
    provider.LLMResponse = type("LLMResponse", (), {})
    provider.ProviderRequest = type("ProviderRequest", (), {})
    star.Context = type("Context", (), {})
    star.Star = type("Star", (), {"__init__": lambda self, context: setattr(self, "context", context)})
    star.StarTools = type(
        "StarTools",
        (),
        {"get_data_dir": staticmethod(lambda name: __import__("pathlib").Path.cwd() / "data" / name)},
    )
    star.register = lambda *args, **kwargs: lambda target: target

    sys.modules.update(
        {
            "astrbot": astrbot,
            "astrbot.api": api,
            "astrbot.api.event": event,
            "astrbot.api.event.filter": event_filter,
            "astrbot.api.provider": provider,
            "astrbot.api.star": star,
        }
    )


_install_astrbot_stubs()

from astrbot_plugin_memory_companion.core.injection import (
    MEMORY_COMPANION_INJECTION_FOOTER,
    MEMORY_COMPANION_INJECTION_HEADER,
)
from astrbot_plugin_memory_companion.main import MemoryCompanionPlugin


class _Config:
    def __init__(self, budget: float):
        self.budget = budget

    def float(self, key: str, default: float) -> float:
        return self.budget if key == "hook_request_budget_seconds" else default


class _Service:
    def __init__(self, budget: float, *, use_parts: bool, block: bool):
        self.config = _Config(budget)
        self.use_parts = use_parts
        self.block = block

    async def initialize_database(self) -> bool:
        return True

    def _mark_memory_companion_injection_state(self, event, req, **kwargs) -> None:
        payload = {
            "injected": bool(kwargs.get("injected")),
            "memory_refs": list(kwargs.get("memory_refs") or []) if kwargs.get("injected") else [],
            "reason_code": kwargs.get("reason_code") or "",
        }
        for target in (event, req):
            target.memory_companion_injection_state = dict(payload)
            target.memory_companion_continuity_snapshot = (
                {"snapshot_id": "test"} if kwargs.get("injected") else None
            )

    async def handle_llm_request(self, event, req) -> None:
        marked = MEMORY_COMPANION_INJECTION_HEADER + "模拟记忆" + MEMORY_COMPANION_INJECTION_FOOTER
        if self.use_parts:
            req.extra_user_content_parts.append(SimpleNamespace(text=marked))
        else:
            req.prompt += marked
        self._mark_memory_companion_injection_state(
            event,
            req,
            injected=True,
            conversation_memory=False,
            slot_map={},
            memory_refs=[{"id": "memory-1", "version": "1"}],
            continuity_snapshot={"snapshot_id": "test"},
        )
        if self.block:
            await asyncio.Event().wait()


class HookInjectionRollbackTests(unittest.IsolatedAsyncioTestCase):
    async def _invoke(self, service: _Service):
        plugin = object.__new__(MemoryCompanionPlugin)
        plugin.service = service
        event = SimpleNamespace()
        req = SimpleNamespace(
            prompt="原始用户正文",
            contexts=[],
            extra_user_content_parts=[SimpleNamespace(text="其他插件内容")],
        )
        handler = inspect.unwrap(MemoryCompanionPlugin.on_llm_request)
        await handler(plugin, event, req)
        return event, req

    async def test_timeout_removes_both_append_variants_and_marks_not_injected(self) -> None:
        for use_parts in (True, False):
            with self.subTest(use_parts=use_parts):
                event, req = await self._invoke(_Service(0.005, use_parts=use_parts, block=True))
                surfaces = [req.prompt, *(part.text for part in req.extra_user_content_parts)]
                self.assertFalse(any(MEMORY_COMPANION_INJECTION_HEADER in text for text in surfaces))
                self.assertFalse(any(MEMORY_COMPANION_INJECTION_FOOTER in text for text in surfaces))
                self.assertIn("原始用户正文", req.prompt)
                self.assertIn("其他插件内容", [part.text for part in req.extra_user_content_parts])
                for target in (event, req):
                    self.assertFalse(target.memory_companion_injection_state["injected"])
                    self.assertEqual([], target.memory_companion_injection_state["memory_refs"])
                    self.assertEqual("hook_timeout", target.memory_companion_injection_state["reason_code"])
                    self.assertIsNone(target.memory_companion_continuity_snapshot)

    async def test_successful_hook_keeps_injection(self) -> None:
        _event, req = await self._invoke(_Service(1.0, use_parts=True, block=False))
        self.assertTrue(req.memory_companion_injection_state["injected"])
        self.assertTrue(
            any(MEMORY_COMPANION_INJECTION_HEADER in part.text for part in req.extra_user_content_parts)
        )


if __name__ == "__main__":
    unittest.main()
