"""The demo map read out of a package that is a zip, which is what the archive is."""

import os
import subprocess
import sys
import zipfile
from pathlib import Path

import spoider


def test_the_demo_map_loads_out_of_a_zip(tmp_path: Path):
    """`--demo` opens a map that ships inside the package. In the archive the package is a zip,
    and a zip member has no path a reader can open: it has to be read as a resource."""
    package = Path(spoider.__file__).resolve().parent
    archive = tmp_path / "app.zip"
    with zipfile.ZipFile(archive, "w") as zipped:
        for path in sorted(package.rglob("*")):
            if "__pycache__" in path.parts or path.is_dir():
                continue
            zipped.write(path, path.relative_to(package.parent).as_posix())

    code = (
        "import spoider;"
        "assert 'app.zip' in spoider.__file__, spoider.__file__;"
        "from spoider.model import MindMap;"
        "map = MindMap.demo();"
        "print(len(list(map.root.walk())))"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(archive)},
        capture_output=True,
        text=True,
    )

    assert done.returncode == 0, done.stderr
    assert int(done.stdout.strip()) > 10, "the manual came out of the archive whole"
