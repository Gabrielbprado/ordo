"""Brazilian Portuguese documents to tune a classifier on.

The other half is in `held_out_pt.py`.  Whoever writes a classifier may read this module and
must not read that one: see "The criterion" in bench/README.md.
"""

from __future__ import annotations

import datetime as dt
import random

from bench.corpus import noise, pools
from bench.corpus.api import TRIAGE, Doc, Lang, Template
from bench.corpus.pools import maybe, page

_PT: Lang = "pt"


def _brl(cents: int) -> str:
    return pools.money(cents, "br")


def _day(day: dt.date) -> str:
    return pools.date_text(day, "br")


# --- receipts ------------------------------------------------------------------------------

_GOODS = (
    ("CADEIRA ESCRITORIO GIRATORIA PRETA", 48990),
    ("MONITOR LED 24 POL FULL HD", 79900),
    ("CABO HDMI 2M", 2990),
    ("FURADEIRA IMPACTO 650W 220V", 25990),
    ("JOGO DE PANELAS 5 PECAS", 31900),
    ("TINTA ACRILICA BRANCA 18L", 28950),
    ("LUMINARIA LED EMBUTIR 18W", 3790),
    ("TECLADO SEM FIO ABNT2", 11990),
)


def _danfe(rng: random.Random) -> Doc:
    day = pools.date(rng)
    seller, buyer = pools.address(rng, "br"), pools.address(rng, "br")
    items = [
        (name, rng.randint(1, 4), price) for name, price in rng.sample(_GOODS, rng.randint(1, 5))
    ]
    goods = sum(count * price for _, count, price in items)
    freight = rng.choice((0, 0, 1990, 4500))
    number = f"{rng.randint(1, 999):03d}.{pools.digits(rng, 3)}"
    issuer = "\n".join(
        (pools.company(rng, "br").upper(), *seller.lines, f"Fone: {pools.phone(rng, 'br')}")
    )
    title = "\n".join(
        (
            "DANFE",
            "Documento Auxiliar da Nota Fiscal Eletrônica",
            f"0 - ENTRADA  1 - SAÍDA   {rng.choice('01')}",
            f"Nº {number}  SÉRIE {rng.randint(1, 5)}",
            "FOLHA 1/1",
        )
    )
    rows = [["CÓDIGO", "DESCRIÇÃO DO PRODUTO", "NCM", "CFOP", "UN", "QTD", "V. UNIT", "V. TOTAL"]]
    for name, count, price in items:
        rows.append(
            [
                pools.digits(rng, 5),
                name,
                pools.digits(rng, 8),
                rng.choice(("5102", "6102", "5405")),
                "UN",
                str(count),
                pools.money(price, "br", symbol=False),
                pools.money(count * price, "br", symbol=False),
            ]
        )
    stub = (
        f"RECEBEMOS DE {pools.brand(rng, 'br').upper()} OS PRODUTOS CONSTANTES DA NOTA FISCAL INDICADA AO LADO\n"
        "DATA DE RECEBIMENTO   IDENTIFICAÇÃO E ASSINATURA DO RECEBEDOR"
    )
    totals = pools.columns(
        [
            ["VALOR DO FRETE", "VALOR TOTAL DOS PRODUTOS", "VALOR TOTAL DA NOTA"],
            [pools.money(part, "br", symbol=False) for part in (freight, goods, goods + freight)],
        ]
    )
    text = page(
        maybe(rng, 0.7, stub),
        pools.side_by_side(issuer, title, gap=10),
        "CHAVE DE ACESSO\n" + " ".join(pools.digits(rng, 4) for _ in range(11)),
        f"NATUREZA DA OPERAÇÃO\n{rng.choice(('VENDA DE MERCADORIA', 'VENDA A CONSUMIDOR FINAL'))}\n"
        f"PROTOCOLO DE AUTORIZAÇÃO DE USO  {pools.digits(rng, 15)}  CNPJ {pools.cnpj(rng)}",
        f"DESTINATÁRIO / REMETENTE\n{pools.person(rng, 'br')}  CPF {pools.cpf(rng)}  DATA DA EMISSÃO {_day(day)}\n{buyer}",
        "CÁLCULO DO IMPOSTO\n" + totals,
        "DADOS DOS PRODUTOS / SERVIÇOS\n" + pools.columns(rows, gap=2),
        maybe(
            rng,
            0.6,
            f"DADOS ADICIONAIS\nPedido {pools.reference(rng, day.year)}. Pagamento: cartão de crédito.",
        ),
    )
    return Doc(
        text, pools.filename(rng, _PT, rng.choice(("nota fiscal", "danfe", f"NF-e {number}")))
    )


def _pix(rng: random.Random) -> Doc:
    day = pools.date(rng)
    payer, payee = pools.person(rng, "br"), rng.choice((pools.person, pools.company))(rng, "br")
    label = rng.choice(
        (
            "Comprovante de transferência",
            "Comprovante de Pix",
            "Pix enviado",
            "Transferência realizada",
        )
    )
    sides = [
        f"{rng.choice(('Destino', 'Para', 'Quem recebeu'))}\nNome {payee}\nCPF/CNPJ ***.{pools.digits(rng, 3)}.{pools.digits(rng, 3)}-**\n"
        f"Instituição Banco {pools.brand(rng, 'br')} S.A.",
        f"{rng.choice(('Origem', 'De', 'Quem pagou'))}\nNome {payer}\nInstituição {pools.brand(rng, 'br')} Pagamentos",
    ]
    rng.shuffle(sides)
    text = page(
        f"{label}\n{_day(day)} às {rng.randrange(24):02d}:{rng.randrange(60):02d}",
        f"{rng.choice(('Valor', 'Valor pago', 'Valor da transferência'))}\n{_brl(rng.randint(500, 300000))}",
        *sides,
        maybe(
            rng,
            0.3,
            f"Descrição\n{rng.choice(('almoço', 'aluguel', 'presente', 'conserto do carro'))}",
        ),
        f"ID da transação\nE{pools.digits(rng, 26)}",
    )
    return Doc(
        text, pools.filename(rng, _PT, rng.choice(("comprovante pix", "comprovante transferencia")))
    )


