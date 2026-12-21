"""The canaries only make sense inside the ``doctools-test`` container, which sets
``DOCTOOLS_CANARIES=1``. Everywhere else (Windows dev, the backend-test image) they are not
collected at all. Inside the container they are never skipped: a canary that cannot run fails."""

import os

collect_ignore_glob = [] if os.environ.get("DOCTOOLS_CANARIES") == "1" else ["test_*.py"]
