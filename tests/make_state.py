"""Usage: make_state.py <folder> <project root> [queued]. Writes made-up MAS data for the first-start tests."""
import sys
from pathlib import Path

from mas_backend.store import Store

folder, root = Path(sys.argv[1]), sys.argv[2]
store = Store(folder)
config = dict(schema_version=1, project=dict(id="old-project", name="Old project", root=root, timezone="UTC", archived=False),
              folders=[dict(id="root", path=root)], logs=[], levels=[], agents=[],
              call_policy=dict(mode="independent", allowed_edges=[], subagents="disabled", max_parallel=2, max_chain_depth=8,
                               max_calls_per_chain=32, run_timeout_seconds=3600, paid_model_fallback=False),
              guard_policy=dict(mode="guarded", protected_paths=[], merge_by="owner", pushes="owner",
                                review_before_merge=True, leases_enabled=False),
              rituals=[], retention=dict(output_days=7, event_days=7, capture_output=True, copy_provider_transcripts=False),
              adapter_options=dict(claude={}, codex={}, opencode={}, gemini={}))
store.register(config)
for number in range(int(sys.argv[3]) if len(sys.argv) > 3 else 0):
    store.put("delivery", f"d{number}", dict(delivery_id=f"d{number}", project_id="removed", state="queued", created_at="2026-01-01T00:00:00Z"))
store.db.commit()
store.db.close()
