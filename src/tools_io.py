import json
from pathlib import Path

# Repository root used as the anchor for allowlisted directories and path-traversal guards.
REPO_ROOT = Path(__file__).resolve().parent.parent

# Only these subdirectories may be listed or read by agent tools.
ALLOWED_DIRS = {
    "logs": (REPO_ROOT / "logs").resolve(),
    "samples": (REPO_ROOT / "samples").resolve(),
}

# Hard caps to keep tool outputs bounded inside the LLM context window.
DEFAULT_MAX_LINES = 200
MAX_LINE_LIMIT = 1000
MAX_FILE_BYTES = 1_000_000


def _resolve_safe_path(rel_path: str) -> Path:
    """Resolve a relative path and verify it stays strictly inside an allowlisted directory."""
    if not isinstance(rel_path, str) or not rel_path.strip():
        raise ValueError("Path must be a non-empty relative string.")

    normalized = rel_path.strip().replace("\\", "/")
    candidate = Path(normalized)
    if candidate.is_absolute():
        raise ValueError("Absolute paths are not allowed.")

    # Resolve symlinks and `..` segments before checking containment.
    resolved = (REPO_ROOT / candidate).resolve()

    for allowed_root in ALLOWED_DIRS.values():
        try:
            resolved.relative_to(allowed_root)
            return resolved
        except ValueError:
            continue

    raise PermissionError(f"Access denied outside allowed directories: {rel_path}")


def list_files(subdir: str) -> dict:
    """List regular files inside an allowlisted subdirectory (`logs` or `samples`)."""
    if subdir not in ALLOWED_DIRS:
        return {
            "error": f"Invalid subdir '{subdir}'. Allowed: {sorted(ALLOWED_DIRS.keys())}"
        }

    target_dir = ALLOWED_DIRS[subdir]
    if not target_dir.exists():
        return {"subdir": subdir, "files": [], "note": "Directory does not exist yet."}

    files: list[str] = []
    for entry in sorted(target_dir.rglob("*")):
        # Skip symlinks pointing outside the allowlist and only expose relative repo paths.
        if entry.is_file():
            try:
                resolved = entry.resolve()
                resolved.relative_to(target_dir)
            except ValueError:
                continue
            files.append(resolved.relative_to(REPO_ROOT).as_posix())

    return {"subdir": subdir, "files": files}


def read_log_file(path: str, max_lines: int = DEFAULT_MAX_LINES) -> dict:
    """Read up to `max_lines` from a safe log/sample file and return structured metadata."""
    try:
        resolved = _resolve_safe_path(path)
    except (ValueError, PermissionError) as exc:
        return {"error": str(exc)}

    if not resolved.exists() or not resolved.is_file():
        return {"error": f"File not found: {path}"}

    file_size = resolved.stat().st_size
    if file_size > MAX_FILE_BYTES:
        return {
            "error": f"File exceeds size limit ({file_size} > {MAX_FILE_BYTES} bytes): {path}"
        }

    # Clamp line limit so a model argument cannot blow up the context window.
    safe_max_lines = max(1, min(int(max_lines), MAX_LINE_LIMIT))

    lines: list[str] = []
    truncated = False
    with resolved.open("r", encoding="utf-8", errors="replace") as handle:
        for idx, line in enumerate(handle):
            if idx >= safe_max_lines:
                truncated = True
                break
            lines.append(line.rstrip("\r\n"))

    return {
        "path": resolved.relative_to(REPO_ROOT).as_posix(),
        "lines_returned": len(lines),
        "truncated": truncated,
        "content": "\n".join(lines),
    }