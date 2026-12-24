"""Brazilian Portuguese documents held out: they are for scoring, never for tuning.

If you write a classifier, its keywords or its thresholds, do not read this module.  What it
holds is counted by `python -m bench.score`, and a keyword chosen after reading it would be
marked on its own answer sheet.  See "The criterion" in bench/README.md.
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


def _service_receipt(rng: random.Random) -> Doc:
    day, amount = pools.date(rng), _brl(rng.randint(50, 4000) * 100)
    payer, worker = pools.person(rng, "br"), pools.person(rng, "br")
    job = rng.choice(
        (
            "pintura da sala",
            "conserto do telhado",
            "aulas de violão",
            "frete de mudança",
            "instalação de ar-condicionado",
        )
    )
    body = rng.choice(
        (
            f"Recebi(emos) de {payer} a importância de {amount}, referente a {job}, da qual dou plena e geral quitação.",
            f"Declaro que recebi de {payer}, CPF {pools.cpf(rng)}, o valor de {amount} pelo serviço de {job}, nada mais tendo a reclamar.",
        )
    )
    text = page(
        f"RECIBO{maybe(rng, 0.5, f'   Nº {rng.randint(1, 900):03d}')}{maybe(rng, 0.5, f'   {amount}')}",
        body,
        maybe(rng, 0.4, f"Forma de pagamento: {rng.choice(('dinheiro', 'Pix', 'cheque'))}"),
        f"{pools.address(rng, 'br').city}, {pools.date_text(day, 'br', 'long')}",
        f"{worker}\nCPF {pools.cpf(rng)}\n{maybe(rng, 0.5, pools.phone(rng, 'br'))}".strip(),
    )
    return Doc(text, pools.filename(rng, _PT, "recibo", rng.choice(("pdf", "docx"))))


_GROCERIES = (
    ("ARROZ AGULHINHA 5KG", 2790), ("FEIJAO CARIOCA 1KG", 849), ("LEITE INTEGRAL 1L", 529), ("CAFE TORRADO 500G", 1890),
    ("BANANA PRATA KG", 699), ("SABAO EM PO 1,6KG", 2199), ("OLEO DE SOJA 900ML", 799), ("PAO FRANCES KG", 1690),
    ("QUEIJO MUSSARELA KG", 4490), ("DETERGENTE 500ML", 259),
)  # fmt: skip


def _grocery_coupon(rng: random.Random) -> Doc:
    items = [
        (name, rng.randint(1, 3), price)
        for name, price in rng.sample(_GROCERIES, rng.randint(3, 9))
    ]
    total = sum(count * price for _, count, price in items)
    cash = rng.random() < 0.5
    paid = -(-total // 5000) * 5000 if cash else total
    lines = [
        f"SUPERMERCADO {pools.brand(rng, 'br').upper()}",
        f"CNPJ {pools.cnpj(rng)}",
        str(pools.address(rng, "br")),
        f"{_day(pools.date(rng))} {rng.randint(8, 21):02d}:{rng.randrange(60):02d}  CCF {pools.digits(rng, 6)}  COO {pools.digits(rng, 6)}",
        rng.choice(("CUPOM FISCAL", "NFC-e CONSUMIDOR NAO IDENTIFICADO")),
        *(
            f"{n:03d} {name} {count} x {pools.money(price, 'br', symbol=False)} {pools.money(count * price, 'br', symbol=False)}"
            for n, (name, count, price) in enumerate(items, 1)
        ),
        f"TOTAL R$ {pools.money(total, 'br', symbol=False)}",
        f"{'DINHEIRO' if cash else 'CARTAO DEBITO'} {pools.money(paid, 'br', symbol=False)}",
        f"TROCO {pools.money(paid - total, 'br', symbol=False)}" if cash else "",
        maybe(rng, 0.5, f"OPERADOR {rng.randint(1, 40):03d}  VOLTE SEMPRE"),
    ]
    text = noise.ocr_noise("\n".join(line for line in lines if line), rng, rng.uniform(0.02, 0.07))
    return Doc(text, pools.filename(rng, _PT, "nota mercado"))


def _nfse(rng: random.Random) -> Doc:
    day = dt.date(2023, 1, 1) + dt.timedelta(days=rng.randrange(1277))
    seller, buyer = pools.address(rng, "br"), pools.address(rng, "br")
    amount, rate = rng.randint(60, 9000) * 100, rng.choice((2, 3, 5))
    iss, withheld = amount * rate // 100, rng.random() < 0.3
    federal = amount * 465 // 10000 if rng.random() < 0.3 else 0
    kept = federal + (iss if withheld else 0)
    simple = rng.random() < 0.5
    code, job = rng.choice(
        (
            (
                "01.07.01",
                "Suporte técnico em informática, manutenção de programas e bancos de dados",
            ),
            ("17.19.01", "Honorários de contabilidade e escrituração fiscal"),
            ("08.02.01", "Curso de idiomas, turma da noite"),
            ("14.01.01", "Revisão e limpeza de equipamento de refrigeração"),
            ("04.12.01", "Tratamento odontológico, duas sessões"),
            ("07.02.03", "Reforma de banheiro, mão de obra"),
        )
    )
    individual = rng.random() < 0.6
    dash = "-"
    issuer = "EMITENTE DA NFS-e\n" + pools.columns(
        [
            ["Prestador do Serviço", "CNPJ / CPF / NIF", "Inscrição Municipal", "Telefone"],
            ["", pools.cnpj(rng), pools.digits(rng, 7), pools.phone(rng, "br")],
            ["Nome / Nome Empresarial", "", "Município / UF", "CEP"],
            [
                pools.company(rng, "br").upper(),
                "",
                f"{seller.city} - {seller.state}",
                seller.postcode,
            ],
            ["Endereço", "", "Simples Nacional na Data de Competência"],
            [
                f"{seller.street}, {seller.district}",
                "",
                "Optante - Microempresa ou Empresa de Pequeno Porte (ME/EPP)"
                if simple
                else "Não Optante",
            ],
        ]
    )
    taker = "TOMADOR DO SERVIÇO\n" + pools.columns(
        [
            ["CNPJ / CPF / NIF", "Inscrição Municipal", "Telefone"],
            [pools.cpf(rng) if individual else pools.cnpj(rng), dash, dash],
            ["Nome / Nome Empresarial", "Município / UF", "CEP"],
            [
                pools.person(rng, "br").upper() if individual else pools.company(rng, "br").upper(),
                f"{buyer.city} - {buyer.state}",
                buyer.postcode,
            ],
        ]
    )
    service = "SERVIÇO PRESTADO\n" + pools.columns(
        [
            ["Código de Tributação Nacional", "Código da NBS", "Local da Prestação"],
            [
                code,
                maybe(rng, 0.5, pools.digits(rng, 9)) or dash,
                f"{seller.city} - {seller.state}",
            ],
        ]
    )
    local = "TRIBUTAÇÃO MUNICIPAL\n" + pools.columns(
        [
            ["Tributação do ISSQN", "Município de Incidência", "Retenção do ISSQN"],
            [
                "Operação Tributável",
                f"{seller.city} - {seller.state}",
                "Retido pelo Tomador" if withheld else "Não Retido",
            ],
            ["BC ISSQN", "Alíquota Aplicada", "ISSQN Apurado"],
            [_brl(amount), f"{rate},00%", _brl(iss)],
        ]
    )
    national = "TRIBUTAÇÃO FEDERAL\n" + pools.columns(
        [
            ["IRRF", "Contribuição Previdenciária - Retida", "Contribuições Sociais - Retidas"],
            [dash, dash, _brl(federal) if federal else dash],
        ]
    )
    reform = ""
    if day.year == 2026:
        reform = "TRIBUTAÇÃO IBS / CBS\n" + pools.columns(
            [
                ["CST / cClassTrib", "Base de Cálculo", "IBS (0,10%)", "CBS (0,90%)"],
                ["000 / 000001", _brl(amount), _brl(amount // 1000), _brl(amount * 9 // 1000)],
            ]
        )
    totals = "VALOR TOTAL DA NFS-e\n" + pools.columns(
        [
            ["Valor do Serviço", "Desconto Incondicionado", "Total das Retenções", "Valor Líquido"],
            [_brl(amount), dash, _brl(kept) if kept else dash, _brl(amount - kept)],
        ]
    )
    text = page(
        f"DANFSe v{rng.choice(('1.0', '2.0'))}\nDocumento Auxiliar da NFS-e\n{maybe(rng, 0.6, f'Município de {seller.city}')}".strip(),
        "Chave de Acesso da NFS-e\n" + pools.digits(rng, 50),
        pools.columns(
            [
                ["Número da NFS-e", "Competência da NFS-e", "Data e Hora da emissão da NFS-e"],
                [
                    str(rng.randint(1, 4000)),
                    _day(day),
                    f"{_day(day)} {rng.randint(8, 19):02d}:{rng.randrange(60):02d}:{rng.randrange(60):02d}",
                ],
                ["Número da DPS", "Série da DPS", "Data e Hora da emissão da DPS"],
                [str(rng.randint(1, 4000)), rng.choice(("1", "900", "70000")), _day(day)],
            ]
        ),
        "A autenticidade desta NFS-e pode ser verificada pela leitura deste código QR ou pela consulta da chave de acesso no portal nacional da NFS-e",
        issuer,
        taker,
        "INTERMEDIÁRIO DO SERVIÇO NÃO IDENTIFICADO NA NFS-e",
        service + f"\nDescrição do Serviço\n{job}",
        local,
        national,
        reform,
        totals,
        maybe(
            rng,
            0.6,
            f"TOTAIS APROXIMADOS DOS TRIBUTOS\nFederais {rng.randint(4, 14)},{pools.digits(rng, 2)}%   Estaduais 0,00%   Municipais {rate},00%",
        ),
        maybe(rng, 0.4, "INFORMAÇÕES COMPLEMENTARES\nServiço concluído e aceito pelo tomador."),
    )
    return Doc(
        text, pools.filename(rng, _PT, rng.choice(("NFSe", "nota fiscal serviço", "danfse")))
    )


# --- bills ---------------------------------------------------------------------------------


def _credit_card_bill(rng: random.Random) -> Doc:
    closing = pools.date(rng)
    due = closing + dt.timedelta(days=rng.randint(7, 12))
    shops = [pools.brand(rng, "br").upper() for _ in range(rng.randint(5, 14))]
    spent = [
        (closing - dt.timedelta(days=rng.randint(1, 29)), shop, rng.randint(990, 60000))
        for shop in shops
    ]
    total = sum(amount for _, _, amount in spent)
    rows = [["Data", "Estabelecimento", "Valor (R$)"]]
    rows += [
        [f"{day:%d/%m}", shop, pools.money(amount, "br", symbol=False)]
        for day, shop, amount in sorted(spent)
    ]
    summary = pools.columns(
        [
            ["Total desta fatura", "Pagamento mínimo", "Vencimento"],
            [_brl(total), _brl(total * 15 // 100), _day(due)],
        ]
    )
    blocks = [
        "Lançamentos no cartão final "
        + pools.digits(rng, 4)
        + "\n"
        + pools.columns(rows, align="llr"),
        maybe(
            rng,
            0.7,
            f"Limite total {_brl(rng.randint(2, 40) * 50000)}   Encargos do rotativo {rng.randint(9, 15)},{rng.randint(10, 99)}% a.m.",
        ),
        maybe(rng, 0.5, "Se pagar menos que o total, a diferença será financiada com juros."),
    ]
    rng.shuffle(blocks)
    text = page(
        f"{pools.brand(rng, 'br')} {rng.choice(('Cartões', 'Card', 'Platinum'))}\nOlá, {pools.person(rng, 'br').split()[0]}. {rng.choice(('Esta é a fatura', 'Chegou a sua fatura'))} de {pools.date_text(due, 'br', 'month')}.",
        summary,
        *blocks,
        maybe(rng, 0.6, pools.linha_digitavel(rng)),
    )
    return Doc(text, pools.filename(rng, _PT, rng.choice(("fatura cartão", f"fatura {due:%Y-%m}"))))


def _property_tax(rng: random.Random) -> Doc:
    day, place = pools.date(rng), pools.address(rng, "br")
    parts, share = rng.randint(6, 9), rng.randint(60, 600) * 100
    first = dt.date(day.year, rng.choice((2, 3)), rng.choice((5, 10, 15)))
    rows = [
        ["Parcela", "Vencimento", "Valor"],
        ["Cota única (desconto de 10%)", _day(first), _brl(parts * share * 9 // 10)],
    ]
    rows += [
        [f"{n:02d}/{parts:02d}", _day(first.replace(month=first.month + n - 1)), _brl(share)]
        for n in range(1, parts + 1)
    ]
    text = page(
        f"PREFEITURA MUNICIPAL DE {place.city.upper()}\nSECRETARIA DA FAZENDA\n"
        f"{rng.choice(('IPTU', 'IMPOSTO PREDIAL E TERRITORIAL URBANO - IPTU', 'CARNÊ IPTU'))} {day.year}",
        f"Contribuinte: {pools.person(rng, 'br')}\nInscrição imobiliária: {pools.digits(rng, 3)}.{pools.digits(rng, 3)}.{pools.digits(rng, 4)}-{rng.randrange(10)}\nLocal do imóvel: {place}",
        maybe(
            rng,
            0.6,
            f"Área do terreno {rng.randint(100, 600)} m²   Área construída {rng.randint(50, 300)} m²   Valor venal {_brl(rng.randint(80, 900) * 100000)}",
        ),
        pools.columns(rows, align="llr"),
        maybe(
            rng,
            0.5,
            "Pague na rede bancária ou casas lotéricas. Após o vencimento incidem multa e juros.",
        ),
        pools.linha_digitavel(rng, utility=True),
    )
    return Doc(
        text, pools.filename(rng, _PT, rng.choice((f"IPTU {day.year}", "carne iptu", "guia iptu")))
    )


def _water_bill(rng: random.Random) -> Doc:
    read, place = pools.date(rng), pools.address(rng, "br")
    issued = read + dt.timedelta(days=rng.randint(0, 3))
    due = issued + dt.timedelta(days=rng.randint(9, 20))
    used, start = rng.randint(4, 38), rng.randint(100, 3000)
    fixed, price = rng.randint(2500, 4800), rng.randint(280, 990)
    water = fixed + used * price
    sewer = water * rng.choice((50, 80, 100)) // 100
    lines = [("ÁGUA", water), (rng.choice(("ESGOTO", "COLETA E TRATAMENTO DE ESGOTO")), sewer)]
    if rng.random() < 0.4:
        lines.append(("MULTA POR ATRASO REF. CONTA ANTERIOR", rng.randint(100, 700)))
    if rng.random() < 0.3:
        lines.append(("PARCELAMENTO DE DÉBITO 03/06", rng.randint(2000, 9000)))
    total = sum(amount for _, amount in lines)
    past = [(read.year * 12 + read.month - 1 - back) for back in range(1, 7)]
    volumes = [max(1, used + rng.randint(-6, 6)) for _ in past]
    history = "HISTÓRICO DE CONSUMO\n" + pools.columns(
        [["Mês/Ano", "Dias", "m³"]]
        + [
            [f"{month % 12 + 1:02d}/{month // 12}", str(rng.randint(28, 33)), str(volume)]
            for month, volume in zip(past, volumes, strict=True)
        ]
        + [["Média 6 meses", "", str(sum(volumes) // len(volumes))]],
        align="lrr",
    )
    charges = "DESCRIÇÃO DOS SERVIÇOS\n" + pools.columns(
        [["Lançamento", "Valor (R$)"]]
        + [[name, pools.money(amount, "br", symbol=False)] for name, amount in lines],
        align="lr",
    )
    reading = "DADOS DA LEITURA\n" + pools.columns(
        [
            ["Hidrômetro", "Leitura anterior", "Leitura atual", "Consumo m³", "Próxima leitura"],
            [
                f"{rng.choice('ABY')}{pools.digits(rng, 2)}{rng.choice('LNS')}{pools.digits(rng, 6)}",
                str(start),
                str(start + used),
                str(used),
                _day(read + dt.timedelta(days=30)),
            ],
        ]
    )
    quality = "QUALIDADE DA ÁGUA DISTRIBUÍDA (Decreto 5.440/2005)\n" + pools.columns(
        [
            ["Parâmetro", "Análises exigidas", "Realizadas", "Em conformidade"],
            *(
                [name, str(count), str(count + 2), str(count + rng.randint(0, 2))]
                for name, count in (
                    ("Turbidez", 42),
                    ("Cor aparente", 10),
                    ("Cloro residual livre", 42),
                    ("Coliformes totais", 42),
                )
            ),
        ],
        align="lrrr",
    )
    blocks = [
        pools.side_by_side(charges, history) if rng.random() < 0.6 else page(charges, history),
        reading,
        maybe(rng, 0.7, quality),
        maybe(
            rng,
            0.35,
            f"DECLARAÇÃO DE QUITAÇÃO ANUAL\nEm atendimento à Lei 12.007/2009, declaramos que não constam débitos desta matrícula no ano de {read.year - 1}.",
        ),
    ]
    rng.shuffle(blocks)
    name = rng.choice(
        (
            f"COMPANHIA {pools.brand(rng, 'br').upper()} DE SANEAMENTO",
            f"SAAE - SERVIÇO AUTÔNOMO DE ÁGUA E ESGOTO DE {place.city.upper()}",
            f"ÁGUAS DE {pools.brand(rng, 'br').upper()} S.A.",
        )
    )
    text = page(
        f"{name}\nCNPJ {pools.cnpj(rng)}\n{maybe(rng, 0.6, f'Nota Fiscal de Água e Saneamento nº {pools.digits(rng, 9)} Série 1')}".strip(),
        f"{pools.person(rng, 'br').upper()}\n{place}",
        pools.columns(
            [
                ["Matrícula", "Referência", "Vencimento", "Total a pagar"],
                [
                    f"{pools.digits(rng, 7)}-{rng.randrange(10)}",
                    f"{read:%m/%Y}",
                    _day(due),
                    _brl(total),
                ],
                ["Localização", "Emissão", "Categoria", "Unidades"],
                [
                    f"{pools.digits(rng, 3)}.{pools.digits(rng, 2)}.{pools.digits(rng, 3)}.{pools.digits(rng, 4)}",
                    _day(issued),
                    rng.choice(("Residencial", "Residencial", "Social", "Comercial")),
                    "1",
                ],
            ]
        ),
        *blocks,
        maybe(
            rng,
            0.7,
            "Após o vencimento: multa de 2% e juros de mora de 0,033% ao dia, cobrados na próxima conta. A falta de pagamento sujeita o imóvel à interrupção do fornecimento.",
        ),
        maybe(rng, 0.6, f"Atendimento 24 horas {pools.phone(rng, 'br')}. Vazamento na rua? Avise."),
        f"Destaque aqui   Matrícula   Vencimento {_day(due)}   Valor {_brl(total)}\n{pools.linha_digitavel(rng, utility=True)}",
    )
    return Doc(
        text,
        pools.filename(
            rng, _PT, rng.choice(("conta de água", f"agua {read:%m-%Y}", "2a via água"))
        ),
    )


# --- statements ----------------------------------------------------------------------------


def _fgts(rng: random.Random) -> Doc:
    start = pools.date(rng).replace(day=7)
    balance, pay = rng.randint(100000, 3000000), rng.randint(15, 90) * 800
    first = balance
    rows = [["DATA", "LANÇAMENTO", "VALOR", "TOTAL"]]
    for n in range(rng.randint(4, 10)):
        when = start + dt.timedelta(days=30 * n)
        for name, amount in (
            ("DEPÓSITO " + pools.date_text(when, "br", "month").upper(), pay),
            ("CRÉDITO DE JAM", balance * 25 // 10000),
        ):
            balance += amount
            rows.append([_day(when), name, _brl(amount), _brl(balance)])
    text = page(
        f"FUNDO DE GARANTIA DO TEMPO DE SERVIÇO\n{rng.choice(('EXTRATO DO TRABALHADOR', 'Extrato analítico FGTS', 'EXTRATO DE CONTA VINCULADA'))}",
        f"Empregador: {pools.company(rng, 'br')}\nTrabalhador: {pools.person(rng, 'br')}\nPIS/PASEP: ***.{pools.digits(rng, 5)}.**-*   Admissão: {_day(start - dt.timedelta(days=rng.randint(100, 2000)))}",
        f"Saldo anterior {_brl(first)}",
        pools.columns(rows, align="llrr"),
        maybe(rng, 0.5, "Valor para fins rescisórios sujeito a confirmação."),
    )
    return Doc(text, pools.filename(rng, _PT, rng.choice(("extrato FGTS", "fgts"))))


def _investments(rng: random.Random) -> Doc:
    day = pools.date(rng)
    names = rng.sample(
        (
            "CDB pós-fixado 105% CDI",
            "Tesouro Selic",
            "Fundo de ações",
            "LCI 92% CDI",
            "Fundo multimercado",
            "Tesouro IPCA+",
        ),
        rng.randint(2, 5),
    )
    rows, total = [["Ativo", "Aplicado", "Rendimento bruto", "Posição"]], 0
    for name in names:
        put, gain = rng.randint(1000, 60000) * 100, rng.randint(-20000, 300000)
        total += put + gain
        rows.append([name, _brl(put), _brl(gain), _brl(put + gain)])
    blocks = [
        rng.choice(("Posição consolidada", "Seus investimentos"))
        + "\n"
        + pools.columns(rows, align="lrrr"),
        maybe(
            rng,
            0.7,
            f"Movimentações do período\n{_day(day)}  Aplicação {names[0]}  {_brl(rng.randint(1000, 9000) * 100)}\n{_day(day)}  IR sobre resgate  {_brl(-rng.randint(1000, 30000))}",
        ),
        maybe(rng, 0.5, "Rentabilidade passada não garante rentabilidade futura."),
    ]
    rng.shuffle(blocks)
    text = page(
        f"{pools.brand(rng, 'br')} Investimentos\n{rng.choice(('Extrato de investimentos', 'Relatório mensal da carteira'))}\nReferência: {pools.date_text(day, 'br', 'month')}",
        f"{pools.person(rng, 'br')}   Conta {pools.bank_account(rng, 'br')[1]}   Patrimônio total {_brl(total)}",
        *blocks,
    )
    return Doc(
        text, pools.filename(rng, _PT, rng.choice(("extrato investimentos", "posição carteira")))
    )


def _savings(rng: random.Random) -> Doc:
    start = pools.date(rng).replace(day=1)
    end = (start + dt.timedelta(days=31)).replace(day=1) - dt.timedelta(days=1)
    birthday, balance = rng.randint(1, 28), rng.randint(20000, 4000000)

    def signed(cents: int) -> str:
        return pools.money(abs(cents), "br", symbol=False) + ("D" if cents < 0 else "C")

    rows = [["Data Mov.", "Nr. Doc.", "Histórico", "Valor (R$)", "Saldo (R$)"]]
    rows.append(["", "", "SALDO ANTERIOR", "", signed(balance)])
    moves = [(birthday, 0, "CORRECAO MONETARIA", 17), (birthday, 1, "CREDITO JUROS", 50)]
    for _ in range(rng.randint(1, 7)):
        kind = rng.choice(
            ("DEP DINHEIRO", "CRED PIX", "CRED TRANSF", "ENVIO PIX", "SAQUE", "DEB AUTOR")
        )
        moves.append((rng.randint(1, 28), 2, kind, 0))
    for when, order, name, basis in sorted(moves):
        if basis:
            amount = balance * basis // 10000
        elif name in {"ENVIO PIX", "SAQUE", "DEB AUTOR"}:
            amount = -min(rng.randint(20, 900) * 100, balance // 2)
        else:
            amount = rng.randint(20, 1500) * 100
        balance += amount
        number = "000000" if order < 2 else pools.digits(rng, 6)
        rows.append([_day(start.replace(day=when)), number, name, signed(amount), signed(balance)])
    rows.append(["", "", rng.choice(("SALDO FINAL", "SALDO TOTAL")), "", signed(balance)])
    branch, account = pools.bank_account(rng, "br")
    text = page(
        f"{rng.choice(('Banco', 'Caixa de Crédito', 'Cooperativa'))} {pools.brand(rng, 'br')}   Internet Banking\n{rng.choice(('Extrato das Contas Individuais', 'Extrato de poupança', 'Poupança - extrato por período'))}",
        f"Conta (agência / produto / número)   {branch} / {rng.choice(('013', '1288', '022'))} / {account}\nNome   {pools.person(rng, 'br').upper()}\nPeríodo   de {_day(start)} até {_day(end)}",
        pools.columns(rows, align="lllrr"),
        maybe(rng, 0.5, f"Dia de aniversário da conta: {birthday:02d}"),
        maybe(
            rng,
            0.6,
            "O Saldo Total é a soma do Saldo Disponível e do Saldo Bloqueado.\nO Saldo Final é o saldo no último dia do período informado.",
        ),
        maybe(rng, 0.4, f"Emitido em {_day(end + dt.timedelta(days=rng.randint(1, 20)))}   1/1"),
    )
    return Doc(text, pools.filename(rng, _PT, rng.choice(("extrato poupança", "poupanca"))))


# --- contracts -----------------------------------------------------------------------------


def _nda(rng: random.Random) -> Doc:
    place = pools.address(rng, "br")
    terms = [
        "Considera-se informação confidencial todo dado técnico, comercial ou financeiro revelado por uma parte à outra.",
        "A parte receptora obriga-se a não divulgar, copiar ou usar as informações para fim diverso do aqui previsto.",
        f"As obrigações de sigilo permanecem por {rng.randint(2, 10)} anos após o término das tratativas.",
        f"A violação sujeita a parte infratora a multa de {_brl(rng.randint(10, 200) * 100000)}, sem prejuízo de perdas e danos.",
        "Não se considera confidencial a informação que já era pública na data da revelação.",
        "Finda a relação, todo material recebido deverá ser devolvido ou destruído.",
    ]
    text = page(
        rng.choice(
            (
                "ACORDO DE CONFIDENCIALIDADE",
                "TERMO DE CONFIDENCIALIDADE E SIGILO",
                "ACORDO DE NÃO DIVULGAÇÃO (NDA)",
            )
        ),
        f"Entre {pools.company(rng, 'br')}, CNPJ {pools.cnpj(rng)}, e {pools.person(rng, 'br')}, CPF {pools.cpf(rng)}, fica ajustado o que segue.",
        *(f"{n}. {term}" for n, term in enumerate(rng.sample(terms, rng.randint(4, 6)), 1)),
        f"As partes elegem o foro de {place.city}/{place.state}.\n{place.city}, {pools.date_text(pools.date(rng), 'br', 'long')}",
    )
    return Doc(
        text,
        pools.filename(
            rng,
            _PT,
            rng.choice(("NDA", "acordo confidencialidade", "termo de sigilo")),
            rng.choice(("docx", "pdf", "odt")),
        ),
    )


def _insurance(rng: random.Random) -> Doc:
    start = pools.date(rng)
    covers = rng.sample(
        (
            "Colisão, incêndio e roubo",
            "Danos materiais a terceiros",
            "Danos corporais a terceiros",
            "Assistência 24 horas",
            "Vidros e faróis",
            "Carro reserva",
        ),
        rng.randint(3, 6),
    )
    rows = [["Cobertura", "Limite máximo de indenização"]] + [
        [cover, _brl(rng.randint(5, 200) * 100000)] for cover in covers
    ]
    blocks = [
        "Coberturas contratadas\n" + pools.columns(rows, align="lr"),
        f"Segurado: {pools.person(rng, 'br')}   CPF {pools.cpf(rng)}\n{pools.address(rng, 'br')}",
        f"Veículo {rng.choice(('hatch 1.0', 'sedã 1.6', 'utilitário 2.0'))}, ano {start.year - rng.randint(0, 9)}   Franquia {_brl(rng.randint(10, 60) * 10000)}",
    ]
    rng.shuffle(blocks)
    text = page(
        f"{pools.brand(rng, 'br')} Seguros S.A.\n{rng.choice(('APÓLICE DE SEGURO AUTOMÓVEL', 'Apólice de seguro'))} nº {pools.digits(rng, 12)}",
        f"Vigência: das 24h de {_day(start)} às 24h de {_day(start + dt.timedelta(days=365))}",
        *blocks,
        f"Prêmio total {_brl(rng.randint(100, 600) * 1000)}, quitado.",
        "Condições gerais\nA seguradora obriga-se a indenizar o segurado, nos termos desta apólice, pelos prejuízos decorrentes dos riscos cobertos.",
    )
    return Doc(text, pools.filename(rng, _PT, rng.choice(("apólice", "seguro carro"))))


def _internship(rng: random.Random) -> Doc:
    start, place = pools.date(rng), pools.address(rng, "br")
    end = start + dt.timedelta(days=rng.choice((180, 364, 364, 728)))
    course = rng.choice(("Administração", "Enfermagem", "Direito", "Engenharia Civil", "Pedagogia"))
    school = f"{rng.choice(('Universidade', 'Faculdade', 'Centro Universitário'))} {pools.brand(rng, 'br')}"
    daily, paid = rng.choice((4, 5, 6)), rng.random() < 0.75
    parties = page(
        f"CONCEDENTE\nRazão social: {pools.company(rng, 'br')}   CNPJ: {pools.cnpj(rng)}\nEndereço: {place}\nRepresentante: {pools.person(rng, 'br')}   Cargo: {rng.choice(('Sócio-administrador', 'Gerente de pessoal'))}",
        f"INTERVENIENTE\nInstituição de ensino: {school}   CNPJ: {pools.cnpj(rng)}\nProfessor(a) orientador(a): {pools.person(rng, 'br')}",
        f"ESTAGIÁRIO(A)\nNome: {pools.person(rng, 'br')}   CPF: {pools.cpf(rng)}\nCurso: {course}   Período: {rng.randint(2, 9)}º   Matrícula: {pools.digits(rng, 8)}",
    )
    fixed = [
        f"O presente termo autoriza a realização de estágio curricular {rng.choice(('obrigatório', 'não obrigatório'))} por aluno do curso de {course}, de {_day(start)} a {_day(end)}.",
        "O estágio não cria vínculo empregatício de qualquer natureza, conforme o art. 3º da Lei nº 11.788, de 25 de setembro de 2008.",
        f"A jornada será de {daily} horas diárias e {daily * 5} horas semanais, em horário compatível com as aulas.",
        f"A concedente pagará bolsa mensal de {_brl(rng.randint(60, 220) * 1000)} e auxílio-transporte, até o quinto dia útil do mês seguinte."
        if paid
        else "O estágio não será remunerado, por se tratar de atividade obrigatória prevista no projeto do curso.",
    ]
    others = [
        f"O estagiário estará coberto por seguro contra acidentes pessoais, apólice nº {pools.digits(rng, 10)}.",
        "Qualquer das partes poderá encerrar o estágio a todo tempo, mediante aviso por escrito com cinco dias de antecedência.",
        "O trancamento da matrícula, o abandono ou a conclusão do curso fazem cessar de imediato este termo.",
        "É assegurado recesso de trinta dias a cada doze meses de estágio, de preferência nas férias escolares.",
        "O estagiário apresentará à instituição de ensino, a cada seis meses, relatório das atividades.",
        "Nos períodos de avaliação escolar a carga horária será reduzida à metade.",
        "O estagiário obriga-se a guardar sigilo sobre os dados a que tiver acesso e a zelar pelos equipamentos.",
        "As atividades deverão guardar relação com a formação acadêmica, vedado o desvio de função.",
    ]
    clauses = [*fixed, *rng.sample(others, rng.randint(4, 8))]
    text = page(
        f"{rng.choice(('TERMO DE COMPROMISSO DE ESTÁGIO', 'TERMO DE COMPROMISSO DE ESTÁGIO - TCE', 'ACORDO DE COOPERAÇÃO E TERMO DE COMPROMISSO DE ESTÁGIO'))}\n{maybe(rng, 0.5, 'Lei Federal nº 11.788/2008')}".strip(),
        parties,
        "As partes acima qualificadas ajustam entre si o seguinte:",
        *(f"Cláusula {n}ª\n{clause}" for n, clause in enumerate(clauses, 1)),
        maybe(
            rng,
            0.6,
            "PLANO DE ATIVIDADES\nApoio às rotinas do setor, organização de arquivos e acompanhamento de atendimentos, sob supervisão.",
        ),
        f"{place.city}, {pools.date_text(start, 'br', 'long')}",
        "______________________   ______________________   ______________________\nConcedente   Estagiário(a)   Instituição de ensino",
    )
    return Doc(
        text,
        pools.filename(
            rng,
            _PT,
            rng.choice(("TCE", "termo de estágio", "estagio")),
            rng.choice(("pdf", "docx")),
        ),
    )


# --- identity ------------------------------------------------------------------------------


def _rg_scan(rng: random.Random) -> Doc:
    born = pools.date(rng).replace(year=rng.randint(1950, 2004), day=rng.randint(1, 28))
    place = pools.address(rng, "br")
    lines = [
        f"{rng.choice(('ESTADO', 'GOVERNO DO ESTADO'))} - {place.state}  SECRETARIA DA SEGURANÇA PÚBLICA",
        "INSTITUTO DE IDENTIFICAÇÃO",
        "CARTEIRA DE IDENTIDADE",
        rng.choice(
            ("VÁLIDA EM TODO O TERRITÓRIO NACIONAL", "POLEGAR DIREITO  ASSINATURA DO TITULAR")
        ),
        f"REGISTRO GERAL {pools.digits(rng, 2)}.{pools.digits(rng, 3)}.{pools.digits(rng, 3)}-{rng.randrange(10)}  DATA DE EXPEDIÇÃO {_day(pools.date(rng))}",
        f"NOME {pools.person(rng, 'br').upper()}",
        f"FILIAÇÃO {pools.person(rng, 'br', female=False).upper()} {pools.person(rng, 'br', female=True).upper()}",
        f"NATURALIDADE {place.city.upper()} - {place.state}  DATA DE NASCIMENTO {_day(born)}",
        maybe(rng, 0.6, f"DOC ORIGEM CERT NASC LV {rng.randint(1, 90)} FL {rng.randint(1, 300)}"),
        maybe(rng, 0.6, f"CPF {pools.cpf(rng)}"),
    ]
    text = noise.ocr_noise("\n".join(line for line in lines if line), rng, rng.uniform(0.04, 0.1))
    return Doc(
        text, pools.filename(rng, _PT, rng.choice(("RG", "rg frente e verso", "identidade")))
    )


def _marriage_certificate(rng: random.Random) -> Doc:
    day = pools.date(rng)
    he, she = pools.person(rng, "br", female=False), pools.person(rng, "br", female=True)
    text = "\n".join(
        (
            "REPÚBLICA FEDERATIVA DO BRASIL",
            "REGISTRO CIVIL DAS PESSOAS NATURAIS",
            "CERTIDÃO DE CASAMENTO",
            f"Nomes: {she} e {he}",
            f"Matrícula: {pools.digits(rng, 6)} {pools.digits(rng, 2)} {pools.digits(rng, 2)} {day.year} 2 {pools.digits(rng, 5)}",
            f"Data de registro do casamento: {pools.date_text(day, 'br', 'long')}",
            f"Regime de bens: {rng.choice(('comunhão parcial de bens', 'separação total de bens', 'comunhão universal de bens'))}",
            f"Nome que cada um dos cônjuges passou a utilizar: {rng.choice(('sem alteração', she + ' ' + he.split()[-1]))}",
            maybe(rng, 0.5, "Observações / averbações: nada consta."),
            f"{pools.address(rng, 'br').city}, {_day(day + dt.timedelta(days=rng.randint(1, 90)))}. Escrevente autorizado(a) {pools.person(rng, 'br')}",
        )
    )
    return Doc(text, pools.filename(rng, _PT, "certidão casamento"))


def _voter_card(rng: random.Random) -> Doc:
    born = pools.date(rng).replace(year=rng.randint(1950, 2006), day=rng.randint(1, 28))
    place = pools.address(rng, "br")
    # The ninth and tenth digits are the state, 01 to 28: a higher one is nobody's number.
    number = (
        f"{pools.digits(rng, 4)} {pools.digits(rng, 4)} {rng.randint(30, 99)}{pools.digits(rng, 2)}"
    )
    zone, section = f"{rng.randint(1, 420):03d}", f"{rng.randint(1, 900):04d}"
    name = pools.person(rng, "br").upper()
    parents = f"{pools.person(rng, 'br', female=True).upper()}\n{pools.person(rng, 'br', female=False).upper()}"
    issued = _day(pools.date(rng))
    if rng.random() < 0.6:
        lines = [
            "REPÚBLICA FEDERATIVA DO BRASIL",
            "JUSTIÇA ELEITORAL",
            "TÍTULO ELEITORAL",
            maybe(rng, 0.5, "IDENTIFICAÇÃO BIOMÉTRICA"),
            f"NOME DO ELEITOR\n{name}",
            f"DATA DE NASCIMENTO   Nº INSCRIÇÃO   ZONA   SEÇÃO\n{_day(born)}   {number}   {zone}   {section}",
            f"MUNICÍPIO / UF   DATA DE EMISSÃO\n{place.city.upper()}/{place.state}   {issued}",
            f"JUIZ ELEITORAL\n{pools.person(rng, 'br').upper()}",
            maybe(rng, 0.6, "POLEGAR DIREITO\nASSINATURA OU IMPRESSÃO DIGITAL DO ELEITOR"),
        ]
        text = noise.ocr_noise(
            "\n".join(line for line in lines if line), rng, rng.uniform(0.02, 0.08)
        )
    else:
        text = page(
            "Justiça Eleitoral\nTítulo Eleitoral",
            f"Eleitor(a)\n{name}",
            pools.columns(
                [
                    ["Inscrição", "Zona", "Seção", "Nascimento"],
                    [number, zone, section, _day(born)],
                    ["Município", "UF", "Emissão"],
                    [place.city.upper(), place.state, issued],
                ]
            ),
            f"Filiação\n{parents}",
            maybe(rng, 0.6, "Biometria coletada"),
            f"Código de validação   {'.'.join(''.join(rng.choices('ABCDEFGHJKLMNPQRSTUVWXYZ0123456789+', k=4)) for _ in range(4))}",
        )
    return Doc(
        text, pools.filename(rng, _PT, rng.choice(("título de eleitor", "titulo eleitoral")))
    )


# --- manuals -------------------------------------------------------------------------------


def _furniture_assembly(rng: random.Random) -> Doc:
    piece = rng.choice(
        ("Estante 5 prateleiras", "Guarda-roupa 3 portas", "Mesa de escritório", "Cômoda 4 gavetas")
    )
    parts = [["Peça", "Descrição", "Qtd"]] + [
        [letter, name, str(rng.randint(1, 8))]
        for letter, name in zip(
            "ABCDE", ("Lateral direita", "Lateral esquerda", "Base", "Tampo", "Fundo"), strict=True
        )
    ]
    steps = [
        "Fixe as cavilhas nas laterais e encaixe a base.",
        "Parafuse o tampo sem apertar totalmente.",
        "Confira o esquadro e pregue o fundo.",
        "Aperte todos os parafusos e coloque os tapa-furos.",
        "Prenda o móvel à parede com a cantoneira fornecida.",
    ]
    text = page(
        f"{pools.brand(rng, 'br')} Móveis\n{rng.choice(('INSTRUÇÕES DE MONTAGEM', 'Esquema de montagem', 'Manual de montagem'))}\n{piece}",
        maybe(
            rng,
            0.6,
            f"Ferramentas necessárias: chave Phillips, martelo e trena. São necessárias {rng.choice((1, 2))} pessoa(s).",
        ),
        "Lista de peças\n" + pools.columns(parts, align="llr"),
        "\n".join(f"Passo {n}: {step}" for n, step in enumerate(steps[: rng.randint(3, 5)], 1)),
        maybe(
            rng, 0.5, f"Peso máximo por prateleira: {rng.randint(5, 25)} kg. Limpe com pano seco."
        ),
    )
    return Doc(text, pools.filename(rng, _PT, rng.choice(("montagem", f"montagem {piece}"))))


def _router_quick_start(rng: random.Random) -> Doc:
    steps = [
        "Conecte o cabo de internet na porta azul.",
        "Ligue a fonte e aguarde a luz ficar verde.",
        f"No celular, entre na rede Wi-Fi {pools.unaccent(pools.brand(rng, 'br')).replace(' ', '')}_{pools.digits(rng, 4)}.",
        f"Abra 192.168.{rng.randrange(2)}.1 e crie uma senha.",
    ]
    text = page(
        f"{rng.choice(('Comece por aqui', 'Guia rápido', 'Início rápido'))}\nRoteador {pools.brand(rng, 'br')} AC{rng.choice((750, 1200, 1900))}",
        "\n".join(f"{n} {step}" for n, step in enumerate(steps, 1)),
        maybe(rng, 0.5, "Luz vermelha? Desligue o aparelho, espere dez segundos e ligue de novo."),
        maybe(rng, 0.4, f"Precisa de ajuda? {pools.phone(rng, 'br')}"),
    )
    return Doc(text, pools.filename(rng, _PT, "guia rápido roteador"))


def _blood_pressure_monitor(rng: random.Random) -> Doc:
    model = f"{rng.choice(('BP', 'MP', 'PA'))}{rng.randint(100, 899)}"
    kind = rng.choice(("braço", "pulso"))
    use = [
        "Relaxe por cinco minutos antes de medir. Não fale nem se mova durante a medição.",
        f"Coloque a braçadeira no {kind} esquerdo, sobre a pele, sem apertar demais.",
        "Mantenha a braçadeira na altura do coração e apoie o cotovelo na mesa.",
        "Pressione INICIAR/PARAR. O aparelho infla sozinho e mostra o resultado em cerca de 40 segundos.",
        "Aguarde pelo menos três minutos antes de repetir.",
    ]
    faults = [
        ["Visor", "O que pode ser", "O que fazer"],
        ["E 01", "Braçadeira muito apertada ou solta", "Ajuste e meça de novo"],
        ["E 02", "Movimento ou fala", "Relaxe um momento e repita"],
        ["E 03", "Pulso não detectado", "Afaste a manga da roupa"],
        ["Pilha piscando", "Carga baixa", "Troque todas as pilhas"],
    ]
    parts = [
        "Descrição geral\nEste monitor mede a pressão sistólica, a pressão diastólica e a pulsação pelo método oscilométrico e guarda as últimas "
        + f"{rng.choice((60, 90, 120))} medições de cada usuário.",
        "Contraindicações\nNão utilize em recém-nascidos. Gestantes e portadores de marcapasso devem consultar o médico antes do uso.",
        "Informações de segurança\nEste aparelho não substitui a consulta. Não altere a dose de nenhum remédio com base nas medidas obtidas em casa.\nNão desmonte o produto nem use a braçadeira sobre feridas.",
        f"Colocação das pilhas\nAbra a tampa no verso e insira {rng.choice((2, 4))} pilhas AAA conforme a polaridade indicada. Retire-as se o aparelho for ficar guardado por muito tempo.",
        "Memória\nCom o monitor desligado, pressione M para ver a média das três últimas medidas. Mantenha M pressionado por três segundos para apagar os registros.",
        "Manutenção\nLimpe com pano seco e macio. Não molhe a braçadeira. Guarde longe do sol e da poeira.",
        "Solução de problemas\n" + pools.columns(faults),
        f"Garantia\n{rng.choice((1, 2, 5))} ano(s) contra defeitos de fabricação, a contar da compra. Guarde a nota fiscal. A garantia não cobre queda, umidade ou pilhas vazadas.",
    ]
    measuring = "Como medir\n" + "\n".join(f"{n}. {step}" for n, step in enumerate(use, 1))
    first, rest = parts[:3], parts[3:]
    text = page(
        f"{pools.brand(rng, 'br')}\nMONITOR DE PRESSÃO ARTERIAL DE {kind.upper()}\nModelo {model}\n{rng.choice(('Manual de Instruções', 'Manual do Usuário', 'Instruções de uso'))}",
        maybe(
            rng, 0.6, "Leia este manual antes de usar o aparelho e guarde-o para consultas futuras."
        ),
        *rng.sample(first, rng.randint(2, 3)),
        measuring,
        *rng.sample(rest, rng.randint(2, 5)),
        maybe(rng, 0.4, f"Atendimento ao cliente {pools.phone(rng, 'br')}"),
    )
    return Doc(
        text, pools.filename(rng, _PT, rng.choice((f"manual {model}", "manual medidor pressão")))
    )


# --- reading -------------------------------------------------------------------------------


def _market_report(rng: random.Random) -> Doc:
    year = pools.date(rng).year
    sector = rng.choice(
        ("panificação", "turismo rural", "energia solar residencial", "moda circular")
    )
    parts = [
        f"Panorama\nO setor de {sector} cresceu {rng.randint(2, 19)}% em {year - 1}, puxado pelas regiões Nordeste e Sul.",
        f"Consumo\nSeis em cada dez entrevistados afirmam ter gastado mais com {sector} do que no ano anterior.",
        "Desafios\nCusto do crédito, falta de mão de obra e informalidade seguem como os principais entraves.",
        f"Perspectivas\nEspera-se expansão moderada até {year + 3}, com maior presença de pequenos negócios.",
        f"Nota metodológica\nForam ouvidas {rng.randint(300, 3000)} empresas entre março e maio.",
    ]
    text = page(
        f"{rng.choice(('Relatório setorial', 'Panorama do setor', 'Estudo de mercado'))} {year}\nO mercado de {sector} no Brasil\nInstituto {pools.brand(rng, 'br')}",
        maybe(
            rng,
            0.6,
            "Sumário executivo\nEste relatório reúne dados de produção, emprego e consumo e discute tendências para os próximos anos.",
        ),
        *rng.sample(parts, rng.randint(3, 5)),
        maybe(
            rng,
            0.4,
            f"Coordenação: {pools.person(rng, 'br')}. Pesquisa: {pools.person(rng, 'br')}.",
        ),
    )
    return Doc(
        text, pools.filename(rng, _PT, rng.choice(("relatorio setorial", f"estudo {sector}")))
    )


def _money_article(rng: random.Random) -> Doc:
    passages = [
        "Quem abre a fatura do cartão e paga só o mínimo raramente percebe quanto a dívida cresce até o mês seguinte.",
        f'"Eu guardava os boletos numa gaveta para não ver", conta {pools.person(rng, "br")}, que levou dois anos para sair do vermelho.',
        "Especialistas sugerem começar pelo extrato: anotar cada gasto de um mês inteiro antes de cortar qualquer coisa.",
        "Renegociar o contrato de aluguel também entrou na lista de muitas famílias ouvidas pela reportagem.",
        "O hábito de guardar recibos, comum entre os avós, volta agora na forma de aplicativos.",
        "Para a economista, a escola deveria falar de juros antes de falar de investimentos.",
    ]
    text = page(
        f"Revista {pools.brand(rng, 'br')}   Edição {rng.randint(20, 400)}   {pools.date_text(pools.date(rng), 'br', 'month')}",
        f"{rng.choice(('O mês que não cabe no salário', 'A conta que nunca fecha', 'Dinheiro também se aprende'))}\nPor {pools.person(rng, 'br')}",
        *rng.sample(passages, rng.randint(4, 6)),
    )
    return Doc(text, pools.filename(rng, _PT, "revista"))


_BOOKLET_CHAPTERS = (
    ("Consumir é escolher", "Toda compra começa antes da loja, no momento em que decidimos que alguma coisa nos falta. Vale esperar um dia e perguntar de novo."),
    ("Seus direitos na prática", "A lei protege quem compra, mas a proteção só funciona quando a pessoa sabe que ela existe. Produto com defeito pode ser reclamado, e a oferta anunciada deve ser cumprida."),
    ("Compras pela internet", "Quem compra à distância não toca no produto. Por isso a lei permite desistir em sete dias, sem explicar o motivo. Antes de pagar, confira quem está vendendo."),
    ("Golpes mais comuns", "O golpista tem pressa e quer que você tenha também. Um boleto que chega fora de hora, um motoboy que vem buscar o cartão, uma ligação que pede a senha: em todos os casos, pare e desligue."),
    ("O orçamento da casa", "Anotar o que entra e o que sai não muda a renda, mas muda a conversa. A família que olha para a mesma folha costuma discutir menos."),
    ("Crédito e dívida", "Parcela pequena também é dívida. O que importa é a soma das parcelas, e não o tamanho de cada uma."),
    ("Água, energia e lixo", "O que jogamos fora também foi comprado. Reduzir o desperdício é bom para o bolso e para a cidade."),
    ("Onde reclamar", "Comece pela própria empresa e anote o protocolo. Se não resolver, procure o órgão de defesa do consumidor da sua cidade."),
)  # fmt: skip


def _consumer_booklet(rng: random.Random) -> Doc:
    chapters = rng.sample(_BOOKLET_CHAPTERS, rng.randint(5, 8))
    at, contents = 5, [f"Apresentação {'.' * rng.randint(30, 50)} 4"]
    for name, _ in chapters:
        contents.append(f"{name} {'.' * rng.randint(20, 50)} {at}")
        at += rng.randint(2, 9)
    contents.append(f"Referências {'.' * rng.randint(30, 50)} {at}")
    region = pools.address(rng, "br")
    text = page(
        f"{rng.choice(('Cartilha do Consumidor', 'Cartilha de Educação para o Consumo', 'Guia do consumo consciente'))}\n{maybe(rng, 0.5, rng.choice(('Conhecer para escolher melhor', 'Informação que cabe no bolso')))}\n{region.city}, {pools.date(rng).year}".replace(
            "\n\n", "\n"
        ),
        maybe(
            rng,
            0.7,
            f"EXPEDIENTE\nTexto: {pools.person(rng, 'br')}\nRevisão: {pools.person(rng, 'br')}\nProjeto gráfico: {pools.brand(rng, 'br')} Editora",
        ),
        "SUMÁRIO\n" + "\n".join(contents),
        "APRESENTAÇÃO\nEsta cartilha nasceu das dúvidas que chegam todos os dias ao balcão de atendimento. Ela não substitui a lei nem o advogado. Quer apenas que o leitor saiba o que perguntar.",
        *(
            f"{n}. {name.upper()}\n{prose}"
            for n, (name, prose) in enumerate(chapters[: rng.randint(1, 4)], 1)
        ),
    )
    return Doc(text, pools.filename(rng, _PT, rng.choice(("cartilha", "cartilha consumidor"))))


# --- distractors ---------------------------------------------------------------------------


def _boarding_pass(rng: random.Random) -> Doc:
    start, end = rng.sample(
        ("GRU São Paulo", "REC Recife", "POA Porto Alegre", "BSB Brasília", "MAO Manaus"), 2
    )
    facts = [
        f"Passageiro {pools.person(rng, 'br').upper()}",
        f"Voo {''.join(rng.choices('BCDFKR', k=2))} {rng.randint(1000, 5999)}   Data {_day(pools.date(rng))}",
        f"De {start}   Para {end}",
        f"Portão {rng.randint(1, 40)}   Embarque {rng.randint(5, 22):02d}:{rng.randrange(0, 60, 5):02d}   Assento {rng.randint(1, 31)}{rng.choice('ABCDEF')}   Grupo {rng.randint(1, 5)}",
        f"Localizador {''.join(rng.choices('ABCDEFGHJKLMNPQRSTUVWXYZ', k=6))}",
    ]
    rng.shuffle(facts)
    text = page(
        rng.choice(("CARTÃO DE EMBARQUE", "Cartão de embarque / Boarding pass")),
        *facts,
        "O portão fecha 15 minutos antes da partida.",
    )
    return Doc(text, pools.filename(rng, _PT, "cartão de embarque"))


def _prescription(rng: random.Random) -> Doc:
    drugs = rng.sample(
        (
            "Amoxicilina 500 mg - 1 cápsula de 8 em 8 horas por 7 dias",
            "Ibuprofeno 600 mg - 1 comprimido após o almoço",
            "Loratadina 10 mg - 1 comprimido à noite",
            "Soro nasal - 3 vezes ao dia",
        ),
        rng.randint(2, 4),
    )
    lines = [
        f"Dr(a). {pools.person(rng, 'br')}  CRM {pools.digits(rng, 5)}",
        rng.choice(("RECEITUÁRIO", "Receita médica", "RECEITUÁRIO SIMPLES")),
        f"Para {pools.person(rng, 'br')}",
        "Uso oral",
        *(f"{n}) {drug}" for n, drug in enumerate(drugs, 1)),
        maybe(rng, 0.5, "Retornar em 15 dias."),
        f"{pools.address(rng, 'br').city}, {_day(pools.date(rng))}",
    ]
    text = noise.ocr_noise("\n".join(line for line in lines if line), rng, rng.uniform(0.01, 0.06))
    return Doc(text, pools.filename(rng, _PT, "receita médica"))


def _course_certificate(rng: random.Random) -> Doc:
    course = rng.choice(
        (
            "Planilhas Avançadas",
            "Primeiros Socorros",
            "Gestão de Projetos",
            "Segurança do Trabalho NR-35",
        )
    )
    text = page(
        "CERTIFICADO",
        f"{rng.choice(('Certificamos que', 'O Instituto ' + pools.brand(rng, 'br') + ' certifica que'))} {pools.person(rng, 'br')}, CPF {pools.cpf(rng)}, "
        f"concluiu com aproveitamento o curso de {course}, com carga horária de {rng.choice((8, 20, 40, 60))} horas.",
        f"{pools.address(rng, 'br').city}, {pools.date_text(pools.date(rng), 'br', 'long')}",
        f"{pools.person(rng, 'br')}\n{rng.choice(('Coordenação', 'Direção de ensino'))}",
        maybe(rng, 0.5, f"Código de validação {pools.digits(rng, 10)}"),
    )
    return Doc(text, pools.filename(rng, _PT, f"certificado {course}"))


def _homework(rng: random.Random) -> Doc:
    subject, questions = rng.choice(
        (
            (
                "Matemática",
                (
                    "Resolva a equação 2x + 7 = 19.",
                    "Calcule a área de um triângulo de base 8 cm e altura 5 cm.",
                    "Simplifique a fração 18/24.",
                ),
            ),
            (
                "História",
                (
                    "Cite duas causas da Independência do Brasil.",
                    "O que foi o Quilombo dos Palmares?",
                    "Explique o ciclo do ouro.",
                ),
            ),
            (
                "Ciências",
                (
                    "Desenhe o ciclo da água.",
                    "Diferencie célula animal de célula vegetal.",
                    "O que é fotossíntese?",
                ),
            ),
        )
    )
    text = page(
        f"Escola Municipal {pools.brand(rng, 'br')}\nLista de exercícios de {subject} - {rng.randint(6, 9)}º ano",
        f"Aluno(a): {pools.person(rng, 'br')}   Turma: {rng.choice('ABC')}   Data: {_day(pools.date(rng))}   {maybe(rng, 0.5, 'Nota: ____')}".strip(),
        *(
            f"{n}) {question}\nR: {maybe(rng, 0.4, 'ver caderno')}".strip()
            for n, question in enumerate(rng.sample(questions, 3), 1)
        ),
    )
    return Doc(text, pools.filename(rng, _PT, f"lista {subject}", rng.choice(("pdf", "docx"))))


def _chat_export(rng: random.Random) -> Doc:
    day = pools.date(rng)
    names = [
        pools.person(rng, "br").split()[0],
        pools.person(rng, "br", female=True).split()[0] + " Trabalho",
    ]
    said = (
        "Bom dia!", "Você já pagou o boleto do condomínio?", "Ainda não, me manda de novo?", "<Mídia oculta>", "Consegue assinar o contrato hoje?",
        "kkkkk", "Chego em 10 minutos", "Pode ser às 19h?", "Me passa a chave Pix", "Fechado, obrigada!", "Leva o guarda-chuva",
    )  # fmt: skip
    minute = rng.randint(400, 900)
    lines = []
    for message in rng.sample(said, rng.randint(6, 11)):
        minute += rng.randint(0, 25)
        lines.append(
            f"{_day(day)} {minute // 60:02d}:{minute % 60:02d} - {rng.choice(names)}: {message}"
        )
    return Doc("\n".join(lines), pools.filename(rng, _PT, f"conversa com {names[1]}", "txt"))


def _blank_form(rng: random.Random) -> Doc:
    fields = [
        "Nome completo: ____________________",
        "CPF: ___.___.___-__   RG: ______________",
        "Endereço: ____________________",
        "Telefone: (__) ________",
        "Data de nascimento: __/__/____",
        "Contato de emergência: ______________",
        "Convênio médico: ______________",
    ]
    text = page(
        f"{rng.choice(('FICHA DE INSCRIÇÃO', 'FICHA CADASTRAL', 'FORMULÁRIO DE MATRÍCULA'))}\n{rng.choice(('Academia', 'Escola de Idiomas', 'Clube'))} {pools.brand(rng, 'br')}",
        rng.choice(
            ("Preencha com letra de forma.", "Preencha todos os campos e devolva na recepção.")
        ),
        "\n".join(rng.sample(fields, rng.randint(4, 7))),
        maybe(rng, 0.6, "( ) Autorizo o uso da minha imagem   ( ) Não autorizo"),
        f"Entregar até {_day(pools.date(rng))}.\nAssinatura: ____________________",
    )
    return Doc(
        text,
        pools.filename(
            rng, _PT, rng.choice(("ficha de inscrição", "formulário")), rng.choice(("pdf", "docx"))
        ),
    )


def _income_statement(rng: random.Random) -> Doc:
    year = rng.randint(2021, 2025)
    gross = rng.randint(180, 2400) * 10000 + rng.randrange(10000)
    pension, tax = gross * rng.randint(7, 11) // 100, gross * rng.randint(0, 18) // 100
    bonus = gross // 12

    def rows(*items: tuple[str, int]) -> str:
        return pools.columns(
            [
                [f"{n}. {name}", pools.money(cents, "br", symbol=False)]
                for n, (name, cents) in enumerate(items, 1)
            ],
            align="lr",
        )

    text = page(
        f"MINISTÉRIO DA {'ECONOMIA' if year < 2022 else 'FAZENDA'}\nSecretaria Especial da Receita Federal do Brasil\nImposto sobre a Renda da Pessoa Física\nExercício de {year + 1}",
        f"Comprovante de Rendimentos Pagos e de Imposto sobre a Renda Retido na Fonte\nAno-calendário de {year}",
        maybe(
            rng,
            0.7,
            "Verifique as condições e o prazo para a apresentação da Declaração do Imposto sobre a Renda da Pessoa Física para este ano-calendário.",
        ),
        f"1. Fonte Pagadora Pessoa Jurídica\nCNPJ {pools.cnpj(rng)}   Nome Empresarial {pools.company(rng, 'br').upper()}",
        f"2. Pessoa Física Beneficiária dos Rendimentos\nCPF {pools.cpf(rng)}   Nome Completo {pools.person(rng, 'br').upper()}\nNatureza do Rendimento: {rng.choice(('Rendimentos do trabalho assalariado', 'Rendimentos do trabalho sem vínculo empregatício', 'Proventos de aposentadoria'))}",
        "3. Rendimentos Tributáveis, Deduções e Imposto sobre a Renda Retido na Fonte   Valores em reais\n"
        + rows(
            ("Total dos rendimentos (inclusive férias)", gross),
            ("Contribuição previdenciária oficial", pension),
            ("Contribuição a entidades de previdência complementar e a Fapi", 0),
            ("Pensão alimentícia", rng.choice((0, 0, 0, gross // 5))),
            ("Imposto sobre a renda retido na fonte", tax),
        ),
        "4. Rendimentos Isentos e Não Tributáveis   Valores em reais\n"
        + rows(
            ("Parcela isenta dos proventos de aposentadoria (65 anos ou mais)", 0),
            ("Diárias e ajuda de custo", rng.choice((0, 0, rng.randint(100, 9000) * 100))),
            ("Lucros e dividendos pagos por pessoa jurídica", 0),
            ("Indenizações por rescisão de contrato de trabalho", 0),
            ("Outros", rng.choice((0, rng.randint(100, 3000) * 100))),
        ),
        "5. Rendimentos Sujeitos à Tributação Exclusiva (rendimento líquido)   Valores em reais\n"
        + rows(
            ("Décimo terceiro salário", bonus - bonus // 9),
            ("Imposto sobre a renda retido na fonte sobre 13º salário", tax // 12),
            ("Outros", 0),
        ),
        maybe(
            rng,
            0.5,
            "6. Rendimentos Recebidos Acumuladamente - Art. 12-A da Lei nº 7.713, de 1988\nQuantidade de meses 0,0   Total 0,00",
        ),
        f"7. Informações Complementares\n{maybe(rng, 0.5, 'Plano de saúde: ' + _brl(rng.randint(500, 9000) * 100))}".strip(),
        f"8. Responsável pelas Informações\nNome {pools.person(rng, 'br').upper()}   Data {_day(dt.date(year + 1, 2, rng.randint(1, 28)))}",
        maybe(
            rng, 0.7, "Aprovado pela Instrução Normativa RFB nº 2.060, de 13 de dezembro de 2021."
        ),
    )
    return Doc(
        text,
        pools.filename(rng, _PT, rng.choice((f"informe rendimentos {year}", "comprovante IRRF"))),
    )


_SUBJECTS = (
    (
        "Cálculo Diferencial e Integral I", "Matemática",
        "Números reais. Funções. Limite e continuidade. Derivada e aplicações. Introdução à integral.",
        ("Funções de uma variável", "Limites laterais e no infinito", "Regras de derivação", "Máximos e mínimos", "Teorema fundamental do cálculo"),
        "Cálculo, volume 1",
    ),
    (
        "História do Brasil Colonial", "História",
        "Ocupação portuguesa. Escravidão e resistência. Economia do açúcar e do ouro. Crise do sistema colonial.",
        ("Capitanias e governo-geral", "Trabalho escravizado e quilombos", "Sociedade mineradora", "Revoltas do século XVIII"),
        "Formação da sociedade colonial",
    ),
    (
        "Microbiologia Geral", "Biologia",
        "Estrutura de bactérias, fungos e vírus. Crescimento microbiano. Controle de microrganismos.",
        ("Célula bacteriana", "Meios de cultura", "Genética microbiana", "Esterilização e desinfecção"),
        "Microbiologia básica",
    ),
    (
        "Introdução à Programação", "Computação",
        "Algoritmos. Tipos de dados. Estruturas de decisão e repetição. Vetores. Funções.",
        ("Variáveis e expressões", "Decisão e repetição", "Vetores e matrizes", "Modularização"),
        "Lógica de programação",
    ),
)  # fmt: skip


def _syllabus(rng: random.Random) -> Doc:
    name, unit, summary, topics, book = rng.choice(_SUBJECTS)
    theory, practice = rng.choice(((60, 0), (45, 15), (60, 30), (30, 30)))
    marks = rng.choice(((30, 30, 40), (35, 35, 30), (25, 35, 40)))
    year = pools.date(rng).year
    identity = pools.columns(
        [
            ["Componente curricular:", name],
            ["Unidade ofertante:", f"{rng.choice(('Instituto', 'Departamento'))} de {unit}"],
            [
                "Código:",
                f"{pools.unaccent(unit)[:3].upper()}{pools.digits(rng, 5)}",
                "Turma:",
                rng.choice("ABCT"),
            ],
            [
                "Carga horária teórica:",
                f"{theory} h",
                "Prática:",
                f"{practice} h",
                "Total:",
                f"{theory + practice} h",
            ],
            [
                "Professor(a):",
                pools.person(rng, "br"),
                "Ano/Semestre:",
                f"{year}/{rng.randint(1, 2)}",
            ],
        ]
    )
    sections = [
        ("Identificação", identity),
        ("Ementa", summary),
        ("Objetivos", f"Ao final do semestre o estudante deverá dominar os conceitos centrais de {name} e aplicá-los a problemas de sua área."),
        ("Programa", "\n".join(f"{n}. {topic}" for n, topic in enumerate(topics, 1))),
        ("Metodologia", "Aulas expositivas com discussão, listas de exercícios e atendimento semanal na sala do professor."),
        (
            "Avaliação",
            f"Três provas escritas, valendo {marks[0]}, {marks[1]} e {marks[2]} pontos. Será aprovado o estudante com 60 pontos ou mais e frequência mínima de 75%.\n"
            + maybe(rng, 0.6, "Haverá uma atividade de recuperação ao final do semestre, com valor de 100 pontos."),
        ),
        ("Bibliografia", f"Básica\n{pools.person(rng, 'br').split()[-1].upper()}, {rng.choice('ABCJMR')}. {book}. {rng.randint(2, 9)}. ed. São Paulo: {pools.brand(rng, 'br')}, {year - rng.randint(2, 20)}.\nComplementar\n{pools.person(rng, 'br').split()[-1].upper()}, {rng.choice('ABCJMR')}. Problemas de {unit.lower()}. Rio de Janeiro: {pools.brand(rng, 'br')}, {year - rng.randint(2, 20)}."),
    ]  # fmt: skip
    if rng.random() < 0.5:
        sections.insert(2, ("Justificativa", "A disciplina fornece a base para os componentes dos semestres seguintes."))  # fmt: skip
    if rng.random() < 0.4:
        sections.append(("Aprovação", f"Aprovado em reunião do Colegiado do Curso em ____/____/{year}."))  # fmt: skip
    text = page(
        f"UNIVERSIDADE {rng.choice(('FEDERAL', 'ESTADUAL'))} DE {pools.brand(rng, 'br').upper()}\n{rng.choice(('PLANO DE ENSINO', 'Plano de Ensino', 'PLANO DE CURSO DA DISCIPLINA'))}",
        *(f"{n}. {title.upper()}\n{body.strip()}" for n, (title, body) in enumerate(sections, 1)),
    )
    return Doc(
        text,
        pools.filename(rng, _PT, rng.choice(("plano de ensino", f"plano {name}"))),
    )


def _appointment(rng: random.Random) -> Doc:
    day, place = pools.date(rng), pools.address(rng, "br")
    exam = rng.random() < 0.5
    what = (
        rng.choice(("Ultrassonografia de abdome total", "Ressonância magnética do joelho", "Endoscopia digestiva alta"))
        if exam
        else rng.choice(("Cardiologia", "Dermatologia", "Ortopedia", "Oftalmologia", "Clínica médica"))
    )  # fmt: skip
    facts = [
        f"Paciente: {pools.person(rng, 'br')}",
        f"{'Procedimento' if exam else 'Especialidade'}: {what}",
        f"Profissional: Dr(a). {pools.person(rng, 'br')}",
        f"Data e hora: {_day(day)} às {rng.randint(7, 18):02d}:{rng.choice(('00', '15', '20', '30', '40', '45'))}",
        f"Unidade: {rng.choice(('Clínica', 'Hospital', 'Centro Médico'))} {pools.brand(rng, 'br')}\n{place}",
    ]
    rng.shuffle(facts)
    booked = f"{'Exame agendado' if exam else 'Consulta agendada'} com sucesso"
    notes = [
        "Chegue com 20 minutos de antecedência.",
        "Leve documento com foto, carteirinha do convênio e o pedido médico.",
        "Jejum de 8 horas. Água é permitida até 2 horas antes."
        if exam
        else "Traga os exames anteriores, se houver.",
        "Menores de 18 anos devem vir com um responsável.",
        "Se não puder comparecer, desmarque com 24 horas de antecedência.",
    ]
    text = page(
        f"{rng.choice(('COMPROVANTE DE AGENDAMENTO', booked, 'Confirmação de agendamento'))}\nProtocolo {pools.reference(rng, day.year)}",
        "\n".join(facts),
        "Orientações\n" + "\n".join(f"- {note}" for note in rng.sample(notes, rng.randint(2, 5))),
        maybe(rng, 0.5, f"Para remarcar ou cancelar: {pools.phone(rng, 'br')} ou pelo aplicativo."),
        maybe(
            rng,
            0.4,
            f"Agendado em {_day(day - dt.timedelta(days=rng.randint(2, 60)))} pela internet",
        ),
    )
    return Doc(
        text, pools.filename(rng, _PT, rng.choice(("comprovante agendamento", "agendamento")))
    )


TEMPLATES = [
    Template(id="pt/receipts/service-receipt", lang="pt", category="receipts", imitates="recibo de prestação de serviço de pessoa física", hard=False, held_out=True, render=_service_receipt),
    Template(id="pt/receipts/grocery-coupon", lang="pt", category="receipts", imitates="cupom fiscal de supermercado, escaneado", hard=True, held_out=True, render=_grocery_coupon),
    Template(id="pt/receipts/nfse", lang="pt", category="receipts", imitates="DANFSe: nota fiscal de serviço eletrônica, padrão nacional", hard=False, held_out=True, render=_nfse),
    Template(id="pt/bills/credit-card", lang="pt", category="bills", imitates="fatura de cartão de crédito, com lista de compras", hard=True, held_out=True, render=_credit_card_bill),
    Template(id="pt/bills/property-tax", lang="pt", category="bills", imitates="carnê de IPTU de prefeitura", hard=False, held_out=True, render=_property_tax),
    Template(id="pt/bills/water-bill", lang="pt", category="bills", imitates="conta de água e esgoto de companhia de saneamento", hard=False, held_out=True, render=_water_bill),
    Template(id="pt/statements/fgts", lang="pt", category="statements", imitates="extrato do FGTS do trabalhador", hard=False, held_out=True, render=_fgts),
    Template(id="pt/statements/investments", lang="pt", category="statements", imitates="extrato mensal de investimentos de corretora", hard=False, held_out=True, render=_investments),
    Template(id="pt/statements/savings", lang="pt", category="statements", imitates="extrato de poupança impresso do internet banking", hard=False, held_out=True, render=_savings),
    Template(id="pt/contracts/nda", lang="pt", category="contracts", imitates="acordo de confidencialidade", hard=False, held_out=True, render=_nda),
    Template(id="pt/contracts/insurance-policy", lang="pt", category="contracts", imitates="apólice de seguro de automóvel, prêmio quitado", hard=True, held_out=True, render=_insurance),
    Template(id="pt/contracts/internship", lang="pt", category="contracts", imitates="termo de compromisso de estágio", hard=True, held_out=True, render=_internship),
    Template(id="pt/identity/rg", lang="pt", category="identity", imitates="carteira de identidade (RG) escaneada, frente e verso", hard=True, held_out=True, render=_rg_scan),
    Template(id="pt/identity/marriage-certificate", lang="pt", category="identity", imitates="certidão de casamento, PDF digital", hard=False, held_out=True, render=_marriage_certificate),
    Template(id="pt/identity/voter-card", lang="pt", category="identity", imitates="título de eleitor, escaneado ou emitido pelo aplicativo", hard=True, held_out=True, render=_voter_card),
    Template(id="pt/manuals/furniture-assembly", lang="pt", category="manuals", imitates="folheto de montagem de móvel", hard=False, held_out=True, render=_furniture_assembly),
    Template(id="pt/manuals/router-quick-start", lang="pt", category="manuals", imitates="guia rápido de roteador, uma página", hard=True, held_out=True, render=_router_quick_start),
    Template(id="pt/manuals/blood-pressure-monitor", lang="pt", category="manuals", imitates="manual de monitor de pressão arterial", hard=False, held_out=True, render=_blood_pressure_monitor),
    Template(id="pt/reading/market-report", lang="pt", category="reading", imitates="relatório setorial de instituto de pesquisa", hard=False, held_out=True, render=_market_report),
    Template(id="pt/reading/money-article", lang="pt", category="reading", imitates="reportagem de revista sobre finanças pessoais", hard=True, held_out=True, render=_money_article),
    Template(id="pt/reading/consumer-booklet", lang="pt", category="reading", imitates="cartilha de órgão de defesa do consumidor", hard=True, held_out=True, render=_consumer_booklet),
    Template(id="pt/triage/boarding-pass", lang="pt", category=TRIAGE, imitates="cartão de embarque", hard=False, held_out=True, render=_boarding_pass),
    Template(id="pt/triage/prescription", lang="pt", category=TRIAGE, imitates="receita médica escaneada", hard=True, held_out=True, render=_prescription),
    Template(id="pt/triage/course-certificate", lang="pt", category=TRIAGE, imitates="certificado de conclusão de curso", hard=True, held_out=True, render=_course_certificate),
    Template(id="pt/triage/homework", lang="pt", category=TRIAGE, imitates="lista de exercícios escolares", hard=False, held_out=True, render=_homework),
    Template(id="pt/triage/chat-export", lang="pt", category=TRIAGE, imitates="conversa exportada de aplicativo de mensagens", hard=True, held_out=True, render=_chat_export),
    Template(id="pt/triage/blank-form", lang="pt", category=TRIAGE, imitates="ficha de inscrição em branco", hard=True, held_out=True, render=_blank_form),
    Template(id="pt/triage/income-statement", lang="pt", category=TRIAGE, imitates="comprovante anual de rendimentos e imposto retido na fonte", hard=True, held_out=True, render=_income_statement),
    Template(id="pt/triage/syllabus", lang="pt", category=TRIAGE, imitates="plano de ensino de disciplina universitária", hard=True, held_out=True, render=_syllabus),
    Template(id="pt/triage/appointment", lang="pt", category=TRIAGE, imitates="comprovante de agendamento de consulta ou exame", hard=True, held_out=True, render=_appointment),
]  # fmt: skip