# --- bills ---------------------------------------------------------------------------------


def _energy_bill(rng: random.Random) -> Doc:
    company = f"{pools.brand(rng, 'br')} {rng.choice(('Energia', 'Distribuição de Energia', 'Elétrica'))} S.A."
    issued = pools.date(rng)
    due = issued + dt.timedelta(days=rng.randint(8, 20))
    used = rng.randint(80, 620)
    energy, light = used * rng.randint(70, 105), rng.randint(900, 4500)
    total = energy + light
    before = rng.randint(1000, 60000)
    customer = "\n".join((pools.person(rng, "br").upper(), *pools.address(rng, "br").lines))
    facts = pools.columns(
        [
            [
                rng.choice(("Mês de referência", "Referência", "Conta do mês")),
                rng.choice(("Vencimento", "Data de vencimento")),
                rng.choice(("Total a pagar", "Valor a pagar")),
            ],
            [pools.date_text(issued, "br", "month"), _day(due), _brl(total)],
        ]
    )
    furniture = [
        f"Leitura anterior {before}   Leitura atual {before + used}   Consumo {used} kWh",
        maybe(
            rng,
            0.5,
            "Histórico de consumo (kWh)\n"
            + "  ".join(str(used + rng.randint(-60, 60)) for _ in range(6)),
        ),
        maybe(
            rng,
            0.5,
            f"Bandeira tarifária: {rng.choice(('verde', 'amarela', 'vermelha patamar 1'))}",
        ),
        maybe(rng, 0.4, "O atraso no pagamento gera multa de 2% e juros de mora de 1% ao mês."),
        maybe(rng, 0.3, "Não constam débitos anteriores nesta unidade consumidora."),
    ]
    rng.shuffle(furniture)
    text = page(
        f"{company}\nCNPJ {pools.cnpj(rng)}\n{rng.choice(('Conta de energia elétrica', 'Nota Fiscal / Conta de Energia Elétrica'))}",
        customer + f"\nUnidade consumidora: {pools.digits(rng, 10)}",
        facts,
        "Descrição do faturamento\n"
        + pools.columns(
            [
                ["Energia elétrica", _brl(energy)],
                ["Contribuição de iluminação pública", _brl(light)],
                ["Total", _brl(total)],
            ],
            align="lr",
        ),
        *furniture,
        pools.linha_digitavel(rng, utility=True),
    )
    return Doc(
        text,
        pools.filename(
            rng, _PT, rng.choice(("conta de luz", f"energia {issued:%m-%Y}", "fatura energia"))
        ),
    )


def _bank_slip(rng: random.Random) -> Doc:
    issued = pools.date(rng)
    due = issued + dt.timedelta(days=rng.randint(3, 30))
    line, amount = pools.linha_digitavel(rng), _brl(rng.randint(4000, 250000))
    branch, account = pools.bank_account(rng, "br")
    payee, payer = pools.company(rng, "br"), pools.person(rng, "br")
    bank = f"Banco {pools.brand(rng, 'br')} S.A.  | {pools.digits(rng, 3)}-{rng.randrange(10)} |  {line}"
    details = pools.columns(
        [
            ["Local de pagamento", "Vencimento"],
            [
                rng.choice(
                    (
                        "Pagável em qualquer banco até o vencimento",
                        "PAGÁVEL PREFERENCIALMENTE NAS AGÊNCIAS DO BANCO",
                    )
                ),
                _day(due),
            ],
            [rng.choice(("Beneficiário", "Cedente")), "Agência/Código beneficiário"],
            [f"{payee}  CNPJ {pools.cnpj(rng)}", f"{branch}/{account}"],
            ["Data do documento   Nº do documento   Espécie doc.   Aceite", "Nosso número"],
            [f"{_day(issued)}   {pools.digits(rng, 7)}   DM   N", pools.digits(rng, 8)],
            ["Espécie   Quantidade   Carteira", "(=) Valor do documento"],
            [f"R$   -   {rng.choice(('17', '109', '18', '101'))}", amount],
        ]
    )
    orders = rng.sample(
        (
            "Após o vencimento cobrar multa de 2%.",
            "Juros de 0,033% ao dia.",
            "Não receber após 30 dias do vencimento.",
            "Sujeito a protesto após 5 dias.",
        ),
        rng.randint(1, 3),
    )
    text = page(
        maybe(
            rng,
            0.7,
            f"Recibo do Pagador\n{payee}\nPagador: {payer}\nVencimento {_day(due)}   Valor {amount}",
        ),
        bank,
        details,
        "Instruções (texto de responsabilidade do beneficiário)\n" + "\n".join(orders),
        f"{rng.choice(('Pagador', 'Sacado'))}\n{payer} - CPF {pools.cpf(rng)}\n{pools.address(rng, 'br')}",
        "Autenticação mecânica - Ficha de Compensação",
    )
    return Doc(
        text,
        pools.filename(
            rng, _PT, rng.choice(("boleto", f"boleto {due:%d-%m-%Y}", "segunda via boleto"))
        ),
    )


# --- statements ----------------------------------------------------------------------------

_MOVES = (
    ("PIX RECEBIDO", 1),
    ("PIX ENVIADO", -1),
    ("COMPRA CARTAO DEBITO", -1),
    ("TED RECEBIDA", 1),
    ("PAGTO CONTA DE LUZ", -1),
    ("TARIFA PACOTE SERVICOS", -1),
    ("SALARIO", 1),
    ("SAQUE TERMINAL", -1),
    ("PAGAMENTO DE BOLETO", -1),
    ("RENDIMENTO", 1),
)


