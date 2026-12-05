# DeadWeight

**Find the dead weight in your projects before it eats your disk.**

DeadWeight is a small CLI for developers who collect virtual environments, `node_modules`, build folders, and caches across dozens of repositories. Point it at a directory, and it shows what is heavy, how stale each project looks, and how much space you can reclaim.

```
   _                     _
  | |                   | |
  | |     ___  __ _  __| |__      __ _  __ _  __ _| |_
  | |    / _ \/ _` |/ _` |\ \ /\ / / _` |/ _` |/ _` | __|
  | |___|  __/ (_| | (_| | \ V  V / (_| | (_| | (_| | |_
  \_____/\___|\__,_|\__,_|  \_/\_/ \__,_|\__, |\__,_|\__|
                                          __/ |
                                         |___/
```

## Features

- Scans a directory tree for heavy artifacts: `venv`, `.venv`, `node_modules`, `__pycache__`, `.pytest_cache`, `dist`, `build`, `.pio`.
- Reports Git state for every project with reported artifacts: clean, dirty (with a change count), no repository, or Git error.
- Shows the date of the last commit so you can spot abandoned projects.
- Rich, colorized report with per-project and total reclaimable space.
- Progress bar while scanning, written to `stderr` so machine-readable output stays clean.
- `--min-size` filter to ignore the small stuff.
- `--json` output for dashboards, scripts, and cron jobs.
- `--clean` is opt-in and always asks for explicit confirmation first.
- Read-only by default. Symlinks and Windows junctions are never followed.

## Requirements

- Python 3.11 or newer
- Git (optional, but required for repository status)
- [rich](https://github.com/Textualize/rich) (installed automatically)

## Installation

From a source checkout:

```bash
git clone <your-repository-url>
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

## Usage

```text
deadweight [PATH] [--min-size MB] [--clean] [--json]
```

| Option | Description |
| --- | --- |
| `PATH` | Directory to scan. Defaults to the current directory. |
| `--min-size MB` | Only report heavy directories of at least this size (in MB). |
| `--clean` | After the report, delete the found artifacts after confirmation. |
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

Nothing is deleted unless you answer `y`. Every target is re-checked before removal: it must still be one of the known artifact directory names and must live inside the scanned root.

## Sample output

```text
DeadWeight v0.1.0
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
- Heavy directories found directly in the scanned root are reported under the root folder's own name.
- Found artifact directories are never traversed further, so nested caches are counted once and their parent's size wins.
- Projects with no artifacts above the size threshold are omitted from the report.

## JSON output

```json
{
  "tool": "deadweight",
  "version": "0.1.0",
  "scanned_path": "/home/dev/projects",
  "scanned_projects": 4,
  "generated_at": "2026-12-05T12:00:00+00:00",
  "min_size_mb": 0.0,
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
- `--clean` and `--json` cannot be combined, so a prompt can never corrupt JSON output.
- Only the known artifact directory names are eligible for deletion.
- Symlinks, junctions, unreadable directories, and locked files do not crash the scan; they are skipped or reported.
- The last line of defense: every deletion target is verified to be inside the scanned root.

## Development

```bash
git clone <your-repository-url>
cd deadweight
pip install -e .
python deadweight.py --help
python deadweight.py . --min-size 10
```

Run a scan against a scratch directory before trying `--clean` on real projects.

## License

MIT
