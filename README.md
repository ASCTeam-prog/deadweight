<p align="center">
  <a href="https://www.python.org/"><img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/License-MIT-2ea44f?style=flat-square"></a>
  <a href="#usage"><img alt="CLI" src="https://img.shields.io/badge/CLI-Rich-8A2BE2?style=flat-square&logo=gnubash&logoColor=white"></a>
  <a href="#safety"><img alt="Zero-Risk" src="https://img.shields.io/badge/Zero--Risk-read--only%20by%20default-0ea5e9?style=flat-square"></a>
</p>

# DeadWeight

**Find the dead weight in your projects before it eats your disk.**

DeadWeight is a small CLI for developers who collect virtual environments, `node_modules`, build folders, and caches across dozens of repositories. Point it at a directory, and it shows what is heavy, how stale each project looks, and how much space you can reclaim.

<p align="center">
  <img src="https://raw.githubusercontent.com/ASCTeam-prog/deadweight/main/assets/1.png" alt="DeadWeight terminal report showing heavy artifacts, Git status, and reclaimable space" width="100%">
</p>

## Features

- Scans a directory tree for heavy artifacts: `venv`, `.venv`, `node_modules`, `__pycache__`, `.pytest_cache`, `dist`, `build`, `.pio`.
- Detects custom virtual environments by their `pyvenv.cfg` marker, even when the folder is named `my_env` or `atlas vpn env`.
- Reports Git state for every project with reported artifacts: clean, dirty (with a change count), no repository, or Git error.
- Shows the date of the last commit so you can spot abandoned projects.
- Rich, colorized report with per-project and total reclaimable space.
- Progress bar while scanning, written to `stderr` so machine-readable output stays clean.
- `--min-size` filter to ignore the small stuff.
- `--older-than DAYS` filter to focus on abandoned projects with stale Git history.
- `--json` output for dashboards, scripts, and cron jobs.
- `--clean` is opt-in and always asks for explicit confirmation first.
- `--clean --select` shows a numbered list and deletes only the artifacts you choose.
- Read-only by default. Symlinks and Windows junctions are never followed.

## Requirements

