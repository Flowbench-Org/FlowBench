"""Release Qt property descriptors at interpreter shutdown."""
import atexit
from functools import cache
import sys


def _release_properties():
    # A PySide Property holds its accessors, whose globals lead back to the
    # owning class. CPython cannot finalize these cycles during module teardown.
    # Detach only descriptors declared by our GUI and its Fluent widgets.
    core = sys.modules.get("PySide6.QtCore")
    if core is None:
        return
    packages = ("qfluentwidgets.", "qframelesswindow.", "app.ui.", "flowbench_installer.")
    for name, module in sys.modules.copy().items():
        if module is None or not name.startswith(packages):
            continue
        for cls in tuple(vars(module).values()):
            if not isinstance(cls, type) or cls.__module__ != name or not issubclass(cls, core.QObject):
                continue
            for key, value in tuple(vars(cls).items()):
                if isinstance(value, core.Property):
                    delattr(cls, key)


@cache
def register_qt_cleanup():
    """Register before importing Qt so its own exit handlers run first."""
    atexit.register(_release_properties)
