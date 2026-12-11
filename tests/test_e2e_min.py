import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "e2e_min.py"

EXPECTED = [
    "1 [1, 1, 2, 3, 0, 0] [1, 1, 2, 3, 0, 0] True",
    "2 [0, 1, 1, 1, 0, 0] [0, 1, 1, 1, 0, 0] True",
    "3 False True",
    "4 48 6",
    "5 41 10 3",
    "6 (54, 54, 0)",
    "7 0",
    "8 35 (54, 48, 6)",
    "9 (54, 47, 7) 7",
]


def test_e2e_min_script_is_runnable_and_prints_expected_numbers():
    proc = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert proc.returncode == 0, proc.stderr
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    assert lines == EXPECTED
