# memonitor

A local macOS disk-space monitor with a Windows 98 interface. Runs independently of AI tools and browser tabs, using only the Python standard library. No external APIs or cloud hosting.

## Features

- Disk usage by category, with folder drill-down and descending size charts.
- Daily scans at **09:30 Europe/Moscow**, with missed scans resumed after wake.
- **Scan now** for manual updates; concurrent scans are blocked.
- **Changes** for growing and first-seen files or folders, with path search and filters.
- Warnings for partial scans, stale data and failures. Failed scans preserve the previous report.

## Requirements

macOS with APFS and **Python 3.11+**. Uses the built-in `diskutil` and `launchctl` commands. No packages to install.

## Run

```sh
python3 service.py
```

Open **http://127.0.0.1:8767/**. On first launch, the service collects a snapshot; until it finishes, the page displays scan status rather than sample figures.

## Start automatically

Run from a permanent checkout using a Python installation that will remain available:

```sh
python3 manage.py install
```

This installs the current user's `local.memonitor` LaunchAgent, without `sudo`. It starts at login and restarts the service if it exits. The browser can stay closed. Scanning pauses while the Mac is asleep, powered off or logged out.

The installer refuses to overwrite an existing LaunchAgent or use an occupied port. Stop an older instance before installing. Reinstall the LaunchAgent if you move the checkout or Python interpreter.

```sh
python3 manage.py stop
python3 manage.py start
python3 manage.py uninstall
```

Uninstalling removes autostart, **not scan data**. `stop` lasts until the next login or explicit `start`.

## Data and measurement limits

Runtime files live outside the repository, in `~/Library/Application Support/memonitor/`. Override this with `MEMONITOR_DATA_DIR` if needed. The port remains fixed at 8767.

The collector reads metadata, not file contents. It excludes other filesystems, cloud directories, symlinks and selected sensitive directories. `Containers` and `Group Containers` are excluded. Scans are bounded to 90 seconds and 700,000 entries per root, with a traversal depth of 25. Reports retain up to five levels of hierarchy and also track large files found deeper in the tree. There is no automatic deletion of user files or old reports.

Sizes estimate allocated blocks. APFS clones, snapshots, cross-scan hard links and changes during collection limit accuracy. **Unallocated** is a calculated remainder, not a list of removable files. Folder size does not guarantee an equivalent amount of reclaimable space.

Changes compare specific snapshots, with a 1 MB threshold. **First seen** does not establish creation time: an existing file may have crossed the tracking threshold. Folder growth requires complete scans of the corresponding root in both snapshots. Individual file observations can be compared even when the containing directory scan is partial. Parent and child rows are not added together. Tracking and display limits apply; uncertain comparisons are not reported as confirmed growth.

## Privacy and publishing

Reports contain private metadata, including file names, paths, sizes and observation times. **Never commit generated HTML, snapshots, logs, screenshots, databases, credentials, local settings or generated LaunchAgent files.** A private repository still requires this care.

`.gitignore` denies files by default and allows only reviewed source files. Release checks inspect the Git index and all reachable history for unexpected paths, binary files, symlinks, common credential patterns and personal absolute paths. Commit author and committer emails must use GitHub noreply addresses. Previously published source filenames remain recognized when checking historical commits.

Enable hooks in each new clone and use your public GitHub name and noreply email in the repository's local Git configuration:

```sh
git config --local core.hooksPath .githooks
python3 scripts/check_release.py
git diff --cached
```

Both pre-commit and pre-push hooks run the release check. It catches known patterns, not every possible sensitive value: review source changes manually as well. Do not bypass hooks or force-add runtime files. New source files require an explicit allowlist update.

The HTTP service binds only to loopback, checks Host and Origin before starting scans, and does not serve arbitrary local files. Do not expose it through a public proxy or tunnel. Local processes running under the same account are outside this isolation boundary.

## Development

```sh
python3 -m unittest discover -p 'test_*.py'
```

Tests use synthetic data and temporary files. They do not scan the computer or require real reports. Application strings and documentation are English; filenames are displayed as stored on disk. Changing the interface language does not change the scan timezone.
