# Privacidade

> 🇬🇧 [Read in English](PRIVACY.md)

O ordo lê os seus documentos. Este documento diz exatamente o que ele guarda, o
que ele envia, e como fazer isso parar.

Tudo aqui é verificável. Onde uma afirmação pode ser conferida com um comando, o
comando está escrito.

## O que sai desta máquina

**Por padrão: nada.** O ordo lê o documento nesta máquina para separá-lo pelas
palavras que estão nele. Nenhum modelo é consultado até você ligar o `[classify]`, e
com ele desligado o ordo não abre socket nenhum.

Para o ordo não ler os seus documentos de jeito nenhum, ponha `enabled = false` em
`[extract]`. Os arquivos passam a ser separados só pelas suas regras, por nome, tipo e
tamanho, e o resto espera na triagem. O ordo ainda calcula o SHA-256 de um arquivo que
planeja mover, e não guarda nada do que o arquivo diz.

| Configuração | O que sai |
|---|---|
| `[classify] enabled = false` (padrão) | Nada. |
| `[extract] enabled = false` | Nada, mesmo com o `[classify]` ligado: o ordo não lê o que os seus arquivos dizem, e nenhum modelo é consultado, nem aqui nem fora. |
| `provider = "local"` | Nada sai da máquina. O Ollama escuta em loopback, e um provedor `local` apontado para outro lugar é erro de configuração. |
| `provider = "remote"` | Os quatro campos abaixo, redigidos, para o host que você nomeou — e só depois de você ter rodado `ordo consent`. |

O `remote` também pode apontar para um servidor neste computador. Esse servidor
pode repassar o texto para outro, e o ordo não tem como saber: ele só enxerga o
primeiro. O `ordo consent` e o `ordo doctor` avisam quando o endereço é deste
computador.

Para um provedor remoto, uma requisição por arquivo que nem uma regra nem as
palavras dele decidiram:

| Enviado | Não enviado |
|---|---|
| O nome do arquivo | O arquivo em si, nunca |
| O tipo de mídia e o tamanho em bytes | O caminho completo |
| Um trecho do texto, limitado a `[extract] max_chars` (4000) | Qualquer coisa além desse teto |
| Metadados que o extrator leu — título e autor de um documento, câmera de uma foto | Sua configuração, seu histórico, seus outros arquivos |

**Binário nunca é encaminhado para nada.** Parsers externos rodam na sua
máquina, confinados; só o texto que eles produzem pode viajar, e só depois da
redação.

Veja com os seus próprios olhos, antes de concordar com qualquer coisa:

```bash
ordo extract --redact ~/Documentos/o-mais-sensivel-que-voce-tiver.pdf
```

## Consentimento

Um provedor remoto não roda sem um registro da sua concordância.

O `ordo consent` mostra um painel nomeando o host, o modelo, a lista de campos e
o teto de caracteres, e então pede que você digite `agree`. Não existe `--yes`:
consentimento que um script concede no seu lugar não é consentimento.

O registro fica em `consent.json` no seu diretório de estado, modo `0600`. Você
pode ler com `cat` e revogar com `rm`, ou:

```bash
ordo consent --show      # com o que você concordou, e se ainda vale
ordo consent --revoke    # retira; um provedor remoto passa a recusar rodar
```

**Ele deixa de valer quando deixa de ser verdade.** Trocar o provedor, o host, o
modelo, a lista de campos ou a versão destes termos invalida o registro, e o
ordo diz qual deles mudou. Aumentar o `[extract] max_chars` também invalida —
mandar oito vezes mais de cada documento sob um painel que prometia 4000
caracteres não seria aquilo com que você concordou. Diminuir não invalida: é
menos do que foi acordado.

## O que a redação remove

Antes de qualquer trecho chegar a um provedor remoto — e ao local também, se
você marcar `[privacy] redact_local = true` — isto vira placeholder tipado, no
trecho, no nome do arquivo e nos metadados.

