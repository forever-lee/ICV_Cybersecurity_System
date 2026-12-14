"""Compatibility entry point for the cloud application."""

import importlib
import sys

_backend_app = importlib.import_module("backend.app")
if __name__ == "__main__":
    _backend_app.main()
else:
    sys.modules[__name__] = _backend_app
