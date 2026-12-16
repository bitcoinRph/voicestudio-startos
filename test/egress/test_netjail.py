"""Exercise the real Linux namespace/capability gate before package packing."""

import json
from pathlib import Path
import subprocess
import sys
import unittest

JAIL = Path(__file__).resolve().parents[2] / "assets" / "egress" / "netjail.py"
CAP_WRAPPER = Path(__file__).with_name("inh_wrapper.py")
DROP_CAPS = (12, 13, 18, 19, 21, 27)
CHILD = (
    "import json; from pathlib import Path; "
    "fields={}; "
    "[fields.__setitem__(k.strip(), v.strip()) for k,v in "
    "(line.split(':',1) for line in Path('/proc/self/status').read_text().splitlines() "
    "if line.startswith(('CapInh:', 'CapPrm:', 'CapEff:', 'CapBnd:', 'CapAmb:', 'NoNewPrivs:')))] ; "
    "print(json.dumps(fields))"
)


class NativeJailCheck(unittest.TestCase):
    def test_child_has_no_escape_caps_in_any_set(self):
        self.assertTrue(JAIL.is_file())
        for mode in ("default", "inheritable", "ambient"):
            with self.subTest(mode=mode):
                command = ["unshare", "-Urn", "/usr/bin/python3", "-I"]
                if mode != "default":
                    command.extend([str(CAP_WRAPPER), mode, "/usr/bin/python3", "-I"])
                command.extend([
                    str(JAIL), "--listen", "127.0.0.1:0", "--app-port", "3900",
                    "--proxy-socket", "/nonexistent-qa-only", "--",
                    sys.executable, "-u", "-I", "-c", CHILD,
                ])
                done = subprocess.run(command, text=True, capture_output=True, timeout=20, check=False)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("jail ready:", done.stderr)
                fields = json.loads(done.stdout.strip())
                self.assertEqual(fields["NoNewPrivs"], "1")
                mask = sum(1 << cap for cap in DROP_CAPS)
                for name in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb"):
                    self.assertEqual(int(fields[name], 16) & mask, 0, name)


if __name__ == "__main__":
    unittest.main()
