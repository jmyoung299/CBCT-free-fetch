"""Cache directory management and reporting."""

import json
from pathlib import Path

CACHE_DIR = Path("cache")

PROPRIETARY_EXTENSIONS = {
    ".ima", ".nrrd", ".nhdr", ".mhd", ".raw", ".vol", ".mnc",
    ".hdr", ".img", ".nii", ".v", ".avw", ".cbs", ".3dv", ".cub",
}
STANDARD_EXTENSIONS = {".dcm", ".dicom"}


def list_cache(subdirectory: str = "") -> dict:
    """List all files in the cache, optionally filtered to a subdirectory."""
    base = CACHE_DIR / subdirectory if subdirectory else CACHE_DIR
    if not base.exists():
        return {"status": "empty", "path": str(base), "files": []}

    files = []
    for p in sorted(base.rglob("*")):
        if p.is_file():
            ext = p.suffix.lower()
            files.append({
                "path": str(p.relative_to(CACHE_DIR)),
                "size_mb": round(p.stat().st_size / 1e6, 3),
                "extension": ext,
                "is_proprietary": ext in PROPRIETARY_EXTENSIONS,
                "is_standard_dicom": ext in STANDARD_EXTENSIONS,
            })

    total_mb = sum(f["size_mb"] for f in files)
    return {
        "status": "success",
        "file_count": len(files),
        "total_mb": round(total_mb, 2),
        "files": files,
    }


def scan_cache_for_proprietary() -> dict:
    """
    Walk the entire cache and produce a report of proprietary DICOM files.
    Groups findings by extension / scanner origin.
    """
    if not CACHE_DIR.exists():
        return {"status": "empty", "proprietary_files": [], "summary": {}}

    found: dict[str, list[str]] = {}
    standard_count = 0
    unknown_count = 0

    for p in CACHE_DIR.rglob("*"):
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        if ext in PROPRIETARY_EXTENSIONS:
            found.setdefault(ext, []).append(str(p.relative_to(CACHE_DIR)))
        elif ext in STANDARD_EXTENSIONS:
            standard_count += 1
        else:
            unknown_count += 1

    from tools.dicom_validate import PROPRIETARY_EXTENSIONS as PE_MAP
    summary = {
        ext: {
            "count": len(paths),
            "description": PE_MAP.get(ext, "proprietary"),
            "examples": paths[:3],
        }
        for ext, paths in found.items()
    }

    return {
        "status": "success",
        "total_proprietary_files": sum(len(v) for v in found.values()),
        "total_standard_dicom_files": standard_count,
        "total_unknown_files": unknown_count,
        "by_extension": summary,
    }


def get_cache_stats() -> dict:
    """Return high-level cache statistics."""
    if not CACHE_DIR.exists():
        return {"total_files": 0, "total_mb": 0}

    all_files = [p for p in CACHE_DIR.rglob("*") if p.is_file()]
    total_bytes = sum(p.stat().st_size for p in all_files)
    return {
        "total_files": len(all_files),
        "total_mb": round(total_bytes / 1e6, 2),
        "cache_dir": str(CACHE_DIR.resolve()),
    }
