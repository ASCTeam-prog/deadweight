from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from types import TracebackType
from typing import Any, Callable, Literal

try:
    from rich import box
    from rich.console import Console
    from rich.markup import escape
    from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
    from rich.prompt import Confirm
    from rich.table import Table
    from rich.text import Text
except ImportError:
    sys.stderr.write("DeadWeight requires the 'rich' package.\nInstall it with: pip install rich\n")
    raise SystemExit(1)

__version__ = "0.1.0"

HEAVY_DIR_NAMES: frozenset[str] = frozenset(
    {"venv", ".venv", "node_modules", "__pycache__", ".pytest_cache", "dist", "build", ".pio"}
)
IGNORED_DIR_NAMES: frozenset[str] = HEAVY_DIR_NAMES | {".git"}

GitStatus = Literal["clean", "dirty", "no-git", "error"]


@dataclass(slots=True)
class HeavyDir:
    path: Path
    size: int


@dataclass(slots=True)
class GitInfo:
    status: GitStatus
    changed: int = 0
    last_commit: datetime | None = None
    error: str | None = None


@dataclass(slots=True)
class Project:
    path: Path
    heavy_dirs: list[HeavyDir]
    git: GitInfo = field(default_factory=lambda: GitInfo(status="no-git"))

    @property
    def total_size(self) -> int:
        return sum(item.size for item in self.heavy_dirs)


@dataclass(slots=True)
class ScanTarget:
    path: Path
    recursive: bool


@dataclass(slots=True)
class ScanResult:
    projects: list[Project]
    scanned_projects: int


def format_size(size_bytes: int) -> str:
    if size_bytes < 1024:
        return f"{size_bytes} B"
    value = float(size_bytes)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024.0
        if value < 1024.0 or unit == "TB":
            return f"{value:.1f} {unit}"
    return f"{value:.1f} TB"


def format_gb(size_bytes: int) -> str:
    return f"{size_bytes / (1024 ** 3):.2f} GB"


def format_reclaim(size_bytes: int) -> str:
    if size_bytes >= 1024 ** 3:
        return format_gb(size_bytes)
    return f"{format_gb(size_bytes)} ({format_size(size_bytes)})"


def pluralize(count: int, singular: str, plural: str | None = None) -> str:
    if count == 1:
        return f"{count} {singular}"
    return f"{count} {plural if plural is not None else singular + 's'}"


def _is_link(entry: os.DirEntry[str]) -> bool:
    try:
        if entry.is_symlink():
            return True
        junction_check = getattr(entry, "is_junction", None)
        if callable(junction_check):
            return bool(junction_check())
        return bool(getattr(entry.stat(follow_symlinks=False), "st_reparse_tag", 0))
    except OSError:
        return True


