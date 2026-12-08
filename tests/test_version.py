import re
import unittest
from pathlib import Path

SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(-[0-9A-Za-z.-]+)?(\+[0-9A-Za-z.-]+)?$")


class VersionTests(unittest.TestCase):
    def test_version_is_semver(self):
        # Orca Cloud refuses any other format (HTTP 400, "Version must use SemVer 2.0.0 format")
        text = (Path(__file__).resolve().parents[1] / "src" / "filaforge" / "plugin.py").read_text(encoding="utf-8")
        version = re.search(r'^VERSION = "([^"]+)"', text, re.M).group(1)
        self.assertRegex(version, SEMVER)


if __name__ == "__main__":
    unittest.main()
