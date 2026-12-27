# memonitor

A local macOS disk-space monitor with a Windows 98 interface. See what uses space, open folders, and track growing or first-seen files. No cloud, AI, Node.js, Docker or Python packages required.

## Install and run

You need **macOS with APFS**, **Git**, and **Python 3.11+**.

**1. Check Python**

```sh
python3 --version
```

If it is missing or older than 3.11, install a current Python 3 release before continuing.

**2. Download the app**

```sh
git clone https://github.com/2loopoff/memonitor.git
cd memonitor
```

Keep this folder in a permanent location. The background service runs from here.

**3. Enable the background service**

```sh
python3 manage.py install
```

**4. Open http://127.0.0.1:8767/ in your browser.**

The first scan starts automatically and may take a few minutes. After that, data updates every day at **09:30 in your Mac’s current time zone**. The dashboard displays snapshots in local time. Use **Scan now** for an immediate update.

You can close Terminal and the browser. The service starts at macOS login and resumes missed scans after wake. It cannot scan while the Mac is asleep, powered off or logged out. No `sudo` is needed.

## Update

Run inside the same `memonitor` folder:

```sh
python3 manage.py stop
git pull --ff-only
python3 manage.py start
```

Select **Scan now** to regenerate the dashboard with the updated interface.

## Stop or uninstall

```sh
python3 manage.py stop        # stop until the next login or explicit start
python3 manage.py start       # start again
python3 manage.py uninstall   # remove autostart; keep saved data
```

For a temporary foreground run **instead of autostart**, use `python3 service.py` and stop it with `Ctrl+C`.

## If something fails

- **Port 8767 is in use:** stop the other monitor instance before installing or starting this one.
- **Already installed:** use `python3 manage.py start`. To change the checkout or Python location, uninstall and install again.
- **The page does not open:** check the service error log below. If the service is stopped, run `python3 manage.py start`.
- **Partial scan:** open the warning to see inaccessible or time-limited folders. Do not interpret missing coverage as zero disk usage.

## Data and privacy

Saved reports and logs are outside the repository:

```text
~/Library/Application Support/memonitor/
├── latest.json
├── index.html
├── snapshots/
├── reports/
├── service-state.json
└── service-error.log
```

Override this location with `MEMONITOR_DATA_DIR` before installation if needed. Reports contain private file names and paths: **do not commit or share them, generated HTML, screenshots, logs, credentials or generated LaunchAgent files**. Old reports are not automatically deleted.

The app reads metadata, not file contents, and never deletes user files. Cloud folders, other filesystems, symlinks and selected sensitive areas are excluded; `Containers` and `Group Containers` are not scanned. Folder detail expands beyond five levels, up to a safety limit of 64, only when a folder exceeds **100 MB** (100,000,000 allocated bytes). Smaller folders remain single rows, including folders of exactly 100 MB. Measuring a folder total still requires visiting descendant metadata; their detailed hierarchy is discarded below the threshold. File change tracking remains enabled. Scans remain bounded to 90 seconds and 700,000 entries per root; incomplete results are marked as partial. Sizes estimate allocated blocks and can be affected by shared APFS blocks and scan timing. **Unallocated** is an unexplained remainder, not removable files. **Changes** compares snapshots from 1 MB upward; **First seen** is an observation, not proof of creation. Incomplete folder scans are not treated as confirmed growth. Parent and child rows are not added together.

The server listens only on this Mac. Do not expose it through a public tunnel or proxy. Open **Settings** in the title bar and choose **English** or **Russian** under **Language**. The dashboard starts in English and remembers your choice in this browser. File names and paths stay unchanged.

## Development

Only four files run the app: `service.py` (server and schedule), `storage_app.py` (scan and comparison), `template.html` (interface), and `manage.py` (autostart). The remaining files are this README, the license, one test suite, and Git privacy safeguards.

```sh
python3 -m unittest discover -p 'test_*.py'
git config --local core.hooksPath .githooks
python3 scripts/check_release.py
```

Enable hooks in each clone and use a GitHub noreply commit email. The allowlist and hooks check staged files and Git history for accidental runtime data and common secret patterns. They are not a guarantee: review diffs before pushing. Tests use synthetic data and do not scan your computer.

## License

[MIT](LICENSE)