def _moves(rng: random.Random, start: dt.date, count: int) -> list[tuple[dt.date, str, int]]:
    days = sorted(rng.randrange(30) for _ in range(count))
    moves = []
    for offset in days:
        name, sign = rng.choice(_MOVES)
        moves.append((start + dt.timedelta(days=offset), name, sign * rng.randint(500, 280000)))
    return moves


def _bank_statement(rng: random.Random) -> Doc:
    start = pools.date(rng).replace(day=1)
    branch, account = pools.bank_account(rng, "br")
    balance = rng.randint(50000, 900000)
    rows = [
        [
            "Data",
            rng.choice(("Histórico", "Lançamento", "Descrição")),
            "Documento",
            "Valor (R$)",
            "Saldo (R$)",
        ]
    ]
    rows.append([_day(start), "SALDO ANTERIOR", "", "", pools.money(balance, "br", symbol=False)])
    for day, name, amount in _moves(rng, start, rng.randint(8, 24)):
        balance += amount
        rows.append(
            [
                _day(day),
                name,
                pools.digits(rng, 6),
                pools.money(amount, "br", symbol=False),
                pools.money(balance, "br", symbol=False),
            ]
        )
    text = page(
        f"Banco {pools.brand(rng, 'br')} S.A.\n{rng.choice(('Extrato de Conta Corrente', 'Extrato mensal', 'EXTRATO CONSOLIDADO'))}",
        f"Cliente: {pools.person(rng, 'br')}\nAgência: {branch}   Conta: {account}\n"
        f"Período: {_day(start)} a {_day(start + dt.timedelta(days=29))}",
        pools.columns(rows, align="lllrr", gap=3),
        f"Saldo final {_brl(balance)}",
        maybe(rng, 0.5, f"Limite de cheque especial {_brl(rng.randint(1, 20) * 50000)}"),
        maybe(rng, 0.5, f"SAC {pools.phone(rng, 'br')}. Ouvidoria {pools.phone(rng, 'br')}."),
    )
    return Doc(
        text,
        pools.filename(
            rng, _PT, rng.choice(("extrato", f"extrato {start:%m-%Y}", "extrato conta corrente"))
        ),
    )


def _statement_csv(rng: random.Random) -> Doc:
    start = pools.date(rng).replace(day=1)
    header = rng.choice(
        (
            "Data;Descrição;Valor;Saldo",
            "data,lancamento,valor,saldo",
            "Data;Histórico;Docto.;Crédito;Débito;Saldo",
        )
    )
    separator, wide = ("," if "," in header else ";"), "Docto." in header
    balance = rng.randint(10000, 500000)
    lines = [header]
    for day, name, amount in _moves(rng, start, rng.randint(10, 40)):
        balance += amount
        value, left = (
            f"{part / 100:.2f}" if separator == "," else pools.money(part, "br", symbol=False)
            for part in (amount, balance)
        )
        cells = (
            [pools.digits(rng, 6), *((value, "") if amount > 0 else ("", value))]
            if wide
            else [value]
        )
        lines.append(separator.join((_day(day), name, *cells, left)))
    return Doc("\n".join(lines), pools.filename(rng, _PT, "extrato conta", "csv"))


# --- contracts -----------------------------------------------------------------------------


def _lease(rng: random.Random) -> Doc:
    day = pools.date(rng)
    months, rent = rng.choice((12, 24, 30, 36)), rng.randint(9, 60) * 10000
    a, b = rng.choice((("LOCADOR", "LOCATÁRIO"), ("LOCADORA", "LOCATÁRIA")))
    clauses = [
        f"DO OBJETO. O imóvel situado em {pools.address(rng, 'br')} destina-se exclusivamente a fins residenciais.",
        f"DO PRAZO. A locação vigorará por {months} meses, com início em {_day(day)}, independentemente de aviso.",
        f"DO ALUGUEL. O aluguel mensal é de {_brl(rent)}, a ser pago até o dia {rng.choice((5, 10, 15))} de cada mês.",
        f"DO REAJUSTE. O valor será reajustado anualmente pelo {rng.choice(('IGP-M', 'IPCA'))}.",
    ]
    optional = [
        f"DA GARANTIA. {rng.choice(('O fiador responde solidariamente pelas obrigações.', 'É dada caução equivalente a três aluguéis.'))}",
        f"DA RESCISÃO. A devolução antecipada sujeita o {b} à multa de três aluguéis, proporcional ao tempo restante.",
        f"DAS BENFEITORIAS. Nenhuma benfeitoria será feita sem autorização escrita do {a}.",
        f"DOS ENCARGOS. Cabem ao {b} as contas de água, luz, gás, condomínio e IPTU.",
        "DA VISTORIA. O laudo de vistoria assinado pelas partes integra este instrumento.",
    ]
    clauses += rng.sample(optional, rng.randint(2, 5))
    style = rng.choice(("CLÁUSULA {n}ª - ", "Cláusula {n}. ", "{n}. "))
    place = pools.address(rng, "br").city
    text = page(
        rng.choice(
            (
                "CONTRATO DE LOCAÇÃO RESIDENCIAL",
                "INSTRUMENTO PARTICULAR DE CONTRATO DE LOCAÇÃO DE IMÓVEL",
            )
        ),
        f"{a}: {pools.person(rng, 'br')}, inscrito(a) no CPF sob nº {pools.cpf(rng)}.\n"
        f"{b}: {pools.person(rng, 'br')}, inscrito(a) no CPF sob nº {pools.cpf(rng)}.",
        "As partes acima identificadas têm entre si justo e contratado o seguinte:",
        *(style.format(n=n) + clause for n, clause in enumerate(clauses, 1)),
        f"Fica eleito o foro da comarca de {place}.",
        f"{place}, {pools.date_text(day, 'br', 'long')}.\n{a}\n{b}\nTestemunhas:",
    )
    return Doc(
        text,
        pools.filename(
            rng,
            _PT,
            rng.choice(("contrato de aluguel", "contrato locação")),
            rng.choice(("docx", "pdf")),
        ),
    )


