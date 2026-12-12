"""
TRUMPA version - the single place it is set.

Format: MAJOR.DEPLOYS.COMMIT
  MAJOR     1
  DEPLOYS   number of updates deployed since the first release, i.e. the
            commits on main after the initial commit, not counting the
            version bump itself: run  git rev-list --count HEAD  before
            committing the bump, and subtract 1
  COMMIT    short GitHub commit ID of the code that is running, read from
            git when the app starts (a commit cannot contain its own ID)

Example: 1.33.37adf91
"""
import os
import subprocess

BASE_VERSION = '1.53'   # MAJOR.DEPLOYS - bump DEPLOYS with every release

_REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _running_commit():
    try:
        res = subprocess.run(['git', 'rev-parse', '--short=7', 'HEAD'], cwd=_REPO_DIR,
                             capture_output=True, text=True, timeout=3)
        commit = res.stdout.strip()
        if res.returncode == 0 and commit:
            return commit
    except (OSError, subprocess.SubprocessError):
        pass
    return 'unknown'


COMMIT = _running_commit()
__version__ = f'{BASE_VERSION}.{COMMIT}'
