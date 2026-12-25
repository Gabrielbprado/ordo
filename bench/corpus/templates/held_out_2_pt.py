"""Brazilian Portuguese documents held out, second set: for scoring, never for tuning.

If you write a classifier, its keywords or its thresholds, do not read this module.  It was
written after the first held-out set had been used to score one, so that the next score has
documents nobody has been marked on.  `python -m bench.score --held-out held_out_2` scores
this set alone.  See "The criterion" in bench/README.md.
"""

from __future__ import annotations

import datetime as dt
import random

from bench.corpus import pools
from bench.corpus.api import TRIAGE, Doc, Lang, Template
from bench.corpus.pools import maybe, page

_PT: Lang = "pt"


def _brl(cents: int) -> str:
    return pools.money(cents, "br")


def _bare(cents: int) -> str:
    return pools.money(cents, "br", symbol=False)


def _day(day: dt.date) -> str:
    return pools.date_text(day, "br")


def _long(day: dt.date) -> str:
    return pools.date_text(day, "br", "long")


def _days(count: int) -> dt.timedelta:
    return dt.timedelta(days=count)


def _clock(rng: random.Random, first: int = 7, last: int = 21) -> str:
    return f"{rng.randint(first, last):02d}:{rng.randrange(60):02d}"


def _hexes(rng: random.Random, count: int) -> str:
    return "".join(rng.choices("0123456789ABCDEF", k=count))


def _ministry(day: dt.date) -> str:
    """The ministry the federal revenue service answered to on `day`."""
    name = "Ministério da Economia" if day.year < 2023 else "Ministério da Fazenda"
    return f"{name}\nSecretaria Especial da Receita Federal do Brasil"


# --- receipts ------------------------------------------------------------------------------

_PERSON_TAXES = (
    ("0190", "IRPF - CARNÊ-LEÃO"), ("0211", "IRPF - QUOTA DA DECLARAÇÃO DE AJUSTE"),
    ("4600", "IRPF - GANHO DE CAPITAL"), ("6015", "IRPF - GANHOS LÍQUIDOS EM BOLSA"),
)  # fmt: skip
_COMPANY_TAXES = (
    ("2089", "IRPJ - LUCRO PRESUMIDO"), ("2372", "CSLL - LUCRO PRESUMIDO"),
    ("8109", "PIS - FATURAMENTO"), ("2172", "COFINS - FATURAMENTO"),
)  # fmt: skip