def _service_contract(rng: random.Random) -> Doc:
    day = pools.date(rng)
    service = rng.choice(
        (
            "manutenção predial",
            "desenvolvimento de sistemas",
            "consultoria contábil",
            "limpeza e conservação",
            "design gráfico",
        )
    )
    price = rng.randint(8, 300) * 10000
    parties = (
        f"CONTRATANTE: {pools.company(rng, 'br')}, CNPJ {pools.cnpj(rng)}, com sede em {pools.address(rng, 'br')};",
        f"CONTRATADA: {pools.company(rng, 'br')}, CNPJ {pools.cnpj(rng)}, com sede em {pools.address(rng, 'br')}.",
    )
    clauses = [
        f"O presente contrato tem por objeto a prestação de serviços de {service} pela CONTRATADA à CONTRATANTE.",
        f"Pelos serviços, a CONTRATANTE pagará {_brl(price)}, {rng.choice(('mensalmente', 'em três parcelas iguais', 'mediante apresentação de nota fiscal'))}.",
        f"O prazo de vigência é de {rng.choice((6, 12, 24))} meses, prorrogável por termo aditivo.",
        *rng.sample(
            (
                "A CONTRATADA manterá sigilo sobre as informações a que tiver acesso.",
                "O contrato poderá ser rescindido por qualquer das partes mediante aviso prévio de 30 dias.",
                "Não há vínculo empregatício entre a CONTRATANTE e os prepostos da CONTRATADA.",
                "O descumprimento de qualquer cláusula sujeita a parte infratora a multa de 10% do valor total.",
                "São obrigações da CONTRATANTE fornecer os meios e as informações necessárias à execução.",
            ),
            rng.randint(2, 5),
        ),
    ]
    text = page(
        f"CONTRATO DE PRESTAÇÃO DE SERVIÇOS{maybe(rng, 0.5, ' Nº ' + pools.reference(rng, day.year))}",
        "\n".join(parties),
        *(f"CLÁUSULA {n}ª. {clause}" for n, clause in enumerate(clauses, 1)),
        f"E por estarem assim justas e contratadas, assinam o presente em duas vias.\n{pools.date_text(day, 'br', 'long')}",
    )
    return Doc(
        text,
        pools.filename(
            rng,
            _PT,
            rng.choice(("contrato prestação de serviços", f"contrato {service}")),
            rng.choice(("pdf", "docx")),
        ),
    )


# --- identity ------------------------------------------------------------------------------


def _birth_certificate(rng: random.Random) -> Doc:
    born = pools.date(rng)
    place = pools.address(rng, "br")
    lines = [
        "REPÚBLICA FEDERATIVA DO BRASIL",
        "REGISTRO CIVIL DAS PESSOAS NATURAIS",
        rng.choice(("CERTIDÃO DE NASCIMENTO", "CERTIDÃO DE NASCIMENTO - INTEIRO TEOR")),
        f"NOME {pools.person(rng, 'br').upper()}",
        f"MATRÍCULA {pools.digits(rng, 6)} {pools.digits(rng, 2)} {pools.digits(rng, 2)} {born.year} 1 {pools.digits(rng, 5)} {pools.digits(rng, 3)}",
        f"DATA DE NASCIMENTO POR EXTENSO {pools.date_text(born, 'br', 'long')}",
        f"HORA {rng.randrange(24):02d}:{rng.randrange(60):02d}  MUNICÍPIO DE NASCIMENTO {place.city} - {place.state}",
        f"FILIAÇÃO {pools.person(rng, 'br', female=False)} e {pools.person(rng, 'br', female=True)}",
        f"AVÓS {'; '.join(pools.person(rng, 'br') for _ in range(4))}",
        maybe(
            rng,
            0.5,
            f"GÊMEO NÃO  DATA DO REGISTRO {_day(born + dt.timedelta(days=rng.randint(1, 20)))}",
        ),
        maybe(rng, 0.4, "OBSERVAÇÕES / AVERBAÇÕES Nada consta."),
        f"Oficial {pools.person(rng, 'br')}. O conteúdo da certidão é verdadeiro. Dou fé.",
    ]
    text = noise.ocr_noise("\n".join(line for line in lines if line), rng, rng.uniform(0.005, 0.04))
    return Doc(text, pools.filename(rng, _PT, "certidão de nascimento"))


def _drivers_licence(rng: random.Random) -> Doc:
    issued = pools.date(rng)
    fields = [
        f"NOME {pools.person(rng, 'br').upper()}",
        f"DOC. IDENTIDADE / ÓRG. EMISSOR / UF {pools.digits(rng, 9)} SSP {pools.address(rng, 'br').state}",
        f"CPF {pools.cpf(rng)}  DATA NASCIMENTO {rng.randint(1, 28):02d}/{rng.randint(1, 12):02d}/{rng.randint(1950, 2000)}",
        f"FILIAÇÃO {pools.person(rng, 'br', female=False).upper()} {pools.person(rng, 'br', female=True).upper()}",
        f"Nº REGISTRO {pools.cpf(rng, formatted=False)}  VALIDADE {_day(issued.replace(day=1, year=issued.year + 10))}  CAT. HAB. {rng.choice(('B', 'AB', 'A', 'D'))}",
        f"1ª HABILITAÇÃO {_day(pools.date(rng))}  DATA EMISSÃO {_day(issued)}",
    ]
    rng.shuffle(fields)
    text = "\n".join(
        (
            "REPÚBLICA FEDERATIVA DO BRASIL",
            rng.choice(
                (
                    "CARTEIRA NACIONAL DE HABILITAÇÃO",
                    "CARTEIRA NACIONAL DE HABILITAÇÃO / DRIVER LICENSE",
                )
            ),
            *fields,
            maybe(
                rng, 0.6, "Documento assinado digitalmente. Válido em todo o território nacional."
            ),
        )
    )
    return Doc(
        text, pools.filename(rng, _PT, rng.choice(("CNH", "cnh digital", "carteira de motorista")))
    )


