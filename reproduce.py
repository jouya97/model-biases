"""Rebuild and verify the public study from saved responses, without using OpenRouter."""

import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    if not __debug__:
        sys.exit("Run without Python optimization so all analysis checks are active.")
    node = shutil.which("node")
    if (
        not node
        or int(subprocess.check_output([node, "-p", "process.versions.node.split('.')[0]"])) < 20
    ):
        sys.exit("Install Node.js 20 or newer for figure generation. No npm packages are needed.")
    for module in ("analysis.report", "analysis.qualified", "analysis.figures"):
        print(f"Running {module}", flush=True)
        subprocess.run([sys.executable, "-m", module], cwd=ROOT, check=True)
    expected = (ROOT / "analysis/expected.sha256").read_text().splitlines()
    changed = []
    for entry in expected:
        checksum, name = entry.split("  ", 1)
        path = ROOT / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
            changed.append(name)
    if changed:
        sys.exit(
            "Unexpected output. Check the input data, environment and code.\n" + "\n".join(changed)
        )
    print(
        f"Verified {len(expected)} files. Open figures/questions.html to explore all 61 questions."
    )


if __name__ == "__main__":
    main()
