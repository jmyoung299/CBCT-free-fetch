"""
CBCT-free-fetch: Claude agent that autonomously finds and downloads free
CBCT/DICOM imaging data (including proprietary suffixes) for a decoder app cache.

Usage:
    python agent.py [--goal "custom goal description"]

Requires:
    ANTHROPIC_API_KEY env var (or .env file)
"""

import json
import os
import sys
import textwrap
from pathlib import Path

import anthropic

from tools.cache_manager import get_cache_stats, list_cache, scan_cache_for_proprietary
from tools.dicom_validate import validate_dicom_file
from tools.download import download_file
from tools.extract import extract_archive
from tools.manifest import get_manifest_summary, record_entry
from tools.search import search_tcia_datasets, search_zenodo_datasets

# ---------------------------------------------------------------------------
# Tool registry — maps tool names to (function, arg_map) pairs
# ---------------------------------------------------------------------------

def _dispatch(name: str, input_: dict) -> dict:
    """Route a tool call to the appropriate Python function."""
    if name == "search_tcia":
        return search_tcia_datasets(
            query=input_["query"],
            modality=input_.get("modality", "CT"),
        )
    if name == "search_zenodo":
        return search_zenodo_datasets(
            query=input_["query"],
            file_type=input_.get("file_type", ""),
        )
    if name == "download_file":
        return download_file(
            url=input_["url"],
            filename=input_.get("filename", ""),
            subdirectory=input_.get("subdirectory", ""),
        )
    if name == "validate_dicom":
        result = validate_dicom_file(filepath=input_["filepath"])
        # Persist validation outcome into the manifest for the decoder app
        if result.get("status") == "success":
            record_entry(
                local_path=result.get("filepath", input_["filepath"]),
                validation={
                    "dicom_valid": result.get("dicom_valid"),
                    "extension": result.get("extension"),
                    "is_proprietary_suffix": result.get("is_proprietary_suffix"),
                    "manufacturer": result.get("manufacturer", ""),
                    "modality": result.get("modality", ""),
                },
            )
        return result
    if name == "extract_archive":
        return extract_archive(
            filepath=input_["filepath"],
            delete_archive=input_.get("delete_archive", False),
        )
    if name == "list_cache":
        return list_cache(subdirectory=input_.get("subdirectory", ""))
    if name == "scan_cache_for_proprietary":
        return scan_cache_for_proprietary()
    if name == "get_manifest_summary":
        return get_manifest_summary()
    return {"error": f"Unknown tool: {name}"}


# ---------------------------------------------------------------------------
# Tool definitions (with prompt caching on the last tool)
# ---------------------------------------------------------------------------

