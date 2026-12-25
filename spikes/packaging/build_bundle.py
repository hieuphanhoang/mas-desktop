"""Phase 0 spike: build a movable MAS engine folder (Python + MAS wheel + uv).

    uv run --no-project build_bundle.py --mas <mas git repository> --python <standalone CPython folder>
        --uv <uv.exe> --out <bundle folder> --work <scratch folder> [--ref HEAD] [--slim] [--online]

The MAS repository is only read (`git archive`); the web UI and the wheel are built in a copy inside --work.
Layout of the result:

    <out>/python/python.exe            standalone CPython
    <out>/python/Lib/site-packages/    the MAS wheel and its locked dependencies
    <out>/python/Scripts/mas.exe       launcher that finds python.exe relative to itself
    <out>/python/Scripts/uv.exe        needed at run time by thread replies
    <out>/bundle.json                  versions and sizes

Standard library only.
"""
import argparse
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tarfile
import time
import zipfile

MARKER = ".mas-packaging-spike"
# Not needed to run the engine. Tcl/Tk, the test suite and IDLE are the large parts.
SLIM_ROOT = ("tcl", "include", "libs", "BUILD")
SLIM_LIB = ("test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "pydoc_data", "turtle.py")
SLIM_DLLS = ("_tkinter.pyd", "tcl86t.dll", "tk86t.dll", "zlib1.dll", "_testcapi.pyd", "_testinternalcapi.pyd",
             "_testbuffer.pyd", "_testimportmultiple.pyd", "_testmultiphase.pyd", "_testconsole.pyd",
             "_testclinic.pyd", "_testsinglephase.pyd", "_ctypes_test.pyd")


def run(args, **options):
    print("  $", subprocess.list2cmdline([str(a) for a in args]), flush=True)
    return subprocess.run([str(a) for a in args], check=True, **options)


def fresh(folder):
    """Empty a folder, but only one that this script made."""
    if folder.exists():
        if any(folder.iterdir()) and not (folder / MARKER).is_file():
            raise SystemExit(f"{folder} exists and was not made by this script; nothing was deleted.")
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    (folder / MARKER).touch()


def size(path):
    return path.stat().st_size if path.is_file() else sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def mib(value):
    return round(value / 1048576, 1)


def export_tree(repository, ref, target):
    commit = subprocess.run(["git", "-C", str(repository), "rev-parse", ref], check=True, capture_output=True,
                            text=True).stdout.strip()
    archive = subprocess.run(["git", "-C", str(repository), "archive", commit], check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(target, filter="data")
    return commit


def relative_launcher(python_root, target, module, function):
    """A `mas.exe` without an absolute path: distlib's launcher (shipped inside pip) resolves
    "<launcher_dir>" against its own folder, so the bundle can be moved."""
    template = (python_root / "Lib/site-packages/pip/_vendor/distlib/t64.exe").read_bytes()
    code = f"import sys\nfrom {module} import {function}\nsys.exit({function}())\n"
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr(zipfile.ZipInfo("__main__.py", (2026, 1, 1, 0, 0, 0)), code)
    # -I ignores PYTHONUTF8, which the engine sets for its agents, so UTF-8 is asked for here.
    target.write_bytes(template + b'#!"<launcher_dir>\\..\\python.exe" -I -X utf8\n' + archive.getvalue())


def imported_dlls(path):
    """Names in the import table of one PE file (delay-loaded DLLs are not listed)."""
    data = path.read_bytes()
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        return []
    count, optional = struct.unpack_from("<H", data, pe + 6)[0], struct.unpack_from("<H", data, pe + 20)[0]
    head = pe + 24
    directory = head + (112 if struct.unpack_from("<H", data, head)[0] == 0x20B else 96) + 8
    rva = struct.unpack_from("<I", data, directory)[0]
    sections = [struct.unpack_from("<IIII", data, head + optional + 40 * i + 8) for i in range(count)]

    def offset(address):
        for virtual_size, virtual, raw_size, raw in sections:
            if virtual <= address < virtual + max(virtual_size, raw_size):
                return raw + address - virtual
        return None

    names, at = [], offset(rva) if rva else None
    while at is not None:
        name = struct.unpack_from("<I", data, at + 12)[0]
        if not name:
            break
        start = offset(name)
        names.append(data[start:data.index(b"\0", start)].decode("ascii"))
        at += 20
    return names


def outside_dlls(bundle):
    """DLLs that programs in the bundle load and the bundle does not carry."""
    carried = {p.name.lower() for p in bundle.rglob("*") if p.suffix.lower() in (".dll", ".pyd", ".exe")}
    wanted = {}
    for path in bundle.rglob("*"):
        if path.suffix.lower() in (".dll", ".pyd", ".exe"):
            for name in imported_dlls(path):
                if name.lower() not in carried:
                    wanted.setdefault(name.lower(), set()).add(path.name)
    return {name: sorted(users)[:4] for name, users in sorted(wanted.items())}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mas", type=Path, required=True)
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--python", type=Path, required=True)
    parser.add_argument("--uv", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--slim", action="store_true", help="Leave out Tcl/Tk, tests, IDLE, headers and pip")
    parser.add_argument("--online", action="store_true", help="Allow downloads of locked packages (default: uv cache only)")
    parser.add_argument("--reuse-wheel", type=Path, help="Skip the source copy and build; use this wheel")
    parser.add_argument("--reuse-requirements", type=Path, help="With --reuse-wheel: the exported requirements file")
    args = parser.parse_args()
    out, work, source_python, uv = (p.resolve() for p in (args.out, args.work, args.python, args.uv))
    started = time.monotonic()
    fresh(out)
    network = [] if args.online else ["--offline"]
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("UV_", "PYTHON", "VIRTUAL_ENV"))}
    commit = None
    if args.reuse_wheel:
        wheel, requirements = args.reuse_wheel.resolve(), args.reuse_requirements.resolve()
    else:
        fresh(work)
        source = work / "src"
        source.mkdir()
        commit = export_tree(args.mas, args.ref, source)
        print(f"[1] copied commit {commit[:12]} to {source}")
        npm = shutil.which("npm")
        run([npm, "ci", "--prefix", source / "frontend", "--prefer-offline", "--no-audit", "--no-fund",
             "--loglevel", "error"], cwd=source)
        # build_release.py builds the UI, stages it and the contract, and packs the wheel: all inside the copy.
        run([source_python / "python.exe", "-I", source / "scripts/build_release.py", "--out-dir", work / "wheel"],
            cwd=source, env=dict(env, UV=str(uv), UV_OFFLINE="1", UV_PYTHON=str(source_python / "python.exe")))
        wheel, = (work / "wheel").glob("*.whl")
        requirements = work / "requirements.txt"
        run([uv, "export", "--project", source / "backend", "--frozen", "--offline", "--no-dev",
             "--no-emit-project", "--quiet", "--output-file", requirements], cwd=source, env=env)
        print(f"[2] wheel {wheel.name} ({mib(size(wheel))} MiB)")

    python = out / "python"

    def skip(folder, names):
        if not args.slim:
            return [n for n in names if n == "__pycache__"]
        at = Path(folder)
        drop = {"__pycache__"}
        if at == source_python:
            drop |= set(SLIM_ROOT)
        elif at == source_python / "Lib":
            drop |= set(SLIM_LIB)
        elif at == source_python / "DLLs":
            drop |= set(SLIM_DLLS)
        elif at == source_python / "Lib/site-packages":
            drop |= {n for n in names if n == "pip" or n.startswith("pip-")}
        return [n for n in names if n in drop]

    shutil.copytree(source_python, python, ignore=skip)
    print(f"[3] Python copied, {mib(size(python))} MiB")
    interpreter = python / "python.exe"
    install = [uv, "pip", "install", "--python", interpreter, "--break-system-packages", "--no-deps",
               "--link-mode", "copy", "--no-config", *network]
    run([*install, "--require-hashes", "--only-binary", ":all:", "-r", requirements], env=env)
    run([*install, wheel], env=env)
    scripts = python / "Scripts"
    generated = sorted(p.name for p in scripts.glob("*.exe"))
    absolute = [n for n in generated if str(python).encode() in (scripts / n).read_bytes()
                or str(python).encode("utf-16-le") in (scripts / n).read_bytes()]
    for name in generated:
        (scripts / name).unlink()
    relative_launcher(source_python, scripts / "mas.exe", "mas_backend.cli", "main")
    shutil.copyfile(uv, scripts / "uv.exe")
    # Unchecked hashes: an installer may change file times, and an installed folder may be read-only.
    run([interpreter, "-I", "-m", "compileall", "-q", "--invalidation-mode", "unchecked-hash", python / "Lib"],
        stdout=subprocess.DEVNULL)
    version = subprocess.run([str(interpreter), "-I", "-c", "import sys;print(sys.version.split()[0])"], check=True,
                             capture_output=True, text=True).stdout.strip()
    uv_version = subprocess.run([str(scripts / "uv.exe"), "--version"], check=True, capture_output=True,
                                text=True).stdout.strip()
    parts = {p.relative_to(out).as_posix(): mib(size(p)) for p in
             (python / "Lib/site-packages", python / "Lib", python / "DLLs", python / "tcl", scripts) if p.exists()}
    files = [p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()]
    info = dict(mas_commit=commit, wheel=wheel.name, python=version, uv=uv_version, slim=args.slim,
                size_mib=mib(size(out)), parts_mib=parts, files=len(files),
                longest_relative_path=max(files, key=len), longest_relative_length=max(map(len, files)),
                launchers_removed=generated, launchers_with_absolute_path=absolute,
                dlls_from_windows=outside_dlls(out), build_seconds=round(time.monotonic() - started))
    (out / "bundle.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    print("[4]", json.dumps(info, indent=2))


if __name__ == "__main__":
    sys.exit(main())
