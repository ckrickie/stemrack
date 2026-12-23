"""Double-click start without a console window."""
import os
import sys

root = os.path.dirname(os.path.abspath(__file__))
os.chdir(root)
sys.path.insert(0, root)
if sys.stdout is None:                                   # pythonw has no console; libraries still print
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")


def crashed():
    """Write down why. A newer version may have it fixed, so look for one before giving up."""
    import traceback

    text = traceback.format_exc()
    fixed = False
    try:
        from stemrack.paths import data_dir

        with open(data_dir() / "stemrack.log", "a", encoding="utf-8") as f:
            f.write(text)
        from stemrack import updates

        fixed = "--after-update" not in sys.argv and updates.rescue()
    except Exception:
        pass
    if not fixed and sys.platform == "win32":
        import ctypes

        why = text.strip().splitlines()[-1]
        ctypes.windll.user32.MessageBoxW(None, f"Stemrack could not start.\n\n{why}\n\nRun the install command from github.com/ckrickie/stemrack once more. "
                                               "It repairs the program and keeps your songs.", "Stemrack", 0x10)
    return 1


try:
    from stemrack.app import main

    code = main()
except Exception:
    code = crashed()
sys.exit(code)