| Placeholder | O que era | Como é reconhecido |
|---|---|---|
| `[CPF]` | CPF | Dois dígitos verificadores mod 11 |
| `[CNPJ]` | CNPJ, só com números ou com letras | Dois dígitos verificadores mod 11 |
| `[CARD]` | Cartão de pagamento | Luhn |
| `[IBAN]` | Conta bancária | Mod 97, ISO 13616 |
| `[PHONE]` | Telefone brasileiro | DDD que existe, 10 ou 11 dígitos |
| `[EMAIL]` | Endereço de e-mail, com ou sem acento | Formato, em letras latinas, gregas ou cirílicas |
| `[CEP]` | CEP | Formato, só na forma com hífen |
| `[PIX]` | Chave PIX aleatória | UUID com `pix` por perto |
| `[TOKEN]` | Chave de API, JWT, segredo | Prefixo emitido, formato JWT, entropia alta, ou a parte antes do `@` em um endereço da web, desde que não haja `/`, `?` ou `#` escritos assim nela |

O placeholder é tipado de propósito. `[CNPJ]` diz ao classificador que o
documento cita uma inscrição de empresa — que é justamente o sinal que separa
uma nota fiscal de um holerite — sem revelar qual empresa. Não há numeração,
então duas ocorrências do mesmo valor não são ligáveis entre si.

Caracteres que ninguém vê, como o espaço de largura zero, são apagados antes da
busca, então um deles no meio de um número ou colado nele não o esconde. O
arquivo no disco mantém o nome. Quando o `max_chars`, ou outro limite de
leitura, cortaria um texto no meio de um desses valores, o texto termina antes
dele.

### O que ela não remove

**Nomes.** O ordo não tem detector para "Ana Paula Ribeiro". Pegar nomes exige
um léxico, e um léxico com um buraco falha em silêncio, que é a pior propriedade
que um controle de privacidade pode ter. É melhor dizer isso a você do que
insinuar uma proteção que não existe.

**Qualquer coisa cujo dígito verificador não fecha.** Um número de nota fiscal
de onze dígitos é indistinguível de um CPF pelo formato e distinguível pela
aritmética, então o padrão apenas propõe e o checksum decide. É isso que impede
a redação de comer o sentido de um recibo — e significa que um identificador
escrito numa forma que o ordo não reconhece vai sobreviver.

**Um cartão ou um IBAN escrito de um jeito incomum.** Um cartão é achado com um
espaço ou um hífen entre os grupos, ou sem nada entre eles; não com quebra de
linha, tabulação, pontos ou dois espaços ali. Um IBAN não é achado com hífens, nem
com uma letra maiúscula colada antes ou uma maiúscula ou um dígito colado depois. Ao
lado de outro número, um cartão só é achado se os grupos são os impressos nos
cartões (4-4-4-4, 4-4-4-4-3, 4-6-5 ou 4-6-4), se começa como os cartões começam
hoje e se não está dentro de uma fila longa de grupos de quatro dígitos. Por isso,
três ou mais cartões na mesma linha, cada um seguido de quatro dígitos, costumam
deixar um ou mais à vista. Ao lado de uma palavra em maiúsculas ou de
outro número, um IBAN só é achado se o país está no registro da ISO 13616.

**Alguns números que não são cartões saem.** Um em cada dez números do tamanho
certo fecha com Luhn por acaso, então uma tabela de números de quatro dígitos com
um espaço entre eles, ou a chave de acesso de uma nota fiscal, pode perder alguns
para `[CARD]`.

**Datas, valores e endereços.** Costumam ser exatamente o que torna um documento
classificável.

## O que o ordo guarda, e onde

Duas tabelas SQLite no seu diretório de estado
(`~/.local/share/ordo/journal.sqlite3` por padrão), e nada além disso. **Não
existe log em lugar nenhum do ordo**: nenhum arquivo de log, nenhum syslog,
nenhuma telemetria. Nada é enviado para nós, porque não existe um "nós" para
onde enviar.

Só o seu usuário consegue ler: o diretório é `0700`, e o banco e os dois arquivos
que o SQLite mantém ao lado dele são `0600`, seja qual for a sua umask. Se você
apontar o ordo para um diretório que já existe, as permissões dele são escolha
sua e o ordo não mexe nelas; os arquivos são `0600` ali também.

**`operations`** — uma linha por decisão, e a fonte da verdade do `ordo undo`.

| Dados pessoais que guarda | |
|---|---|
| `source_path`, `source_name`, `planned_path`, `applied_path`, `trash_path` | Caminhos completos e nomes de arquivo |
| `reasoning` | A frase do modelo sobre o documento. Desliga com `[privacy] keep_reasoning = false` |
| `decision_detail`, `error` | Por que uma camada decidiu, com as palavras que ela conhecia no documento ("Passaporte", "Total a pagar"). Elas vêm de listas que acompanham o ordo, feitas sem nomes de pessoas, e mensagens de falha, que podem embutir caminhos |
| `content_hash`, `size_bytes`, `mtime_ns` | Impressões digitais do conteúdo |

