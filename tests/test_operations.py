from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path


try:
    from .package_bootstrap import bootstrap_package
except ImportError:
    from package_bootstrap import bootstrap_package


ROOT = bootstrap_package()

from astrbot_plugin_memory_companion.core.config import ConfigView
from astrbot_plugin_memory_companion.core.models import EntityRef, MemoryRecord
from astrbot_plugin_memory_companion.core.operations import (
    PORTABLE_EXPORT_PAGE_SIZE,
    PORTABLE_FORMAT,
    PRESETS,
    PortableMemoryArchive,
    apply_preset,
    detect_preset,
    persist_runtime_config,
    scan_plugin_conflicts,
)
from astrbot_plugin_memory_companion.core.store import MemoryStore


class OperationPresetTests(unittest.TestCase):
    def test_preset_preserves_provider_selection(self) -> None:
        raw = {
            "retrieval": {
                "mode": "rerank",
                "embedding_provider_id": "embed-1",
                "rerank_provider_id": "rerank-1",
            },
            "memory_summary": {"provider_id": "summary-1"},
        }

        result = apply_preset(raw, "light")

        self.assertEqual("light", result["preset"])
        self.assertEqual("basic", raw["retrieval"]["mode"])
        self.assertFalse(raw["retrieval"]["embedding_enabled"])
        self.assertEqual("embed-1", raw["retrieval"]["embedding_provider_id"])
        self.assertEqual("rerank-1", raw["retrieval"]["rerank_provider_id"])
        self.assertEqual("summary-1", raw["memory_summary"]["provider_id"])
        self.assertEqual("light", detect_preset(ConfigView(raw)))

    def test_standard_preset_defaults_to_fewer_complete_memories(self) -> None:
        schema = json.loads((Path(__file__).resolve().parents[1] / "_conf_schema.json").read_text(encoding="utf-8"))
        injection = schema["memory_injection"]["items"]
        self.assertEqual(4, injection["top_k"]["default"])
        self.assertEqual(4000, injection["max_chars"]["default"])
        self.assertEqual(320, injection["max_item_chars"]["default"])
        self.assertEqual(4, PRESETS["standard"]["memory_injection.top_k"])
        self.assertEqual(1800, PRESETS["standard"]["memory_injection.max_chars"])
        self.assertEqual(320, PRESETS["standard"]["memory_injection.max_item_chars"])
        self.assertEqual(5, schema["memory_summary"]["items"]["max_retries"]["default"])
        self.assertEqual(24, schema["memory_summary"]["items"]["max_calls_per_session_hour"]["default"])
        self.assertEqual(300, schema["memory_summary"]["items"]["provider_timeout_seconds"]["default"])

    def test_persist_runtime_config_is_utf8_and_atomic_target(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            data_dir = Path(temp) / "plugin_data" / "astrbot_plugin_memory_companion"
            data_dir.mkdir(parents=True)
            path = persist_runtime_config({"备注": "中文配置"}, data_dir)

            self.assertEqual("astrbot_plugin_memory_companion_config.json", path.name)
            self.assertIn("中文配置", path.read_text(encoding="utf-8"))


class PluginConflictTests(unittest.TestCase):
    def test_scan_distinguishes_conflict_and_coordinated_plugins(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            plugins = Path(temp) / "plugins"
            root = plugins / "astrbot_plugin_memory_companion"
            root.mkdir(parents=True)
            (plugins / "astrbot_plugin_livingmemory").mkdir()
            (plugins / "astrbot_plugin_private_companion").mkdir()

            result = scan_plugin_conflicts(root)

            levels = {item["plugin_dir"]: item["level"] for item in result}
            self.assertEqual("high", levels["astrbot_plugin_livingmemory"])
            self.assertEqual("coordinated", levels["astrbot_plugin_private_companion"])


class PortableArchiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_utf8_round_trip_preserves_boundaries_and_relationships(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            source = MemoryStore(base / "source.db")
            target = MemoryStore(base / "target.db")
            source.initialize()
            target.initialize()
            try:
                memory = MemoryRecord(
                    id="mem_utf8",
                    memory_type="user_preference",
                    subject=EntityRef(kind="user", id="u1", name="小明"),
                    object=EntityRef(kind="bot", id="b1", name="助手"),
                    scope="private",
                    session_id="qq:FriendMessage:u1",
                    platform="qq",
                    visibility="private_pair",
                    lifecycle="stable_memory",
                    content="用户喜欢蓝风铃，并要求仅限私聊使用。",
                    owner_bot_id="owner-bot",
                    validity_status="expired",
                    valid_from="2026-01-01T00:00:00+08:00",
                    valid_to="2026-02-01T00:00:00+08:00",
                    salience=0.81,
                    durability="pinned",
                    sensitivity="restricted",
                    reinforcement_score=0.67,
                    injection_count=7,
                    last_injected_at="2026-01-15T12:00:00+08:00",
                    tags=["偏好", "隐私"],
                    metadata={"language": "中文"},
                )
                await source.insert_memory(memory)
                source_stored = await source.get_memory(memory.id)
                self.assertIsNotNone(source_stored)
                await source.upsert_identity(
                    platform="qq",
                    entity=memory.subject,
                    aliases=["明明"],
                    profile={"timezone": "Asia/Shanghai"},
                )
                await source.upsert_relationship(
                    subject=memory.subject,
                    object=memory.object,
                    relation_type="trusts",
                    scope="private",
                    session_id=memory.session_id,
                    visibility="private_pair",
                    evidence="用户明确授权私聊记忆。",
                    source_memory_id=memory.id,
                )
                timeline_id = await source.add_timeline_event(
                    event_type="user_message",
                    session_id=memory.session_id,
                    scope="private",
                    subject_id="u1",
                    object_id="b1",
                    content="请记住蓝风铃。",
                    metadata={"message_id": "msg-1"},
                )
                await source.mark_timeline_summarized([timeline_id])
                await source.upsert_acl_rule(
                    owner_scope="private",
                    owner_id="u1",
                    reader_scope="private",
                    reader_id="u1",
                    effect="allow",
                )
                await source.upsert_acl_policy(
                    window_scope="private",
                    window_id="u1",
                    read_mode="whitelist",
                    share_mode="whitelist",
                )

                exported = await PortableMemoryArchive(source, base / "source-data").export()
                self.assertEqual(PORTABLE_FORMAT, exported["format"])
                self.assertIn("蓝风铃", Path(exported["path"]).read_text(encoding="utf-8"))

                archive = PortableMemoryArchive(target, base / "target-data")
                preview = archive.preview(exported["path"])
                self.assertTrue(preview["valid"])
                self.assertEqual(1, preview["counts"]["memory"])

                result = await archive.import_data(exported["path"])
                self.assertEqual(1, result["imported"]["memory"])
                restored = await target.get_memory("mem_utf8")
                self.assertIsNotNone(restored)
                self.assertEqual("private_pair", restored.visibility)
                self.assertEqual("用户喜欢蓝风铃，并要求仅限私聊使用。", restored.content)
                self.assertEqual(["偏好", "隐私"], restored.tags)
                for field in (
                    "owner_bot_id",
                    "validity_status",
                    "valid_from",
                    "valid_to",
                    "salience",
                    "durability",
                    "sensitivity",
                    "reinforcement_score",
                    "injection_count",
                    "last_injected_at",
                    "canonical_key",
                ):
                    with self.subTest(atom_field=field):
                        self.assertEqual(getattr(source_stored, field), getattr(restored, field))
                recallable = await target.list_memories_by_validity(
                    validity_statuses=["active"],
                    valid_at="2026-01-15T12:00:00+08:00",
                    owner_bot_id="owner-bot",
                )
                self.assertEqual([], recallable)
                self.assertEqual(1, len(await target.list_relationships(limit=10)))
                self.assertEqual(1, len(await target.list_acl_rules()))
                self.assertEqual(1, len(await target.list_acl_policies()))
                restored_timeline = await target.recent_timeline(limit=10)
                self.assertEqual(1, len(restored_timeline))
                self.assertTrue(restored_timeline[0]["summarized_at"])
                self.assertTrue(Path(result["backup"]).exists())
            finally:
                source.close()
                target.close()

    async def test_store_rejects_alias_enums_without_changing_memory(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            store = MemoryStore(Path(temp) / "memory.db")
            store.initialize()
            try:
                record = MemoryRecord(
                    id="enum-guard",
                    content="原正文",
                    visibility="private_pair",
                    lifecycle="stable_memory",
                )
                await store.insert_memory(record)
                invalid_calls = (
                    lambda: store.update_memory_payload(record.id, visibility="public"),
                    lambda: store.update_memory_payload(record.id, lifecycle="active"),
                    lambda: store.update_memory_visibility(record.id, "private"),
                    lambda: store.update_memory_lifecycle(record.id, "stable"),
                )
                for call in invalid_calls:
                    with self.subTest(call=call):
                        with self.assertRaises(ValueError):
                            await call()
                current = await store.get_memory(record.id)
                self.assertEqual("private_pair", current.visibility)
                self.assertEqual("stable_memory", current.lifecycle)
                self.assertEqual("原正文", current.content)
            finally:
                store.close()

    async def test_legacy_archive_without_atom_columns_keeps_metadata_fallbacks(self) -> None:
        record = PortableMemoryArchive._memory_record(
            {
                "id": "legacy-atom",
                "content": "旧档案仍按 metadata 恢复治理值。",
                "metadata": {
                    "owner_bot_id": "legacy-bot",
                    "validity_status": "expired",
                    "valid_from": "2025-01-01T00:00:00+08:00",
                    "valid_to": "2025-02-01T00:00:00+08:00",
                    "salience": 0.72,
                    "durability": "pinned",
                    "sensitivity": "restricted",
                    "reinforcement_score": 0.42,
                    "injection_count": 3,
                    "last_injected_at": "2025-01-10T00:00:00+08:00",
                },
            },
            "new-import-batch",
        ).ensure_defaults()

        self.assertEqual("legacy-bot", record.owner_bot_id)
        self.assertEqual("expired", record.validity_status)
        self.assertEqual("2025-02-01T00:00:00+08:00", record.valid_to)
        self.assertEqual(0.72, record.salience)
        self.assertEqual("pinned", record.durability)
        self.assertEqual("restricted", record.sensitivity)
        self.assertEqual(0.42, record.reinforcement_score)
        self.assertEqual(3, record.injection_count)
        self.assertEqual("new-import-batch", record.import_batch_id)

    async def test_export_uses_one_snapshot_across_counts_and_pages(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            store = MemoryStore(base / "memory.db")
            store.initialize()
            try:
                records = [
                    MemoryRecord(
                        id=f"snapshot-{index:04d}",
                        memory_type="user_fact",
                        scope="private",
                        visibility="private_pair",
                        content=f"快照记录 {index}",
                    )
                    for index in range(PORTABLE_EXPORT_PAGE_SIZE + 1)
                ]
                for start in range(0, len(records), 200):
                    results = await store.import_batch_ops(
                        [{"kind": "memory", "record": record} for record in records[start : start + 200]]
                    )
                    self.assertTrue(all(result.get("ok") for result in results))
                expected_ids = {record.id for record in records}
                original_open = store.open_consistent_snapshot

                async def open_and_inject_writes(path):
                    snapshot = await original_open(path)
                    original_page = snapshot.list_memories
                    injected = False

                    async def page_then_write(**kwargs):
                        nonlocal injected
                        rows = await original_page(**kwargs)
                        if not injected:
                            injected = True
                            await store.insert_memory(
                                MemoryRecord(
                                    id="snapshot-new-after-first-page",
                                    memory_type="user_fact",
                                    scope="private",
                                    visibility="private_pair",
                                    content="分页后才写入的新记录",
                                )
                            )
                            await store.delete_memory("snapshot-0000")
                        return rows

                    snapshot.list_memories = page_then_write
                    return snapshot

                store.open_consistent_snapshot = open_and_inject_writes
                archive = PortableMemoryArchive(store, base / "exports")
                exported = await archive.export()
                preview = archive.preview(exported["path"])
                exported_ids = {
                    item["data"]["id"]
                    for item in (
                        json.loads(line)
                        for line in Path(exported["path"]).read_text(encoding="utf-8").splitlines()
                    )
                    if item.get("record_type") == "memory"
                }

                self.assertTrue(preview["valid"])
                self.assertEqual(len(records), preview["counts"]["memory"])
                self.assertEqual(expected_ids, exported_ids)
                self.assertIn("snapshot-0000", exported_ids)
                self.assertNotIn("snapshot-new-after-first-page", exported_ids)
            finally:
                store.close()

    async def test_invalid_archive_is_rejected_before_backup(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            store = MemoryStore(base / "memory.db")
            store.initialize()
            try:
                invalid = base / "invalid.jsonl"
                invalid.write_text('{"record_type":"header","format":"other","version":1}\n', encoding="utf-8")

                archive = PortableMemoryArchive(store, base / "data")
                with self.assertRaises(ValueError):
                    await archive.import_data(str(invalid))
            finally:
                store.close()

    async def test_qq_chat_exporter_json_is_directed_to_historical_chat_import(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            store = MemoryStore(base / "memory.db")
            store.initialize()
            try:
                exported_chat = base / "qq-export.json"
                exported_chat.write_text('{"metadata":{"name":"QQChatExporter"},"messages":[]}', encoding="utf-8")

                archive = PortableMemoryArchive(store, base / "data")
                with self.assertRaisesRegex(ValueError, "历史聊天导入"):
                    archive.preview(str(exported_chat))
            finally:
                store.close()

    async def test_portable_jsonl_keeps_working_when_file_uses_json_suffix(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            archive_path = base / "renamed.json"
            archive_path.write_text(
                '{"record_type":"header","format":"astrbot-memory-jsonl","version":1}\n',
                encoding="utf-8",
            )

            header, records = PortableMemoryArchive._read(str(archive_path))

        self.assertEqual(PORTABLE_FORMAT, header["format"])
        self.assertEqual([], records)

    async def test_truncated_portable_archive_is_rejected_by_declared_counts(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive_path = Path(temp) / "truncated.jsonl"
            archive_path.write_text(
                '{"record_type":"header","format":"astrbot-memory-jsonl","version":1,'
                '"counts":{"memory":2,"timeline":1}}\n',
                encoding="utf-8",
            )

            archive = PortableMemoryArchive(object(), Path(temp) / "data")
            with self.assertRaisesRegex(ValueError, "record count mismatch"):
                archive.preview(str(archive_path))


if __name__ == "__main__":
    unittest.main()