def _is_link_path(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        junction_check = getattr(path, "is_junction", None)
        if callable(junction_check):
            return bool(junction_check())
        return bool(getattr(path.lstat(), "st_reparse_tag", 0))
    except OSError:
        return True


def _iter_subdirectories(directory: Path) -> list[Path]:
    subdirectories: list[Path] = []
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                if _is_link(entry):
                    continue
                try:
                    if entry.is_dir(follow_symlinks=False):
                        subdirectories.append(Path(entry.path))
                except OSError:
                    continue
    except OSError:
        return []
    subdirectories.sort(key=lambda item: item.name.lower())
    return subdirectories


def directory_size(path: Path) -> int:
    total = 0
    stack: list[Path] = [path]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    if _is_link(entry):
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def discover_targets(root: Path) -> list[ScanTarget]:
    if (root / ".git").exists():
        return [ScanTarget(path=root, recursive=True)]
    children = [
        child for child in _iter_subdirectories(root) if child.name not in IGNORED_DIR_NAMES
    ]
    has_root_heavy = any(
        (root / name).is_dir() and not (root / name).is_symlink() for name in HEAVY_DIR_NAMES
    )
    targets: list[ScanTarget] = []
    if has_root_heavy:
        targets.append(ScanTarget(path=root, recursive=False))
    targets.extend(ScanTarget(path=child, recursive=True) for child in children)
    if not targets:
        targets.append(ScanTarget(path=root, recursive=False))
    return targets


def find_heavy_dirs(base: Path, recursive: bool, min_size_bytes: int) -> list[HeavyDir]:
    found: list[HeavyDir] = []
    if recursive:
        stack: list[Path] = [base]
        while stack:
            current = stack.pop()
            for child in _iter_subdirectories(current):
                if child.name in HEAVY_DIR_NAMES:
                    size = directory_size(child)
                    if size >= min_size_bytes:
                        found.append(HeavyDir(path=child, size=size))
                elif child.name != ".git":
                    stack.append(child)
    else:
        try:
            with os.scandir(base) as entries:
                for entry in entries:
                    if _is_link(entry):
                        continue
                    try:
                        if not entry.is_dir(follow_symlinks=False):
                            continue
                    except OSError:
                        continue
                    if entry.name not in HEAVY_DIR_NAMES:
                        continue
                    path = Path(entry.path)
                    size = directory_size(path)
                    if size >= min_size_bytes:
                        found.append(HeavyDir(path=path, size=size))
        except OSError:
            return found
    found.sort(key=lambda item: item.size, reverse=True)
    return found


def _run_git(project_path: Path, arguments: list[str]) -> subprocess.CompletedProcess[str] | None:
    environment = os.environ.copy()
    environment["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        return subprocess.run(
            ["git", "-C", str(project_path), *arguments],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            env=environment,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def read_git_info(project_path: Path) -> GitInfo:
    if not (project_path / ".git").exists():
        return GitInfo(status="no-git")
    status_result = _run_git(project_path, ["status", "--porcelain"])
    if status_result is None:
        return GitInfo(status="error", error="git executable not available")
    if status_result.returncode != 0:
        message = status_result.stderr.strip() or "git status failed"
        return GitInfo(status="error", error=message)
    changed = sum(1 for line in status_result.stdout.splitlines() if line.strip())
    last_commit: datetime | None = None
    log_result = _run_git(project_path, ["log", "-1", "--format=%ct"])
    if log_result is not None and log_result.returncode == 0:
        raw_timestamp = log_result.stdout.strip()
        if raw_timestamp:
            try:
                last_commit = datetime.fromtimestamp(int(raw_timestamp), tz=timezone.utc)
            except (ValueError, OverflowError, OSError):
                last_commit = None
    status: GitStatus = "dirty" if changed else "clean"
    return GitInfo(status=status, changed=changed, last_commit=last_commit)


def _display_name(path: Path) -> str:
    return path.name or str(path)


def _relative_label(path: Path, root: Path) -> str:
    try:
        relative = path.relative_to(root)
    except ValueError:
        return str(path)
    label = relative.as_posix()
    return label if label != "." else _display_name(path)


def scan(root: Path, min_size_mb: float, error_console: Console) -> ScanResult:
    try:
        with os.scandir(root) as entries:
            for _entry in entries:
                break
    except OSError as exc:
        error_console.print(f"[red]Cannot access {escape(str(root))}:[/red] {escape(str(exc))}")
        return ScanResult(projects=[], scanned_projects=0)
    targets = discover_targets(root)
    min_size_bytes = int(min_size_mb * 1024 * 1024)
    projects: list[Project] = []
    with Progress(
        SpinnerColumn(style="cyan"),
        TextColumn("{task.description}"),
        BarColumn(bar_width=24, complete_style="green", finished_style="green"),
        TextColumn("[dim]{task.completed}/{task.total}[/dim]"),
        TimeElapsedColumn(),
        console=error_console,
        transient=True,
        disable=not error_console.is_terminal,
    ) as progress:
        scan_task = progress.add_task("Scanning projects", total=len(targets))
        for target in targets:
            label = _relative_label(target.path, root)
            progress.update(scan_task, description=f"Scanning {escape(label)}")
            heavy_dirs = find_heavy_dirs(target.path, target.recursive, min_size_bytes)
            if heavy_dirs:
                projects.append(Project(path=target.path, heavy_dirs=heavy_dirs))
            progress.advance(scan_task)
        projects.sort(key=lambda item: item.total_size, reverse=True)
        if projects:
            git_task = progress.add_task("Reading Git status", total=len(projects))
            for project in projects:
                label = _relative_label(project.path, root)
                progress.update(git_task, description=f"Git {escape(label)}")
                project.git = read_git_info(project.path)
                progress.advance(git_task)
    return ScanResult(projects=projects, scanned_projects=len(targets))


def _git_cell(info: GitInfo) -> Text:
    if info.status == "clean":
        return Text("clean", style="green")
    if info.status == "dirty":
        cell = Text("dirty", style="bold red")
        cell.append(f" ({info.changed})", style="dim")
        return cell
    if info.status == "error":
        return Text("error", style="yellow")
    return Text("no git", style="dim")


def _commit_cell(info: GitInfo) -> Text:
    if info.last_commit is not None:
        return Text(info.last_commit.astimezone().strftime("%Y-%m-%d"), style="dim")
    if info.status == "no-git":
        return Text("—", style="dim")
    return Text("no commits", style="dim")


def _artifact_label(artifact: HeavyDir, project_path: Path) -> str:
    try:
        relative = artifact.path.relative_to(project_path)
    except ValueError:
        relative = artifact.path
    return relative.as_posix()


def _heavy_cell(project: Project, limit: int = 6) -> Text:
    cell = Text()
    visible = project.heavy_dirs[:limit]
    for index, artifact in enumerate(visible):
        if index:
            cell.append("\n")
        cell.append(_artifact_label(artifact, project.path), style="magenta")
        cell.append(" ")
        cell.append(format_size(artifact.size), style="dim")
    remaining = len(project.heavy_dirs) - len(visible)
    if remaining > 0:
        cell.append(f"\n… +{remaining} more", style="dim")
    return cell


def render_report(result: ScanResult, root: Path, min_size_mb: float, console: Console) -> None:
    total_bytes = sum(project.total_size for project in result.projects)
    total_dirs = sum(len(project.heavy_dirs) for project in result.projects)
    console.print()
    console.print(f"[bold]DeadWeight[/bold] [dim]v{__version__}[/dim]")
    console.print(
        f"[dim]{pluralize(result.scanned_projects, 'target')} scanned in "
        f"{escape(str(root))}[/dim]"
    )
    if min_size_mb > 0:
        console.print(f"[dim]Filter: artifacts ≥ {min_size_mb:g} MB[/dim]")
    console.print()
    if not result.projects:
        console.print("[bold green]No heavy artifacts found.[/bold green]")
        return
    table = Table(
        box=box.ROUNDED,
        header_style="bold cyan",
        border_style="grey37",
        expand=True,
    )
    table.add_column("Project", style="bold", overflow="fold", max_width=24)
    table.add_column("Git", no_wrap=True)
    table.add_column("Last commit", no_wrap=True)
    table.add_column("Heavy artifacts", overflow="fold", ratio=2, min_width=16)
    table.add_column("Size", justify="right", no_wrap=True)
    for project in result.projects:
        table.add_row(
            _display_name(project.path),
            _git_cell(project.git),
            _commit_cell(project.git),
            _heavy_cell(project),
            Text(format_size(project.total_size), style="bold"),
        )
    table.add_section()
    table.add_row(
        Text("TOTAL", style="bold"),
        Text(""),
        Text(""),
        Text(
            f"{pluralize(total_dirs, 'dir')} · "
            f"{pluralize(len(result.projects), 'project')}",
            style="dim",
        ),
        Text(format_size(total_bytes), style="bold red"),
    )
    console.print(table)
    console.print()
    console.print(f"[bold]Total junk:[/bold] [red]{format_size(total_bytes)}[/red]")
    console.print(
        f"[bold green]Can free:[/bold green] "
        f"[green]{format_reclaim(total_bytes)}[/green]"
    )


def _validate_clean_target(target: Path, root: Path) -> None:
    if target.name not in HEAVY_DIR_NAMES:
        raise OSError(f"refusing to delete unexpected directory: {target}")
    if _is_link_path(target):
        raise OSError(f"refusing to delete link or reparse point: {target}")
    resolved = target.resolve(strict=True)
    if not resolved.is_relative_to(root):
        raise OSError(f"refusing to delete outside scan root: {resolved}")
    if not resolved.is_dir():
        raise OSError(f"not a directory: {resolved}")


def _retry_with_write_permission(
    function: Callable[..., Any],
    path: str,
    _exc_info: tuple[type[BaseException], BaseException, TracebackType],
) -> None:
    os.chmod(path, stat.S_IWRITE)
    function(path)


def clean_artifacts(projects: list[Project], root: Path, console: Console) -> int:
    artifacts = [artifact for project in projects for artifact in project.heavy_dirs]
    total_bytes = sum(item.size for item in artifacts)
    if not artifacts:
        console.print("[green]Nothing to clean.[/green]")
        return 0
    console.print()
    try:
        confirmed = Confirm.ask(
            f"Delete [bold]{pluralize(len(artifacts), 'directory', 'directories')}[/bold] "
            f"and free [bold]{format_size(total_bytes)}[/bold]?",
            default=False,
            console=console,
        )
    except (EOFError, KeyboardInterrupt):
        console.print("[yellow]Cleanup cancelled.[/yellow]")
        return 0
    if not confirmed:
        console.print("[yellow]Cleanup cancelled.[/yellow]")
        return 0
    removed = 0
    freed_bytes = 0
    failures: list[tuple[Path, str]] = []
    for artifact in artifacts:
        try:
            _validate_clean_target(artifact.path, root)
            shutil.rmtree(artifact.path, onerror=_retry_with_write_permission)
            removed += 1
            freed_bytes += artifact.size
        except OSError as exc:
            failures.append((artifact.path, str(exc)))
    console.print()
    if failures:
        summary = (
            f"[bold red]Removed {removed} of "
            f"{pluralize(len(artifacts), 'directory', 'directories')}.[/bold red]"
        )
    else:
        summary = f"[bold green]Removed {pluralize(removed, 'directory', 'directories')}.[/bold green]"
    console.print(f"{summary} Freed [green]{format_size(freed_bytes)}[/green].")
    for path, message in failures:
        console.print(
            f"[red]Failed[/red] {escape(str(path))}: [dim]{escape(message)}[/dim]"
        )
    return 1 if failures else 0


def build_json_report(result: ScanResult, root: Path, min_size_mb: float) -> dict[str, Any]:
    projects_payload: list[dict[str, Any]] = []
    total_bytes = 0
    total_dirs = 0
    for project in result.projects:
        total_bytes += project.total_size
        total_dirs += len(project.heavy_dirs)
        projects_payload.append(
            {
                "name": _display_name(project.path),
                "path": str(project.path),
                "git": {
                    "status": project.git.status,
                    "changed_files": project.git.changed,
                    "last_commit": (
                        project.git.last_commit.isoformat()
                        if project.git.last_commit is not None
                        else None
                    ),
                    "error": project.git.error,
                },
                "heavy_dirs": [
                    {
                        "path": str(artifact.path),
                        "name": artifact.path.name,
                        "size_bytes": artifact.size,
                        "size": format_size(artifact.size),
                    }
                    for artifact in project.heavy_dirs
                ],
                "total_size_bytes": project.total_size,
                "total_size": format_size(project.total_size),
            }
        )
    return {
        "tool": "deadweight",
        "version": __version__,
        "scanned_path": str(root),
        "scanned_projects": result.scanned_projects,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "min_size_mb": min_size_mb,
        "projects": projects_payload,
        "totals": {
            "projects": len(result.projects),
            "heavy_dirs": total_dirs,
            "total_size_bytes": total_bytes,
            "total_size": format_size(total_bytes),
            "reclaimable_gb": round(total_bytes / (1024 ** 3), 2),
        },
    }


def write_json(payload: dict[str, Any]) -> None:
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is not None:
        buffer.write(text.encode("utf-8"))
        buffer.flush()
    else:
        sys.stdout.write(text)


def _non_negative_float(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid number: {value}") from exc
    if not math.isfinite(parsed):
        raise argparse.ArgumentTypeError(f"invalid number: {value}")
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be zero or greater")
    return parsed


def _existing_directory(value: str) -> Path:
    path = Path(value).expanduser()
    try:
        resolved = path.resolve(strict=True)
    except OSError as exc:
        raise argparse.ArgumentTypeError(f"invalid path: {value}") from exc
    if not resolved.is_dir():
        raise argparse.ArgumentTypeError(f"not a directory: {value}")
    return resolved


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="deadweight",
        description=(
            "Scan a directory for heavy development artifacts (venv, node_modules, "
            "caches, builds) and report Git status for each project."
        ),
        epilog=(
            "examples:\n"
            "  deadweight\n"
            "  deadweight ~/projects\n"
            "  deadweight ~/projects --min-size 100\n"
            "  deadweight ~/projects --json > report.json\n"
            "  deadweight ~/projects --clean"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "path",
        nargs="?",
        default=".",
        type=_existing_directory,
        help="directory to scan (default: current directory)",
    )
    parser.add_argument(
        "--min-size",
        metavar="MB",
        type=_non_negative_float,
        default=0.0,
        help="only report heavy directories of at least this size in MB (default: 0)",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="interactively delete found artifacts after confirmation",
    )
    parser.add_argument(
        "--json",
        dest="as_json",
        action="store_true",
        help="print the report as JSON",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.clean and args.as_json:
        parser.error("--clean cannot be combined with --json")
    console = Console()
    error_console = Console(stderr=True)
    root: Path = args.path
    result = scan(root, args.min_size, error_console)
    if args.as_json:
        payload = build_json_report(result, root, args.min_size)
        write_json(payload)
        return 0
    render_report(result, root, args.min_size, console)
    if args.clean:
        return clean_artifacts(result.projects, root, console)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
