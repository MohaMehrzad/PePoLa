"""Set or remove the Windows file icon for .pep under the current user only."""

import argparse
from pathlib import Path
import sys

ICON = Path(__file__).resolve().with_name("pep.ico")
KEY = r"Software\Classes\.pep\DefaultIcon"


def current(registry):
    try:
        with registry.OpenKey(registry.HKEY_CURRENT_USER, KEY) as key:
            return registry.QueryValueEx(key, "")
    except FileNotFoundError:
        return None


def update(registry, operation, icon):
    desired = (f'"{icon}",0', registry.REG_SZ)
    existing = current(registry)
    if operation == "status":
        if existing == desired:
            return f"Registered {icon}" if icon.is_file() else f"Missing registered icon {icon}"
        return "Another icon is registered." if existing else "No per-user .pep icon."
    if existing is not None and existing != desired:
        raise ValueError("An existing .pep icon was preserved. Remove it at its original location first.")
    if operation == "install":
        if not icon.is_file():
            raise FileNotFoundError(icon)
        if existing is not None:
            return "Already registered."
        with registry.CreateKeyEx(registry.HKEY_CURRENT_USER, KEY, 0, registry.KEY_SET_VALUE) as key:
            registry.SetValueEx(key, "", 0, registry.REG_SZ, desired[0])
    elif operation == "remove":
        if existing is None:
            return "Already removed."
        with registry.OpenKey(registry.HKEY_CURRENT_USER, KEY, 0, registry.KEY_SET_VALUE) as key:
            registry.DeleteValue(key, "")
    else:
        raise ValueError(operation)
    if current(registry) != (desired if operation == "install" else None):
        raise OSError("The .pep icon did not match after the change.")
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["status", "install", "remove"])
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("This command requires Windows.")
    import ctypes
    import winreg

    try:
        result = update(winreg, args.operation, ICON)
        if result is None:
            notify = ctypes.windll.shell32.SHChangeNotify
            notify.argtypes = [ctypes.c_long, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
            notify.restype = None
            notify(0x08000000, 0, None, None)  # SHCNE_ASSOCCHANGED with SHCNF_IDLIST
            result = update(winreg, "status", ICON)
        print(result)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
