# ordo

Organização automática, auditável e reversível de arquivos baixados no Linux.

> 🇬🇧 [Read in English](README.md)

A `~/Downloads` vira um cemitério. Regras por extensão resolvem parte, mas
`documento_final_v2(3).pdf` não diz nada. Um LLM que lê o conteúdo classifica
corretamente — e um LLM é não-determinístico, o que faz dele uma coisa perigosa
de se colocar no comando de mover seus arquivos.

**A tese do ordo: o LLM é um classificador restrito, nunca um agente com
autoridade sobre o filesystem.** Ele escolhe dentro de um conjunto fechado de
destinos e preenche campos estruturados. Toda decisão sobre onde os bytes de
fato caem no disco é tomada por código determinístico, auditável e reversível.

## Status

Em desenvolvimento inicial. **As fases 1 a 4 estão prontas, e metade da fase
5.** O ordo organiza arquivos pelas regras que você escrever, registra cada
decisão e reverte qualquer uma delas; separa documentos comuns, em português e em
inglês, pelas palavras que estão neles, sem baixar modelo, e deixa os recibos na
triagem, porque uma conta não paga arquivada como recibo é uma conta esquecida;
lê um trecho limitado e higienizado de um PDF, de um documento, de um arquivo
comprimido ou dos metadados de uma foto; consegue perguntar a um modelo onde um
arquivo pertence quando nem uma regra nem essas palavras decidiram; retira dados
pessoais de tudo que sai da máquina — coisa que ele não faz sem o seu
consentimento gravado; e consegue enfileirar cada movimentação para a
sua aprovação, uma de cada vez. O daemon que vigia pastas continuamente é o que
falta da fase 5.

## Garantias de projeto

- **Nada é sobrescrito.** Colisão de nome ganha sufixo incremental; conteúdo
  idêntico é deduplicado em vez de copiado.
- **Nada é removido antes de o conteúdo ser encontrado no destino.** Uma cópia
  repetida vai para a lixeira XDG, então o seu gerenciador de arquivos consegue
  restaurar. Quando um arquivo vai para outro disco, o original só sai depois de a
  cópia ser conferida. Se você configurar `duplicate_disposal = "unlink"`, uma
  cópia repetida no mesmo dispositivo do outro arquivo é apagada de vez e o `ordo
  undo` não consegue trazê-la de volta. Em outro dispositivo ela ainda vai para a
  lixeira.
- **Toda escrita passa por uma whitelist.** Caminhos fora das raízes
  configuradas, e uma lista de zonas proibidas hard-coded, são rejeitados antes
  de qualquer syscall tocar neles.
- **Toda operação é registrada e reversível**, menos a cópia repetida apagada com
  `"unlink"`. O `ordo undo` confere o hash do arquivo antes de reverter.
- **Modo shadow por padrão.** Na primeira execução o ordo só registra o que
  *faria*. Ele precisa merecer autonomia.
- **Ele consegue perguntar antes de mover.** O modo assistido enfileira cada
  movimentação; o `ordo review` mostra o que ele decidiu e por quê, um arquivo
  de cada vez. O arquivo é relido e reconferido na hora em que você aprova, não
  na hora em que ele entrou na fila — e um *não* fica registrado no modo
  assistido, então a mesma movimentação não é proposta de novo (no modo `auto`,
  esses arquivos são movidos mesmo assim).
- **Só texto sai de um arquivo.** A extração tem teto de 4000 caracteres, os
  parsers externos rodam com limites de memória, CPU e relógio numa sessão
  própria, e um binário nunca é encaminhado a lugar nenhum.
- **O modelo escolhe de uma lista fechada.** Ele escolhe uma das categorias que
  você declarou, ou triagem. Não pode nomear um caminho, não pode compor um
  nome de arquivo e não pode causar uma escrita — uma pasta que não existe é
  erro de validação, não arquivo no lugar errado.
- **Dado pessoal é retirado antes de qualquer coisa sair.** CPF, CNPJ, cartão,
  telefone, e-mail, chave PIX e token de API viram placeholders tipados — e só
  quando o dígito verificador fecha, então número de nota fiscal continua sendo
  número de nota fiscal. Não dá para desligar isso num provedor remoto.
- **Local-first, e um provedor remoto tem que pedir.** Nada sai da sua máquina
  a menos que você configure um e digite a sua concordância num painel que
  nomeia o host, o modelo e cada campo. Retire com um comando.
- **Você pode levar tudo, ou apagar tudo.** O `ordo export` grava tudo que está
  registrado; o `ordo purge` apaga, e diz o que deliberadamente não tocou.

## Começando

Para instalar, o ordo precisa do `git` e de `pipx` ou `uv`. No Ubuntu 24.04:

```bash
sudo apt update && sudo apt install git pipx
pipx ensurepath
pipx install git+https://github.com/Gabrielbprado/ordo
```

Depois, abra um terminal novo, onde o `ordo` é encontrado.

Se você já tem o `uv`, use isto no lugar do `pipx`:
`uv tool install git+https://github.com/Gabrielbprado/ordo`.

**`ordo: command not found`, ou "comando não encontrado"?** Abra outro terminal. Se
não bastar, saia da sessão e entre de novo.

