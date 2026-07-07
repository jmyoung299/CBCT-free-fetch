"""Safe archive extraction for downloaded datasets (zip / tar.gz)."""

import tarfile
import zipfile
from pathlib import Path

CACHE_DIR = Path("cache")

# Extensions worth keeping after extraction — everything else is discarded
KEEP_EXTENSIONS = {
    ".dcm", ".dicom", ".ima", ".nrrd", ".nhdr", ".mhd", ".raw", ".vol",
    ".mnc", ".hdr", ".img", ".nii", ".v", ".avw", ".cbs", ".3dv", ".cub",
    ".gz",  # .nii.gz
}

MAX_MEMBERS = 2000
MAX_TOTAL_MB = 2000


def _is_within(base: Path, target: Path) -> bool:
    """Guard against path traversal (zip-slip)."""
    try:
        target.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def extract_archive(filepath: str, delete_archive: bool = False) -> dict:
    """
    Extract a .zip or .tar.gz archive inside the cache, keeping only
    imaging files (DICOM + proprietary volume formats).

    Args:
        filepath: Archive path relative to cache/ (or absolute).
        delete_archive: Remove the archive after successful extraction.
    """
    path = Path(filepath)
    if not path.is_absolute():
        path = CACHE_DIR / filepath
    if not path.exists():
        return {"status": "error", "error": f"Archive not found: {path}"}

    dest = path.parent / (path.name.replace(".tar.gz", "").replace(".tgz", "").rsplit(".", 1)[0] + "_extracted")
    dest.mkdir(parents=True, exist_ok=True)

    kept, skipped, total_bytes = [], 0, 0

    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as zf:
                members = zf.infolist()[:MAX_MEMBERS]
                for m in members:
                    if m.is_dir():
                        continue
                    name = Path(m.filename).name
                    ext = Path(name).suffix.lower()
                    if ext not in KEEP_EXTENSIONS:
                        skipped += 1
                        continue
                    out = dest / name
                    if not _is_within(dest, out):
                        skipped += 1
                        continue
                    total_bytes += m.file_size
                    if total_bytes > MAX_TOTAL_MB * 1e6:
                        break
                    with zf.open(m) as src, open(out, "wb") as f:
                        f.write(src.read())
                    kept.append(str(out.relative_to(CACHE_DIR)))
        elif tarfile.is_tarfile(path):
            with tarfile.open(path) as tf:
                members = tf.getmembers()[:MAX_MEMBERS]
                for m in members:
                    if not m.isfile():
                        continue
                    name = Path(m.name).name
                    ext = Path(name).suffix.lower()
                    if ext not in KEEP_EXTENSIONS:
                        skipped += 1
                        continue
                    out = dest / name
                    if not _is_within(dest, out):
                        skipped += 1
                        continue
                    total_bytes += m.size
                    if total_bytes > MAX_TOTAL_MB * 1e6:
                        break
                    src = tf.extractfile(m)
                    if src is None:
                        continue
                    with open(out, "wb") as f:
                        f.write(src.read())
                    kept.append(str(out.relative_to(CACHE_DIR)))
        else:
            return {"status": "error", "error": f"Not a recognised archive: {path.name}"}
    except (zipfile.BadZipFile, tarfile.TarError, OSError) as e:
        return {"status": "error", "error": f"Extraction failed: {e}"}

    if delete_archive and kept:
        path.unlink(missing_ok=True)

    return {
        "status": "success",
        "extracted_to": str(dest.relative_to(CACHE_DIR)),
        "files_kept": len(kept),
        "files_skipped_non_imaging": skipped,
        "sample_files": kept[:10],
        "archive_deleted": delete_archive and bool(kept),
    }