# --- manuals -------------------------------------------------------------------------------


def _appliance_manual(rng: random.Random) -> Doc:
    product, steps = rng.choice(
        (
            (
                "Lavadora de Roupas",
                (
                    "Coloque as roupas no cesto sem ultrapassar o nível máximo.",
                    "Abra a torneira e ligue o plugue na tomada.",
                    "Selecione o programa desejado e pressione Iniciar.",
                ),
            ),
            (
                "Micro-ondas",
                (
                    "Coloque o alimento sobre o prato giratório.",
                    "Feche a porta até ouvir o clique.",
                    "Ajuste a potência e o tempo e pressione Ligar.",
                ),
            ),
            (
                "Ventilador de Coluna",
                (
                    "Encaixe a coluna na base e aperte o parafuso.",
                    "Regule a altura e a inclinação.",
                    "Gire o botão para escolher a velocidade.",
                ),
            ),
        )
    )
    model = f"{''.join(rng.choices('ABCLMVX', k=2))}{rng.randint(10, 99)}0"
    warnings = rng.sample(
        (
            "Não use o aparelho com o cordão de alimentação danificado.",
            "Desligue da tomada antes de limpar.",
            "Mantenha fora do alcance de crianças.",
            "Não utilize extensões ou benjamins.",
            "Não lave o produto com jato de água.",
        ),
        rng.randint(2, 5),
    )
    sections = [
        "Limpeza e conservação\nUse pano macio umedecido em água e sabão neutro. Não use álcool nem produtos abrasivos.",
        "Solução de problemas\nNão liga: verifique se há energia na tomada.\nRuído excessivo: verifique se o produto está nivelado.",
        f"Especificações técnicas\nTensão {rng.choice(('127 V', '220 V', 'bivolt'))}   Potência {rng.randint(5, 150) * 10} W   Peso {rng.randint(3, 40)} kg",
        "Certificado de garantia\nEste produto tem garantia de 12 meses a contar da data de emissão da nota fiscal de compra.",
    ]
    rng.shuffle(sections)
    text = page(
        f"{pools.brand(rng, 'br')}\n{rng.choice(('Manual de Instruções', 'Manual do Usuário', 'Guia do Consumidor'))}\n{product} {model}",
        "Parabéns pela compra. Leia este manual antes de usar o produto e guarde-o para consultas.",
        "Instruções de segurança\n" + "\n".join(f"- {one}" for one in warnings),
        "Como usar\n" + "\n".join(f"{n}. {step}" for n, step in enumerate(steps, 1)),
        *sections[: rng.randint(2, 4)],
        f"Atendimento ao consumidor: {pools.phone(rng, 'br')}",
    )
    return Doc(text, pools.filename(rng, _PT, rng.choice((f"manual {product}", f"manual {model}"))))


def _software_guide(rng: random.Random) -> Doc:
    tool = pools.unaccent(pools.brand(rng, "br")).lower().replace(" ", "-")
    port = rng.randint(3000, 9000)
    sections = [
        f"## Configuração\n\nEdite o arquivo `config.yml` e informe a porta:\n\n    porta: {port}\n    registro: info",
        f"## Primeiros passos\n\n1. Inicie o serviço com `{tool} iniciar`.\n2. Abra `http://localhost:{port}` no navegador.\n3. Crie o usuário administrador.",
        f"## Atualização\n\nFaça uma cópia do banco de dados e execute `{tool} atualizar`.",
        "## Erros comuns\n\n- **Porta em uso**: escolha outra porta na configuração.\n- **Permissão negada**: execute com o usuário do serviço.",
    ]
    rng.shuffle(sections)
    text = page(
        f"# {tool} {rng.randint(1, 5)}.{rng.randint(0, 20)}",
        rng.choice(
            (
                "Guia de instalação e uso.",
                "Documentação do usuário.",
                "Como instalar, configurar e atualizar.",
            )
        ),
        f"## Instalação\n\nRequisitos: Linux de 64 bits, {rng.choice((1, 2, 4))} GB de memória.\n\n    sudo apt install {tool}",
        *sections[: rng.randint(2, 4)],
    )
    return Doc(
        text,
        pools.filename(
            rng,
            _PT,
            rng.choice((f"guia {tool}", "leia-me", "documentação")),
            rng.choice(("md", "txt")),
        ),
    )


# --- reading -------------------------------------------------------------------------------