Este projeto ainda não está no PyPI: o nome dele lá será `ordo-files`, porque
o `ordo` que você encontraria hoje é um projeto sem relação com este.

```bash
ordo init                 # assistente: detecta suas pastas, gera uma config comentada
ordo doctor               # verifica dependências, permissões e configuração
ordo scan ~/Downloads     # mostra o plano inteiro; sem --apply, nada é movido
ordo extract ~/Downloads/nota.pdf   # exatamente o que um classificador veria
```

Para ler PDFs, o ordo usa dois programas que o seu sistema talvez ainda não
tenha: o `pdftotext`, para o texto de um PDF, e o `tesseract`, para páginas
digitalizadas. Sem o `pdftotext`, um PDF vai para a triagem, a não ser que uma
regra sua case com ele. Sem o `tesseract`, isso acontece só com os PDFs
digitalizados. O `ordo doctor` diz qual deles está faltando.

```bash
sudo apt install poppler-utils tesseract-ocr tesseract-ocr-por     # Debian/Ubuntu
sudo dnf install poppler-utils tesseract tesseract-langpack-por    # Fedora
```

Um PDF digitalizado pode levar até 10 segundos, e o `ordo scan` e o `ordo run`
mostram qual arquivo estão lendo. Para não ler PDFs digitalizados, ponha
`disabled_extractors = ["ocr"]` em `[extract]` na configuração.

Depois, quando você confiar:

Troque `mode = "shadow"` por `mode = "assisted"` em `~/.config/ordo/config.toml`.
O ordo começa só anotando e, enquanto você não trocar, nem o `--apply` move nada.
No modo assistido, o `--apply` põe cada movimentação numa fila e o `ordo review`
pergunta uma por uma. Com `"auto"`, o ordo move sem perguntar.

```bash
ordo scan ~/Downloads --apply   # põe as movimentações na fila
ordo review               # pergunta arquivo por arquivo: [a]provar [r]ecusar [s]pular [q]sair
ordo history              # cada decisão, da mais recente para a mais antiga
ordo explain 3            # qual camada decidiu, com que entrada e por quê
ordo undo --last          # devolve só o último arquivo movido
ordo undo --since 1h      # devolve tudo que foi movido na última hora
ordo stats                # qual camada está fazendo o trabalho
```

Prefere uma janela? O `ordo gui` abre uma em que você escolhe a pasta e vê o
mesmo plano do `ordo scan`: cada arquivo, o nome novo, para onde iria e por quê.
Você aprova ou recusa os movimentos ali, um por vez ou vários que você
selecionar, e um arquivo só se move quando você aprova, em qualquer modo. Um
movimento com aviso nunca é aprovado junto com outros: você responde a ele
sozinho. Se você ainda não rodou o `ordo init`, a janela primeiro pergunta que
pasta olhar e para onde vão os arquivos organizados, e cria a configuração
quando você aperta **Create**. O botão **History** mostra o que o ordo fez, na
janela ou no terminal, e o **Undo** devolve o arquivo da linha escolhida, um por
vez. Para desfazer vários de uma vez, use o `ordo undo` no terminal. Os textos da
janela estão em inglês. Ela é opcional e precisa do Qt, que a instalação normal
não traz: com `pipx` no Ubuntu 24.04, o ordo ocupa 29 MB em disco sem a janela e
276 MB com ela.

```bash
# --force põe a janela no ordo que você instalou acima; do zero, tire essa opção
pipx install --force "ordo-files[gui] @ git+https://github.com/Gabrielbprado/ordo"
# ou: uv tool install "ordo-files[gui] @ git+https://github.com/Gabrielbprado/ordo"
ordo gui
```

Para abrir pelo menu de aplicativos, sem terminal, rode
`ordo gui --add-to-menu`. O `ordo gui --remove-from-menu` tira do menu; rode esse
comando antes de desinstalar o ordo.

Só em X11, a janela também precisa do `libxcb-cursor0`: `sudo apt install libxcb-cursor0`.

O `ordo review` também mostra a fila, ou devolve um arquivo a ela:

```bash
ordo review --list        # o que está esperando por você, e o que ainda vale
ordo review --requeue 3   # devolve à fila uma que você recusou
```

E se você decidir usar um modelo que não está na sua máquina:

```bash
ordo extract --redact ~/Documentos/sensivel.pdf   # o que sairia, exatamente
ordo consent                                      # o painel, e uma concordância digitada
ordo purge                                        # o que está registrado, e como apagar
```

## Documentação

| Documento | Conteúdo |
|---|---|
| [`CONFIG.md`](CONFIG.md) | Cada chave de configuração |
| [`PRIVACIDADE.md`](PRIVACIDADE.md) · [`PRIVACY.md`](PRIVACY.md) | O que é guardado, o que é enviado, e como apagar |
| [`SECURITY.md`](SECURITY.md) | O modelo de ameaças, e como relatar uma vulnerabilidade |

`ARCHITECTURE.md` e `CONTRIBUTING.md` chegam nas fases seguintes, junto das
funcionalidades que descrevem.

## Idioma

A interface de linha de comando é em inglês, igual às mensagens que as camadas
internas gravam no histórico. A documentação voltada ao usuário é bilíngue.

## Licença

Apache-2.0. Veja [`LICENSE`](LICENSE) e [`NOTICE`](NOTICE).