TOOLS = [
    {
        "name": "search_tcia",
        "description": (
            "Search The Cancer Imaging Archive (TCIA) public API for free CBCT/DICOM "
            "collections. Returns collection names, series counts, scanner manufacturers, "
            "and sample SeriesInstanceUIDs that can be downloaded."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Keyword to match against collection names (e.g. 'CBCT', 'Head', 'Neck', 'Dental')",
                },
                "modality": {
                    "type": "string",
                    "description": "DICOM modality filter (default 'CT'). Use 'OT' for non-standard.",
                    "default": "CT",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "search_zenodo",
        "description": (
            "Search Zenodo for publicly available CBCT/DICOM datasets. "
            "Returns dataset records with direct download URLs. "
            "Particularly useful for finding .nrrd, .mhd, and .ima files from research groups."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search terms (e.g. 'CBCT dental DICOM', 'cone beam CT nrrd')",
                },
                "file_type": {
                    "type": "string",
                    "description": "Optional file extension to filter results (e.g. 'nrrd', 'ima', 'dcm')",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "download_file",
        "description": (
            "Download a file from a URL into the local cache directory. "
            "Handles streaming downloads up to 500 MB. Skips files already cached. "
            "Returns the local file path, size, and file extension."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "Direct download URL",
                },
                "filename": {
                    "type": "string",
                    "description": "Override filename (optional — auto-detected from URL/headers if omitted)",
                },
                "subdirectory": {
                    "type": "string",
                    "description": "Subdirectory within cache/ to organise the file (e.g. 'tcia/CBCT_HeadNeck')",
                },
            },
            "required": ["url"],
        },
    },
    {
        "name": "validate_dicom",
        "description": (
            "Validate a downloaded file as DICOM and extract metadata. "
            "Detects proprietary suffixes (.ima, .nrrd, .mhd, .vol etc.), "
            "scanner manufacturer, modality, and image dimensions. "
            "Pass the path relative to the cache/ directory."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "filepath": {
                    "type": "string",
                    "description": "Path to the file — relative to cache/ (e.g. 'tcia/series/image001.ima')",
                },
            },
            "required": ["filepath"],
        },
    },
    {
        "name": "list_cache",
        "description": (
            "List all files in the local cache with their sizes and DICOM type. "
            "Optionally scoped to a subdirectory."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "subdirectory": {
                    "type": "string",
                    "description": "Subdirectory to list (optional — lists entire cache if omitted)",
                },
            },
        },
    },
    {
        "name": "scan_cache_for_proprietary",
        "description": (
            "Scan the entire cache and produce a report of all proprietary-suffix "
            "DICOM files grouped by extension, with counts and examples. "
            "Use this to assess progress toward the goal of collecting proprietary formats."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "extract_archive",
        "description": (
            "Extract a downloaded .zip or .tar.gz archive inside the cache. "
            "Keeps only imaging files (DICOM + proprietary volume formats), discards "
            "everything else, and guards against path traversal. "
            "Use after downloading archive files to expose the imaging data for validation."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "filepath": {
                    "type": "string",
                    "description": "Archive path relative to cache/ (e.g. 'zenodo/dataset.zip')",
                },
                "delete_archive": {
                    "type": "boolean",
                    "description": "Delete the archive after successful extraction (default false)",
                },
            },
            "required": ["filepath"],
        },
    },
    {
        "name": "get_manifest_summary",
        "description": (
            "Summarise the persistent download manifest (cache/manifest.json): "
            "entry counts by source and how many files have been validated. "
            "The manifest is the contract with the downstream decoder app."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
        },
        # Cache all tool definitions — render order is tools → system → messages
        "cache_control": {"type": "ephemeral"},
    },
]

# ---------------------------------------------------------------------------
# System prompt (also cached)
# ---------------------------------------------------------------------------

SYSTEM_BLOCKS = [
    {
        "type": "text",
        "text": textwrap.dedent("""\
            You are an autonomous CBCT/DICOM data-fetching agent. Your mission:

            1. Find freely available CBCT (Cone Beam CT) and DICOM imaging datasets.
            2. Prioritise datasets that use proprietary or non-standard file formats:
               - .ima  → Siemens scanners
               - .nrrd → Planmeca, Carestream, 3D Slicer exports
               - .mhd  → MetaImage (paired with .raw)
               - .vol  → Galileos, Orthos CBCT scanners
               - .cbs  → Carestream proprietary
               - .3dv  → Planmeca ProMax 3D
               - .cub  → Sirona GALILEOS Comfort
               Standard .dcm files are also valuable but lower priority.
            3. Download and validate each file.
            4. Organise downloads into the cache/ directory.
            5. Stop when the cache contains files from at least 3 different sources
               OR you have attempted all reachable datasets.

            Known sources to search:
            - TCIA (The Cancer Imaging Archive) — large public collections
            - Zenodo — research group uploads (often .nrrd / .mhd)
            - OsiriX sample library — https://www.osirix-viewer.com/resources/dicom-image-library/
            - PhysioNet — https://physionet.org/

            Strategy:
            a. Search TCIA for CBCT collections first.
            b. Search Zenodo for nrrd, ima, and mhd files.
            c. Download small samples from each source (prefer files < 50 MB each).
            d. If a download is a .zip or .tar.gz, extract it with extract_archive
               before validating — only imaging files are kept.
            e. Validate files and report proprietary suffixes found.
            f. Check get_manifest_summary to confirm provenance is recorded, then
               summarise what the decoder app cache now contains.

            Be systematic. When search returns SeriesInstanceUIDs, construct
            TCIA download URLs: https://services.cancerimagingarchive.net/nbia-api/services/v1/getImage?SeriesInstanceUID=<uid>
        """),
        "cache_control": {"type": "ephemeral"},  # Cache tools + system together
    }
]

# ---------------------------------------------------------------------------
# Agent loop
# ---------------------------------------------------------------------------

