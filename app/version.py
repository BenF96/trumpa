"""
TRUMPA version - the single place it is set.

Format: MAJOR.DEPLOYS.DDMMYYYY
  MAJOR     1
  DEPLOYS   number of updates deployed since the first release, i.e. the
            commits on main after the initial commit, not counting the
            version bump itself: run  git rev-list --count HEAD  before
            committing the bump, and subtract 1
  DDMMYYYY  date of the deploy
"""
__version__ = '1.31.12122026'