**`classifications`** — respostas lembradas, para que o mesmo conteúdo nunca
seja pago duas vezes. Guarda `reasoning`, `title_slug` e `doc_date`. **Nenhum
caminho, nenhum nome de arquivo, e nunca o trecho** — o trecho não é armazenado
em lugar nenhum, em momento nenhum.

Fora do banco, o ordo escreve arquivos `.trashinfo` para tudo que manda para a
lixeira, como a especificação freedesktop exige. Eles contêm o caminho absoluto
original do arquivo, e são o que permite ao seu gerenciador de arquivos
restaurar.

## Apagando

```bash
ordo purge                       # relata o que existe; não apaga nada
ordo purge --older-than 180      # aplica a sua janela de retenção agora; 1 dia ou mais
ordo purge --all                 # apaga toda operação e toda resposta lembrada
```

O purge leva as duas tabelas numa transação só: apagar o histórico e manter a
prosa do modelo sobre esses mesmos documentos seria um purge que mente.

**Ele recusa enquanto houver operação em andamento.** Aquela linha é a única
coisa entre uma movimentação pela metade e um arquivo perdido. Rode `ordo
doctor` para reconciliar, e então purgue.

**O que o purge deliberadamente não toca**, e diz em voz alta toda vez que roda:

| Não tocado | Por quê |
|---|---|
| A lixeira | O `.trashinfo` guarda os caminhos originais, e apagá-los quebraria a restauração pelo gerenciador de arquivos — trocaria uma rede de segurança real por um ganho de privacidade que os próprios arquivos não entregam |
| Os arquivos organizados | Os nomes vieram do slug do classificador, então um nome de arquivo pode descrever o que um documento é |
| O registro de consentimento | O purge apaga o que o ordo sabe sobre os seus documentos; retirar a permissão é `ordo consent --revoke` |
| O `config.toml` | Suas categorias e destinos, que você escreveu |

A retenção roda sozinha: operações que terminaram há mais de `[journal]
retention_days` (180) dias são removidas pelo `ordo run`, pelo `ordo scan` e
pelo `ordo doctor`. Nunca por um comando que só lê. O `ordo gui` registra os
movimentos que você aprova ou recusa, mas não o plano que mostra, e só remove operações antigas quando há um modelo ligado, porque
aí as respostas dele podem ser guardadas. Os dias contam de quando o
arquivo foi movido, ou de quando você desfez ou recusou a movimentação. Sem essa
data, contam de quando a operação foi registrada. Isso inclui os planos que o
`ordo scan` registra sem mover nada. Uma operação que espera a sua aprovação
nunca é removida assim.

## Levando uma cópia

```bash
ordo export                              # um documento JSON, na saída padrão
ordo export --output ~/ordo-export.json  # gravado com modo 0600
ordo export --redact                     # seguro para anexar a um relatório de bug
```

A exportação é tudo que está registrado — cada operação, cada resposta lembrada,
e o seu registro de consentimento — do mais antigo para o mais novo. Ela não é
redigida por padrão, porque uma exportação dos seus próprios dados deve ser
completa. O `--redact` existe para quando você vai entregá-la a outra pessoa.

## Base legal

O ordo roda no seu computador, sob o seu controle, sobre os seus próprios
arquivos. Não há serviço, não há conta e não há operador. Para a LGPD e para o
GDPR, você é o controlador dos seus próprios dados e o ordo é uma ferramenta que
você executa — a mesma relação que você tem com um editor de texto.

Se você configurar um provedor remoto, esse provedor passa a ser um controlador
separado daquilo que você mandar para ele, sob os termos dele. O ordo mostra
exatamente o que sairia e pede que você concorde antes; o que acontece depois é
política daquele provedor, e o ordo não pode prometer nada a respeito.

## Relatando um problema

Se o ordo vazar algo que este documento diz que ele não vaza, isso é um bug de
segurança. Abra uma issue em <https://github.com/Gabrielbprado/ordo/issues> — e se o
relato for incluir uma exportação, rode `ordo export --redact` antes.
