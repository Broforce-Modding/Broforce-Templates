"""A stand-in Aseprite for the staging tests."""
import json
import os
import sys

STUB_ASEPRITE = '''#!{python}
import json, sys
log = sys.argv[0] + ".calls"
with open(log, "a", encoding="utf-8") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
params = dict(a.split("=", 1) for a in sys.argv[1:] if "=" in a and not a.startswith("-"))
if {code}:
    sys.stderr.write("stub aseprite: failed\\n")
    sys.exit({code})
open(params["out"], "wb").write(b"stub source")
'''


def aseprite_stub(directory, code=0):
    """An executable stand-in for Aseprite that appends each argv to <stub>.calls and writes the `out`
    script-param's file, or exits `code` without writing it. Returns (stub path, calls path)."""
    path = directory / "aseprite"
    path.write_text(STUB_ASEPRITE.format(python=sys.executable, code=code), encoding="utf-8")
    os.chmod(path, 0o755)
    return path, directory / "aseprite.calls"


def stub_calls(calls_path):
    if not calls_path.exists():
        return []
    return [json.loads(line) for line in calls_path.read_text(encoding="utf-8").splitlines()]
