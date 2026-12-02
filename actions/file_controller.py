# actions/file_controller.py
# File management — create, delete, move, rename, list, find, organize

import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from datetime import datetime
import send2trash

_LANG_EXT_MAP = {
    "html": ".html", "htm": ".html",
    "css": ".css",
    "js": ".js", "javascript": ".js",
    "ts": ".ts", "typescript": ".ts",
    "py": ".py", "python": ".py",
    "c": ".c",
    "cpp": ".cpp", "c++": ".cpp",
    "java": ".java",
    "json": ".json",
    "md": ".md", "markdown": ".md",
    "txt": ".txt", "text": ".txt",
    "sql": ".sql",
    "sh": ".sh", "bash": ".sh",
    "xml": ".xml",
    "yaml": ".yaml", "yml": ".yml",
}


def _find_vscode_executable() -> str | None:
    found = shutil.which("code") or shutil.which("code.cmd")
    if found:
        return found
    if platform.system() == "Windows":
        candidates = [
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "bin" / "code.cmd",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Microsoft VS Code" / "bin" / "code.cmd",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "Code.exe",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Microsoft VS Code" / "Code.exe",
        ]
        for p in candidates:
            try:
                if p.exists():
                    return str(p)
            except Exception:
                continue
    return None


def open_path_in_vscode(path: Path) -> bool:
    """Opens a file or folder in Visual Studio Code."""
    exe = _find_vscode_executable()
    try:
        if exe:
            subprocess.Popen(
                [exe, str(path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=(exe.lower().endswith(".cmd")),
            )
            return True
        if platform.system() == "Windows":
            subprocess.Popen(
                f'code "{path}"',
                shell=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        if platform.system() == "Darwin":
            subprocess.Popen(["open", "-a", "Visual Studio Code", str(path)])
            return True
    except Exception as e:
        print(f"[FileController] ⚠️ Could not open VS Code: {e}")
    return False


def _ensure_extension(filename: str, language: str = "") -> str:
    clean = (filename or "").strip().strip('"').strip("'")
    if not clean:
        clean = "untitled"
    ext = _LANG_EXT_MAP.get((language or "").strip().lower(), "")
    if ext and not Path(clean).suffix:
        return clean + ext
    return clean


def _default_template(filename: str, language: str = "") -> str:
    ext = Path(filename).suffix.lower() or _LANG_EXT_MAP.get((language or "").strip().lower(), "")
    stem = Path(filename).stem or "Untitled"
    if ext in (".html", ".htm"):
        return (
            "<!DOCTYPE html>\n"
            "<html lang=\"en\">\n"
            "<head>\n"
            "    <meta charset=\"UTF-8\">\n"
            "    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\">\n"
            f"    <title>{stem}</title>\n"
            "</head>\n"
            "<body>\n"
            f"    <h1>{stem}</h1>\n"
            "</body>\n"
            "</html>\n"
        )
    if ext == ".py":
        return (
            "def main() -> None:\n"
            f"    print(\"Hello from {stem}\")\n\n\n"
            "if __name__ == \"__main__\":\n"
            "    main()\n"
        )
    if ext in (".js", ".ts"):
        return f"// {stem}\nconsole.log(\"Hello from {stem}\");\n"
    if ext == ".css":
        return (
            "* {\n    box-sizing: border-box;\n    margin: 0;\n    padding: 0;\n}\n\n"
            "body {\n    font-family: system-ui, sans-serif;\n}\n"
        )
    if ext == ".c":
        return (
            "#include <stdio.h>\n\n"
            "int main(void) {\n"
            f"    printf(\"Hello from {stem}\\n\");\n"
            "    return 0;\n"
            "}\n"
        )
    if ext == ".cpp":
        return (
            "#include <iostream>\n\n"
            "int main() {\n"
            f"    std::cout << \"Hello from {stem}\" << std::endl;\n"
            "    return 0;\n"
            "}\n"
        )
    if ext == ".json":
        return "{\n    \"name\": \"" + stem + "\"\n}\n"
    if ext == ".md":
        return f"# {stem}\n\n"
    return ""

def _get_desktop() -> Path:
    """Returns desktop path — works on Windows, Mac, Linux."""
    return Path.home() / "Desktop"


def _get_downloads() -> Path:
    return Path.home() / "Downloads"


def _resolve_path(raw: str) -> Path:
    """
    Resolves a path from user input.
    Supports shortcuts: 'desktop', 'downloads', 'documents', 'home'
    """
    shortcuts = {
        "desktop":   Path.home() / "Desktop",
        "downloads": Path.home() / "Downloads",
        "documents": Path.home() / "Documents",
        "pictures":  Path.home() / "Pictures",
        "music":     Path.home() / "Music",
        "videos":    Path.home() / "Videos",
        "home":      Path.home(),
    }
    raw_str = (raw or "").strip()
    if not raw_str:
        return Path.home() / "Desktop"

    cleaned = raw_str.replace("\\", "/")
    lower = cleaned.lower()

    if lower in shortcuts:
        return shortcuts[lower]

    for k, v in shortcuts.items():
        if lower.startswith(f"{k}/"):
            subpath = cleaned[len(k) + 1:]
            return v / subpath

    if "desktop" in lower and not Path(raw_str).is_absolute():
        cleaned_name = lower.replace("on the desktop", "").replace("on desktop", "").replace("in desktop", "").strip()
        cleaned_name = cleaned_name.replace("desktop/", "").replace("desktop", "").strip()
        if cleaned_name.startswith("/"):
            cleaned_name = cleaned_name[1:]
        if cleaned_name:
            return Path.home() / "Desktop" / cleaned_name
        return Path.home() / "Desktop"

    return Path(raw_str).expanduser()


def _format_size(bytes_size: int) -> str:
    """Converts bytes to human readable format."""
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if bytes_size < 1024:
            return f"{bytes_size:.1f} {unit}"
        bytes_size /= 1024
    return f"{bytes_size:.1f} TB"


def list_files(path: str = "desktop", show_hidden: bool = False) -> str:
    """Lists files and folders in a directory."""
    try:
        target = _resolve_path(path)
        if not target.exists():
            return f"Path not found: {target}"
        if not target.is_dir():
            return f"Not a directory: {target}"

        items = []
        for item in sorted(target.iterdir()):
            if not show_hidden and item.name.startswith("."):
                continue
            if item.is_dir():
                items.append(f"📁 {item.name}/")
            else:
                size = _format_size(item.stat().st_size)
                items.append(f"📄 {item.name} ({size})")

        if not items:
            return f"Directory is empty: {target}"

        return f"Contents of {target.name}/ ({len(items)} items):\n" + "\n".join(items)

    except PermissionError:
        return f"Permission denied: {path}"
    except Exception as e:
        return f"Error listing files: {e}"


def create_file(path: str, content: str = "", language: str = "", open_in_vscode: bool = False) -> str:
    """Creates a new file with optional content (or starter template) and optionally opens it in VS Code."""
    try:
        target = _resolve_path(path)
        if language and not target.suffix:
            target = target.with_name(_ensure_extension(target.name, language))
        final_content = content if content else _default_template(target.name, language)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(final_content, encoding="utf-8")
        if target.exists():
            opened_note = ""
            if open_in_vscode:
                opened = open_path_in_vscode(target)
                opened_note = " and opened in VS Code" if opened else " (could not auto-launch VS Code)"
            return f"File created at {target}{opened_note} (verified)"
        return f"Could not create file: {path} (verification failed)"
    except Exception as e:
        return f"Could not create file: {e}"


def modify_file(
    path: str,
    old_text: str = "",
    new_text: str = "",
    content: str = "",
    append: bool = False,
    open_in_vscode: bool = False,
) -> str:
    """
    Modifies an existing file anywhere on the laptop:
    - If old_text is given: replaces occurrences of old_text with new_text.
    - Else if append=True: appends content/new_text to the end of the file.
    - Else: writes content/new_text to the file.
    Optionally opens the file in VS Code afterwards.
    """
    try:
        target = _resolve_path(path)
        if old_text:
            if not target.exists():
                return f"File not found: {target}"
            existing = target.read_text(encoding="utf-8", errors="replace")
            if old_text not in existing:
                return f"Text '{old_text[:60]}' not found in {target.name}."
            updated = existing.replace(old_text, new_text)
            target.write_text(updated, encoding="utf-8")
            action_desc = f"Modified {target}"
        elif append:
            target.parent.mkdir(parents=True, exist_ok=True)
            to_add = content or new_text
            with open(target, "a", encoding="utf-8") as f:
                f.write(to_add)
            action_desc = f"Appended to {target}"
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content if content else new_text, encoding="utf-8")
            action_desc = f"Updated {target}"

        if open_in_vscode:
            opened = open_path_in_vscode(target)
            if opened:
                action_desc += " and opened in VS Code"
        return action_desc
    except Exception as e:
        return f"Could not modify file: {e}"


def create_folder(path: str) -> str:
    """Creates a new folder (and parent folders if needed)."""
    try:
        target = _resolve_path(path)
        target.mkdir(parents=True, exist_ok=True)
        return f"Folder created: {target}"
    except Exception as e:
        return f"Could not create folder: {e}"


def delete_file(path: str, confirm: bool = True) -> str:
    """
    Deletes a file or folder.
    Moves to Recycle Bin on Windows if possible, otherwise permanent delete.
    """
    try:
        target = _resolve_path(path)
        if not target.exists():
            return f"Not found: {path}"

        try:
            send2trash.send2trash(str(target))
            return f"Moved to Recycle Bin: {target.name}"
        except ImportError:
            pass

        # Fallback: permanent delete
        if target.is_dir():
            shutil.rmtree(target)
            return f"Folder deleted permanently: {target.name}"
        else:
            target.unlink()
            return f"File deleted permanently: {target.name}"

    except PermissionError:
        return f"Permission denied: {path}"
    except Exception as e:
        return f"Could not delete: {e}"


def move_file(source: str, destination: str) -> str:
    """Moves a file or folder."""
    try:
        src = Path(source).expanduser()
        dst = _resolve_path(destination)

        if not src.exists():
            return f"Source not found: {source}"

        if dst.is_dir():
            dst = dst / src.name

        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return f"Moved: {src.name} → {dst.parent.name}/"

    except Exception as e:
        return f"Could not move: {e}"


def copy_file(source: str, destination: str) -> str:
    """Copies a file or folder."""
    try:
        src = Path(source).expanduser()
        dst = _resolve_path(destination)

        if not src.exists():
            return f"Source not found: {source}"

        if dst.is_dir():
            dst = dst / src.name

        dst.parent.mkdir(parents=True, exist_ok=True)

        if src.is_dir():
            shutil.copytree(str(src), str(dst))
        else:
            shutil.copy2(str(src), str(dst))

        return f"Copied: {src.name} → {dst.parent.name}/"

    except Exception as e:
        return f"Could not copy: {e}"


def rename_file(path: str, new_name: str) -> str:
    """Renames a file or folder."""
    try:
        target   = Path(path).expanduser()
        new_path = target.parent / new_name

        if not target.exists():
            return f"Not found: {path}"
        if new_path.exists():
            return f"A file named '{new_name}' already exists."

        target.rename(new_path)
        return f"Renamed: {target.name} → {new_name}"

    except Exception as e:
        return f"Could not rename: {e}"


def read_file(path: str, max_chars: int = 3000) -> str:
    """Reads and returns the content of a text file."""
    try:
        target = Path(path).expanduser()
        if not target.exists():
            return f"File not found: {path}"
        if not target.is_file():
            return f"Not a file: {path}"

        content = target.read_text(encoding="utf-8", errors="ignore")
        if len(content) > max_chars:
            content = content[:max_chars] + f"\n\n... (truncated, {len(content)} total chars)"
        return content

    except Exception as e:
        return f"Could not read file: {e}"


def write_file(path: str, content: str, append: bool = False) -> str:
    """Writes or appends content to a file with verification."""
    try:
        target = _resolve_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = "a" if append else "w"
        with open(target, mode, encoding="utf-8") as f:
            f.write(content)
        if target.exists():
            action = "Appended to" if append else "Written to"
            return f"{action}: {target.name} (verified)"
        return f"Could not write file: {path}"
    except Exception as e:
        return f"Could not write file: {e}"


def find_files(name: str = "", extension: str = "", path: str = "home",
               max_results: int = 20) -> str:
    """
    Searches for files by name or extension.
    Example: find_files(extension=".pdf", path="documents")
    """
    try:
        search_path = _resolve_path(path)
        if not search_path.exists():
            return f"Search path not found: {path}"

        results = []
        pattern = f"*{extension}" if extension else "*"

        for item in search_path.rglob(pattern):
            if item.is_file():
                if name and name.lower() not in item.name.lower():
                    continue
                size = _format_size(item.stat().st_size)
                results.append(f"📄 {item.name} ({size}) — {item.parent}")
                if len(results) >= max_results:
                    break

        if not results:
            query = name or extension or "files"
            return f"No {query} found in {search_path.name}/"

        return f"Found {len(results)} file(s):\n" + "\n".join(results)

    except Exception as e:
        return f"Error finding files: {e}"


def get_largest_files(path: str = "downloads", count: int = 10) -> str:
    """Finds the largest files in a directory."""
    try:
        target = _resolve_path(path)
        if not target.exists():
            return f"Path not found: {path}"

        files = []
        for item in target.rglob("*"):
            try:
                if item.is_file():
                    files.append((item.stat().st_size, item))
            except (PermissionError, FileNotFoundError):
                continue

        files.sort(key=lambda x: x[0], reverse=True)
        top = files[:count]

        if not top:
            return f"No files found in {target.name}/"

        lines = [f"Largest {len(top)} files in {target.name}/:"]
        for size, item in top:
            lines.append(f"  {_format_size(size):>10}  {item.name}")

        return "\n".join(lines)

    except Exception as e:
        return f"Error getting largest files: {e}"


def get_disk_usage(path: str = "home") -> str:
    """Returns disk space usage for the drive containing path."""
    try:
        target = _resolve_path(path)
        usage  = shutil.disk_usage(target)

        total = _format_size(usage.total)
        used  = _format_size(usage.used)
        free  = _format_size(usage.free)
        pct   = (usage.used / usage.total) * 100

        return (
            f"Disk Usage ({target}):\n"
            f"  Total : {total}\n"
            f"  Used  : {used} ({pct:.1f}%)\n"
            f"  Free  : {free}"
        )
    except Exception as e:
        return f"Could not get disk usage: {e}"


def organize_desktop() -> str:
    """
    Organizes the desktop by grouping files into folders by type.
    Creates folders: Images, Documents, Videos, Music, Archives, Others
    """
    try:
        desktop = _get_desktop()
        type_map = {
            "Images":    [".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".ico"],
            "Documents": [".pdf", ".doc", ".docx", ".txt", ".xls", ".xlsx", ".ppt", ".pptx", ".csv"],
            "Videos":    [".mp4", ".avi", ".mkv", ".mov", ".wmv", ".flv", ".webm"],
            "Music":     [".mp3", ".wav", ".flac", ".aac", ".ogg", ".wma"],
            "Archives":  [".zip", ".rar", ".7z", ".tar", ".gz"],
            "Code":      [".py", ".js", ".html", ".css", ".json", ".xml", ".ts", ".cpp", ".java"],
        }

        moved    = []
        skipped  = []

        for item in desktop.iterdir():
            if item.is_dir() or item.name.startswith("."):
                continue

            ext        = item.suffix.lower()
            target_dir = None

            for folder, extensions in type_map.items():
                if ext in extensions:
                    target_dir = desktop / folder
                    break

            if target_dir is None:
                target_dir = desktop / "Others"

            target_dir.mkdir(exist_ok=True)
            new_path = target_dir / item.name

            if new_path.exists():
                skipped.append(item.name)
                continue

            shutil.move(str(item), str(new_path))
            moved.append(f"{item.name} → {target_dir.name}/")

        result = f"Desktop organized. {len(moved)} files moved."
        if moved:
            result += "\n" + "\n".join(moved[:10])
            if len(moved) > 10:
                result += f"\n... and {len(moved)-10} more."
        if skipped:
            result += f"\n{len(skipped)} files skipped (already exist)."

        return result

    except Exception as e:
        return f"Could not organize desktop: {e}"


def get_file_info(path: str) -> str:
    """Returns detailed information about a file."""
    try:
        target = _resolve_path(path)
        if not target.exists():
            return f"Not found: {path}"

        stat = target.stat()
        info = {
            "Name":     target.name,
            "Type":     "Folder" if target.is_dir() else "File",
            "Size":     _format_size(stat.st_size),
            "Location": str(target.parent),
            "Created":  datetime.fromtimestamp(stat.st_ctime).strftime("%Y-%m-%d %H:%M"),
            "Modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
            "Extension": target.suffix or "None",
        }

        return "\n".join(f"  {k}: {v}" for k, v in info.items())

    except Exception as e:
        return f"Could not get file info: {e}"


def file_controller(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None
) -> str:
    action         = (parameters or {}).get("action", "").lower().strip()
    path           = (parameters or {}).get("path", "desktop")
    name           = (parameters or {}).get("name", "")
    content        = (parameters or {}).get("content", "")
    language       = (parameters or {}).get("language", "")
    open_in_vscode = bool((parameters or {}).get("open_in_vscode", False))

    def _full_path(p: str, n: str, lang: str = "") -> str:
        base = _resolve_path(p)
        if n:
            final_name = _ensure_extension(n, lang)
            if base.is_dir() or not base.suffix:
                return str(base / final_name)
            return str(base.parent / final_name)
        return str(base)

    result = "Unknown action."

    try:
        if action == "list":
            result = list_files(path)

        elif action in ("create_file", "create", "new_file"):
            full = _full_path(path, name, language)
            result = create_file(full, content=content, language=language, open_in_vscode=open_in_vscode)

        elif action in ("modify", "edit", "replace", "modify_file", "edit_file"):
            full = _full_path(path, name, language)
            result = modify_file(
                full,
                old_text=(parameters or {}).get("old_text", ""),
                new_text=(parameters or {}).get("new_text", ""),
                content=content,
                append=bool((parameters or {}).get("append", False)),
                open_in_vscode=open_in_vscode,
            )

        elif action == "open_in_vscode":
            full = Path(_full_path(path, name, language))
            ok = open_path_in_vscode(full)
            result = f"Opened {full} in VS Code." if ok else f"Could not launch VS Code for {full}."

        elif action == "create_folder":
            full = _full_path(path, name)
            result = create_folder(full)

        elif action == "delete":
            full = _full_path(path, name)
            result = delete_file(full)

        elif action == "move":
            full = _full_path(path, name)
            result = move_file(full, parameters.get("destination", ""))

        elif action == "copy":
            full = _full_path(path, name)
            result = copy_file(full, parameters.get("destination", ""))

        elif action == "rename":
            full = _full_path(path, name)
            result = rename_file(full, parameters.get("new_name", ""))

        elif action == "read":
            full = _full_path(path, name)
            result = read_file(full)

        elif action == "write":
            full = _full_path(path, name, language)
            result = write_file(
                full,
                content=content,
                append=parameters.get("append", False)
            )
            if open_in_vscode:
                open_path_in_vscode(Path(full))
                result += " and opened in VS Code"

        elif action == "find":
            result = find_files(
                name=name or parameters.get("name", ""),
                extension=parameters.get("extension", ""),
                path=path,
                max_results=parameters.get("max_results", 20)
            )

        elif action == "largest":
            result = get_largest_files(
                path=path,
                count=parameters.get("count", 10)
            )

        elif action == "disk_usage":
            result = get_disk_usage(path)

        elif action == "organize_desktop":
            result = organize_desktop()

        elif action == "info":
            full = _full_path(path, name)
            result = get_file_info(full)

        else:
            result = f"Unknown action: '{action}'"

    except Exception as e:
        result = f"File controller error: {e}"

    if player:
        player.write_log(f"[file] {result[:60]}")

    return result
