# Hindsight shadow evaluation

This evaluates Hindsight alongside the existing retriever using the same labeled queries. It does not change production retrieval or prompt injection.

The runner exports only records that pass the plugin's visibility and ACL checks for each evaluated session. Visibility defaults mirror production: raw events are excluded, pending review is hidden, private/group scopes remain isolated, and ACL rules are enabled. If the plugin uses different visibility settings, pass the corresponding flags. Each session gets a separate temporary Hindsight bank. Banks are deleted when the run finishes; `--keep-banks` retains the uploaded data for inspection. The default retain mode is `verbatim`, so this focuses on recall over the plugin's already-curated memories rather than testing Hindsight's memory extraction or observation consolidation.

## Historical run record

The `benchmarks/` runners used by this trial are not included in the current release tree, so the former commands are not reproducible from this checkout alone. This document is a historical protocol record, not an instruction to connect to a Hindsight service.

The original protocol used labeled JSONL cases with `relevant_ids` filled by reviewers, then compared the local pipeline and Hindsight with Recall@K, MRR, Hit@1, per-query IDs, and mean query latency. Hindsight bank seeding time was reported separately from recall latency.

Any future restoration of the optional runner must keep evaluation local and use synthetic or explicitly authorized test data. It must not send production memory text or credentials to an external service.
