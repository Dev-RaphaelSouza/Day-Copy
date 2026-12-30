# Guia do Day Copy

[Voltar à página inicial](../README.md) · [Downloads](https://github.com/Dev-RaphaelSouza/Day-Copy/releases/latest)

## Escrever e encontrar entradas

Clique em **Nova entrada** ou selecione um dia no calendário antes de criar o registro. O título é opcional. Selecione palavras para abrir a barra de formatação. Use **Aa** para fontes, tabelas, citações, marca-texto e verificação ortográfica em português.

Clique no sinal de adição no rodapé para incluir etiquetas separadas por vírgulas. Busque por `#viagem` para limitar a pesquisa às etiquetas. O botão ao lado de **Linha do tempo** combina filtros de período, diário e humor. Local e clima são campos manuais.

Arraste uma foto para o texto ou escolha o clipe. Clique na imagem para ajustar sua largura. Para remover o arquivo, remova a imagem do texto e abra o anexo com dois cliques. O microfone só é usado quando você inicia uma gravação. A reprodução depende dos formatos suportados no computador.

## Atalhos

| Ação | Windows | Mac |
| --- | --- | --- |
| Criar | Ctrl + N | ⌘ N |
| Salvar | Ctrl + S | ⌘ S |
| Buscar na lista | Ctrl + F | ⌘ F |
| Ler sem editar | Ctrl + R | ⌘ R |
| Bloquear | Ctrl + L | ⌘ L |
| Recolher barra lateral | Ctrl + \\ | ⌘ \\ |
| Escrever sem distrações | F11 | F11 ou Fn + F11 |
| Voltar ao editor | Esc | Esc |

## Onde ficam os dados

- Windows guarda o diário em `%LOCALAPPDATA%\DayCopy\diario.db`.
- macOS usa `~/Library/Application Support/DayCopy/diario.db`. No Finder, use **Ir → Ir para a pasta**.
- O diário privado tem uma janela, uma senha e um banco separados na subpasta `Privado`. Bloqueie cada janela individualmente e faça backup das duas.

O aplicativo usa scrypt para derivar a chave da senha e AES-GCM para proteger o conteúdo dos registros e anexos. A estrutura do banco, os identificadores e os tamanhos ficam visíveis. O tema fica em texto simples para desenhar a tela inicial de senha. Conteúdo aberto pode permanecer na memória. Não houve auditoria independente.

O Windows Hello é opcional para desbloquear uma sessão já aberta no Windows. O Mac usa a senha do diário. A opção de ocultar prévias muda apenas a lista de entradas. Para interromper a leitura, bloqueie a janela.

## Transferir ou recuperar um diário

1. No computador de origem, abra **Preferências → Backups → Criar backup protegido**. Guarde o arquivo em uma unidade externa e faça a verificação com a senha atual.
2. No destino, abra o aplicativo. Se for a primeira abertura, configure uma senha inicial. Se já houver registros, crie uma cópia separada antes de prosseguir.
3. Escolha **Restaurar backup**, selecione o arquivo e use a senha que estava em vigor na criação dele. Confirme a substituição e reabra o aplicativo com a senha da cópia.
4. Confira textos, fotos e anexos antes de apagar qualquer arquivo de origem. Revise a pasta de backup no destino, especialmente ao trocar de sistema.

Na primeira abertura do dia com registros existentes, o app tenta criar uma cópia automática. A pasta padrão mantém as três mais recentes. Em uma pasta personalizada, gerencie o espaço manualmente. Uma cópia no mesmo disco não protege contra perda do dispositivo.

O histórico de cada entrada preserva até 20 versões do título e do texto. Ele não recupera anexos removidos. PDFs, textos e anexos exportados ficam sem criptografia. A importação do Day One lê textos de JSON descompactado, datas, favoritos e etiquetas compatíveis. Não traz os arquivos de mídia.
