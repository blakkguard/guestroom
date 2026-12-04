"""Load the Qt modules used by Guestroom."""

import importlib
import importlib.machinery
import importlib.util
from pathlib import Path
import sys
import sysconfig

import PyQt6


def load_module(name):
    qualified_name = f"PyQt6.{name}"
    if importlib.util.find_spec(qualified_name) is not None:
        return importlib.import_module(qualified_name)

    # Some Neon builds insert an extra -abi3 into the CPython extension suffix.
    suffix = sysconfig.get_config_var("EXT_SUFFIX") or ""
    prefix = f".{sys.implementation.cache_tag}-"
    if suffix.startswith(prefix):
        neon_suffix = suffix.replace(prefix, f"{prefix}abi3-", 1)
        for directory in PyQt6.__path__:
            path = Path(directory) / f"{name}{neon_suffix}"
            if path.is_file():
                loader = importlib.machinery.ExtensionFileLoader(qualified_name, str(path))
                spec = importlib.util.spec_from_file_location(qualified_name, path, loader=loader)
                module = importlib.util.module_from_spec(spec)
                loader.exec_module(module)
                sys.modules[qualified_name] = module
                setattr(PyQt6, name, module)
                return module
    return importlib.import_module(qualified_name)


QtCore = load_module("QtCore")
QtDBus = load_module("QtDBus")
QtGui = load_module("QtGui")
QtWidgets = load_module("QtWidgets")
