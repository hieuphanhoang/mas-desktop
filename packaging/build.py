"""Build the installer of MAS Desktop from clean copies of both repositories.

    uv run --no-project packaging/build.py --mas <MAS repository>

It needs git, Node 24 and uv, and on the first run the internet. The PC that installs the result needs
none of them. Both repositories are only read (`git archive`): changes that are not committed are not
in the installer. Everything it downloads or builds goes below --work and --out.

The engine inside the installed app (resources/engine):

    python/python.exe    a standalone CPython with the MAS wheel and its locked packages
    bin/mas.exe          the only thing agents get on their PATH; it finds Python relative to itself
    bundle.json          versions and commits; the engine reads engine_commit
    licenses/            the licence texts of everything in it

Standard library only.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import time
import tomllib
import zipfile

APP = Path(__file__).resolve().parents[1]
MARKER = ".mas-desktop-build"
PYTHON = "3.12.12"
LICENCE = re.compile(r"(licen[cs]e|copying|notice|copyright)", re.I)
# Parts of Python the engine never uses. Tcl/Tk, the test suite and IDLE are the large ones.
UNUSED = {
    ".": ("tcl", "include", "libs", "BUILD", "Scripts"),
    "Lib": ("test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "pydoc_data", "turtle.py"),
    "Lib/site-packages": ("pip", "README.txt"),
    "DLLs": ("_tkinter.pyd", "tcl86t.dll", "tk86t.dll", "zlib1.dll", "_testcapi.pyd", "_testinternalcapi.pyd",
             "_testbuffer.pyd", "_testimportmultiple.pyd", "_testmultiphase.pyd", "_testconsole.pyd",
             "_testclinic.pyd", "_testsinglephase.pyd", "_ctypes_test.pyd"),
}


def run(args, **options):
    print("  $", subprocess.list2cmdline([str(a) for a in args]), flush=True)
    return subprocess.run([str(a) for a in args], check=True, **options)


def output(args, **options):
    return subprocess.run([str(a) for a in args], check=True, capture_output=True, text=True, **options).stdout.strip()


def tool(name):
    found = shutil.which(name)
    if not found:
        raise SystemExit(f"{name} is needed for the build and was not found on PATH.")
    return found


def fresh(folder):
    """Empty a folder, but only one that this script made."""
    if folder.exists() and any(folder.iterdir()):
        if not (folder / MARKER).is_file():
            raise SystemExit(f"{folder} exists and was not made by this script; nothing was deleted.")
        shutil.rmtree(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / MARKER).touch()


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def files(folder):
    return {path.relative_to(folder).as_posix(): path for path in folder.rglob("*") if path.is_file()}


def size(folder):
    return sum(path.stat().st_size for path in files(folder).values())


def export_tree(repository, ref, target):
    commit = output(["git", "-C", repository, "rev-parse", ref])
    archive = subprocess.run(["git", "-C", str(repository), "archive", commit], check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(target, filter="data")
    return commit


def same_version(mas, app, wanted):
    """The engine and the window carry one version. --version writes another one into the copies."""
    project = mas / "backend/pyproject.toml"
    text = project.read_text(encoding="utf-8")
    engine = tomllib.loads(text)["project"]["version"]
    window = json.loads((app / "package.json").read_text(encoding="utf-8"))["version"]
    if not wanted and engine != window:
        raise SystemExit(f"MAS is {engine} but MAS Desktop is {window}. Give both the same version, or use --version.")
    version = wanted or engine
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit(f"{version!r} is not a version like 1.2.3.")
    project.write_text(text.replace(f'version = "{engine}"', f'version = "{version}"', 1), encoding="utf-8")
    return version


def copy_python(source, target):
    def unused(folder, names):
        at = Path(folder).relative_to(source).as_posix()
        return [n for n in names if n == "__pycache__" or n in UNUSED.get(at, ()) or n.startswith("pip-")]
    shutil.copytree(source, target, ignore=unused)


def make_launcher(source_python, target):
    """A mas.exe that finds Python relative to itself, so it works in every install folder. The ones
    pip and uv make hold the full path of the build folder."""
    distlib = source_python / "Lib/site-packages/pip/_vendor/distlib"
    code = "import sys\nfrom mas_backend.cli import main\nsys.exit(main())\n"
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        archive.writestr(zipfile.ZipInfo("__main__.py", (2026, 1, 1, 0, 0, 0)), code)
    # -I ignores PYTHONUTF8, so UTF-8 is asked for here.
    start = b'#!"<launcher_dir>\\..\\python\\python.exe" -I -X utf8\n'
    target.parent.mkdir()
    target.write_bytes((distlib / "t64.exe").read_bytes() + start + packed.getvalue())


def imported_dlls(path):
    """The DLL names in the import table of a program (delay-loaded ones are not in there)."""
    data = path.read_bytes()
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        return []
    count, optional = struct.unpack_from("<H", data, pe + 6)[0], struct.unpack_from("<H", data, pe + 20)[0]
    head = pe + 24
    directory = head + (112 if struct.unpack_from("<H", data, head)[0] == 0x20B else 96) + 8
    sections = [struct.unpack_from("<IIII", data, head + optional + 40 * i + 8) for i in range(count)]

    def offset(address):
        return next((raw + address - at for length, at, raw_length, raw in sections
                     if at <= address < at + max(length, raw_length)), None)

    names, table = [], struct.unpack_from("<I", data, directory)[0]
    at = offset(table) if table else None
    while at is not None and (name := struct.unpack_from("<I", data, at + 12)[0]):
        start = offset(name)
        names.append(data[start:data.index(b"\0", start)].decode("ascii").lower())
        at += 20
    return names


def check_bundle(engine, build_folders):
    """Nothing in it may need a runtime that a clean Windows lacks, or remember the build folder."""
    programs = [p for p in files(engine).values() if p.suffix.lower() in (".dll", ".pyd", ".exe")]
    carried = {p.name.lower() for p in programs}
    missing = {name for p in programs for name in imported_dlls(p) if name not in carried}
    if runtime := sorted(n for n in missing if re.match(r"(vcruntime|msvcp|msvcr\d|concrt|vcomp|mfc|python)", n)):
        raise SystemExit(f"The bundle needs DLLs that a clean Windows does not have: {runtime}")
    forms = {form.encode(coding) for folder in build_folders for form in (str(folder), folder.as_posix())
             for coding in ("utf-8", "utf-16-le")}
    if named := [name for name, path in files(engine).items() if any(form in path.read_bytes() for form in forms)]:
        raise SystemExit(f"These files name the build folder: {named[:10]}")


def copy_licences(source, target, label):
    texts = [p for p in source.rglob("*") if p.is_file() and LICENCE.match(p.name) and p.suffix.lower() in ("", ".txt", ".md", ".rst", ".apache", ".bsd", ".mit", ".apache2")]
    if not texts:
        raise SystemExit(f"No licence text found for {label} in {source}")
    target.mkdir(parents=True)
    for number, path in enumerate(sorted(texts)):
        name = path.name if not (target / path.name).exists() else f"{number}-{path.name}"
        shutil.copyfile(path, target / name)


def collect_licences(engine, mas, source_python):
    """One folder for each part. Electron's own licences are in the app's main folder."""
    folder, parts = engine / "licenses", []

    def add(kind, name, version, licence, source):
        copy_licences(source, folder / kind / f"{name.replace('/', '-').lstrip('@')}-{version}", name)
        parts.append((kind, name, version, licence))

    folder.mkdir()
    shutil.copyfile(mas / "LICENSE", folder / "MAS-LICENSE.txt")
    shutil.copyfile(engine / "python/LICENSE.txt", folder / "Python-LICENSE.txt")
    shutil.copyfile(source_python / "Lib/site-packages/pip/_vendor/distlib/LICENSE.txt", folder / "distlib-LICENSE.txt")
    for info in sorted((engine / "python/Lib/site-packages").glob("*.dist-info")):
        name, version = info.name.removesuffix(".dist-info").rsplit("-", 1)
        if name != "mas_backend":
            head = (info / "METADATA").read_text(encoding="utf-8").split("\n\n")[0]
            licence = re.search(r"^License-Expression: (.+)$", head, re.M) or re.search(r"^License: (.{1,60})$", head, re.M)
            add("python-packages", name, version, licence[1] if licence else "see its text", info)
    lock = json.loads((mas / "frontend/package-lock.json").read_text(encoding="utf-8"))["packages"]
    for place, package in lock.items():
        if place and not package.get("dev"):
            name = place.rsplit("node_modules/", 1)[1]
            add("web-page", name, package["version"], package.get("license", "see its text"), mas / "frontend" / place)
    table = "\n".join(f"{kind:16} {name} {version}: {licence}" for kind, name, version, licence in parts)
    (folder / "README.txt").write_text(
        "What MAS Desktop contains, apart from its own code (MAS-LICENSE.txt), and under which licence.\n"
        "The full texts are in this folder.\n\n"
        "Electron and Chromium: LICENSE.electron.txt and LICENSES.chromium.html in the main folder of the app.\n"
        "Python and the libraries in it: Python-LICENSE.txt\n"
        "Launcher in bin\\mas.exe: distlib-LICENSE.txt\n"
        "Installer and uninstaller: made with NSIS (zlib/libpng licence, https://nsis.sourceforge.io/License)\n\n"
        + table + "\n", encoding="utf-8")
    return {f"{kind}:{name}": version for kind, name, version, _ in parts}


def build_engine(mas, source_python, uv, engine, work, env, info):
    npm = tool("npm")
    run([npm, "ci", "--prefix", mas / "frontend", "--prefer-offline", "--no-audit", "--no-fund", "--loglevel", "error"], cwd=mas, env=env)
    # It builds the pages, puts them and the API contract into the package, and makes the wheel.
    run([source_python / "python.exe", "-I", mas / "scripts/build_release.py", "--out-dir", work / "wheel"], cwd=mas,
        env=dict(env, UV=str(uv), UV_PYTHON=str(source_python / "python.exe")))
    wheel, = (work / "wheel").glob("*.whl")
    requirements = work / "requirements.txt"
    run([uv, "export", "--project", mas / "backend", "--frozen", "--no-dev", "--no-emit-project", "--quiet",
         "--python", source_python / "python.exe", "--output-file", requirements], cwd=mas, env=env)

    python = engine / "python"
    copy_python(source_python, python)
    install = [uv, "pip", "install", "--python", python / "python.exe", "--break-system-packages", "--no-deps",
               "--link-mode", "copy", "--no-config"]
    run([*install, "--require-hashes", "--only-binary", ":all:", "-r", requirements], env=env)
    run([*install, wheel], env=env)
    shutil.rmtree(python / "Scripts")  # launchers with the build folder's path in them
    for name in ("direct_url.json", "uv_cache.json"):
        for path in python.glob(f"Lib/site-packages/*.dist-info/{name}"):
            path.unlink()
    make_launcher(source_python, engine / "bin/mas.exe")
    # -f: Python already cached some files while uv used it, with the build folder in them.
    # Unchecked: an installer may change file times, and nothing is written into the install folder later.
    run([python / "python.exe", "-I", "-B", "-m", "compileall", "-q", "-f", "--invalidation-mode", "unchecked-hash", "-s", engine, python / "Lib"],
        env=env, stdout=subprocess.DEVNULL)
    info.update(python=output([python / "python.exe", "-I", "-B", "-c", "import sys;print(sys.version)"]), wheel=wheel.name,
                wheel_sha256=sha256(wheel), requirements_sha256=sha256(requirements), mas_exe_sha256=sha256(engine / "bin/mas.exe"),
                packages=collect_licences(engine, mas, source_python))
    (engine / "bundle.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    check_bundle(engine, (work, source_python))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mas", type=Path, required=True, help="MAS repository")
    parser.add_argument("--mas-ref", default="HEAD")
    parser.add_argument("--app", type=Path, default=APP, help="MAS Desktop repository (default: the one of this script)")
    parser.add_argument("--app-ref", default="HEAD")
    parser.add_argument("--out", type=Path, default=APP / "work/installer", help="Gets the installer and its hashes (default: work/installer)")
    parser.add_argument("--work", type=Path, default=APP / "work/package", help="Copies, caches and downloads (default: work/package)")
    parser.add_argument("--name", default="MAS Desktop", help="Another product name gives an app with its own folders, for tests")
    parser.add_argument("--version", help="Default: the version in both repositories")
    parser.add_argument("--python", type=Path, help=f"Folder of a standalone CPython (default: uv downloads {PYTHON})")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9]+( [A-Za-z0-9]+)*", args.name):
        parser.error("--name may hold only letters, digits and single spaces.")
    started, out, work, cache = time.monotonic(), args.out.resolve(), args.work.resolve() / "build", args.work.resolve() / "cache"
    fresh(work)
    out.mkdir(parents=True, exist_ok=True)
    uv, node = Path(tool("uv")), tool("node")
    # Downloads stay in the cache folder, and no setting of this PC changes the result.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("UV_", "PYTHON", "VIRTUAL_ENV", "NPM_CONFIG_", "ELECTRON_", "MAS_", "CSC_", "WIN_CSC_"))}
    env.update(npm_config_cache=str(cache / "npm"), UV_CACHE_DIR=str(cache / "uv"), UV_PYTHON_INSTALL_DIR=str(cache / "python"),
               UV_PYTHON_INSTALL_BIN="0", UV_PYTHON_INSTALL_REGISTRY="0", UV_NO_CONFIG="1", electron_config_cache=str(cache / "electron"),
               ELECTRON_BUILDER_CACHE=str(cache / "electron-builder"), CSC_IDENTITY_AUTO_DISCOVERY="false")

    mas, app, engine = work / "mas", work / "app", work / "engine"
    for folder in (mas, app, engine):
        folder.mkdir()
    info = dict(engine_commit=export_tree(args.mas, args.mas_ref, mas), app_commit=export_tree(args.app, args.app_ref, app))
    info["version"] = version = same_version(mas, app, args.version)
    print(f"[1] {args.name} {version}: MAS {info['engine_commit'][:12]}, app {info['app_commit'][:12]}")

    source_python = args.python.resolve() if args.python else None
    if not source_python:
        run([uv, "python", "install", PYTHON], env=env)
        found = output([uv, "python", "find", "--managed-python", "--no-project", PYTHON], env=env, cwd=work)
        source_python = Path(found).resolve().parent
    if (seen := output([source_python / "python.exe", "-I", "-c", "import platform;print(platform.python_version())"])) != PYTHON:
        raise SystemExit(f"{source_python} is Python {seen}, not {PYTHON}.")
    build_engine(mas, source_python, uv, engine, work, env, info)
    print(f"[2] engine: {size(engine) / 1048576:.1f} MiB in {len(files(engine))} files")

    run([tool("npm"), "ci", "--prefer-offline", "--ignore-scripts", "--no-audit", "--no-fund", "--loglevel", "error"], cwd=app, env=env)
    run([tool("npm"), "run", "build"], cwd=app, env=env)
    lock = json.loads((app / "package-lock.json").read_text(encoding="utf-8"))["packages"]
    electron = lock["node_modules/electron"]["version"]
    packed = work / "packed"
    run([node, app / "node_modules/electron-builder/cli.js", "--win", "--x64", "--config", "packaging/electron-builder.cjs"], cwd=app,
        env=dict(env, MAS_PACKAGE_NAME=args.name, MAS_PACKAGE_VERSION=version, MAS_PACKAGE_ENGINE=str(engine), MAS_PACKAGE_OUT=str(packed), MAS_PACKAGE_ELECTRON=electron))

    # electron-builder has its own ideas about files that nobody needs.
    want, got = files(engine), files(packed / "win-unpacked/resources/engine")
    want.pop(MARKER, None)
    if wrong := [n for n in want.keys() | got.keys() if n not in want or n not in got or sha256(want[n]) != sha256(got[n])]:
        raise SystemExit(f"The packed engine differs from the built one: {sorted(wrong)[:10]}")
    said = output([packed / "win-unpacked/resources/engine/bin/mas.exe", "handoff", "--help"], env=dict(SYSTEMROOT=os.environ["SYSTEMROOT"]))
    if "reply" not in said:
        raise SystemExit("mas.exe in the packed app does not work.")
    built, = packed.glob("*.exe")
    installer = out / built.name
    shutil.copyfile(built, installer)
    record = dict(installer=installer.name, sha256=sha256(installer), bytes=installer.stat().st_size, installed_bytes=size(packed / "win-unpacked"),
                  electron=electron, electron_builder=lock["node_modules/electron-builder"]["version"], node=output([node, "--version"]),
                  uv=output([uv, "--version"]), signed=False, **info)
    installer.with_suffix(".json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(f"[3] {installer}\n    {record['bytes'] / 1048576:.1f} MiB, installed {record['installed_bytes'] / 1048576:.1f} MiB, "
          f"SHA-256 {record['sha256']}, {time.monotonic() - started:.0f} s")


if __name__ == "__main__":
    sys.exit(main())
