import os
from pathlib import Path
from typing import Dict, Any, List

DESK_ROOT = Path(os.environ.get("DESK_ROOT", Path.cwd()))


class PathEscapeError(ValueError):
    """Raised when a caller path would leave the desk workspace."""


def resolve_path(relative_path: str = ".") -> Path:
    """Resolve a path safely under the desk root. Escapes raise PathEscapeError."""
    if relative_path is None:
        raise PathEscapeError("Path is required.")
    raw = str(relative_path)
    if "\x00" in raw:
        raise PathEscapeError("Path contains a null byte.")
    # Callers must pass workspace-relative paths. Absolute inputs used to be
    # stripped of their leading slash and re-rooted under DESK_ROOT (still
    # "inside"), which hid escapes like /tmp/evil on Linux.
    if Path(raw).is_absolute() or (len(raw) >= 2 and raw[1] == ":"):
        raise PathEscapeError("Absolute paths are not allowed.")
    cleaned = raw.strip().lstrip("/\\")
    if not cleaned or cleaned == ".":
        return DESK_ROOT.resolve()
    root = DESK_ROOT.resolve()
    target = (root / cleaned).resolve()
    # Fail closed: never remap an escape to the workspace root (that used to
    # turn `../../x` into a write against DESK_ROOT itself).
    if target != root and root not in target.parents:
        raise PathEscapeError("Path escapes the workspace.")
    return target

def list_files(relative_path: str = ".") -> Dict[str, Any]:
    """List entries inside a directory under desk root."""
    try:
        target = resolve_path(relative_path)
    except PathEscapeError as e:
        return {"ok": False, "error": str(e), "path": relative_path, "entries": []}
    if not target.exists() or not target.is_dir():
        return {"ok": False, "error": "Directory not found", "path": relative_path, "entries": []}
    
    entries = []
    try:
        for child in sorted(target.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            # skip large or hidden git/build directories
            if child.name in [".git", "node_modules", ".venv", "__pycache__", ".next"]:
                continue
            is_dir = child.is_dir()
            size = 0 if is_dir else child.stat().st_size
            entries.append({
                "name": child.name,
                "type": "dir" if is_dir else "file",
                "size": size,
                "extension": child.suffix.lower() if not is_dir else None
            })
        
        display_path = str(target.relative_to(DESK_ROOT)).replace("\\", "/")
        if display_path == ".":
            display_path = "/"
        else:
            display_path = "/" + display_path
            
        return {
            "ok": True,
            "path": display_path,
            "relative_path": str(target.relative_to(DESK_ROOT)).replace("\\", "/"),
            "entries": entries
        }
    except Exception as e:
        return {"ok": False, "error": str(e), "entries": []}

def read_file(relative_path: str) -> Dict[str, Any]:
    """Read a text file capped at 256KB."""
    try:
        target = resolve_path(relative_path)
    except PathEscapeError as e:
        return {"ok": False, "error": str(e)}
    if not target.exists() or not target.is_file():
        return {"ok": False, "error": "File not found"}
    
    try:
        size = target.stat().st_size
        cap = 256 * 1024
        with open(target, "rb") as f:
            raw = f.read(cap)
        content = raw.decode("utf-8", errors="replace")
        return {
            "ok": True,
            "path": relative_path,
            "name": target.name,
            "size": size,
            "content": content,
            "truncated": size > cap
        }
    except Exception as e:
        return {"ok": False, "error": str(e)}

def write_file(relative_path: str, content: str) -> Dict[str, Any]:
    """Write contents to a file under desk root. Never the workspace root itself."""
    try:
        target = resolve_path(relative_path)
    except PathEscapeError as e:
        return {"ok": False, "error": str(e)}
    root = DESK_ROOT.resolve()
    if target == root or root not in target.parents:
        return {"ok": False, "error": "Refusing to write outside a file path in the workspace."}
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return {"ok": True, "path": relative_path, "size": len(content.encode("utf-8"))}
    except Exception as e:
        return {"ok": False, "error": str(e)}


MAX_UPLOAD_BYTES = 8 * 1024 * 1024


def _inside(target: Path) -> bool:
    root = DESK_ROOT.resolve()
    try:
        resolved = target.resolve()
    except Exception:
        return False
    return resolved != root and root in resolved.parents


def make_dir(relative_path: str) -> Dict[str, Any]:
    try:
        target = resolve_path(relative_path)
    except PathEscapeError as e:
        return {"ok": False, "error": str(e)}
    if not _inside(target):
        return {"ok": False, "error": "That is not a folder path inside the workspace."}
    try:
        target.mkdir(parents=True, exist_ok=True)
        return {"ok": True, "path": relative_path}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def delete_path(relative_path: str) -> Dict[str, Any]:
    """Delete a file or a folder (recursively) inside the workspace. Never the workspace itself."""
    import shutil

    try:
        target = resolve_path(relative_path)
    except PathEscapeError as e:
        return {"ok": False, "error": str(e)}
    if not _inside(target):
        return {"ok": False, "error": "Refusing: that is not a path inside the workspace."}
    if not target.exists():
        return {"ok": False, "error": "Not found."}
    try:
        if target.is_dir() and not target.is_symlink():
            shutil.rmtree(target)
        else:
            target.unlink()
        return {"ok": True, "path": relative_path}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def rename_path(relative_path: str, new_name: str) -> Dict[str, Any]:
    """Rename within the same folder (a plain name, no slashes)."""
    try:
        target = resolve_path(relative_path)
    except PathEscapeError as e:
        return {"ok": False, "error": str(e)}
    if not _inside(target) or not target.exists():
        return {"ok": False, "error": "Not found inside the workspace."}
    if not new_name or "/" in new_name or "\\" in new_name or new_name in (".", ".."):
        return {"ok": False, "error": "Use a plain name (no folders)."}
    dest = target.with_name(new_name)
    if dest.exists():
        return {"ok": False, "error": "A file with that name already exists."}
    try:
        target.rename(dest)
        return {"ok": True, "path": str(dest.relative_to(DESK_ROOT.resolve())).replace("\\", "/")}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def upload_file(relative_path: str, data: bytes) -> Dict[str, Any]:
    """Write raw bytes (an uploaded file). Refuses to replace an existing file."""
    try:
        target = resolve_path(relative_path)
    except PathEscapeError as e:
        return {"ok": False, "error": str(e)}
    if not _inside(target):
        return {"ok": False, "error": "That is not a file path inside the workspace."}
    if len(data) > MAX_UPLOAD_BYTES:
        return {"ok": False, "error": f"File too large (limit {MAX_UPLOAD_BYTES // (1024 * 1024)} MB)."}
    if target.exists():
        return {"ok": False, "error": "A file with that name already exists; rename or delete it first."}
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return {"ok": True, "path": relative_path, "size": len(data)}
    except Exception as e:
        return {"ok": False, "error": str(e)}
