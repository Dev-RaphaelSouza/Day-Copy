"""Build on the target OS. Only packaged, tested outputs go into dist/release."""

import os
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
MAC = sys.platform == "darwin"
VERSION = "2.2.0"
out = ROOT / "dist" / "release"
out.mkdir(parents=True, exist_ok=True)


def run(*args):
    subprocess.run([str(a) for a in args], check=True, timeout=900)


run(sys.executable, "src/diario.py", "--teste")
cmd = [
    sys.executable,
    "-m",
    "PyInstaller",
    "--noconfirm",
    "--windowed",
    "--name",
    "DayCopy",
    "--exclude-module",
    "PySide6.QtWebEngineCore",
]
for asset in [
    "DayCopy.ico",
    "pt.json.gz",
    "phosphor-1.3.0.ttf",
    "phosphor-charmap-1.3.0.json",
]:
    cmd += ["--add-data", f"src/{asset}:."]
if MAC:
    cmd += [
        "--onedir",
        "--icon",
        "src/DayCopy.icns",
        "--osx-bundle-identifier",
        "com.devraphaelsouza.daycopy",
    ]
elif sys.platform == "win32":
    cmd += ["--onefile", "--icon", "src/DayCopy.ico", "--collect-submodules", "winrt"]
else:
    raise SystemExit("Compile no Windows ou macOS.")
run(*cmd, "src/diario.py")
if MAC:
    bundle = Path("dist/DayCopy.app")
    plist = bundle / "Contents/Info.plist"
    info = plistlib.loads(plist.read_bytes())
    info.update(
        CFBundleDisplayName="Day Copy",
        CFBundleShortVersionString=VERSION,
        CFBundleVersion=VERSION,
        LSMinimumSystemVersion="14.0",
        NSMicrophoneUsageDescription="Grave áudio localmente para anexar a uma entrada do diário.",
        CFBundleDevelopmentRegion="pt_BR",
    )
    plist.write_bytes(plistlib.dumps(info))
    run("codesign", "--force", "--deep", "--sign", "-", "--timestamp=none", bundle)
    run("codesign", "--verify", "--deep", "--strict", bundle)
    binary = bundle / "Contents/MacOS/DayCopy"
    run("lipo", binary, "-verify_arch", platform.machine())
    run(binary, "--teste")
    dmg = out / f"DayCopy-macOS-{platform.machine()}.dmg"
    with tempfile.TemporaryDirectory() as folder:
        run("ditto", bundle, Path(folder) / "DayCopy.app")
        (Path(folder) / "Applications").symlink_to("/Applications")
        run(
            "hdiutil",
            "create",
            "-ov",
            "-volname",
            "Day Copy",
            "-srcfolder",
            folder,
            "-format",
            "UDZO",
            dmg,
        )
    run("hdiutil", "verify", dmg)
else:
    run("dist/DayCopy.exe", "--teste")
    shutil.copy2("dist/DayCopy.exe", out / "DayCopy-Windows-x64.exe")
