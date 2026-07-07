"""HTTP download tool with progress tracking and safe filename handling."""

import hashlib
import os
import re
import urllib.parse
from pathlib import Path

import requests

from tools.http_util import SESSION

CACHE_DIR = Path("cache")
CHUNK_SIZE = 1024 * 1024  # 1 MB chunks
MAX_FILE_MB = 500  # Skip files larger than 500 MB


def _safe_filename(url: str, hint: str = "") -> str:
    """Derive a safe filename from URL or hint."""
    if hint:
        # Sanitize the hint — strip path separators
        return re.sub(r"[^\w.\-]", "_", os.path.basename(hint))
    parsed = urllib.parse.urlparse(url)
    name = os.path.basename(parsed.path) or "download"
    name = re.sub(r"[^\w.\-]", "_", name)
    # If no extension, derive one from query params or leave bare
    if "." not in name:
        qs = urllib.parse.parse_qs(parsed.query)
        series_uid = qs.get("SeriesInstanceUID", [""])[0]
        if series_uid:
            name = f"series_{series_uid[:20]}.zip"
    return name or "download.bin"


def download_file(url: str, filename: str = "", subdirectory: str = "") -> dict:
    """
    Download a file from url into the local cache.

    Args:
        url: Direct download URL.
        filename: Override filename (optional).
        subdirectory: Subdirectory inside cache/ (optional).

    Returns:
        dict with status, local_path, size_mb, and file extension.
    """
    # Build target directory
    target_dir = CACHE_DIR / subdirectory if subdirectory else CACHE_DIR
    target_dir.mkdir(parents=True, exist_ok=True)

    safe_name = _safe_filename(url, filename)
    target_path = target_dir / safe_name

    # Skip if already cached
    if target_path.exists():
        size_mb = target_path.stat().st_size / 1e6
        return {
            "status": "already_cached",
            "local_path": str(target_path),
            "size_mb": round(size_mb, 2),
            "extension": target_path.suffix.lower(),
        }

    try:
        with SESSION.get(url, stream=True, timeout=60) as resp:
            resp.raise_for_status()

            content_length = int(resp.headers.get("content-length", 0))
            if content_length and content_length > MAX_FILE_MB * 1e6:
                return {
                    "status": "skipped",
                    "reason": f"File too large ({content_length / 1e6:.0f} MB > {MAX_FILE_MB} MB limit)",
                    "url": url,
                }

            # Refine filename from Content-Disposition if available
            cd = resp.headers.get("content-disposition", "")
            if "filename=" in cd and not filename:
                m = re.search(r'filename=["\']?([^"\';\s]+)', cd)
                if m:
                    safe_name = _safe_filename("", m.group(1))
                    target_path = target_dir / safe_name

            bytes_written = 0
            sha256 = hashlib.sha256()
            with open(target_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=CHUNK_SIZE):
                    if chunk:
                        f.write(chunk)
                        sha256.update(chunk)
                        bytes_written += len(chunk)

    except requests.exceptions.RequestException as e:
        return {"status": "error", "error": str(e), "url": url}
    except OSError as e:
        return {"status": "error", "error": f"Disk write failed: {e}"}

    size_mb = bytes_written / 1e6
    digest = sha256.hexdigest()

    # Record in the manifest so the decoder app has provenance
    from tools.manifest import record_entry
    source_name = urllib.parse.urlparse(url).hostname or ""
    record_entry(
        local_path=str(target_path),
        source_url=url,
        source_name=source_name,
        sha256=digest,
    )

    return {
        "status": "success",
        "local_path": str(target_path),
        "size_mb": round(size_mb, 2),
        "sha256": digest[:16],
        "extension": target_path.suffix.lower(),
    }
