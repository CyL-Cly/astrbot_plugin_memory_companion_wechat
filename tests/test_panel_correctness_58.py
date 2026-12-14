from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / "pages" / "记忆面板" / "app.js"


DRIVER = r"""
const raw = require("fs").readFileSync(process.argv[2], "utf8").replace(/\r\n/g, "\n");
const constantsStart = raw.indexOf("const MEMORY_VISIBILITY_LABEL = {");
const constantsEnd = raw.indexOf("const VALIDITY_LABEL = {", constantsStart);
const optionsStart = raw.indexOf("function memoryEditOptions(");
const optionsEnd = raw.indexOf("function memoryDetailHtml(", optionsStart);
const batchStart = raw.indexOf("function historicalImportBatchId(");
const batchEnd = raw.indexOf("function previewSummary(", batchStart);
if (Math.min(constantsStart, constantsEnd, optionsStart, optionsEnd, batchStart, batchEnd) < 0) {
  console.error("SLICE_MISSING");
  process.exit(2);
}
const compact = (value) => value == null ? "" : String(value).trim();
const esc = (value) => String(value == null ? "" : value);
const load = new Function(
  "compact",
  "esc",
  raw.slice(constantsStart, constantsEnd) +
    raw.slice(optionsStart, optionsEnd) +
    raw.slice(batchStart, batchEnd) +
    "\nreturn { memoryEditOptions, historicalImportBatchId, MEMORY_VISIBILITY_LABEL, MEMORY_LIFECYCLE_LABEL };",
);
const api = load(compact, esc);
const visibility = api.memoryEditOptions(api.MEMORY_VISIBILITY_LABEL, "private_pair");
const lifecycle = api.memoryEditOptions(api.MEMORY_LIFECYCLE_LABEL, "stable_memory");
const legacy = api.memoryEditOptions(api.MEMORY_LIFECYCLE_LABEL, "active");
const result = {
  visibility,
  lifecycle,
  legacy,
  nested: api.historicalImportBatchId({ batch: { id: "batch-nested" }, segment_status: {}, recent_segments: [] }),
  flat: api.historicalImportBatchId({ batch_id: "batch-flat" }),
  old: api.historicalImportBatchId({ id: "batch-old" }),
  missing: api.historicalImportBatchId({ batch: {} }),
};
console.log(JSON.stringify(result));
"""


class PanelCorrectness58Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.script = PANEL.read_text(encoding="utf-8")

    def test_edit_uses_storage_enums_and_status_is_explicitly_read_only(self) -> None:
        for value in ("private_pair", "group_public", "bot_self", "shareable", "internal"):
            self.assertIn(f"  {value}:", self.script)
        for value in (
            "raw_event",
            "short_term_candidate",
            "stable_memory",
            "open_loop",
            "planned_projection",
            "archived",
        ):
            self.assertIn(f"  {value}:", self.script)
        self.assertIn("memoryEditOptions(MEMORY_VISIBILITY_LABEL, memory.visibility)", self.script)
        self.assertIn("memoryEditOptions(MEMORY_LIFECYCLE_LABEL, memory.lifecycle)", self.script)
        self.assertIn('"&upgrade_legacy=false"', self.script)
        self.assertIn('apiGet("/conversation-import/status?upgrade_legacy=false")', self.script)

    @unittest.skipIf(shutil.which("node") is None, "容器/CI 没有 node，跳过 JS 行为断言")
    def test_selected_options_round_trip_and_nested_batch_id(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            driver = Path(temp) / "probe.js"
            driver.write_text(DRIVER, encoding="utf-8")
            proc = subprocess.run(
                ["node", str(driver), str(PANEL)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=30,
            )
        self.assertEqual(0, proc.returncode, proc.stderr)
        result = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertIn('<option value="private_pair" selected>', result["visibility"])
        self.assertNotIn('value="public"', result["visibility"])
        self.assertIn('<option value="stable_memory" selected>', result["lifecycle"])
        self.assertNotIn('value="active"', result["lifecycle"])
        self.assertIn('<option value="" selected>', result["legacy"])
        self.assertEqual("batch-nested", result["nested"])
        self.assertEqual("batch-flat", result["flat"])
        self.assertEqual("batch-old", result["old"])
        self.assertEqual("", result["missing"])


if __name__ == "__main__":
    unittest.main()
