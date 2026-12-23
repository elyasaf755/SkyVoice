"""Write requirements.lock: every package that is needed to build SkyVoice, with its version and checksums.

Run after changing a version in one of the requirements files and installing it:

    .venv\\Scripts\\python tools\\lock.py

The versions are those in .venv, and the checksums come from PyPI. pip refuses any file that differs.
"""
import json
import re
import urllib.request

from build import ROOT, needed_packages, requirements, with_all_they_need

USABLE = re.compile(r"(cp312|cp313|abi3|py3|py2\.py3)-.*(win_amd64|any)\.whl$")


def checksums(name, version):
    with urllib.request.urlopen(f"https://pypi.org/pypi/{name}/{version}/json", timeout=30) as answer:
        files = json.load(answer)["urls"]
    usable = [file for file in files if USABLE.search(file["filename"])] or files  # some come as source code only
    return sorted(file["digests"]["sha256"] for file in usable)


def main():
    lines = ["# Made by tools/lock.py. Install with --no-deps, because some packages ask for more than SkyVoice uses."]
    packages = [*needed_packages(), *with_all_they_need(requirements("requirements-convert.txt")).values()]
    for name, version in sorted({(package.metadata["Name"].lower(), package.version) for package in packages}):
        lines.append(" \\\n    ".join([f"{name}=={version}", *(f"--hash=sha256:{sum}" for sum in checksums(name, version))]))
    (ROOT / "requirements.lock").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(lines) - 1} packages")


if __name__ == "__main__":
    main()