- Python 3.11 or newer
- Git (optional, but required for repository status)
- [rich](https://github.com/Textualize/rich) (installed automatically)

## Installation

From PyPI:

```bash
pipx install deadweight-cli
```

The package is named `deadweight-cli` and installs the `deadweight` command.

From a source checkout:

```bash
git clone https://github.com/ASCTeam-prog/deadweight.git
cd deadweight
pipx install .
```

Or install it into the current environment in editable mode:

```bash
pip install -e .
```

The package exposes a single `deadweight` command:

```bash
deadweight --help
```

## Binary Downloads

Prebuilt one-file binaries for every supported platform are attached to each [GitHub Release](https://github.com/ASCTeam-prog/deadweight/releases/latest):

| Platform | Download |
| --- | --- |
| Windows x64 | [`deadweight-windows-x64.exe`](https://github.com/ASCTeam-prog/deadweight/releases/latest/download/deadweight-windows-x64.exe) |
| Linux x64 | [`deadweight-linux-x64`](https://github.com/ASCTeam-prog/deadweight/releases/latest/download/deadweight-linux-x64) |
| macOS arm64 | [`deadweight-macos-arm64`](https://github.com/ASCTeam-prog/deadweight/releases/latest/download/deadweight-macos-arm64) |

On Linux and macOS, make the downloaded file executable with `chmod +x <file>` before running it. If macOS Gatekeeper blocks the unsigned binary, remove the quarantine flag with `xattr -d com.apple.quarantine <file>`.

## Usage

```text
deadweight [PATH] [--min-size MB] [--older-than DAYS] [--clean] [--select] [--json]
```

| Option | Description |
| --- | --- |
| `PATH` | Directory to scan. Defaults to the current directory. |
| `--min-size MB` | Only report heavy directories of at least this size (in MB). |
| `--older-than DAYS` | Only report projects whose last commit is older than this many days. |
| `--clean` | After the report, delete the found artifacts after confirmation. |
| `--select` | With `--clean`, show a numbered list and delete only the selected artifacts. |
| `--json` | Print the report as JSON instead of a table. |
| `--version` | Print the version and exit. |

### Scan the current directory

```bash
deadweight
```

### Scan a projects folder

```bash
deadweight ~/projects
```

### Only look at artifacts larger than 100 MB

```bash
deadweight ~/projects --min-size 100
```

### Only look at abandoned projects

```bash
deadweight ~/projects --older-than 180
```

This includes only projects whose last commit is older than 180 days. Projects without a Git repository, without commits, or with Git errors are excluded while the filter is active. The default value is `0`, which disables the filter. It also applies to `--json`, `--clean`, and `--select`.

### Export a machine-readable report

```bash
deadweight ~/projects --json > report.json
```

### Clean up interactively

```bash
deadweight ~/projects --clean
```

`--clean` prints the report first, then asks once to confirm deletion of everything that was found:

```text
Delete 14 directories and free 6.4 GB? [y/n] (n):
```

Nothing is deleted unless you answer `y`. Every target is re-checked before removal: it must still be a known artifact directory or a valid virtual environment, and it must live inside the scanned root.

### Choose exactly what to clean

```bash
deadweight ~/projects --clean --select
```

`--select` adds a numbered list of every artifact with its project and size. Enter one or more numbers separated by commas, a range such as `3-5`, a combination such as `1, 3-5`, or `all`. An empty answer cancels the cleanup.

<p align="center">
  <img src="https://raw.githubusercontent.com/ASCTeam-prog/deadweight/main/assets/2.png" alt="DeadWeight --clean --select showing a numbered artifact list and the selection prompt" width="100%">
</p>

The final confirmation is still required, and only the selected directories are removed.

## Sample output

```text
DeadWeight v1.0.2
4 targets scanned in /home/dev/projects

┌───────────────┬───────────┬─────────────┬─────────────────────────────────────────────┬──────────┐
│ Project       │ Git       │ Last commit │ Heavy artifacts                             │     Size │
├───────────────┼───────────┼─────────────┼─────────────────────────────────────────────┼──────────┤
│ data-pipeline │ no git    │ —           │ .venv 3.1 GB                                │   3.3 GB │
│               │           │             │ build 220.8 MB                              │          │
│ legacy-api    │ dirty (3) │ 2024-11-02  │ .venv 1.2 GB                                │   1.2 GB │
│               │           │             │ __pycache__ 12.4 MB                         │          │
│ web-dashboard │ clean     │ 2026-05-18  │ node_modules 840.1 MB                       │ 885.8 MB │
│               │           │             │ dist 45.7 MB                                │          │
├───────────────┼───────────┼─────────────┼─────────────────────────────────────────────┼──────────┤
│ TOTAL         │           │             │ 6 dirs · 3 projects                         │   5.4 GB │
└───────────────┴───────────┴─────────────┴─────────────────────────────────────────────┴──────────┘

Total junk: 5.4 GB
Can free: 5.39 GB
```

## How projects are detected

- If the scanned directory is a Git repository, it is treated as **one project**. Artifacts are searched recursively, but `.git`, symlinks, and junctions are skipped.
- Otherwise, every first-level subdirectory is treated as a separate project.
- Any directory containing a `pyvenv.cfg` file is treated as a virtual environment, even if its name is not `venv` or `.venv` (for example, `my_env` or `atlas vpn env`).
- Artifacts found directly in the scanned root, including custom environments, are reported under the root folder's own name instead of being treated as projects.
- Found artifact directories are never traversed further, so nested caches are counted once and their parent's size wins.
- Projects with no artifacts above the size threshold are omitted from the report.

## JSON output

```json
{
  "tool": "deadweight",
  "version": "1.0.2",
  "scanned_path": "/home/dev/projects",
  "scanned_projects": 4,
  "generated_at": "2026-12-05T12:00:00+00:00",
  "min_size_mb": 0.0,
  "older_than_days": 0,
  "projects": [
    {
      "name": "legacy-api",
      "path": "/home/dev/projects/legacy-api",
      "git": {
        "status": "dirty",
        "changed_files": 3,
        "last_commit": "2024-11-02T09:14:00+00:00",
        "error": null
      },
      "heavy_dirs": [
        {
          "path": "/home/dev/projects/legacy-api/.venv",
          "name": ".venv",
          "size_bytes": 1288490188,
          "size": "1.2 GB"
        }
      ],
      "total_size_bytes": 1288490188,
      "total_size": "1.2 GB"
    }
  ],
  "totals": {
    "projects": 1,
    "heavy_dirs": 1,
    "total_size_bytes": 1288490188,
    "total_size": "1.2 GB",
    "reclaimable_gb": 1.2
  }
}
```

The `totals.reclaimable_gb` field makes it easy to feed the result into dashboards or alerting.

## Safety

- DeadWeight is **read-only by default**.
- Deletion requires both `--clean` and a `y` answer to the confirmation prompt.
- `--select` is only accepted together with `--clean`, and the final confirmation is still mandatory.
- `--clean` and `--json` cannot be combined, so a prompt can never corrupt JSON output.
- Only known artifact directory names or directories containing a valid `pyvenv.cfg` marker are eligible for deletion.
- Symlinks, junctions, unreadable directories, and locked files do not crash the scan; they are skipped or reported.
- The last line of defense: every deletion target is verified to be inside the scanned root.

## Development

```bash
git clone https://github.com/ASCTeam-prog/deadweight.git
cd deadweight
pip install -e .
python deadweight.py --help
python deadweight.py . --min-size 10
python -m unittest discover -s tests -v
```

The test suite creates disposable projects in a temporary directory, including custom-named virtual environments, and exercises selective cleanup. Run a manual scan against a scratch directory before trying `--clean` on real projects.

## License

MIT
