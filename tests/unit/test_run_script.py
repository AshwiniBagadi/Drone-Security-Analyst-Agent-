"""The local start script: it must not start a second server on a port already in use."""

import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "run_dashboard.ps1"


@pytest.mark.skipif(
    sys.platform != "win32" or not shutil.which("powershell")
    or not (SCRIPT.parent / ".venv" / "Scripts" / "python.exe").exists(),
    reason="needs Windows PowerShell and the project virtual environment",
)  # fmt: skip
def test_a_busy_port_is_refused_without_starting_a_server():
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        done = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT),
             "-Port", str(port)],
            capture_output=True,
            text=True,
            timeout=60,
        )  # fmt: skip
    assert done.returncode == 1
    assert f"Port {port} is already in use" in done.stdout


def test_the_script_uses_the_project_interpreter_not_a_bare_streamlit():
    lines = [line for line in SCRIPT.read_text(encoding="ascii").splitlines() if line[:1] != "#"]
    assert any("& $python -m streamlit run dashboard/app.py" in line for line in lines)
    assert not any(line.lstrip().startswith("streamlit ") for line in lines)
