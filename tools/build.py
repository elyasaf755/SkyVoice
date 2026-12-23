"""Build dist/SkyVoiceSetup.exe, the installer.

Run: .venv\\Scripts\\python tools\\build.py [--programs | --installer]

--programs builds only the programs, which is enough to run SkyVoice from the source. --installer packs
programs that are already built, so that they can be signed in between.

Needs the .NET SDK, and the packages of requirements.lock in .venv. The installer brings along the Python
that .venv was made with and the packages that SkyVoice uses, so that a PC needs neither. The English voice
model is made first if it is not there yet (see convert.py).
"""
import argparse
import importlib.metadata
import os
import re
import shutil
import struct
import subprocess
import sys
import zipfile
from pathlib import Path

from pip._vendor.packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parent.parent
BUILD, DIST = ROOT / "build", ROOT / "dist"
APP = BUILD / "app"
ENGINE = APP / "engine"
MARK = b"SKYVOICE"  # as in windows/Setup/Payload.cs
# Parts of the Visual C++ runtime that the packages need, but that neither Python nor Windows brings along.
RUNTIME = "msvcp140.dll", "msvcp140_1.dll", "msvcp140_atomic_wait.dll", "vcruntime140_threads.dll"
LICENCE = re.compile(r"licen[sc]e|copying", re.I)
UNUSED_LIBRARY = {"test", "idlelib", "tkinter", "turtledemo", "ensurepip", "lib2to3", "site-packages", "__pycache__"}
UNUSED_FILES = re.compile(
    r"__pycache__|(^|[\\/])tests?[\\/]|^(pythonwin|adodbapi|isapi)[\\/]"
    r"|espeak-ng-data[\\/](?!en_)\w+_dict$|\.(lib|pyi|pdb|h|hpp|cmake|chm)$|opencv_videoio_ffmpeg|libportaudio(?!64bit\.dll)", re.I)
UNUSED_PACKAGES = {"huggingface-hub"}  # only for downloads that SkyVoice makes itself


def make_voice():
    if not (ROOT / "voices" / "pocket" / "language.onnx").exists():
        subprocess.run([sys.executable, ROOT / "tools" / "convert.py"], check=True)


def build_programs():
    for project in ("App/SkyVoice", "Engine/SkyVoiceEngine", "Setup/SkyVoiceSetup"):
        subprocess.run(["dotnet", "build", ROOT / "windows" / f"{project}.csproj", "-c", "Release", "--nologo", "-v", "q"],
                       check=True)


def requirements(file):
    lines = (ROOT / file).read_text(encoding="utf-8").splitlines()
    return [Requirement(line) for line in lines if line and not line.startswith("#")]


def with_all_they_need(waiting, unused=()):
    found = {}
    while waiting:
        requirement = waiting.pop()
        if requirement.name.lower() in unused:
            continue
        package = importlib.metadata.distribution(requirement.name)
        name = package.metadata["Name"].lower()
        if name in found:
            continue
        found[name] = package
        for line in package.requires or []:
            other = Requirement(line)
            if other.marker is None or any(other.marker.evaluate({"extra": e}) for e in requirement.extras or {""}):
                waiting.append(other)
    return found


def needed_packages():
    """The distributions in requirements.txt with all they need, and those of the Hebrew list as they are."""
    found = with_all_they_need(requirements("requirements.txt"), UNUSED_PACKAGES)
    for requirement in requirements("requirements-hebrew.txt"):
        found[requirement.name.lower()] = importlib.metadata.distribution(requirement.name)
    return found.values()


