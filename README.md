<p align="center">
  <img src="docs/images/icon.png" width="94" alt="Ícone azul do Day Copy">
</p>
<h1 align="center">Day Copy</h1>
<p align="center"><strong>Um diário pessoal que mora no seu computador.</strong><br>Escreva em português, guarde fotos e áudios e reencontre um dia pelo calendário.</p>

<p align="center">
  <a href="https://github.com/Dev-RaphaelSouza/Day-Copy/releases/latest"><img alt="Downloads" src="https://img.shields.io/badge/Downloads-v2.2.0-0876d6?style=for-the-badge"></a>
  <a href="docs/GUIA.md"><img alt="Guia de uso" src="https://img.shields.io/badge/Guia-PT--BR-168777?style=for-the-badge"></a>
  <a href="https://github.com/Dev-RaphaelSouza/Day-Copy/actions/workflows/build.yml"><img alt="Compilações" src="https://github.com/Dev-RaphaelSouza/Day-Copy/actions/workflows/build.yml/badge.svg"></a>
</p>

![Uma entrada com foto, etiquetas e localização no editor claro](docs/images/editor.png)

## Baixar o Day Copy

O aplicativo funciona sem internet e sem cadastro. Baixe o pacote do seu sistema na [página de versões](https://github.com/Dev-RaphaelSouza/Day-Copy/releases/latest).

| Sistema | Download | Como abrir |
| --- | --- | --- |
| Windows 10 ou 11 • x64 | [DayCopy-Windows-x64.exe](https://github.com/Dev-RaphaelSouza/Day-Copy/releases/download/v2.2.0/DayCopy-Windows-x64.exe) | Abra o executável portátil. |
| macOS 14 ou posterior • Apple Silicon | [Ver arquivos da versão](https://github.com/Dev-RaphaelSouza/Day-Copy/releases/tag/v2.2.0) | Escolha o arquivo terminado em `arm64.dmg`. |
| macOS 14 ou posterior • Intel | [Ver arquivos da versão](https://github.com/Dev-RaphaelSouza/Day-Copy/releases/tag/v2.2.0) | Escolha o arquivo terminado em `x86_64.dmg`. |

**Mac** · No menu Apple, abra **Sobre Este Mac**. Se aparecer um chip Apple M, use Apple Silicon. Se aparecer um processador Intel, use Intel. Abra o DMG e arraste o DayCopy para Aplicativos. Os DMGs aparecem em *Assets* após a [compilação e os testes](https://github.com/Dev-RaphaelSouza/Day-Copy/actions/runs/52863948093). Para gerar o aplicativo no próprio Mac, use o [kit de código-fonte para Mac](https://github.com/Dev-RaphaelSouza/Day-Copy/releases/download/v2.2.0/DayCopy-macOS-fonte.zip) e o [guia de compilação local](docs/BUILD.md).

Os pacotes não têm certificado comercial de editor. As imagens para Mac usam assinatura local e não são notarizadas pela Apple. O sistema pode exibir um aviso ou impedir a abertura. Confira a origem do arquivo e o SHA-256 antes de executar. Os arquivos *Source code* são para desenvolvimento.

> **Guarde sua senha.** O diário não envia uma cópia para a nuvem e não existe recuperação de senha por e-mail. Mantenha uma cópia protegida em outro disco.

## Um passeio pelo diário

### Comece pelo dia de hoje

A capa muda de acordo com o horário. Abra uma entrada recente, escolha uma data marcada no calendário ou releia o que escreveu nesse mesmo dia em outro ano.

![Tela inicial com paisagem, calendário e memórias](docs/images/inicio.png)

### Escreva do seu jeito

- **Texto e mídia** · Formate parágrafos, insira imagens, desenhe, grave áudio e anexe vídeos ou PDFs. Cada arquivo pode ter até 128 MB.
- **Organização** · Separe diários por assunto, aplique etiquetas, fixe entradas e combine filtros de data, humor e conteúdo.
- **Leitura** · Oculte os painéis para escrever ou abra uma coluna centralizada para reler sem editar.
- **Rotina** · Marque hábitos, acompanhe metas e escreva cartas para abrir no futuro. A data de abertura segue o relógio do computador.

| Preto puro | Grafite |
| --- | --- |
| [![Editor preto com foto](docs/images/preto.png)](docs/images/preto.png) | [![Editor grafite com foto](docs/images/grafite.png)](docs/images/grafite.png) |

Clique na lua para alternar entre **Preto**, **Grafite**, **Claro** e **Automático**. O modo automático usa o tema claro das 7h às 19h e grafite no restante do dia.

### Releia e acompanhe suas memórias

| Modo de leitura | Retrospectiva anual |
| --- | --- |
| [![Leitura centralizada](docs/images/leitura.png)](docs/images/leitura.png) | [![Mapa de calor e estatísticas](docs/images/estatisticas.png)](docs/images/estatisticas.png) |

As capturas foram feitas no Windows com dados fictícios. A foto de praia foi gerada para a demonstração. O aplicativo não depende de serviços de IA.

## Primeiros passos

1. Crie uma senha na primeira abertura e escolha **Nova entrada**.
2. Escreva o título e o texto. O salvamento é automático. Use o clipe para adicionar fotos ou documentos.
3. Em **Preferências → Backups**, crie uma cópia protegida `.daycopy` e use **Verificar backup** para conferir o arquivo.
4. Para levar o diário a outro computador, copie o backup e restaure pelo mesmo menu. A restauração substitui os registros locais, sem mesclar os dois diários.

[Atalhos e privacidade](docs/GUIA.md) · [Compilar e testar](docs/BUILD.md) · [Notas da versão](CHANGELOG.md) · [Créditos](licenses/README.md)

## Desenvolvimento

O Day Copy é um aplicativo desktop em Python e Qt para Python. O SQLite armazena registros protegidos individualmente. A interface e a lógica do diário estão em [src/diario.py](src/diario.py). O [script de empacotamento](scripts/build.py) gera os executáveis no sistema de destino.

Encontrou um problema? [Abra uma issue](https://github.com/Dev-RaphaelSouza/Day-Copy/issues/new) com o sistema, a versão e passos de reprodução. Use dados fictícios. Nunca publique sua senha, banco de dados, fotos pessoais ou backups.

<p align="center">Desenvolvido por <a href="https://github.com/Dev-RaphaelSouza">Dev-RaphaelSouza</a></p>
