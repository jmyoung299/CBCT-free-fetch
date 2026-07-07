"""Offline smoke tests for the tool layer — no network, no API key needed.

Run: python3 test_tools.py
"""

import json
import shutil
import tempfile
import zipfile
from pathlib import Path

import tools.cache_manager as cache_manager
import tools.dicom_validate as dicom_validate
import tools.download as download
import tools.extract as extract
import tools.manifest as manifest

PASS, FAIL = 0, 0


def check(name: str, cond: bool, detail: str = ""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {detail}")


def run_tests():
    tmp = Path(tempfile.mkdtemp(prefix="cbct_test_"))
    cache = tmp / "cache"
    cache.mkdir()

    # Point every module's CACHE_DIR at the temp dir
    for mod in (cache_manager, dicom_validate, download, extract):
        if hasattr(mod, "CACHE_DIR"):
            mod.CACHE_DIR = cache
    manifest.CACHE_DIR = cache
    manifest.MANIFEST_PATH = cache / "manifest.json"

    # --- proprietary suffix detection ---
    r = dicom_validate.detect_proprietary_suffix("scan.ima")
    check("detect .ima proprietary", r["is_proprietary"] and "Siemens" in r["description"])
    r = dicom_validate.detect_proprietary_suffix("scan.dcm")
    check("detect .dcm standard", not r["is_proprietary"])
    r = dicom_validate.detect_proprietary_suffix("scan.xyz")
    check("detect unknown ext", not r["is_proprietary"] and r["description"] == "Unknown")

    # --- safe filename ---
    check("safe filename strips path", "/" not in download._safe_filename("https://x.com/a/b/c.dcm"))
    check("safe filename from series UID",
          download._safe_filename("https://x.com/getImage?SeriesInstanceUID=1.2.3.4").startswith("series_"))
    check("safe filename sanitizes hint",
          download._safe_filename("", "../../etc/passwd") == "passwd")

    # --- cache manager ---
    (cache / "a.dcm").write_bytes(b"x" * 100)
    (cache / "b.nrrd").write_bytes(b"y" * 200)
    (cache / "notes.txt").write_bytes(b"z")
    r = cache_manager.list_cache()
    check("list_cache counts", r["file_count"] == 3, f"got {r['file_count']}")
    prop = [f for f in r["files"] if f["is_proprietary"]]
    check("list_cache flags .nrrd proprietary", len(prop) == 1 and prop[0]["extension"] == ".nrrd")

    r = cache_manager.scan_cache_for_proprietary()
    check("scan finds 1 proprietary", r["total_proprietary_files"] == 1)
    check("scan finds 1 standard", r["total_standard_dicom_files"] == 1)

    # --- manifest ---
    r = manifest.record_entry("cache/a.dcm", source_url="https://x.com/a.dcm",
                              source_name="x.com", sha256="abc123")
    check("manifest record", r["total_entries"] == 1)
    r = manifest.record_entry("cache/a.dcm", validation={"dicom_valid": True})
    check("manifest update keeps source", r["entry"]["source_name"] == "x.com")
    check("manifest validation stored", r["entry"]["validation"]["dicom_valid"] is True)
    r = manifest.get_manifest_summary()
    check("manifest summary", r["total_entries"] == 1 and r["validated_entries"] == 1)

    # --- archive extraction ---
    zpath = cache / "data.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("vol1.nrrd", b"NRRD0004\n")
        zf.writestr("readme.txt", b"ignore me")
        zf.writestr("sub/img.dcm", b"DICM")
    r = extract.extract_archive("data.zip")
    check("extract keeps imaging only", r["files_kept"] == 2, json.dumps(r))
    check("extract skips non-imaging", r["files_skipped_non_imaging"] == 1)

    # zip-slip guard
    zslip = cache / "evil.zip"
    with zipfile.ZipFile(zslip, "w") as zf:
        zf.writestr("../../evil.dcm", b"DICM")
    r = extract.extract_archive("evil.zip")
    # basename-only extraction means the file lands inside dest, never outside
    escaped = (tmp / "evil.dcm").exists() or (tmp.parent / "evil.dcm").exists()
    check("zip-slip contained", not escaped)

    # --- validate a fake DICOM (pydicom force-read) ---
    r = dicom_validate.validate_dicom_file("a.dcm")
    check("validate returns status", r["status"] == "success")
    check("validate flags standard", r["is_proprietary_suffix"] is False)
    r = dicom_validate.validate_dicom_file("b.nrrd")
    check("validate nrrd note", "NRRD" in str(r.get("format_note", "")) or "NRRD" in str(r.get("proprietary_info", "")))
    r = dicom_validate.validate_dicom_file("missing.dcm")
    check("validate missing file errors", r["status"] == "error")

    shutil.rmtree(tmp)
    print(f"\n{PASS} passed, {FAIL} failed")
    return FAIL == 0


if __name__ == "__main__":
    import sys
    sys.exit(0 if run_tests() else 1)
