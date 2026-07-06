"""Search tools for finding free CBCT/DICOM datasets."""

import requests

HEADERS = {
    "User-Agent": "cbct-free-fetch/1.0 (CBCT data aggregator; research use)"
}

TCIA_BASE = "https://services.cancerimagingarchive.net/nbia-api/services/v1"
ZENODO_BASE = "https://zenodo.org/api"


def search_tcia_datasets(query: str, modality: str = "CT") -> dict:
    """
    Search TCIA (The Cancer Imaging Archive) for CBCT/DICOM collections.
    Uses the public NBIA REST API — no auth required for public collections.
    """
    try:
        resp = requests.get(
            f"{TCIA_BASE}/getCollectionValues",
            headers=HEADERS,
            timeout=30,
        )
        resp.raise_for_status()
        all_collections = resp.json()
    except Exception as e:
        return {"status": "error", "error": f"Failed to fetch TCIA collections: {e}"}

    q = query.lower()
    matching = [
        c for c in all_collections
        if q in c.get("Collection", "").lower()
    ]

    results = []
    for col in matching[:8]:
        col_name = col.get("Collection", "")
        try:
            s_resp = requests.get(
                f"{TCIA_BASE}/getSeries",
                params={"Collection": col_name, "Modality": modality},
                headers=HEADERS,
                timeout=30,
            )
            if s_resp.ok:
                series = s_resp.json()
                # Surface the first few series UIDs so the agent can download
                results.append({
                    "collection": col_name,
                    "series_count": len(series),
                    "sample_series": [
                        {
                            "SeriesInstanceUID": s.get("SeriesInstanceUID", ""),
                            "Modality": s.get("Modality", ""),
                            "BodyPartExamined": s.get("BodyPartExamined", ""),
                            "Manufacturer": s.get("Manufacturer", ""),
                            "ManufacturerModelName": s.get("ManufacturerModelName", ""),
                        }
                        for s in series[:3]
                    ],
                })
        except Exception:
            results.append({"collection": col_name, "series_count": "unknown"})

    return {
        "status": "success",
        "query": query,
        "total_matching_collections": len(matching),
        "collections": results,
        "download_note": (
            "To download a series use: "
            f"{TCIA_BASE}/getImage?SeriesInstanceUID=<uid>"
        ),
    }


def search_zenodo_datasets(query: str, file_type: str = "") -> dict:
    """
    Search Zenodo for free CBCT/DICOM datasets.
    Returns records with download links.
    """
    params = {
        "q": f"{query} DICOM" if "dicom" not in query.lower() else query,
        "size": 10,
        "sort": "mostrecent",
        "type": "dataset",
    }
    if file_type:
        params["q"] += f" {file_type}"

    try:
        resp = requests.get(
            f"{ZENODO_BASE}/records",
            params=params,
            headers=HEADERS,
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
    except Exception as e:
        return {"status": "error", "error": f"Zenodo search failed: {e}"}

    records = []
    for hit in data.get("hits", {}).get("hits", []):
        meta = hit.get("metadata", {})
        files = hit.get("files", [])
        records.append({
            "id": hit.get("id"),
            "doi": hit.get("doi", ""),
            "title": meta.get("title", ""),
            "description": meta.get("description", "")[:300],
            "keywords": meta.get("keywords", []),
            "files": [
                {
                    "key": f.get("key", ""),
                    "size_mb": round(f.get("size", 0) / 1e6, 1),
                    "download_url": f.get("links", {}).get("self", ""),
                }
                for f in files
                if any(
                    f.get("key", "").lower().endswith(ext)
                    for ext in [".dcm", ".nrrd", ".ima", ".mhd", ".zip", ".tar.gz"]
                )
            ][:5],
        })

    return {
        "status": "success",
        "query": query,
        "total_hits": data.get("hits", {}).get("total", {}).get("value", 0),
        "records": records,
    }