def run_agent(goal: str = "", model: str = "claude-opus-4-7", max_iterations: int = 40) -> None:
    """Run the CBCT fetching agent until the task is complete."""
    client = anthropic.Anthropic()

    initial_message = goal or (
        "Build the CBCT/DICOM cache. Find datasets from multiple sources, "
        "prioritising proprietary file formats (.ima, .nrrd, .mhd, .vol). "
        "Download at least one sample from each source you find, validate the files, "
        "then produce a final report of what is in the cache."
    )

    messages: list[dict] = [{"role": "user", "content": initial_message}]

    stats = get_cache_stats()
    print(f"[cache] Starting with {stats['total_files']} files ({stats['total_mb']} MB)")
    print("=" * 70)

    iteration = 0

    while iteration < max_iterations:
        iteration += 1
        print(f"\n[iter {iteration}] Calling Claude...")

        with client.messages.stream(
            model=model,
            max_tokens=4096,
            thinking={"type": "adaptive"},
            system=SYSTEM_BLOCKS,
            tools=TOOLS,
            messages=messages,
        ) as stream:
            assistant_content = []
            current_block_type = None

            for event in stream:
                if event.type == "content_block_start":
                    current_block_type = event.content_block.type
                    if current_block_type == "text":
                        print()  # newline before text output

                elif event.type == "content_block_delta":
                    if event.delta.type == "text_delta":
                        print(event.delta.text, end="", flush=True)
                    elif event.delta.type == "thinking_delta":
                        # Show condensed thinking indicator
                        pass

            response = stream.get_final_message()

        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "end_turn":
            print("\n\n" + "=" * 70)
            print("[agent] Task complete.")
            final = scan_cache_for_proprietary()
            print(f"\n[cache] Final proprietary file count: {final['total_proprietary_files']}")
            print(f"[cache] Final standard DICOM count: {final['total_standard_dicom_files']}")
            if final["by_extension"]:
                print("[cache] Proprietary breakdown:")
                for ext, info in final["by_extension"].items():
                    print(f"  {ext}: {info['count']} files — {info['description']}")
            break

        if response.stop_reason != "tool_use":
            print(f"\n[agent] Unexpected stop_reason: {response.stop_reason}")
            break

        # Execute every tool the model requested
        tool_results = []
        for block in response.content:
            if block.type != "tool_use":
                continue

            print(f"\n[tool] {block.name}({json.dumps(block.input)[:120]})")
            result = _dispatch(block.name, block.input)
            # Truncate very long results to avoid flooding context
            result_str = json.dumps(result)
            if len(result_str) > 8000:
                result_str = result_str[:8000] + "... [truncated]"
            print(f"[result] {result_str[:300]}")

            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": result_str,
            })

        messages.append({"role": "user", "content": tool_results})

    else:
        print(f"\n[agent] Reached iteration limit ({max_iterations}).")


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Autonomous CBCT/DICOM data-fetching agent."
    )
    parser.add_argument(
        "--goal", default="",
        help="Custom goal for the agent (default: build a multi-source proprietary-format cache)",
    )
    parser.add_argument(
        "--model", default="claude-opus-4-7",
        help="Claude model ID (default: claude-opus-4-7)",
    )
    parser.add_argument(
        "--max-iterations", type=int, default=40,
        help="Safety cap on agent loop iterations (default: 40)",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Print cache + manifest state and exit without calling Claude",
    )
    args = parser.parse_args()

    if args.dry_run:
        print(json.dumps(get_cache_stats(), indent=2))
        print(json.dumps(get_manifest_summary(), indent=2))
        return

    if not os.environ.get("ANTHROPIC_API_KEY"):
        # Try loading from .env
        env_path = Path(".env")
        if env_path.exists():
            for line in env_path.read_text().splitlines():
                if line.startswith("ANTHROPIC_API_KEY="):
                    os.environ["ANTHROPIC_API_KEY"] = line.split("=", 1)[1].strip()
                    break
        if not os.environ.get("ANTHROPIC_API_KEY"):
            print("Error: ANTHROPIC_API_KEY not set. Copy .env.example to .env and fill it in.")
            sys.exit(1)

    run_agent(goal=args.goal, model=args.model, max_iterations=args.max_iterations)


if __name__ == "__main__":
    main()