def _paper(rng: random.Random) -> Doc:
    topic, field, finding = rng.choice(
        (
            (
                "Uso de bicicletas em cidades médias",
                "mobilidade urbana",
                "a distância percorrida pesa mais que o relevo",
            ),
            (
                "Polinização por abelhas nativas em cultivos de tomate",
                "agroecologia",
                "a proximidade da mata eleva a produção",
            ),
            (
                "Hábitos de leitura no ensino médio",
                "educação",
                "o acesso à biblioteca aumenta a frequência de leitura",
            ),
            (
                "Reúso de água de chuva em edifícios públicos",
                "engenharia ambiental",
                "a economia depende do tamanho da cisterna",
            ),
        )
    )
    year, sample = pools.date(rng).year, rng.randint(40, 900)
    intro = (
        f"O campo de {field} tem recebido atenção crescente na última década. Trabalhos anteriores ({pools.person(rng, 'br').split()[-1].upper()}, {year - rng.randint(2, 9)}) "
        "descrevem o fenômeno em capitais, mas pouco se sabe sobre cidades menores. Este artigo busca preencher essa lacuna."
    )
    text = page(
        f"Revista {pools.brand(rng, 'br')} de Estudos, v. {rng.randint(3, 40)}, n. {rng.randint(1, 4)}, {year}",
        f"{topic}: {rng.choice(('um estudo de caso', 'uma análise quantitativa', 'evidências de campo'))}",
        ", ".join(pools.person(rng, "br") for _ in range(rng.randint(1, 3))),
        f"RESUMO\nEste artigo analisa dados de {sample} observações coletadas em {pools.address(rng, 'br').city}. Os resultados indicam que {finding}.",
        f"Palavras-chave: {field}; pesquisa de campo; Brasil.",
        maybe(
            rng,
            0.6,
            "ABSTRACT\nThis article discusses the results of a field study carried out in Brazil.",
        ),
        f"1 INTRODUÇÃO\n{intro}",
        f"2 METODOLOGIA\nForam aplicados questionários a {sample} participantes, com análise por regressão linear.",
        maybe(
            rng,
            0.7,
            f"3 RESULTADOS E DISCUSSÃO\nObservou-se que {finding}, com diferença significativa entre os grupos (p < 0,05).",
        ),
        maybe(
            rng,
            0.6,
            "REFERÊNCIAS\n"
            + "\n".join(
                f"{pools.person(rng, 'br').split()[-1].upper()}, {rng.choice('ABCDE')}. Estudos de {field}. {year - n}."
                for n in range(1, 4)
            ),
        ),
    )
    return Doc(
        text,
        pools.filename(
            rng, _PT, rng.choice(("artigo", topic.split()[0] + " artigo", f"artigo {field}"))
        ),
    )


_SCENES = (
    "A chuva começou antes que ela alcançasse o portão, e a rua inteira pareceu prender a respiração.",
    "O velho relógio da sala marcava uma hora que já não existia.",
    "Ninguém na vila falava do rio, embora todos o ouvissem à noite.",
    "Ele dobrou a carta com cuidado, como quem fecha uma janela num dia de vento.",
    "Na estação vazia, o último trem deixou apenas um cheiro de ferro e de café.",
    "Minha avó dizia que as casas aprendem o nome de quem mora nelas.",
    "Do alto do morro, as luzes da cidade pareciam um segundo céu, mais baixo e mais cansado.",
    "Foi então que o menino perguntou por que os barcos nunca voltavam pelo mesmo caminho.",
)


def _novel(rng: random.Random) -> Doc:
    title = f"{rng.choice(('O Silêncio', 'A Memória', 'As Margens', 'O Inverno'))} de {pools.brand(rng, 'br')}"
    name = pools.person(rng, "br").split()[0]
    paragraphs = [
        " ".join(rng.sample(_SCENES, rng.randint(3, 5))).replace("Ele ", f"{name} ")
        for _ in range(rng.randint(3, 7))
    ]
    text = page(
        f"{title}\n{pools.person(rng, 'br')}",
        maybe(
            rng,
            0.6,
            f"Editora {pools.brand(rng, 'br')}\n{rng.randint(1, 9)}ª edição, {pools.date(rng).year}\nTodos os direitos reservados.",
        ),
        maybe(rng, 0.4, "Sumário\nCapítulo 1 ... 7\nCapítulo 2 ... 23\nCapítulo 3 ... 41"),
        rng.choice(("Capítulo 1", "I", "CAPÍTULO UM", "Prólogo")),
        *paragraphs,
    )
    return Doc(text, pools.filename(rng, _PT, title))


# --- distractors ---------------------------------------------------------------------------


def _cv(rng: random.Random) -> Doc:
    name, year = pools.person(rng, "br"), pools.date(rng).year
    job = rng.choice(
        (
            "Analista Financeiro",
            "Técnica em Enfermagem",
            "Desenvolvedor de Software",
            "Auxiliar Administrativo",
        )
    )
    sections = [
        "\n".join(
            ["Experiência profissional"]
            + [
                f"{pools.company(rng, 'br')} - {job} ({year - n - 2} a {year - n})\n{rng.choice(('Emissão de notas fiscais e controle de contratos.', 'Atendimento ao público e organização de agendas.', 'Elaboração de relatórios mensais.'))}"
                for n in (0, 3)
            ]
        ),
        f"Formação\n{rng.choice(('Bacharelado em Administração', 'Curso técnico', 'Ciência da Computação'))}, conclusão em {year - 5}",
        "Idiomas\nInglês intermediário, espanhol básico",
    ]
    rng.shuffle(sections)
    text = page(
        f"{maybe(rng, 0.5, 'CURRICULUM VITAE')}\n{name}\n{pools.address(rng, 'br')}\n{pools.phone(rng, 'br')}".strip(),
        f"Objetivo\nAtuar como {job}.",
        *sections,
    )
    return Doc(
        text,
        pools.filename(
            rng,
            _PT,
            rng.choice((f"curriculo {name.split()[0]}", "currículo")),
            rng.choice(("pdf", "docx")),
        ),
    )


