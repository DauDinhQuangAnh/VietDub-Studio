"""Use SQLAlchemy's pure-Python wheel if Windows cannot load its native extensions."""

import os
import subprocess
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path


def main():
    check = [sys.executable, "-c", "import sqlalchemy"]
    result = subprocess.run(check, capture_output=True)
    if result.returncode == 0:
        return
    if not (
        os.name == "nt"
        and sys.prefix != sys.base_prefix
        and b"DLL load failed" in result.stderr
        and b"_cy" in result.stderr
    ):
        sys.stderr.buffer.write(result.stderr)
        raise SystemExit(result.returncode)
    package = "SQLAlchemy==" + version("SQLAlchemy")
    pip = [sys.executable, "-m", "pip", "--disable-pip-version-check"]
    print("Installing pure Python wheel for", package)
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run(
            [
                *pip,
                "download",
                "--only-binary=:all:",
                "--platform",
                "any",
                "--abi",
                "none",
                "--no-deps",
                "-d",
                folder,
                package,
            ],
            check=True,
        )
        (wheel,) = Path(folder).glob("*-none-any.whl")
        subprocess.run(
            [*pip, "install", "--no-index", "--no-deps", "--force-reinstall", str(wheel)],
            check=True,
        )
    subprocess.run(check, check=True)


if __name__ == "__main__":
    main()
