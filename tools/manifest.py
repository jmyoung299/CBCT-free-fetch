"""Persistent manifest of everything the agent has downloaded and validated.

The manifest (cache/manifest.json) is the contract with the downstream
decoder app: one entry per file with source, checksum, and validation state.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

CACHE_DIR = Path("cache")
MANIFEST_PATH = CACHE_DIR / "manifest.json"


def _load() -> dict:
    if MANIFEST_PATH.exists():
        try:
            return json.loads(MANIFEST_PATH.read_text())
        except json.JSONDecodeError:
            pass
    return {"version": 1, "entries": {}}


def _save(manifest: dict) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, sort_keys=True))


def record_entry(
    local_path: str,
    source_url: str = "",
    source_name: str = "",
    sha256: str = "",
    validation: dict | None = None,
) -> dict:
    """Add or update a manifest entry for a cached file."""
    manifest = _load()
    key = str(Path(local_path)).replace("cache/", "", 1)
    entry = manifest["entries"].get(key, {})
    entry.update({
        "path": key,
        "source_url": source_url or entry.get("source_url", ""),
        "source_name": source_name or entry.get("source_name", ""),
        "sha256": sha256 or entry.get("sha256", ""),
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    })
    if validation:
        entry["validation"] = validation
    manifest["entries"][key] = entry
    _save(manifest)
    return {"status": "success", "entry": entry, "total_entries": len(manifest["entries"])}


def get_manifest_summary() -> dict:
    """Summarise the manifest: entry counts by source and validation state."""
    manifest = _load()
    entries = manifest["entries"]
    by_source: dict[str, int] = {}
    validated = 0
    for e in entries.values():
        src = e.get("source_name") or "unknown"
        by_source[src] = by_source.get(src, 0) + 1
        if e.get("validation"):
            validated += 1
    return {
        "status": "success",
        "total_entries": len(entries),
        "validated_entries": validated,
        "by_source": by_source,
        "manifest_path": str(MANIFEST_PATH),
    }