def _quote(rng: random.Random) -> Doc:
    day = pools.date(rng)
    items = [
        (name, rng.randint(1, 6), price) for name, price in rng.sample(_GOODS, rng.randint(2, 5))
    ]
    rows = [["Item", "Qtd", "Unitário", "Total"]] + [
        [name.capitalize(), str(n), _brl(price), _brl(n * price)] for name, n, price in items
    ]
    title = rng.choice(("ORÇAMENTO", "PROPOSTA COMERCIAL - ORÇAMENTO", "Cotação de preços"))
    text = page(
        f"{pools.company(rng, 'br')}\nCNPJ {pools.cnpj(rng)}\n{pools.phone(rng, 'br')}",
        f"{title} nº {pools.reference(rng, day.year)}\nData: {_day(day)}\nCliente: {pools.person(rng, 'br')}",
        pools.columns(rows, align="lrrr"),
        f"Valor total estimado: {_brl(sum(n * price for _, n, price in items))}",
        f"Validade deste orçamento: {rng.choice((7, 10, 15, 30))} dias.",
        maybe(
            rng,
            0.6,
            "Condições: 50% na aprovação e 50% na entrega. Este documento não tem valor fiscal.",
        ),
        maybe(rng, 0.4, "Aguardamos a sua aprovação para emitir o pedido."),
    )
    return Doc(text, pools.filename(rng, _PT, rng.choice(("orçamento", "cotação", "proposta"))))


def _payslip(rng: random.Random) -> Doc:
    day = pools.date(rng)
    base = rng.randint(18, 120) * 10000
    inss, tax, fund = base * 9 // 100, base * 5 // 100, base * 8 // 100
    rows = [
        ["Cód.", "Descrição", "Referência", "Vencimentos", "Descontos"],
        ["001", "Salário base", "30,00", pools.money(base, "br", symbol=False), ""],
        ["901", "INSS", "9,00", "", pools.money(inss, "br", symbol=False)],
        ["903", "IRRF", "5,00", "", pools.money(tax, "br", symbol=False)],
    ]
    text = page(
        f"{rng.choice(('Recibo de Pagamento de Salário', 'Demonstrativo de Pagamento', 'HOLERITE'))}\n{pools.company(rng, 'br')}  CNPJ {pools.cnpj(rng)}\n"
        f"Competência: {pools.date_text(day, 'br', 'month')}",
        f"Funcionário: {pools.person(rng, 'br')}   Cargo: {rng.choice(('Assistente', 'Motorista', 'Vendedora', 'Analista'))}   Admissão: {_day(pools.date(rng))}",
        pools.columns(rows, align="lllrr"),
        f"Valor líquido {_brl(base - inss - tax)}",
        f"Base FGTS {_brl(base)}   FGTS do mês {_brl(fund)}",
        maybe(
            rng,
            0.6,
            "Declaro ter recebido a importância líquida discriminada neste recibo.\nAssinatura do funcionário",
        ),
    )
    return Doc(
        text, pools.filename(rng, _PT, rng.choice(("holerite", f"contracheque {day:%m-%Y}")))
    )


def _lab_result(rng: random.Random) -> Doc:
    items = [
        f"HEMOGLOBINA  {rng.randint(110, 170) / 10:.1f} g/dL   Valores de referência: 12,0 a 16,0",
        f"GLICOSE EM JEJUM  {rng.randint(70, 130)} mg/dL   Valores de referência: 70 a 99",
        f"COLESTEROL TOTAL  {rng.randint(130, 260)} mg/dL   Desejável: inferior a 190",
        f"TSH  {rng.randint(5, 60) / 10:.1f} mUI/L   Valores de referência: 0,4 a 4,5",
        f"CREATININA  {rng.randint(5, 14) / 10:.1f} mg/dL   Valores de referência: 0,6 a 1,2",
    ]
    text = page(
        f"Laboratório {pools.brand(rng, 'br')}\nLaudo de exames",
        f"Paciente: {pools.person(rng, 'br')}   Idade: {rng.randint(18, 88)} anos\nMédico solicitante: Dr(a). {pools.person(rng, 'br')}\nData da coleta: {_day(pools.date(rng))}",
        *(item.replace(".", ",", 1) for item in rng.sample(items, rng.randint(2, 5))),
        maybe(
            rng,
            0.6,
            f"Material: sangue. Método automatizado. Responsável técnico CRBM {pools.digits(rng, 5)}",
        ),
    )
    return Doc(
        text, pools.filename(rng, _PT, rng.choice(("resultado exame", "exames laboratório")))
    )


def _recipe(rng: random.Random) -> Doc:
    dish, things, steps = rng.choice(
        (
            (
                "Bolo de fubá",
                (
                    "3 ovos",
                    "2 xícaras de fubá",
                    "1 xícara de açúcar",
                    "1/2 xícara de óleo",
                    "1 colher de fermento",
                ),
                (
                    "Bata os líquidos no liquidificador.",
                    "Misture os ingredientes secos.",
                    "Asse por 40 minutos em forno médio.",
                ),
            ),
            (
                "Moqueca de peixe",
                (
                    "1 kg de peixe em postas",
                    "2 tomates",
                    "1 pimentão",
                    "200 ml de leite de coco",
                    "azeite de dendê",
                ),
                (
                    "Tempere o peixe com limão e sal.",
                    "Monte camadas na panela.",
                    "Cozinhe em fogo baixo sem mexer.",
                ),
            ),
            (
                "Pão caseiro",
                (
                    "1 kg de farinha",
                    "10 g de fermento seco",
                    "600 ml de água morna",
                    "1 colher de sal",
                ),
                (
                    "Misture tudo e sove por dez minutos.",
                    "Deixe crescer até dobrar de volume.",
                    "Asse até dourar.",
                ),
            ),
        )
    )
    text = page(
        dish,
        f"Rendimento: {rng.randint(4, 16)} porções\nTempo de preparo: {rng.randint(3, 12) * 10} minutos",
        "Ingredientes\n" + "\n".join(f"- {one}" for one in rng.sample(things, len(things))),
        "Modo de preparo\n" + "\n".join(f"{n}. {step}" for n, step in enumerate(steps, 1)),
        maybe(
            rng,
            0.5,
            f"Dica da {pools.person(rng, 'br', female=True).split()[0]}: sirva ainda quente.",
        ),
    )
    return Doc(
        text, pools.filename(rng, _PT, f"receita {dish}", rng.choice(("pdf", "txt", "docx")))
    )


