"""The readers, one module for each hiring system.

Each module has `read(slug)`, which returns the board's roles in the one shape that `common.role` makes. To add a
system, write one module like the others and add it to READERS below. Check the system's terms first: it must be
public, need no login and have no bot check.
"""
from . import ashby, common, greenhouse, lever, personio, recruitee, smartrecruiters  # noqa: F401

READERS = {"greenhouse": greenhouse.read, "lever": lever.read, "ashby": ashby.read, "smartrecruiters": smartrecruiters.read,
           "recruitee": recruitee.read, "personio": personio.read}
