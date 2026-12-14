from pathlib import Path, PureWindowsPath


def require_local_workspace_path(path: str | Path, workspace: Path) -> Path:
    if PureWindowsPath(str(path)).drive.upper() == "X:":
        raise ValueError("X drive cannot contain generated files")
    root = workspace.resolve()
    candidate = Path(path).resolve()
    if not candidate.is_relative_to(root):
        raise ValueError("Path is outside C platform workspace")
    return candidate
