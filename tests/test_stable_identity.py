from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path

try:
    from .package_bootstrap import bootstrap_package
except ImportError:
    from package_bootstrap import bootstrap_package


bootstrap_package()

from astrbot_plugin_memory_companion.core.models import MemoryRecord, clean_text
from astrbot_plugin_memory_companion.core.service import MemoryCompanionService
from astrbot_plugin_memory_companion.core.store import MemoryStore


class StableIdentityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.service = object.__new__(MemoryCompanionService)

    @staticmethod
    def record(memory_id: str, content: str) -> MemoryRecord:
        return MemoryRecord(
            id=memory_id,
            memory_type="user_fact",
            scope="private",
            session_id="qq:FriendMessage:u1",
            platform="qq",
            visibility="private_pair",
            lifecycle="stable_memory",
            content=content,
        )

    def test_short_ids_stay_compatible_and_long_suffixes_change_id(self) -> None:
        short = self.service.stable_id("tool", "note", "session", "body")
        expected = "mem_" + hashlib.sha1(b"tool|note|session|body").hexdigest()[:20]
        self.assertEqual(expected, short)
        self.assertNotEqual(
            self.service.stable_id("a|b"),
            self.service.stable_id("a", "b"),
        )

        prefix = "长" * 600
        first = self.service.stable_id("tool", "note", "session", prefix + "甲")
        second = self.service.stable_id("tool", "note", "session", prefix + "乙")
        self.assertNotEqual(first, second)
        self.assertEqual(first, self.service.stable_id("tool", "note", "session", prefix + "甲"))

    async def test_long_records_both_survive_and_exact_retry_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            store = MemoryStore(Path(temp) / "memory.db")
            store.initialize()
            try:
                prefix = "共同前缀" * 200
                first_content = prefix + "第一结尾"
                second_content = prefix + "第二结尾"
                first_id = self.service.stable_id("tool", "note", "session", first_content)
                second_id = self.service.stable_id("tool", "note", "session", second_content)
                await store.insert_memory(self.record(first_id, first_content))
                await store.insert_memory(self.record(second_id, second_content))
                retry_id = await store.insert_memory(self.record(first_id, first_content))

                self.assertEqual(first_id, retry_id)
                self.assertEqual(2, (await store.stats())["total_memories"])
                self.assertEqual(first_content, (await store.get_memory(first_id)).content)
                self.assertEqual(second_content, (await store.get_memory(second_id)).content)
            finally:
                store.close()

    async def test_legacy_long_record_is_reused_only_for_exact_content(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            store = MemoryStore(Path(temp) / "memory.db")
            store.initialize()
            try:
                prefix = "旧记录前缀" * 150
                first_content = prefix + "旧结尾"
                second_content = prefix + "新结尾"
                parts = ("tool", "note", "session", first_content)
                legacy_raw = "|".join(clean_text(part, 500) for part in parts)
                legacy_id = "mem_" + hashlib.sha1(legacy_raw.encode("utf-8")).hexdigest()[:20]
                new_first_id = self.service.stable_id(*parts)
                second_id = self.service.stable_id("tool", "note", "session", second_content)
                self.assertNotEqual(legacy_id, new_first_id)

                await store.insert_memory(self.record(legacy_id, first_content))
                replayed = await store.insert_memory(self.record(new_first_id, first_content))
                inserted_second = await store.insert_memory(self.record(second_id, second_content))
                replayed_again = await store.insert_memory(self.record(new_first_id, first_content))

                self.assertEqual(legacy_id, replayed)
                self.assertEqual(legacy_id, replayed_again)
                self.assertEqual(second_id, inserted_second)
                self.assertEqual(2, (await store.stats())["total_memories"])
                self.assertEqual(first_content, (await store.get_memory(legacy_id)).content)
                self.assertEqual(second_content, (await store.get_memory(second_id)).content)
            finally:
                store.close()


if __name__ == "__main__":
    unittest.main()