def copy(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def copy_python():
    python = Path(sys.base_prefix)
    copy(BUILD / "bin" / "SkyVoiceEngine" / "SkyVoiceEngine.exe", ENGINE / "SkyVoiceEngine.exe")
    for library in [*python.glob("python3*.dll"), *python.glob("vcruntime*.dll"), python / "LICENSE.txt"]:
        copy(library, ENGINE / library.name)
    for library in RUNTIME:
        copy(Path(os.environ["SystemRoot"]) / "System32" / library, ENGINE / library)
    shutil.copytree(python / "DLLs", ENGINE / "DLLs", ignore=shutil.ignore_patterns("*.pdb", "*test*", "tcl*", "tk*", "_tkinter*"))
    shutil.copytree(python / "Lib", ENGINE / "Lib", ignore=lambda folder, names: set(names) & (
        UNUSED_LIBRARY if Path(folder) == python / "Lib" else {"__pycache__"}))
    # Only these folders are searched, whatever else is installed on the PC.
    (ENGINE / "SkyVoiceEngine._pth").write_text("Lib\nDLLs\nLib\\site-packages\n.\nimport site\n", encoding="utf-8")


def copy_packages():
    packages = ENGINE / "Lib" / "site-packages"
    copy(ROOT / "licences" / "portaudio.txt", packages / "portaudio-LICENSE.txt")  # comes with sounddevice
    for package in needed_packages():
        if not any(LICENCE.search(str(file)) for file in package.files or []):
            name = package.metadata["Name"]
            copy(ROOT / "licences" / f"{name}.txt", packages / f"{name}-LICENSE.txt")
        base = Path(package.locate_file("")).resolve()
        for file in package.files or []:
            source = Path(os.path.normpath(base / file))
            if source.is_file() and source.is_relative_to(base) and not UNUSED_FILES.search(str(source.relative_to(base))):
                copy(source, packages / source.relative_to(base))


def assemble():
    shutil.rmtree(APP, ignore_errors=True)
    copy(BUILD / "bin" / "SkyVoice" / "SkyVoice.exe", APP / "SkyVoice.exe")
    copy(BUILD / "bin" / "SkyVoiceSetup" / "SkyVoiceSetup.exe", APP / "SkyVoiceUninstall.exe")
    for name in ("README.md", "LICENSE"):
        copy(ROOT / name, APP / name)
    copy_python()
    copy_packages()
    shutil.copytree(ROOT / "voices", ENGINE / "voices")
    shutil.copytree(ROOT / "skyvoice", ENGINE / "skyvoice", ignore=shutil.ignore_patterns("__pycache__"))


def compile_python():
    """Compile ahead of time: SkyVoice starts faster, and never writes to its own folder.

    The paths stored in the compiled files start at the engine folder, not at this PC's folders.
    """
    subprocess.run([sys.executable, "-m", "compileall", "-q", "-j", "4", "-s", ENGINE, "--invalidation-mode", "unchecked-hash",
                    ENGINE / "Lib", ENGINE / "skyvoice"], stdout=subprocess.DEVNULL)


def unsigned(program):
    """The program without its signature, which is only valid without a payload."""
    content = bytearray(program.read_bytes())
    entry = struct.unpack_from("<I", content, 0x3C)[0] + 24 + 112 + 4 * 8  # as in windows/Setup/Payload.cs
    start, size = struct.unpack_from("<II", content, entry)
    if start:
        del content[start:start + size]
        content[entry:entry + 8] = bytes(8)
    return content


def pack():
    DIST.mkdir(exist_ok=True)
    payload, setup = BUILD / "payload.zip", DIST / "SkyVoiceSetup.exe"
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for file in sorted(APP.rglob("*")):
            if file.is_file():
                archive.write(file, file.relative_to(APP))
    with setup.open("wb") as target:
        target.write(unsigned(BUILD / "bin" / "SkyVoiceSetup" / "SkyVoiceSetup.exe"))
        target.write(bytes(-(target.tell() + payload.stat().st_size) % 8))  # a signature starts at a multiple of 8
        with payload.open("rb") as source:
            shutil.copyfileobj(source, target, 1 << 20)
        target.write(struct.pack("<q", payload.stat().st_size) + MARK)
    payload.unlink()
    print(f"{setup}: {setup.stat().st_size / 1e6:.0f} MB")


def main():
    parser = argparse.ArgumentParser()
    part = parser.add_mutually_exclusive_group()
    part.add_argument("--programs", action="store_true", help="build only the programs")
    part.add_argument("--installer", action="store_true", help="pack programs that are already built")
    args = parser.parse_args()
    if not args.installer:
        make_voice()
        build_programs()
    if not args.programs:
        assemble()
        compile_python()
        pack()


if __name__ == "__main__":
    main()
