"""Double-click start without a console window."""
import os
import sys

root = os.path.dirname(os.path.abspath(__file__))
os.chdir(root)
sys.path.insert(0, root)
if sys.stdout is None:                                   # pythonw has no console; libraries still print
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")

from stemrack.app import main  # noqa: E402

sys.exit(main())
