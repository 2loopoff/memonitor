"""Machine-local locations. No personal paths belong in source control."""
import os
from pathlib import Path
from zoneinfo import ZoneInfo

HOME = Path.home()
TZ = ZoneInfo('Europe/Moscow')
DATA_DIR = Path(os.environ.get('MEMONITOR_DATA_DIR', HOME / 'Library' / 'Application Support' / 'memonitor')).expanduser().resolve()

def ensure_runtime():
    os.umask(0o077)
    DATA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    (DATA_DIR / 'reports').mkdir(exist_ok=True, mode=0o700)
