"""Gera o aplicativo e a imagem de disco sem instalar bibliotecas no Python global."""
import os
import platform
import shutil
import subprocess
import sys
import venv
from pathlib import Path

if sys.platform != "darwin" or sys.version_info[:2] != (3, 14):
    sys.exit("Use python3.14 scripts/mac.py em um Mac com macOS 14 ou posterior.")
if int(platform.mac_ver()[0].split(".")[0]) < 14:
    sys.exit("O Day Copy precisa de macOS 14 ou posterior.")
if subprocess.run(["xcode-select", "-p"], capture_output=True).returncode:
    sys.exit("Instale as ferramentas da Apple com xcode-select --install e tente novamente.")

os.chdir(Path(__file__).resolve().parents[1])
env = os.environ.copy()
env.pop("PYTHONPATH", None)
if platform.machine() == "x86_64":
    if not shutil.which("cargo"):
        sys.exit("A compilação Intel requer Rust e OpenSSL. Consulte docs/BUILD.md.")
    if shutil.which("brew") and not env.get("OPENSSL_DIR"):
        result = subprocess.run(["brew", "--prefix", "openssl@3"], capture_output=True, text=True)
        if result.returncode == 0:
            env["OPENSSL_DIR"] = result.stdout.strip()
print("Preparando o ambiente local para", platform.machine(), flush=True)
venv.create(".venv", with_pip=True)
python = Path(".venv/bin/python")
subprocess.run([python, "-m", "pip", "install", "-r", "requirements.txt"], env=env, check=True)
subprocess.run([python, "scripts/build.py"], env=env, check=True)
print("Imagem verificada em dist/release.")
subprocess.run(["open", "dist/release"], check=False)