def _minutes(rng: random.Random) -> Doc:
    day, place = pools.date(rng), pools.address(rng, "br")
    topics = rng.sample(
        (
            "aprovação das contas do exercício anterior",
            "reajuste da taxa condominial",
            "renovação do contrato de limpeza",
            "troca do portão da garagem",
            "eleição de síndico",
            "inadimplência e boletos em atraso",
        ),
        rng.randint(2, 5),
    )
    text = page(
        f"ATA DA ASSEMBLEIA GERAL {rng.choice(('ORDINÁRIA', 'EXTRAORDINÁRIA'))}\nCondomínio Edifício {pools.brand(rng, 'br')}",
        f"Aos {day.day} dias do mês de {pools.date_text(day, 'br', 'long').split()[2]} de {day.year}, às {rng.randint(18, 20)}h30, em segunda convocação, "
        f"reuniram-se os condôminos no salão de festas, em {place}.",
        "Ordem do dia:\n" + "\n".join(f"{n}. {topic}" for n, topic in enumerate(topics, 1)),
        *(
            f"Sobre o item {n}, o presidente expôs o assunto e, após discussão, a proposta foi {rng.choice(('aprovada por maioria', 'aprovada por unanimidade', 'adiada'))}."
            for n in range(1, len(topics) + 1)
        ),
        f"Nada mais havendo a tratar, eu, {pools.person(rng, 'br')}, secretariei e lavrei a presente ata.",
    )
    return Doc(text, pools.filename(rng, _PT, "ata assembleia", rng.choice(("pdf", "docx"))))


TEMPLATES = [
    Template(
        id="pt/receipts/danfe",
        lang="pt",
        category="receipts",
        imitates="DANFE de NF-e de venda, PDF digital",
        hard=False,
        render=_danfe,
    ),
    Template(
        id="pt/receipts/pix",
        lang="pt",
        category="receipts",
        imitates="comprovante de Pix de aplicativo de banco, uma página curta",
        hard=True,
        render=_pix,
    ),
    Template(
        id="pt/bills/energy-bill",
        lang="pt",
        category="bills",
        imitates="conta de energia de distribuidora, PDF digital",
        hard=False,
        render=_energy_bill,
    ),
    Template(
        id="pt/bills/bank-slip",
        lang="pt",
        category="bills",
        imitates="boleto bancário com recibo do pagador, PDF digital",
        hard=False,
        render=_bank_slip,
    ),
    Template(
        id="pt/statements/current-account",
        lang="pt",
        category="statements",
        imitates="extrato mensal de conta corrente, PDF digital",
        hard=False,
        render=_bank_statement,
    ),
    Template(
        id="pt/statements/csv-export",
        lang="pt",
        category="statements",
        imitates="extrato exportado do internet banking em CSV, sem título",
        hard=True,
        render=_statement_csv,
    ),
    Template(
        id="pt/contracts/lease",
        lang="pt",
        category="contracts",
        imitates="contrato de locação residencial",
        hard=False,
        render=_lease,
    ),
    Template(
        id="pt/contracts/services",
        lang="pt",
        category="contracts",
        imitates="contrato de prestação de serviços entre empresas",
        hard=False,
        render=_service_contract,
    ),
    Template(
        id="pt/identity/birth-certificate",
        lang="pt",
        category="identity",
        imitates="certidão de nascimento escaneada",
        hard=True,
        render=_birth_certificate,
    ),
    Template(
        id="pt/identity/drivers-licence",
        lang="pt",
        category="identity",
        imitates="CNH digital exportada em PDF",
        hard=False,
        render=_drivers_licence,
    ),
    Template(
        id="pt/manuals/appliance",
        lang="pt",
        category="manuals",
        imitates="manual de eletrodoméstico, primeiras páginas",
        hard=False,
        render=_appliance_manual,
    ),
    Template(
        id="pt/manuals/software-guide",
        lang="pt",
        category="manuals",
        imitates="guia de instalação de um programa em Markdown",
        hard=False,
        render=_software_guide,
    ),
    Template(
        id="pt/reading/paper",
        lang="pt",
        category="reading",
        imitates="artigo de revista acadêmica, primeiras páginas",
        hard=False,
        render=_paper,
    ),
    Template(
        id="pt/reading/novel",
        lang="pt",
        category="reading",
        imitates="romance em PDF, primeiras páginas",
        hard=True,
        render=_novel,
    ),
    Template(
        id="pt/triage/cv", lang="pt", category=TRIAGE, imitates="currículo", hard=False, render=_cv
    ),
    Template(
        id="pt/triage/quote",
        lang="pt",
        category=TRIAGE,
        imitates="orçamento de loja, ainda não aprovado",
        hard=True,
        render=_quote,
    ),
    Template(
        id="pt/triage/payslip",
        lang="pt",
        category=TRIAGE,
        imitates="holerite",
        hard=True,
        render=_payslip,
    ),
    Template(
        id="pt/triage/lab-result",
        lang="pt",
        category=TRIAGE,
        imitates="laudo de exame de sangue",
        hard=False,
        render=_lab_result,
    ),
    Template(
        id="pt/triage/recipe",
        lang="pt",
        category=TRIAGE,
        imitates="receita culinária",
        hard=False,
        render=_recipe,
    ),
    Template(
        id="pt/triage/minutes",
        lang="pt",
        category=TRIAGE,
        imitates="ata de assembleia de condomínio",
        hard=True,
        render=_minutes,
    ),
]
