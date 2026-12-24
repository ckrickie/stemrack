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
    if not fixed:
        what = f"{text.strip().splitlines()[-1]}\n\nRun the install command from github.com/ckrickie/stemrack once more. It repairs the program and keeps your songs."
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, f"Stemrack could not start.\n\n{what}", "Stemrack", 0x10)
        else:
            import shutil
            import subprocess

            print(text, file=sys.stderr)
            if sys.platform == "darwin":                 # the text goes in as an argument, so nothing in it can be a command
                command = ["osascript", "-e", "on run a", "-e", "display alert \"Stemrack could not start\" message (item 1 of a) as critical", "-e", "end run", what]
            else:
                command = ["zenity", "--error", "--no-markup", "--width=460", "--title=Stemrack", f"--text=Stemrack could not start.\n\n{what}"]
            if shutil.which(command[0]):
                subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return 1


try:
    from stemrack.app import main

    code = main()
except Exception:
    code = crashed()
sys.exit(code)
