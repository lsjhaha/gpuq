"""Build the Windows x64 installer after building gpuq-web/web/dist."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
WEB = HERE.parent / "gpuq-web"
PYTHON = "python-3.11.9-embed-amd64.zip"
SHA256 = "009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b"


def prepare_runtime(cache, dest):
    archive = cache / PYTHON
    if not archive.exists():
        urllib.request.urlretrieve("https://www.python.org/ftp/python/3.11.9/" + PYTHON, archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
        raise SystemExit("Embedded Python checksum mismatch")
    with zipfile.ZipFile(archive) as z:
        z.extractall(dest)
    packages = dest / "packages"
    subprocess.run([sys.executable, "-m", "pip", "install", "--platform", "win_amd64",
                    "--python-version", "3.11", "--implementation", "cp", "--abi", "cp311",
                    "--target", str(packages), "--no-compile", "--only-binary=:all:",
                    "--no-deps", "--require-hashes", "-r", str(HERE / "windows.lock")], check=True)
    # pip's console scripts belong to the build machine. The distribution
    # exposes only gpuq.cmd and the embedded runtime.
    for folder in ("Scripts", "bin"):
        if (packages / folder).is_dir():
            shutil.rmtree(packages / folder)
    (dest / "python311._pth").write_text(
        "python311.zip\n.\npackages\n../backend\n../scripts\n..\n", encoding="ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=HERE / "build")
    parser.add_argument("--makensis", default="makensis")
    args = parser.parse_args()
    out = args.output.resolve()
    bundle = out / "bundle"
    if not (WEB / "web/dist/index.html").is_file():
        raise SystemExit("Build the web interface first")
    out.mkdir(parents=True, exist_ok=True)
    bundle.mkdir(exist_ok=False)
    prepare_runtime(out, bundle / "runtime")
    # Package only the code, CLI, compiled web assets and published examples.
    # A local checkout may also contain state, private hosts and test outputs.
    files = [
        "scripts/gpuq-web", "scripts/gpuq_cli.py", "docs/examples/transfer.json",
        "skills/gpuq-experiments/SKILL.md", "skills/gpuq-experiments/AUTOPILOT.md",
        "web/dist/index.html",
    ]
    for pattern in ("backend/*.py", "backend/api/*.py", "web/dist/assets/*.css", "web/dist/assets/*.js"):
        files.extend(path.relative_to(WEB) for path in WEB.glob(pattern))
    for name in files:
        path = WEB / name
        if path.resolve() != path:
            raise SystemExit(f"Symlink not allowed in the desktop payload: {name}")
        target = bundle / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    for source in ("launcher.py", "gpuq.cmd", "THIRD_PARTY_NOTICES.txt"):
        shutil.copyfile(HERE / source, bundle / source)
    shutil.copyfile(WEB / "LICENSE", bundle / "LICENSE.txt")
    flag = "/D" if os.name == "nt" else "-D"
    subprocess.run([args.makensis, flag + "BUILD=" + str(out), str(HERE / "setup.nsi")], check=True)


if __name__ == "__main__":
    main()
