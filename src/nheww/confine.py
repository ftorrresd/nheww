"""How little a process may take that nheww starts for work it does not trust: a file somebody sent
(apart.py), a query the model wrote (model_query.py); and for a file to download, which is
only heavy (download_file.py). Such a process starts with this."""

from __future__ import annotations

import contextlib
import os
import resource


def confine(memory: int, seconds: int) -> None:
    """At most so much memory (bytes, of addresses) and so much time of the processor; no file is
    written; and when the memory of the server ends, this process is the first to go."""
    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    with contextlib.suppress(OSError):  # not Linux
        fd = os.open("/proc/self/oom_score_adj", os.O_WRONLY)
        os.write(fd, b"1000")
        os.close(fd)
