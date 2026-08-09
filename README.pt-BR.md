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

Em desenvolvimento inicial. **As fases 1 a 3 estão prontas.** O ordo organiza
arquivos pelas regras que você escrever, registra cada decisão e reverte
qualquer uma delas; lê um trecho limitado e higienizado de um PDF, de um
documento, de um arquivo comprimido ou dos metadados de uma foto; e consegue
perguntar a um modelo local onde um arquivo pertence quando nenhuma regra
casou. Tudo roda na sua máquina. Redação de dados pessoais e consentimento para
provedores remotos chegam na fase 4 — que é por que ainda não existe provedor
remoto.

## Garantias de projeto

- **Nada é sobrescrito.** Colisão de nome ganha sufixo incremental; conteúdo
  idêntico é deduplicado em vez de copiado.
- **Nada é apagado de verdade.** Toda remoção vai para a lixeira XDG, então o
  seu gerenciador de arquivos consegue restaurar.
- **Toda escrita passa por uma whitelist.** Caminhos fora das raízes
  configuradas, e uma lista de zonas proibidas hard-coded, são rejeitados antes
  de qualquer syscall tocar neles.
- **Toda operação é registrada e reversível.** O `ordo undo` confere o hash do
  arquivo antes de reverter.
- **Modo shadow por padrão.** Na primeira execução o ordo só registra o que
  *faria*. Ele precisa merecer autonomia.
- **Só texto sai de um arquivo.** A extração tem teto de 4000 caracteres, os
  parsers externos rodam com limites de memória, CPU e relógio numa sessão
  própria, e um binário nunca é encaminhado a lugar nenhum.
- **O modelo escolhe de uma lista fechada.** Ele escolhe uma das categorias que
  você declarou, ou triagem. Não pode nomear um caminho, não pode compor um
  nome de arquivo e não pode causar uma escrita — uma pasta que não existe é
  erro de validação, não arquivo no lugar errado.
- **Local-first.** Nada sai da sua máquina a menos que você configure
  explicitamente um provedor remoto e consinta com isso.

## Começando

```bash
uv tool install ordo
ordo init                 # assistente: detecta suas pastas, gera uma config comentada
ordo doctor               # verifica dependências, permissões e configuração
ordo scan ~/Downloads     # mostra o plano inteiro; sem --apply, nada é movido
ordo extract ~/Downloads/nota.pdf   # exatamente o que um classificador veria
```

Depois, quando você confiar:

```bash
ordo scan ~/Downloads --apply
ordo history              # cada decisão, da mais recente para a mais antiga
ordo explain 3            # qual camada decidiu, com que entrada e por quê
ordo undo --last          # confere o hash antes de reverter
ordo stats                # qual camada está fazendo o trabalho
```

## Documentação

| Documento | Conteúdo |
|---|---|
| [`CONFIG.md`](CONFIG.md) | Cada chave de configuração |

`ARCHITECTURE.md`, `PRIVACY.md`/`PRIVACIDADE.md`, `SECURITY.md` e
`CONTRIBUTING.md` chegam nas fases seguintes, junto das funcionalidades que
descrevem.

## Idioma

A interface de linha de comando é em inglês, igual às mensagens que as camadas
internas gravam no histórico. A documentação voltada ao usuário é bilíngue.

## Licença

Apache-2.0. Veja [`LICENSE`](LICENSE) e [`NOTICE`](NOTICE).
