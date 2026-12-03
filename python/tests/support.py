"""Shared test setup: a fake pyotherside, a throwaway data directory, and
cheap scrypt parameters so the tests run in seconds."""
import atexit
import os
import shutil
import sys
import tempfile
import types
import unittest

import vault as V

FAST_SCRYPT_N = 2 ** 14          # the smallest N that derive_key() accepts

# A data directory that is never the user's real one: importing backend
# builds a Backend for data_dir(), and a DEMO file there would make it write.
_DATA_HOME = tempfile.mkdtemp(prefix="cardwallet-test-home-")
atexit.register(shutil.rmtree, _DATA_HOME, True)
os.environ["XDG_DATA_HOME"] = _DATA_HOME
os.environ.pop("CARDWALLET_DEMO", None)

if "pyotherside" not in sys.modules:
    _fake = types.ModuleType("pyotherside")
    _fake.sent = []
    _fake.send = lambda *args: _fake.sent.append(args)
    sys.modules["pyotherside"] = _fake


def import_backend():
    import backend
    return backend


class TempDirTest(unittest.TestCase):
    """Gives each test a fresh directory and fast scrypt."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="cardwallet-test-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self._saved_n = V.SCRYPT_N
        V.SCRYPT_N = FAST_SCRYPT_N
        self.addCleanup(setattr, V, "SCRYPT_N", self._saved_n)

    def path(self, *parts):
        return os.path.join(self.dir, *parts)


class FakeClock:
    def __init__(self, now=1000000.0):
        self.now = now

    def __call__(self):
        return self.now
