# Compilar e testar

Use Python 3.14 de 64 bits em um ambiente virtual. A instalação das dependências requer internet. Depois de instalado, o diário funciona offline.

## macOS 14 ou posterior

### Compilação assistida

Baixe [DayCopy-macOS-fonte.zip](https://github.com/Dev-RaphaelSouza/Day-Copy/releases/download/v2.2.0/DayCopy-macOS-fonte.zip) e extraia o conteúdo. Este arquivo é um kit de desenvolvimento. Para usá-lo, é preciso ter Python 3.14, as ferramentas de linha de comando da Apple e acesso à internet durante a instalação. No Intel, o pacote cryptography requer Rust e OpenSSL para compilar. Se já usa o Homebrew, os pacotes necessários são rust e openssl@3.

Abra um Terminal na pasta que contém requirements.txt e execute o comando abaixo.

    python3.14 scripts/mac.py

O script cria o ambiente local .venv, instala as dependências nele, roda os testes, gera o aplicativo e abre a pasta com o DMG. O processo não usa o diário pessoal.

### Compilação manual

Use uma instalação de Python compatível com o processador do Mac. Para obter o código sem Git, baixe o [ZIP do projeto](https://github.com/Dev-RaphaelSouza/Day-Copy/archive/refs/heads/main.zip), descompacte e abra o Terminal na pasta extraída. Para clonar, execute os dois primeiros comandos abaixo.

```bash
git clone https://github.com/Dev-RaphaelSouza/Day-Copy.git
cd Day-Copy
python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python src/diario.py --teste
python src/diario.py
```

Feche o app antes de empacotar. Para gerar um aplicativo e a imagem de disco, use o mesmo Terminal.

```bash
python scripts/build.py
```

O empacotamento requer as ferramentas de linha de comando da Apple. O resultado fica em `dist/DayCopy.app` e `dist/release/`. Confira a arquitetura com `uname -m`. Use um ambiente nativo para cada arquitetura. A assinatura local não equivale a uma assinatura Developer ID nem à notarização da Apple.

## Windows x64

No PowerShell, dentro da pasta do projeto, execute os comandos abaixo.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe src\diario.py --teste
.\.venv\Scripts\python.exe scripts\build.py
```

Abra `dist\release\DayCopy-Windows-x64.exe`. Para executar diretamente pelo código, use `.\.venv\Scripts\python.exe src\diario.py`.

## Testes e publicação

O argumento `--teste` cria um diário fictício em pasta temporária e usa a interface Qt fora da tela. Exercita o editor, os temas, a busca, a galeria, o bloqueio de edição no modo leitura, o backup, a senha incorreta e a reabertura do banco.

O [fluxo de compilação](../.github/workflows/build.yml) testa tanto o código quanto o programa empacotado e confere as imagens de disco. O teste automático não cobre permissões reais do microfone, biometria, todos os codecs nem abertura de um download pelo Gatekeeper. Valide esses itens em um dispositivo de destino.

Para comparar com os arquivos SHA-256 publicados, use `Get-FileHash .\DayCopy-Windows-x64.exe` no Windows ou `shasum -a 256 DayCopy-macOS-*.dmg` no Mac.

Os ícones já estão incluídos. Para regenerá-los, instale Pillow e execute `python scripts/icon.py`.