def _tax_payment_proof(rng: random.Random) -> Doc:
    due = pools.date(rng).replace(day=rng.choice((20, 25, 28)))
    late = rng.choice((0, 0, 0, rng.randint(1, 90)))
    paid = due + _days(late) if late else due - _days(rng.randint(0, 8))
    period = due.replace(day=1) - _days(1)
    individual = rng.random() < 0.5
    taxes = (
        [rng.choice(_PERSON_TAXES)] if individual else rng.sample(_COMPANY_TAXES, rng.randint(1, 4))
    )
    sums = [0, 0, 0]
    rows = [["Código", "Denominação", "Principal", "Multa", "Juros", "Total"]]
    for code, name in taxes:
        principal = rng.randint(4000, 900000)
        # 0.33% for each day of delay, up to a fifth; interest starts the month after.
        fine = principal * min(33 * late, 2000) // 10000
        interest = principal * (late // 30) // 100
        sums = [a + b for a, b in zip(sums, (principal, fine, interest), strict=True)]
        rows.append([code, name, *map(_bare, (principal, fine, interest, principal + fine + interest))])  # fmt: skip
    rows.append(["", "Totais", *map(_bare, (*sums, sum(sums)))])
    payer = pools.person(rng, "br").upper() if individual else pools.company(rng, "br").upper()
    branch, _ = pools.bank_account(rng, "br")
    text = page(
        f"{_ministry(paid)}\n{rng.choice(('Comprovante de Arrecadação', 'COMPROVANTE DE ARRECADAÇÃO DE RECEITAS FEDERAIS'))}",
        "Consta nos controles da Receita Federal o registro da arrecadação abaixo identificada.",
        pools.columns(
            [
                ["Contribuinte", "CPF" if individual else "CNPJ"],
                [payer, pools.cpf(rng) if individual else pools.cnpj(rng)],
                ["Período de Apuração", "Data de Vencimento", "Número do Documento"],
                [_day(period), _day(due), f"07.{pools.digits(rng, 2)}.{pools.digits(rng, 5)}.{pools.digits(rng, 7)}-{pools.digits(rng, 1)}"],
            ]
        ),
        "Composição do Documento de Arrecadação\n" + pools.columns(rows, align="llrrrr"),
        pools.columns(
            [
                ["Banco", "Data de Arrecadação", "Agência", "Valor Reservado/Restituído", "Referência"],
                [f"{pools.digits(rng, 3)} - BANCO {pools.brand(rng, 'br').upper()} S.A.", _day(paid), branch, "-", maybe(rng, 0.3, pools.digits(rng, 9)) or "-"],
            ]
        ),
        f"Comprovante emitido às {_clock(rng)}:{rng.randrange(60):02d} de {_day(paid + _days(rng.randint(1, 300)))} (horário de Brasília), sob o código de controle {'.'.join(_hexes(rng, 4).lower() for _ in range(4))}",
        maybe(rng, 0.7, "A autenticidade deste comprovante pode ser verificada no sítio da Receita Federal na internet, no e-CAC, opção Pagamentos e Parcelamentos."),
    )  # fmt: skip
    return Doc(
        text,
        pools.filename(rng, _PT, rng.choice(("comprovante arrecadacao", "comprovante darf pago"))),
    )


# --- bills ---------------------------------------------------------------------------------


def _telecom_bill(rng: random.Random) -> Doc:
    issued = pools.date(rng)
    due = issued + _days(rng.randint(8, 20))
    start, end = issued - _days(32), issued - _days(2)
    operator = f"{pools.brand(rng, 'br')} {rng.choice(('Telecom', 'Telecomunicações', 'Fibra', 'Móvel'))} S.A."
    home, line = pools.address(rng, "br"), pools.phone(rng, "br")
    plans = [
        (f"Plano Controle {rng.choice((15, 25, 40))}GB   {line}", rng.randint(45, 90) * 100 + 99),
        (f"Internet Fibra {rng.choice((300, 500, 700))} Mega", rng.randint(80, 150) * 100 + 90),
        ("Telefone Fixo Ilimitado Local", rng.randint(20, 45) * 100 + 90),
        ("TV por Assinatura Essencial", rng.randint(70, 130) * 100 + 90),
    ]
    extras = [
        ("Pacote adicional de internet 2GB", 1499),
        ("Aluguel de equipamento Wi-Fi", 1500),
        ("Chamadas para outras operadoras", rng.randint(80, 2600)),
        ("Roaming internacional", rng.randint(2990, 9990)),
        ("Aplicativos e serviços digitais", 990),
        ("Multa e juros por atraso na conta anterior", rng.randint(90, 700)),
    ]
    charged = rng.sample(plans, rng.randint(1, 3)) + rng.sample(extras, rng.randint(0, 3))
    if rng.random() < 0.4:
        charged.append(("Desconto fidelidade", -rng.randint(5, 12) * 100))
    total = sum(price for _, price in charged)
    customer = pools.person(rng, "br").upper()
    calls = [["Data", "Hora", "Número chamado", "Duração", "Valor R$"]]
    for _ in range(rng.randint(3, 9)):
        when = start + _days(rng.randrange(30))
        calls.append(
            [f"{when:%d/%m}", _clock(rng, 0, 23), pools.phone(rng, "br"), f"{rng.randint(0, 19)}m{rng.randrange(60):02d}s", rng.choice(("0,00", "0,00", _bare(rng.randint(20, 900))))]
        )  # fmt: skip
    notes = [
        "Conta em atraso está sujeita a multa de 2%, juros de 1% ao mês e bloqueio parcial dos serviços.",
        "Cadastre o débito automático e receba a conta por e-mail.",
        "O valor do primeiro mês é proporcional aos dias de uso do plano.",
        f"Fale com a gente: {pools.phone(rng, 'br')}, todos os dias, 24 horas.",
        "Se não resolvermos o seu problema, procure a Anatel com o protocolo do atendimento em mãos.",
        "Contribuições ao FUST e ao FUNTTEL não são repassadas às tarifas.",
    ]
    text = page(
        pools.side_by_side(
            f"{operator}\nCNPJ {pools.cnpj(rng)}\n{pools.address(rng, 'br')}",
            f"{rng.choice(('Sua conta chegou', 'FATURA DE SERVIÇOS DE TELECOMUNICAÇÕES', 'Conta de serviços'))}\nMês de referência {pools.date_text(end, 'br', 'month')}\nEmissão {_day(issued)}",
        ),
        "\n".join((customer, *home.lines)),
        pools.columns(
            [
                ["Número da conta", "Período de utilização", "Vencimento", "Total a pagar"],
                [pools.digits(rng, 10), f"{_day(start)} a {_day(end)}", _day(due), _brl(total)],
            ]
        ),
        "Resumo da sua conta\n" + pools.columns([*([name, _bare(price)] for name, price in charged), ["TOTAL", _bare(total)]], align="lr"),
        "\n".join(rng.sample(notes, rng.randint(2, 5))),
        maybe(rng, 0.5, f"Detalhamento das ligações de {line}\n{pools.columns(calls, align='llllr')}"),
        maybe(rng, 0.4, f"Nota Fiscal Fatura de Serviços de Comunicação Eletrônica nº {pools.digits(rng, 9)}  Série 1\nBase de cálculo ICMS {_bare(total)}  Alíquota 18%  Valor ICMS {_bare(total * 18 // 100)}"),
        f"Autenticação mecânica\n{customer}   Vencimento {_day(due)}   Valor {_brl(total)}\nCódigo para débito automático {pools.digits(rng, 11)}\n{pools.linha_digitavel(rng, utility=True)}",
        maybe(rng, 0.6, "Pague também com Pix: aponte a câmera do aplicativo do seu banco para o QR Code."),
    )  # fmt: skip
    return Doc(
        text,
        pools.filename(rng, _PT, rng.choice(("conta internet", "fatura celular", "conta telefone"))),
    )  # fmt: skip


# --- statements ----------------------------------------------------------------------------


def _card_acquirer(rng: random.Random) -> Doc:
    first = pools.date(rng).replace(day=1)
    last = (first + _days(32)).replace(day=1) - _days(1)
    cards = [f"{name} " for name in ("Visa", "Mastercard", "Elo", "Hipercard", "Amex")]
    kinds = (("Débito", 1, 139), ("Crédito à vista", 1, 315), ("Crédito parcelado", 0, 389), ("Pix", 1, 75))  # fmt: skip
    rows = [["Data", "Hora", "Modalidade", "Parcela", "Valor bruto", "Taxa", "Valor líquido", "Situação"]]  # fmt: skip
    gross = fees = refused = 0
    # Quarters of an hour from nine in the morning to nine at night, so the list is in order.
    for number in sorted(rng.sample(range(last.day * 48), rng.randint(8, 24))):
        minutes = 9 * 60 + number % 48 * 15 + rng.randrange(15)
        kind, parts, rate = rng.choice(kinds)
        parts = parts or rng.randint(2, 10)
        value = rng.randint(1200, 68000)
        fee = value * rate // 10000
        cancelled = rng.random() < 0.06
        gross, fees = gross + value, fees + fee
        refused += value - fee if cancelled else 0
        rows.append(
            [f"{first + _days(number // 48):%d/%m}", f"{minutes // 60:02d}:{minutes % 60:02d}", ("" if kind == "Pix" else rng.choice(cards[:3] if kind == "Débito" else cards)) + kind, f"1/{parts}", _bare(value), _bare(-fee), _bare(value - fee), "Cancelada" if cancelled else rng.choice(("Aprovada", "Paga", "Paga"))]
        )  # fmt: skip
    advance = rng.choice((0, (gross - fees) * rng.randint(8, 25) // 1000))
    bank, account = pools.bank_account(rng, "br")
    summary = [
        ["Vendas brutas", _brl(gross)],
        ["Taxas da maquininha (MDR)", _brl(-fees)],
        ["Vendas canceladas e contestadas", _brl(-refused)],
    ]
    if advance:
        summary.append(["Custo da antecipação de recebíveis", _brl(-advance)])
    summary.append(["Total líquido depositado", _brl(gross - fees - refused - advance)])
    blocks = [
        "Resumo do período\n" + pools.columns(summary, align="lr"),
        "Vendas\n" + pools.columns(rows, align="llllrrrl"),
    ]
    if rng.random() < 0.3:
        blocks.reverse()
    text = page(
        f"{pools.brand(rng, 'br')} {rng.choice(('Pagamentos', 'Meios de Pagamento', 'Cartões'))}\n{rng.choice(('Extrato de vendas e recebimentos', 'EXTRATO DO ESTABELECIMENTO', 'Extrato mensal da maquininha'))}",
        f"Estabelecimento {pools.company(rng, 'br')}\nCNPJ {pools.cnpj(rng)}   Código do estabelecimento {pools.digits(rng, 10)}\nPeríodo de {_day(first)} a {_day(last)}",
        *blocks,
        f"Domicílio bancário dos depósitos: Banco {pools.brand(rng, 'br')}, agência {bank}, conta {account}",
        maybe(rng, 0.5, "Débito e Pix caem em até um dia útil. Crédito à vista cai em 30 dias, ou antes quando há antecipação automática."),
        maybe(rng, 0.4, f"Extrato gerado em {_day(last + _days(rng.randint(1, 20)))} às {_clock(rng)}. Valores sujeitos a contestação do portador do cartão."),
    )  # fmt: skip
    return Doc(
        text,
        pools.filename(rng, _PT, rng.choice(("extrato vendas", "extrato maquininha", "recebimentos"))),
    )  # fmt: skip


# --- contracts -----------------------------------------------------------------------------

_CARS = (
    ("hatch 1.0 flex", "Prata"), ("sedã 1.6 automático", "Preta"), ("picape cabine dupla 2.8 diesel", "Branca"),
    ("motocicleta 160 cc", "Vermelha"), ("utilitário esportivo 2.0", "Cinza"), ("furgão 1.4", "Branca"),
)  # fmt: skip
_JOBS = ("autônomo(a)", "professor(a)", "comerciante", "motorista", "engenheiro(a)", "servidor(a) público(a)")  # fmt: skip


def _party(rng: random.Random, name: str) -> str:
    state = rng.choice(("solteiro(a)", "casado(a)", "divorciado(a)", "viúvo(a)"))
    return f"{name}, brasileiro(a), {state}, {rng.choice(_JOBS)}, portador(a) da Cédula de Identidade nº {pools.digits(rng, 2)}.{pools.digits(rng, 3)}.{pools.digits(rng, 3)}-{pools.digits(rng, 1)} e do CPF nº {pools.cpf(rng)}, residente e domiciliado(a) em {pools.address(rng, 'br')}"


def _vehicle_sale(rng: random.Random) -> Doc:
    day = pools.date(rng)
    seller, buyer = pools.person(rng, "br"), pools.person(rng, "br")
    model, colour = rng.choice(_CARS)
    built, price = day.year - rng.randint(2, 15), rng.randint(90, 1400) * 10000
    plate = "".join(rng.choices("ABCDEFGHJKLMNPQRSTUVWXYZ", k=3)) + f"{pools.digits(rng, 1)}{rng.choice('ABCDEFGHIJ')}{pools.digits(rng, 2)}"  # fmt: skip
    chassis = "9B" + "".join(rng.choices("ABCDEFGHJKLMNPRSTUVWXYZ0123456789", k=9)) + pools.digits(rng, 6)  # fmt: skip
    deposit = price * rng.randint(1, 4) // 10
    payment = rng.choice(
        (
            f"O preço certo e ajustado é de {_brl(price)}, que o COMPRADOR paga à vista, por transferência bancária, no ato da assinatura.",
            f"Pela compra o COMPRADOR pagará {_brl(price)}, sendo {_brl(deposit)} de sinal na assinatura e {_brl(price - deposit)} na entrega do veículo e do documento de transferência.",
        )
    )
    city = pools.address(rng, "br")
    clauses = [
        f"DO OBJETO. O VENDEDOR vende ao COMPRADOR o veículo usado de sua propriedade com as seguintes características: marca {pools.brand(rng, 'br')}, modelo {model}, ano {built}/{built + rng.randint(0, 1)}, cor {colour.lower()}, placa {plate}, chassi {chassis}, RENAVAM {pools.digits(rng, 11)}.",
        f"DO PREÇO E DO PAGAMENTO. {payment}",
        f"DO ESTADO DO VEÍCULO. O COMPRADOR declara ter examinado o veículo, com {rng.randint(18, 210)}.{pools.digits(rng, 3)} km rodados, e o recebe no estado de conservação em que se encontra.",
        f"DAS RESPONSABILIDADES DO VENDEDOR. O VENDEDOR responde por multas, tributos e quaisquer ônus anteriores à entrega, e garante motor e câmbio pelo prazo de {rng.choice((30, 60, 90))} dias.",
        f"DA TRANSFERÊNCIA. O COMPRADOR obriga-se a transferir a propriedade junto ao órgão de trânsito em até 30 (trinta) dias, e responde pelas infrações cometidas a partir das {_clock(rng, 9, 18)} da data da entrega.",
        f"DA RESCISÃO. A parte que descumprir este contrato pagará à outra multa de {rng.choice((5, 10, 20))}% sobre o valor do negócio.",
        f"DO FORO. As partes elegem o foro da comarca de {city.city}/{city.state} para resolver qualquer questão oriunda deste contrato.",
    ]  # fmt: skip
    if rng.random() < 0.4:
        del clauses[5]
    ordinals = ("PRIMEIRA", "SEGUNDA", "TERCEIRA", "QUARTA", "QUINTA", "SEXTA", "SÉTIMA")
    numbered = rng.random() < 0.5
    heads = [f"Cláusula {n}ª" if numbered else f"CLÁUSULA {ordinals[n - 1]}" for n in range(1, len(clauses) + 1)]  # fmt: skip
    text = page(
        rng.choice(("CONTRATO DE COMPRA E VENDA DE VEÍCULO USADO", "INSTRUMENTO PARTICULAR DE COMPRA E VENDA DE VEÍCULO")),
        f"VENDEDOR: {_party(rng, seller)}.",
        f"COMPRADOR: {_party(rng, buyer)}.",
        "As partes acima identificadas têm entre si, justo e contratado, o que segue:",
        *(f"{head} - {clause}" for head, clause in zip(heads, clauses, strict=True)),
        "E, por estarem de acordo, assinam este instrumento em duas vias de igual teor, na presença de duas testemunhas.",
        f"{city.city}, {_long(day)}",
        f"______________________________\n{seller}\nVENDEDOR",
        f"______________________________\n{buyer}\nCOMPRADOR",
        maybe(rng, 0.7, f"Testemunhas:\n1. {pools.person(rng, 'br')}  CPF {pools.cpf(rng)}\n2. {pools.person(rng, 'br')}  CPF {pools.cpf(rng)}"),
    )  # fmt: skip
    hint = rng.choice(("contrato compra e venda", "venda do carro", "contrato veiculo"))
    return Doc(text, pools.filename(rng, _PT, hint, rng.choice(("pdf", "docx", "docx"))))


# --- identity ------------------------------------------------------------------------------


def _cpf_proof(rng: random.Random) -> Doc:
    issued = pools.date(rng)
    born = issued - _days(rng.randint(18 * 365, 80 * 365))
    joined = born + _days(rng.randint(0, 17 * 365))
    number = pools.cpf(rng)
    status = rng.choice(("REGULAR",) * 6 + ("PENDENTE DE REGULARIZAÇÃO", "SUSPENSA"))
    fields = [
        f"Nº do CPF: {number}",
        f"Nome: {pools.person(rng, 'br').upper()}",
        maybe(rng, 0.1, f"Nome Social: {pools.person(rng, 'br').upper()}"),
        f"Data de Nascimento: {_day(born)}",
        f"Situação Cadastral: {status}",
        f"Data da Inscrição: {_day(joined) if joined >= dt.date(1990, 11, 10) else 'anterior a 10/11/1990'}",
        f"Dígito Verificador: {number[-2:]}",
    ]  # fmt: skip
    control = ".".join(_hexes(rng, 4) for _ in range(4))
    text = page(
        maybe(rng, 0.3, f"{issued:%d/%m/%Y}, {_clock(rng)}   Comprovante de Situação Cadastral no CPF"),
        _ministry(issued),
        "Comprovante de Situação Cadastral no CPF",
        "\n".join(field for field in fields if field),
        f"Emitido às {_clock(rng, 0, 23)}:{rng.randrange(60):02d} do dia {_day(issued)} (hora e data de Brasília).\nCódigo de controle do comprovante: {control}",
        maybe(rng, 0.7, "A autenticidade deste comprovante deve ser confirmada na página da Receita Federal na internet."),
        maybe(rng, 0.3, "Este documento não substitui o Cartão CPF nem o documento de identidade com foto."),
    )  # fmt: skip
    return Doc(
        text,
        pools.filename(rng, _PT, rng.choice(("comprovante cpf", "situacao cadastral cpf", "cpf"))),
    )


# --- manuals -------------------------------------------------------------------------------


def _shower_manual(rng: random.Random) -> Doc:
    volts = rng.choice((127, 220))
    watts = rng.choice((4600, 5500) if volts == 127 else (5500, 6800, 7500))
    amps = watts / volts
    breaker = next(size for size in (32, 40, 50, 63) if size > amps)
    wire = "10" if amps > 41 else "6" if amps > 32 else "4"
    name = f"{pools.brand(rng, 'br')} {rng.choice(('Ducha', 'Banho', 'Jet'))} {rng.choice(('Plus', 'Eletrônica', '4 Temperaturas', 'Slim'))}"
    safety = [
        "Desligue o disjuntor antes de instalar, limpar ou trocar a resistência.",
        "O fio terra é obrigatório: ligue-o ao sistema de aterramento conforme a NBR 5410.",
        "Nunca use plugue e tomada para ligar este aparelho; faça emenda com conector de porcelana.",
        "Não mude a chave de temperatura com o chuveiro em funcionamento.",
        "Pessoas com capacidade física ou mental reduzida e crianças devem ser supervisionadas no uso do aparelho.",
        "Não ligue o aparelho se houver suspeita de água congelada na tubulação.",
    ]
    install = [
        "Deixe correr água pelo cano por alguns instantes para eliminar resíduos.",
        "Passe fita veda-rosca na saída da parede, com rosca de 1/2 polegada.",
        "Rosqueie o chuveiro com as mãos, sem usar ferramenta.",
        "Encaixe a mangueira da ducha manual e o suporte na parede.",
        "Com o disjuntor ainda desligado, abra o registro e deixe a água sair por um minuto, para encher a câmara e não queimar a resistência.",
        "Ligue os fios fase e neutro aos fios do aparelho e o fio verde ao terra.",
        "Religue o disjuntor e escolha a temperatura.",
    ]
    faults = rng.sample(
        [
            ["A água não esquenta", "Disjuntor desligado ou resistência queimada"],
            ["A água esquenta pouco", "Vazão alta demais ou tensão da rede baixa"],
            ["Sai pouca água", "Espalhador entupido: limpe os furos com escova macia"],
            ["O disjuntor desarma", "Disjuntor ou fiação abaixo do indicado na tabela"],
        ],
        rng.randint(2, 4),
    )
    sections = [
        "Troca da resistência\nDesligue o disjuntor, feche o registro, gire o espalhador no sentido anti-horário, retire a resistência queimada e encaixe a nova, original do fabricante. Antes de religar a energia, deixe correr água.",
        "Limpeza\nUse pano úmido e sabão neutro. Não use produtos abrasivos nem solventes.",
        "Problemas e soluções\n" + pools.columns(faults),
        f"Garantia\nEste produto tem garantia de {rng.choice((12, 24))} meses contra defeitos de fabricação, contados da data da nota fiscal, já incluída a garantia legal de 90 dias. A resistência não está coberta. Assistência técnica: {pools.phone(rng, 'br')}.",
    ]
    rng.shuffle(sections)
    text = page(
        f"{name}\n{rng.choice(('Manual de instruções', 'MANUAL DE INSTALAÇÃO E USO', 'Guia de instalação e uso'))}",
        maybe(rng, 0.6, "Leia este manual antes de instalar o produto e guarde-o para consultas futuras."),
        "IMPORTANTE PARA SUA SEGURANÇA\n" + "\n".join(f"• {line}" for line in rng.sample(safety, rng.randint(3, 6))),
        "Características técnicas\n" + pools.columns(
            [
                ["Tensão nominal", f"{volts} V~"],
                ["Potência nominal", f"{watts} W"],
                ["Disjuntor", f"{breaker} A"],
                ["Seção mínima dos fios (até 30 m)", f"{wire} mm²"],
                ["Pressão de funcionamento", f"{rng.choice((10, 15, 20))} a 400 kPa"],
                ["Grau de proteção", "IP24"],
            ]
        ),
        "Instalação\n" + "\n".join(f"{n}. {step}" for n, step in enumerate(install, 1)),
        *sections[: rng.randint(2, 4)],
    )  # fmt: skip
    return Doc(
        text, pools.filename(rng, _PT, rng.choice(("manual chuveiro", "manual ducha", "manual")))
    )


# --- reading -------------------------------------------------------------------------------

_THESES = (
    ("Engenharia Civil", "Reaproveitamento de água de chuva em escolas públicas", "o reaproveitamento de água de chuva para fins não potáveis", "captação pluvial; sustentabilidade; edificações escolares", "rainwater harvesting; sustainability; school buildings"),
    ("Enfermagem", "A visita domiciliar no cuidado de idosos com diabetes", "a contribuição da visita domiciliar para o controle da glicemia de idosos", "atenção primária; idoso; diabetes mellitus", "primary care; elderly; diabetes mellitus"),
    ("Pedagogia", "Jogos de tabuleiro no ensino da multiplicação", "o uso de jogos de tabuleiro nas aulas de matemática do terceiro ano", "ludicidade; matemática; anos iniciais", "playfulness; mathematics; early years"),
    ("Administração", "Fluxo de caixa em microempresas do comércio varejista", "o modo como pequenos comerciantes registram entradas e saídas e decidem compras", "fluxo de caixa; microempresa; gestão financeira", "cash flow; micro business; financial management"),
    ("Ciência da Computação", "Reconhecimento de folhas de plantas por imagem", "o reconhecimento de espécies vegetais a partir de fotografias de folhas", "visão computacional; aprendizado de máquina; botânica", "computer vision; machine learning; botany"),
    ("Direito", "O aluguel por aplicativo e a convenção do condomínio", "os limites que a convenção do condomínio pode impor à locação por temporada", "condomínio; locação por temporada; direito de propriedade", "condominium; short-term rental; property law"),
)  # fmt: skip


def _undergraduate_thesis(rng: random.Random) -> Doc:
    course, title, subject, words, english = rng.choice(_THESES)
    day, city = pools.date(rng), pools.address(rng, "br")
    author, advisor = pools.person(rng, "br"), pools.person(rng, "br")
    school = f"{rng.choice(('UNIVERSIDADE', 'CENTRO UNIVERSITÁRIO', 'FACULDADE'))} {pools.brand(rng, 'br').upper()}"
    subtitle = rng.choice(("um estudo de caso", "revisão de literatura", "uma análise em três municípios"))  # fmt: skip
    degree = "Licenciado" if course == "Pedagogia" else "Bacharel"
    people = rng.randint(12, 180)
    cover = page(
        f"{school}\nCURSO DE {course.upper()}",
        author.upper(),
        f"{title.upper()}: {subtitle}",
        f"{city.city.upper()}\n{day.year}",
    )
    front = page(
        author.upper(),
        f"{title}: {subtitle}",
        f"Trabalho de Conclusão de Curso apresentado ao Curso de {course} da {school.title()} como requisito parcial para a obtenção do título de {degree} em {course}.",
        f"Orientador(a): Prof(a). Dr(a). {advisor}",
        f"{city.city}\n{day.year}",
    )
    approval = page(
        "FOLHA DE APROVAÇÃO",
        f"Aprovado em {_long(day)}.",
        "BANCA EXAMINADORA",
        *(f"Prof(a). {rng.choice(('Dr(a).', 'Me.'))} {name}" for name in (advisor, pools.person(rng, "br"), pools.person(rng, "br"))),
    )  # fmt: skip
    thanks = "AGRADECIMENTOS\n" + rng.choice(
        (
            "À minha família, pela paciência nos fins de semana de escrita, e aos colegas de turma, pelas conversas no corredor.",
            f"A {pools.person(rng, 'br')}, que leu a primeira versão, e a todos os que aceitaram participar da pesquisa.",
        )
    )
    summary = page(
        "RESUMO",
        f"Este trabalho investiga {subject}. Partiu-se da hipótese de que o tema é conhecido na prática, mas pouco documentado. A pesquisa, de natureza {rng.choice(('qualitativa', 'quantitativa', 'exploratória'))}, reuniu {people} participantes entre {day.year - 1} e {day.year}, por meio de {rng.choice(('questionários', 'entrevistas semiestruturadas', 'observação em campo'))}. Os resultados indicam {rng.choice(('melhora em relação ao ponto de partida', 'diferenças importantes entre os grupos', 'que a falta de tempo é o principal obstáculo'))}. Conclui-se que há espaço para ações simples e de baixo custo, e sugerem-se caminhos para estudos futuros.",
        f"Palavras-chave: {words}.",
    )
    abstract = maybe(rng, 0.6, f"ABSTRACT\n\nThis study looks at the subject through a survey of {people} participants. The findings point to simple, low-cost measures and to questions for further research.\n\nKeywords: {english}.")  # fmt: skip
    chapters = ["INTRODUÇÃO", "REFERENCIAL TEÓRICO", "METODOLOGIA", "RESULTADOS E DISCUSSÃO", "CONSIDERAÇÕES FINAIS", "REFERÊNCIAS"]  # fmt: skip
    number, rows = rng.randint(9, 13), []
    for index, chapter in enumerate(chapters, 1):
        rows.append(f"{f'{index} ' if index < len(chapters) else ''}{chapter} {'.' * rng.randint(20, 40)} {number}")  # fmt: skip
        number += rng.randint(3, 14)
    contents = "SUMÁRIO\n" + "\n".join(rows)
    # A PDF is read for two pages, which here are the cover and the title page.
    pdf = rng.random() < 0.4
    text = page(cover, front) if pdf else page(cover, front, approval, maybe(rng, 0.7, thanks), summary, abstract, contents)  # fmt: skip
    return Doc(
        text,
        pools.filename(rng, _PT, rng.choice(("tcc", "tcc versao final", "monografia")), "pdf" if pdf else "docx"),
    )  # fmt: skip


# --- triage --------------------------------------------------------------------------------


def _police_report(rng: random.Random) -> Doc:
    filed = pools.date(rng)
    fact = filed - _days(rng.randint(0, 6))
    place, reporter = pools.address(rng, "br"), pools.person(rng, "br")
    thing = rng.choice(("um aparelho celular", "uma bicicleta aro 29", "uma carteira com documentos e cartões", "um notebook e uma mochila"))  # fmt: skip
    spot = f"{place.street}, {place.district}"
    nature, story = rng.choice(
        (
            ("FURTO", f"deixou {thing} em local de sua confiança e, ao retornar, percebeu que havia sido levado por pessoa desconhecida. Não há sinais de arrombamento."),
            ("ROUBO", f"caminhava pela via quando foi abordado(a) por dois indivíduos em uma motocicleta, que mediante ameaça levaram {thing} e fugiram em direção ignorada."),
            ("PERDA / EXTRAVIO DE OBJETO", f"notou a falta de {thing} depois de descer do ônibus, não sabendo precisar em que ponto do trajeto ocorreu o fato."),
            ("ACIDENTE DE TRÂNSITO SEM VÍTIMA", "conduzia seu veículo quando teve a traseira atingida por outro automóvel no semáforo. Os condutores trocaram dados e não houve feridos."),
        )
    )  # fmt: skip
    born = filed - _days(rng.randint(19 * 365, 75 * 365))
    unit = f"{rng.randint(1, 40)}ª Delegacia de Polícia de {place.city}"
    online = rng.random() < 0.5
    text = page(
        f"SECRETARIA DE ESTADO DA SEGURANÇA PÚBLICA\nPOLÍCIA CIVIL - {place.state}\n{'DELEGACIA ELETRÔNICA' if online else unit.upper()}",
        f"{rng.choice(('BOLETIM DE OCORRÊNCIA', 'BOLETIM DE OCORRÊNCIA POLICIAL', 'REGISTRO DE OCORRÊNCIA'))} Nº {pools.digits(rng, 5)}/{filed.year}",
        pools.columns(
            [
                ["Natureza", nature],
                ["Data e hora do registro", f"{_day(filed)} {_clock(rng, 0, 23)}"],
                ["Data e hora do fato", f"{_day(fact)} {_clock(rng, 0, 23)}"],
                ["Local do fato", f"{spot} - {place.city}/{place.state}"],
                ["Tipo de local", rng.choice(("Via pública", "Residência", "Estabelecimento comercial", "Transporte coletivo"))],
            ]
        ),
        f"ENVOLVIDOS\n{rng.choice(('Comunicante/Vítima', 'Vítima', 'Comunicante'))}: {reporter}\nNascimento {_day(born)}   CPF {pools.cpf(rng)}   Telefone {pools.phone(rng, 'br')}\nEndereço {pools.address(rng, 'br')}" + maybe(rng, 0.3, f"\nTestemunha: {pools.person(rng, 'br')}"),
        f"HISTÓRICO\n{rng.choice(('Relata o(a) comunicante que', 'Compareceu a esta unidade o(a) comunicante, informando que', 'Informa a vítima que'))} {story}",
        maybe(rng, 0.4, f"OBJETOS\n1 (uma) unidade, {rng.choice(('cor preta', 'cor azul', 'usada, em bom estado'))}, valor estimado {_brl(rng.randint(3, 45) * 10000)}"),
        maybe(rng, 0.6, "O(A) declarante foi cientificado(a) de que comunicar falsamente a ocorrência de crime é infração prevista no art. 340 do Código Penal."),
        f"Encaminhado a: {unit}" if online else f"{pools.person(rng, 'br')}\nEscrivão(ã) de Polícia   Matrícula {pools.digits(rng, 6)}",
    )  # fmt: skip
    return Doc(
        text,
        pools.filename(rng, _PT, rng.choice(("boletim de ocorrencia", "BO", "ocorrencia"))),
    )


#: Each item as one of it is written, and as several are: a list asks for "01 régua" but
#: "04 cadernos".  An item with no plural is only ever asked for once.
_INDIVIDUAL = (
    ("caderno brochura capa dura, 96 folhas", "cadernos brochura capa dura, 96 folhas"), ("lápis preto nº 2", "lápis preto nº 2"),
    ("borracha branca macia", "borrachas brancas macias"), ("apontador com depósito", ""), ("caixa de lápis de cor, 24 cores", ""),
    ("estojo com dois compartimentos", ""), ("tesoura sem ponta", ""), ("cola em bastão 20 g", "colas em bastão 20 g"),
    ("régua de 30 cm transparente", ""), ("pasta plástica com elástico", "pastas plásticas com elástico"), ("agenda escolar", ""),
    ("garrafinha de água com nome", ""),
)  # fmt: skip
_ART = (
    ("bloco de papel canson A4", "blocos de papel canson A4"), ("folha de cartolina branca", "folhas de cartolina branca"),
    ("pote de tinta guache", "potes de tinta guache"), ("pincel chato nº 12", ""), ("pacote de palitos de sorvete", ""),
    ("folha de EVA colorida", "folhas de EVA coloridas"), ("caixa de massa de modelar", "caixas de massa de modelar"), ("rolo de fita crepe", ""),
)  # fmt: skip


def _school_supplies(rng: random.Random) -> Doc:
    starts = dt.date(rng.randint(2020, 2026), 2, 1) + _days(rng.randrange(12))
    grade = f"{rng.randint(1, 5)}º ano do Ensino Fundamental"
    school = (
        f"{rng.choice(('Colégio', 'Escola', 'Instituto Educacional'))} {pools.brand(rng, 'br')}"
    )

    def items(pool: tuple[tuple[str, str], ...], count: int) -> str:
        lines = []
        for one, several in rng.sample(pool, count):
            quantity = rng.randint(1, 5) if several else 1
            lines.append(f"{quantity:02d} {one if quantity == 1 else several}")
        return "\n".join(lines)

    guidance = [
        "Todo o material e o uniforme devem vir identificados com o nome completo e a turma do aluno.",
        "Os cadernos e livros do ano anterior em bom estado podem ser reaproveitados.",
        "A marca dos produtos é de livre escolha da família.",
        "O material de uso diário deve ser reposto sempre que necessário.",
        "Não enviar corretivo líquido nem estilete.",
    ]
    first_book, second_book = rng.sample(("Língua Portuguesa", "Matemática", "Ciências", "História", "Geografia", "Inglês"), 2)  # fmt: skip
    blocks = [
        f"MATERIAL INDIVIDUAL\n{items(_INDIVIDUAL, rng.randint(6, 11))}",
        f"MATERIAL DE ARTE\n{items(_ART, rng.randint(3, 7))}",
        maybe(rng, 0.6, f"LIVROS DIDÁTICOS\n{first_book}, volume {grade[0]}, Editora {pools.brand(rng, 'br')}\n{second_book}, volume {grade[0]}, Editora {pools.brand(rng, 'br')}"),
        maybe(rng, 0.5, "LEITURA\n02 livros de literatura infantil, à escolha da família"),
    ]  # fmt: skip
    text = page(
        f"{school}\n{rng.choice(('LISTA DE MATERIAL ESCOLAR', 'Lista de Materiais', 'MATERIAL ESCOLAR'))} {starts.year}\n{grade}",
        maybe(rng, 0.4, "Senhores pais e responsáveis, segue a relação de materiais para o próximo ano letivo."),
        *blocks,
        "ORIENTAÇÕES\n" + "\n".join(f"- {line}" for line in rng.sample(guidance, rng.randint(2, 5))),
        maybe(rng, 0.7, f"Entrega do material: {_day(starts - _days(5))} e {_day(starts - _days(4))}, das 8h às 17h, na sala da turma."),
        maybe(rng, 0.5, f"Reunião de pais: {_day(starts - _days(3))}, às {rng.choice(('18h30', '19h', '8h'))}."),
        f"Início das aulas: {_day(starts)}",
    )  # fmt: skip
    hint = rng.choice(("lista de material", "lista material escolar", "material escolar"))
    return Doc(text, pools.filename(rng, _PT, hint, rng.choice(("pdf", "pdf", "docx"))))


def _health_plan_adjustment(rng: random.Random) -> Doc:
    day = pools.date(rng)
    month = (day.replace(day=1) + _days(rng.choice((32, 62)))).replace(day=1)
    basis_points = rng.randint(480, 1590)
    rate = f"{basis_points // 100},{basis_points % 100:02d}%"
    old = rng.randint(18000, 190000)
    new = old + old * basis_points // 10000
    insurer = (
        f"{pools.brand(rng, 'br')} {rng.choice(('Saúde', 'Assistência Médica', 'Planos de Saúde'))}"
    )
    group = rng.random() < 0.4
    reason = (
        "O percentual foi negociado entre a operadora e a administradora do contrato coletivo por adesão e considera a variação dos custos médicos e a sinistralidade do grupo."
        if group
        else f"O percentual respeita o teto autorizado pela Agência Nacional de Saúde Suplementar (ANS) para os planos individuais e familiares, conforme ofício nº {pools.digits(rng, 3)}/{day.year}."
    )
    text = page(
        f"{insurer}\nRegistro ANS nº {pools.digits(rng, 5)}-{pools.digits(rng, 1)}",
        f"{pools.address(rng, 'br').city}, {_long(day)}",
        f"Prezado(a) {pools.person(rng, 'br')},",
        f"Assunto: {rng.choice(('reajuste anual do seu plano de saúde', 'comunicado de reajuste anual', 'atualização anual da mensalidade'))}",
        f"Informamos que, no aniversário do seu contrato, em {pools.date_text(month, 'br', 'month')}, a mensalidade do seu plano será reajustada em {rate}.",
        reason,
        pools.columns(
            [
                ["Plano", f"{rng.choice(('Essencial', 'Clássico', 'Total'))} {rng.choice(('Enfermaria', 'Apartamento'))}"],
                ["Registro do produto", pools.digits(rng, 9)],
                ["Tipo de contratação", "Coletivo por adesão" if group else "Individual ou familiar"],
                ["Mensalidade atual", _brl(old)],
                ["Mensalidade a partir do reajuste", _brl(new)],
            ]
        ),
        maybe(rng, 0.5, "O reajuste anual não se confunde com o reajuste por mudança de faixa etária, que ocorre apenas nas idades previstas em contrato."),
        maybe(rng, 0.5, "Você não precisa tomar nenhuma providência. Este comunicado é apenas informativo e não vale para pagamento."),
        maybe(rng, 0.4, "Se preferir, consulte a portabilidade de carências no Guia ANS de Planos de Saúde."),
        f"Em caso de dúvida, ligue {pools.phone(rng, 'br')}.",
        f"Atenciosamente,\n{rng.choice(('Relacionamento com o Beneficiário', 'Diretoria Comercial', 'Central de Atendimento'))}\n{insurer}",
    )  # fmt: skip
    return Doc(
        text,
        pools.filename(rng, _PT, rng.choice(("reajuste plano de saude", "comunicado reajuste", "carta plano"))),
    )  # fmt: skip


TEMPLATES = [
    Template(id="pt/receipts/tax-payment-proof", lang="pt", category="receipts", imitates="comprovante de arrecadação de DARF já pago, emitido pela Receita Federal", hard=True, held_out=True, render=_tax_payment_proof),
    Template(id="pt/bills/telecom-bill", lang="pt", category="bills", imitates="conta de internet e celular de operadora", hard=False, held_out=True, render=_telecom_bill),
    Template(id="pt/statements/card-acquirer", lang="pt", category="statements", imitates="extrato de vendas e recebimentos de maquininha de cartão", hard=True, held_out=True, render=_card_acquirer),
    Template(id="pt/contracts/vehicle-sale", lang="pt", category="contracts", imitates="contrato particular de compra e venda de veículo usado", hard=False, held_out=True, render=_vehicle_sale),
    Template(id="pt/identity/cpf-proof", lang="pt", category="identity", imitates="comprovante de situação cadastral no CPF, uma página curta", hard=True, held_out=True, render=_cpf_proof),
    Template(id="pt/manuals/electric-shower", lang="pt", category="manuals", imitates="manual de instalação e uso de chuveiro elétrico", hard=False, held_out=True, render=_shower_manual),
    Template(id="pt/reading/undergraduate-thesis", lang="pt", category="reading", imitates="trabalho de conclusão de curso, páginas iniciais", hard=True, held_out=True, render=_undergraduate_thesis),
    Template(id="pt/triage/police-report", lang="pt", category=TRIAGE, imitates="boletim de ocorrência da polícia civil", hard=True, held_out=True, render=_police_report),
    Template(id="pt/triage/school-supplies", lang="pt", category=TRIAGE, imitates="lista de material escolar de colégio", hard=False, held_out=True, render=_school_supplies),
    Template(id="pt/triage/health-plan-adjustment", lang="pt", category=TRIAGE, imitates="carta de reajuste anual de plano de saúde, sem cobrança", hard=True, held_out=True, render=_health_plan_adjustment),
]  # fmt: skip
