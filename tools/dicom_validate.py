"""DICOM validation and proprietary suffix detection."""

from pathlib import Path

CACHE_DIR = Path("cache")

# Known proprietary / non-standard DICOM extensions and their scanner origins
PROPRIETARY_EXTENSIONS = {
    ".ima":  "Siemens (private DICOM variant)",
    ".nrrd": "Nearly Raw Raster Data — Planmeca/Carestream/Slicer export",
    ".nhdr": "NRRD detached header — same ecosystem as .nrrd",
    ".mhd":  "MetaImage header — ITK/SimpleITK pipeline",
    ".raw":  "MetaImage raw data paired with .mhd",
    ".vol":  "Volume format — various CBCT scanners (Galileos, Orthos)",
    ".mnc":  "MINC format — Montreal Neurological Institute",
    ".hdr":  "Analyze 7.5 header — legacy neuroimaging",
    ".img":  "Analyze 7.5 data or Siemens legacy",
    ".nii":  "NIfTI-1 — common in dental CBCT research exports",
    ".v":    "AMIRA volume format",
    ".avw":  "AnalyzeAVW — Carestream proprietary",
    ".cbs":  "Carestream proprietary CBCT format",
    ".3dv":  "Planmeca ProMax 3D proprietary",
    ".cub":  "Sirona GALILEOS Comfort",
}

STANDARD_EXTENSIONS = {".dcm", ".dicom"}


def validate_dicom_file(filepath: str) -> dict:
    """
    Validate a file as DICOM and extract key metadata.
    Also detects whether the file uses a proprietary suffix.
    """
    path = Path(filepath)
    if not path.is_absolute():
        # Resolve relative to the cache directory
        path = CACHE_DIR / filepath

    if not path.exists():
        return {"status": "error", "error": f"File not found: {path}"}

    ext = path.suffix.lower()
    proprietary_info = PROPRIETARY_EXTENSIONS.get(ext)
    is_standard = ext in STANDARD_EXTENSIONS

    result: dict = {
        "filepath": str(path),
        "size_mb": round(path.stat().st_size / 1e6, 3),
        "extension": ext,
        "is_proprietary_suffix": bool(proprietary_info),
        "proprietary_info": proprietary_info or ("Standard DICOM" if is_standard else "Unknown format"),
    }

    # Try pydicom for .dcm and .ima (both carry a DICOM preamble)
    if ext in {".dcm", ".dicom", ".ima"} or ext == "":
        try:
            import pydicom
            ds = pydicom.dcmread(str(path), stop_before_pixels=True, force=True)
            result.update({
                "dicom_valid": True,
                "modality": str(getattr(ds, "Modality", "")),
                "sop_class": str(getattr(ds, "SOPClassUID", "")),
                "manufacturer": str(getattr(ds, "Manufacturer", "")),
                "model": str(getattr(ds, "ManufacturerModelName", "")),
                "patient_id": str(getattr(ds, "PatientID", "ANON")),
                "study_date": str(getattr(ds, "StudyDate", "")),
                "rows": int(getattr(ds, "Rows", 0)),
                "columns": int(getattr(ds, "Columns", 0)),
                "bits_allocated": int(getattr(ds, "BitsAllocated", 0)),
            })
        except Exception as e:
            result["dicom_valid"] = False
            result["dicom_parse_error"] = str(e)
    elif ext == ".nrrd":
        result["format_note"] = "NRRD: readable via pynrrd or SimpleITK"
        result["dicom_valid"] = "n/a — NRRD is not DICOM but carries CBCT volume data"
    elif ext == ".mhd":
        result["format_note"] = "MetaImage: readable via SimpleITK/ITK"
        result["dicom_valid"] = "n/a — MetaImage encapsulates CBCT volumes"
    else:
        result["dicom_valid"] = "unknown"

    return {"status": "success", **result}


def detect_proprietary_suffix(filepath: str) -> dict:
    """Quick check: is this file's extension proprietary?"""
    ext = Path(filepath).suffix.lower()
    info = PROPRIETARY_EXTENSIONS.get(ext)
    return {
        "extension": ext,
        "is_proprietary": bool(info),
        "description": info or ("Standard DICOM" if ext in STANDARD_EXTENSIONS else "Unknown"),
    }
