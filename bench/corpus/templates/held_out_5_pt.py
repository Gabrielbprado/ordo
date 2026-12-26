"""Brazilian Portuguese documents held out, fifth set: for scoring, never for tuning.

If you write a classifier, its keywords or its thresholds, do not read this module.  It was
written after the earlier held-out sets had been used to score one, so that the next
score has documents nobody has been marked on.  `python -m bench.score --held-out
held_out_5` scores this set alone.  See "The criterion" in bench/README.md.
"""

from __future__ import annotations

import datetime as dt
import random

from bench.corpus import noise, pools
from bench.corpus.api import TRIAGE, Doc, Lang, Template
from bench.corpus.pools import maybe, page

_PT: Lang = "pt"
_WEEKDAYS = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")  # fmt: skip
_MONTHS = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro", "outubro", "novembro", "dezembro")  # fmt: skip
#: Towns that are on no map, for a page that reports facts about one.
_TOWNS = ("São Bento do Ingazal", "Barra do Jatobá-Mirim", "Águas do Caraíbal", "Porto da Samambaia", "Serra do Mutum-Açu", "Vila do Araçazal")  # fmt: skip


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


def _month(day: dt.date, count: int) -> dt.date:
    """The first day of the month `count` months after that of `day`."""
    years, month = divmod(day.month - 1 + count, 12)
    return dt.date(day.year + years, month + 1, 1)


def _month_name(day: dt.date) -> str:
    return f"{_MONTHS[day.month - 1]} de {day.year}"


def _weekday(day: dt.date) -> dt.date:
    """`day`, or the Monday after it when it falls on a weekend."""
    return day + _days(7 - day.weekday()) if day.weekday() > 4 else day


def _clock(rng: random.Random, first: int = 7, last: int = 21) -> str:
    return f"{rng.randint(first, last):02d}:{rng.randrange(60):02d}"


def _dec(value: float, places: int = 1) -> str:
    return f"{value:.{places}f}".replace(".", ",")


def _thousands(value: int) -> str:
    return f"{value:,}".replace(",", ".")


def _plate(rng: random.Random) -> str:
    letters = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    return f"{''.join(rng.choices(letters, k=3))}{rng.randrange(10)}{rng.choice('ABCDEFGHIJ')}{pools.digits(rng, 2)}"


def _people(rng: random.Random, count: int) -> list[str]:
    """`count` different names."""
    names: list[str] = []
    while len(names) < count:
        name = pools.person(rng, "br")
        if name not in names:
            names.append(name)
    return names


def _code(rng: random.Random, count: int) -> str:
    return "".join(rng.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=count))


def _sheet(rows: list[list[str]]) -> str:
    """The cells of a workbook as they are read from it: each different one once, a line each."""
    return "\n".join(dict.fromkeys(cell for row in rows for cell in row if cell))


# --- receipts ------------------------------------------------------------------------------


def _notary_fees(rng: random.Random) -> Doc:
    day, place = _weekday(pools.date(rng)), pools.address(rng, "br")
    acts = (
        ("Reconhecimento de firma por semelhança", 810, (1, 2, 3, 4)),
        ("Reconhecimento de firma por autenticidade", 1640, (1, 2)),
        ("Autenticação de cópia, por página", 540, (1, 2, 3, 5, 8)),
        ("Procuração pública, um outorgante", 9870, (1,)),
        ("Certidão de escritura, segunda via", 6215, (1,)),
        ("Abertura de cartão de assinatura", 1290, (1, 2)),
        ("Ata notarial, primeira folha", 41_230, (1,)),
    )
    rows, base = [["Ato", "Qtd.", "Emolumentos"]], 0
    for name, price, counts in rng.sample(acts, rng.randint(1, 4)):
        count = rng.choice(counts)
        base += count * price
        rows.append([name, str(count), _bare(count * price)])
    funds, tax = round(base * rng.choice((0.15, 0.2, 0.25, 0.3))), round(base * rng.choice((0.02, 0.03, 0.05)))  # fmt: skip
    total = base + funds + tax
    client = pools.person(rng, "br")
    office = rng.choice(
        ("Tabelionato de Notas", "Ofício de Notas e Registros", "Cartório de Notas")
    )
    paid = rng.choice(("Pix", "dinheiro", "cartão de débito", "cartão de crédito"))
    text = page(
        f"{rng.randint(1, 9)}º {office.upper()}\n{place.city} - {place.state}\n{place.street}, {place.district}",
        f"RECIBO DE EMOLUMENTOS Nº {pools.digits(rng, 6)}",
        rng.choice(
            (
                f"Recebi de {client}, CPF {pools.cpf(rng)}, a quantia de {_brl(total)}, pelos atos praticados nesta serventia e relacionados a seguir.",
                f"Solicitante: {client}\nCPF: {pools.cpf(rng)}\nProtocolo: {pools.digits(rng, 5)}",
            )
        ),
        pools.columns(rows, align="lrr"),
        pools.columns([["Emolumentos do tabelião", _bare(base)], ["Repasse aos fundos estaduais", _bare(funds)], ["ISS do município", _bare(tax)], ["TOTAL RECEBIDO", _brl(total)]], align="lr"),
        f"Pago em {_day(day)}. Forma de pagamento: {paid}.",
        maybe(rng, 0.6, f"Selo digital: {_code(rng, 4)}-{_code(rng, 5)}-{_code(rng, 4)}\nConsulte o selo no portal do tribunal de justiça do estado."),
        maybe(rng, 0.4, "Valores conforme a tabela de custas em vigor, afixada no balcão."),
        f"{pools.person(rng, 'br')}\n{rng.choice(('Escrevente autorizado(a)', 'Substituto(a) do tabelião', 'Caixa'))}",
    )  # fmt: skip
    if rng.random() < 0.5:
        text = noise.ocr_noise(text, rng, 0.015)
    return Doc(text, pools.filename(rng, _PT, rng.choice(("recibo cartorio", "emolumentos", "cartorio firma"))))  # fmt: skip


def _repair_order_paid(rng: random.Random) -> Doc:
    arrived = _weekday(pools.date(rng))
    left = _weekday(arrived + _days(rng.randint(1, 15)))
    device, fault, part, price = rng.choice(
        (
            (
                "Celular",
                "Tela trincada, toque falhando na parte de baixo",
                "Tela completa com moldura",
                38_000,
            ),
            ("Celular", "Não carrega", "Conector de carga", 9_500),
            (
                "Notebook",
                "Desliga sozinho depois de alguns minutos",
                "Ventoinha e pasta térmica",
                14_000,
            ),
            ("Notebook", "Teclas sem resposta após queda de líquido", "Teclado", 21_000),
            ("Televisor", "Tem som, mas não tem imagem", "Barras de LED da tela", 26_000),
            ("Videogame", "Não lê disco", "Leitor óptico", 24_500),
            ("Cafeteira", "Vazando água por baixo", "Vedação da bomba", 4_800),
        )
    )
    labour, off = rng.randrange(6_000, 22_000, 500), rng.choice((0, 0, 0, 1000, 2000))
    total = price + labour - off
    values = [[part, _brl(price)], ["Mão de obra", _brl(labour)]]
    values += [["Desconto", _brl(-off)]] if off else []
    months = rng.choice((90, 90, 90, 180))
    place, number = pools.address(rng, "br"), pools.digits(rng, 5)
    text = page(
        f"{pools.brand(rng, 'br')} {rng.choice(('Assistência Técnica', 'Eletrônica', 'Consertos'))}\nCNPJ {pools.cnpj(rng)}\n{place.street} - {place.city}/{place.state}    {pools.phone(rng, 'br')}",
        pools.side_by_side(f"ORDEM DE SERVIÇO {number}", rng.choice(("SITUAÇÃO: ENTREGUE E PAGA", "ENCERRADA - PAGA", "STATUS: FINALIZADA / QUITADA"))),
        pools.columns([["Cliente", pools.person(rng, "br")], ["Telefone", pools.phone(rng, "br")], ["Aparelho", f"{device} {pools.brand(rng, 'br')}"], ["Nº de série", _code(rng, 10)], ["Entrada", _day(arrived)], ["Retirada", _day(left)]]),
        f"Defeito relatado: {fault}.",
        maybe(rng, 0.5, "Estado na entrada: " + rng.choice(("riscos leves na tampa", "sem carregador", "marcas de uso, com capa", "sem avarias aparentes")) + "."),
        f"Serviço executado: troca de peça ({part.lower()}), limpeza interna e verificação do funcionamento.",
        pools.columns([*values, ["Valor pago", _brl(total)]], align="lr"),
        f"Pagamento em {_day(left)}: " + rng.choice(("Pix", "dinheiro", "cartão de débito", f"cartão de crédito em {rng.randint(2, 4)} vezes")),
        rng.choice(
            (
                f"Garantia de {months} dias sobre a peça trocada e o serviço, contada da retirada. Queda, líquido e lacre rompido anulam a garantia.",
                f"A garantia do conserto vale até {_day(left + _days(months))} e cobre somente o defeito descrito acima. Traga esta via.",
            )
        ),
        maybe(rng, 0.6, "Retirei o aparelho funcionando.\n\n______________________________\nAssinatura do cliente"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice((f"OS {number}", f"conserto {device}", "ordem de serviço paga"))))  # fmt: skip


def _phone_topup(rng: random.Random) -> Doc:
    day, bank = pools.date(rng), pools.brand(rng, "br")
    value = rng.choice((1500, 2000, 2500, 3000, 4000, 5000, 10_000))
    branch, account = pools.bank_account(rng, "br")
    phone = pools.phone(rng, "br")
    while phone.split()[1][0] != "9":  # only a mobile line takes credit
        phone = pools.phone(rng, "br")
    fields = [
        ["Operadora", f"{pools.brand(rng, 'br')} {rng.choice(('Móvel', 'Celular', 'Telecom'))}"],
        ["Número", phone],
        ["Valor", _brl(value)],
        ["Data", f"{_day(day)} {rng.choice(('às', '-'))} {_clock(rng, 6, 23)}"],
    ]
    if rng.random() < 0.6:
        fields.insert(2, ["Titular da linha", pools.person(rng, "br")])
    source = rng.choice(
        (
            f"Debitado da conta {account}, agência {branch}",
            f"Saiu da conta de {pools.person(rng, 'br')}",
            f"Pago com cartão de crédito de final {pools.digits(rng, 4)}",
        )
    )
    text = page(
        f"{bank}\n{rng.choice(('Recarga feita!', 'Recarga de celular', 'Comprovante de recarga', 'Sua recarga foi concluída'))}",
        pools.columns(fields),
        source,
        maybe(rng, 0.5, f"Bônus da operadora: {rng.randint(1, 8)} GB por {rng.choice((7, 15, 30))} dias"),
        maybe(rng, 0.6, f"Código da operadora: {pools.digits(rng, 9)}"),
        f"Autenticação\n{_code(rng, 8)}.{_code(rng, 8)}.{_code(rng, 8)}",
        rng.choice(
            (
                "Os créditos costumam entrar na linha em poucos minutos. Se isso não acontecer, fale com a operadora e informe o código acima.",
                "Uma recarga concluída não pode ser cancelada pelo aplicativo.",
                f"O crédito vale por {rng.choice((30, 60, 90))} dias, segundo a regra da operadora.",
            )
        ),
        maybe(rng, 0.3, "Quer repetir todo mês? Programe a próxima recarga no menu Celular."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("recarga celular", "comprovante recarga", "recarga"))))  # fmt: skip


# --- bills ---------------------------------------------------------------------------------


def _health_plan_bill(rng: random.Random) -> Doc:
    month = pools.date(rng).replace(day=1)
    due = _weekday(month.replace(day=rng.choice((5, 10, 15, 20))))
    holder, *others = _people(rng, rng.randint(1, 4))
    rows, total = [["Beneficiário", "Carteirinha", "Mensalidade"]], 0
    card = pools.digits(rng, 8)
    for index, name in enumerate((holder, *others)):
        fee = rng.randrange(19_000, 118_000, 7)
        total += fee
        rows.append([name, f"{card}-{index:02d}", _bare(fee)])
    uses = []
    if rng.random() < 0.6:
        for name, low, high in rng.sample(
            (
                ("Consulta em consultório", 2500, 6000),
                ("Pronto-socorro", 4500, 9000),
                ("Hemograma completo", 400, 1500),
                ("Sessão de fisioterapia", 1200, 2800),
                ("Ressonância", 9000, 18_000),
            ),
            rng.randint(1, 3),
        ):
            fee = rng.randrange(low, high, 5)
            total += fee
            seen = _month(month, -2) + _days(rng.randrange(28))
            uses.append([_day(seen), name, _bare(fee)])
    seller = pools.company(rng, "br")
    text = page(
        f"{pools.brand(rng, 'br')} Saúde\nOperadora registrada na ANS sob o nº {pools.digits(rng, 5)}-{rng.randrange(10)}",
        pools.side_by_side(f"Fatura do plano de saúde\nCompetência: {_month_name(month)}", f"Vencimento: {_day(due)}\nValor a pagar: {_brl(total)}"),
        f"Titular: {holder}\nCPF: {pools.cpf(rng)}\nPlano: {rng.choice(('Essencial Regional', 'Completo Nacional', 'Família Mais', 'Clássico'))}, {rng.choice(('enfermaria', 'apartamento'))}, {rng.choice(('individual ou familiar', f'coletivo por adesão ({seller})'))}",
        pools.columns(rows, align="llr"),
        ("Coparticipação por uso\n" + pools.columns(uses, align="llr")) if uses else "",
        f"Total desta fatura: {_brl(total)}",
        rng.choice(
            (
                "Depois do vencimento: multa de 2% e juros de 1% ao mês, calculados por dia. O atraso acima de 60 dias em um ano pode suspender o plano.",
                "Pague até o vencimento para manter o atendimento. Em atraso, há multa de 2% mais juros de 0,033% por dia.",
            )
        ),
        maybe(rng, 0.4, f"Reajuste anual: a mensalidade muda em {_MONTHS[rng.randrange(12)]}, no aniversário do plano."),
        f"Pague pelo código de barras\n{pools.linha_digitavel(rng)}",
        maybe(rng, 0.5, f"Dúvidas: {pools.phone(rng, 'br')}, de segunda a sexta, das 8h às 18h"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("fatura plano saude", "plano de saúde", "mensalidade plano"))))  # fmt: skip


def _rent_charge(rng: random.Random) -> Doc:
    month = pools.date(rng).replace(day=1)
    due = _weekday(month.replace(day=rng.choice((5, 7, 10))))
    rent = rng.randrange(80_000, 420_000, 1000)
    part = rng.randint(1, 10)
    before = _MONTHS[_month(month, -1).month - 1]
    extras = (
        ("Taxa de condomínio", rng.randrange(18_000, 95_000, 25)),
        (f"IPTU, parcela {part} de 10", rng.randrange(4_000, 28_000, 7)),
        ("Seguro contra incêndio", rng.randrange(1_500, 6_000, 10)),
        ("Água do prédio, rateio", rng.randrange(3_000, 12_000, 9)),
        ("Tarifa de cobrança", rng.choice((350, 490, 600))),
    )
    lines: list[tuple[str, int]] = [
        (f"Aluguel de {before}", rent),
        *rng.sample(extras, rng.randint(1, 4)),
    ]
    if rng.random() < 0.2:
        lines.append(
            ("Abatimento por reparo feito pelo inquilino", -rng.randrange(5_000, 20_000, 500))
        )
    total = sum(cents for _, cents in lines)
    place = pools.address(rng, "br")
    agency = f"{pools.brand(rng, 'br')} {rng.choice(('Imóveis', 'Negócios Imobiliários', 'Administradora de Bens'))}"
    text = page(
        f"{agency}\nCRECI J-{pools.digits(rng, 5)}",
        rng.choice(("DEMONSTRATIVO DE COBRANÇA DA LOCAÇÃO", "Cobrança de aluguel", "AVISO DE COBRANÇA - ALUGUEL E ENCARGOS")),
        pools.columns([["Inquilino(a)", pools.person(rng, "br")], ["Imóvel", f"{place.street}, {place.district}, {place.city}/{place.state}"], ["Código do imóvel", pools.digits(rng, 5)], ["Referência", f"{month.month:02d}/{month.year}"], ["Vence em", _day(due)]]),
        pools.columns([[name, _bare(cents)] for name, cents in lines] + [["TOTAL A PAGAR", _brl(total)]], align="lr"),
        rng.choice(
            (
                f"Após {_day(due)}, acrescentar multa de 10% e juros de 1% ao mês.",
                "O pagamento fora do prazo tem multa de 10%, juros de mora e correção. Passados 30 dias, a cobrança segue para o departamento jurídico.",
                f"Pagando até o dia {due.day}, você evita a multa de 10%.",
            )
        ),
        rng.choice((f"Boleto\n{pools.linha_digitavel(rng)}", f"Chave Pix da administradora: {pools.cnpj(rng)}\nEnvie o comprovante para o financeiro.")),
        maybe(rng, 0.4, "Pagamento em atraso de meses anteriores não aparece neste aviso. Consulte a administradora."),
        maybe(rng, 0.3, f"O próximo reajuste do aluguel será em {_month_name(_month(month, rng.randint(1, 11)))}."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("aluguel cobrança", f"boleto aluguel {month.month:02d}", "cobranca locacao"))))  # fmt: skip


def _traffic_fine(rng: random.Random) -> Doc:
    seen = pools.date(rng)
    sent = _weekday(seen + _days(rng.randint(45, 120)))
    due = _weekday(sent + _days(rng.randint(35, 50)))
    what, code, points, grade, fine = rng.choice(
        (
            (
                "Transitar em velocidade superior à máxima permitida em até 20%",
                "745-5",
                4,
                "Média",
                13_016,
            ),
            (
                "Transitar em velocidade superior à máxima em mais de 20% até 50%",
                "746-3",
                5,
                "Grave",
                19_523,
            ),
            ("Avançar o sinal vermelho do semáforo", "605-0", 7, "Gravíssima", 29_347),
            ("Estacionar em desacordo com a sinalização", "554-1", 5, "Grave", 19_523),
            ("Dirigir veículo segurando telefone celular", "763-3", 7, "Gravíssima", 29_347),
            ("Deixar de usar o cinto de segurança", "518-5", 5, "Grave", 19_523),
            (
                "Parar o veículo sobre a faixa de pedestres na mudança de sinal",
                "567-3",
                4,
                "Média",
                13_016,
            ),
        )
    )
    place = pools.address(rng, "br")
    office = rng.choice((f"Prefeitura de {place.city}\nSecretaria de Mobilidade e Trânsito", f"Departamento de Estradas de Rodagem - {place.state}", f"Autarquia Municipal de Trânsito de {place.city}"))  # fmt: skip
    text = page(
        office,
        rng.choice(("NOTIFICAÇÃO DE PENALIDADE", "NOTIFICAÇÃO DE IMPOSIÇÃO DE PENALIDADE DE MULTA")),
        pools.columns([["Auto de infração", f"{_code(rng, 2)}{pools.digits(rng, 8)}"], ["Placa", _plate(rng)], ["Proprietário(a)", pools.person(rng, "br")], ["Data da notificação", _day(sent)]]),
        "Infração\n" + pools.columns([["Descrição", what], ["Código", code], ["Gravidade", f"{grade}, {points} pontos"], ["Local", f"{place.street}, {place.district}"], ["Data e hora", f"{_day(seen)} {_clock(rng, 0, 23)}"]]),
        maybe(rng, 0.4, f"Equipamento {pools.digits(rng, 6)}, aferido em {_day(seen - _days(rng.randint(20, 300)))}"),
        pools.columns([["Valor da multa", _brl(fine)], [f"Até {_day(due)}, com 20% de desconto", _brl(round(fine * 0.8))]], align="lr"),
        rng.choice(
            (
                "Depois da data acima, o valor é cobrado sem desconto e com juros. A multa em aberto impede o licenciamento do veículo.",
                "Se a multa não for paga, o licenciamento fica bloqueado e a dívida pode ir para a dívida ativa.",
            )
        ),
        f"Recurso à JARI: até {_day(due)}, pelo portal ou no protocolo do órgão. O pagamento não impede o recurso.",
        maybe(rng, 0.7, f"Linha para pagamento\n{pools.linha_digitavel(rng, utility=True)}"),
        maybe(rng, 0.3, "A pontuação será registrada no prontuário do condutor indicado."),
    )  # fmt: skip
    if rng.random() < 0.35:
        text = noise.ocr_noise(text, rng, 0.015)
    return Doc(text, pools.filename(rng, _PT, rng.choice(("multa", "notificacao multa", "multa transito"))))  # fmt: skip


# --- statements ----------------------------------------------------------------------------


def _consortium_statement(rng: random.Random) -> Doc:
    end = _month(_weekday(pools.date(rng)), 0)
    good, credit, terms = rng.choice((("Automóvel", rng.randrange(4_500_000, 12_000_000, 50_000), (60, 72, 80)), ("Imóvel", rng.randrange(12_000_000, 45_000_000, 500_000), (120, 180, 200)), ("Motocicleta", rng.randrange(1_400_000, 3_000_000, 10_000), (48, 60, 72)), ("Serviços", rng.randrange(1_000_000, 3_000_000, 50_000), (36, 48))))  # fmt: skip
    term, fee, reserve = rng.choice(terms), rng.choice((12, 14, 16, 18)), rng.choice((1, 2, 3))  # fmt: skip
    paid = rng.randint(7, term - 10)
    fund, admin, safe = round(credit / term), round(credit * fee / 100 / term), round(credit * reserve / 100 / term)  # fmt: skip
    rows = [["Data", "Parcela", "Fundo comum", "Taxa adm.", "Fundo de reserva", "Total"]]
    count = rng.randint(4, 7)
    for index in range(count):
        day = _weekday(_month(end, index - count).replace(day=10))
        rows.append([_day(day), f"{paid - count + index + 1:03d}/{term}", _bare(fund), _bare(admin), _bare(safe), _bare(fund + admin + safe)])  # fmt: skip
    share = paid * 100 / term
    text = page(
        f"{pools.brand(rng, 'br')} Administradora de Consórcios",
        f"EXTRATO DO CONSORCIADO\nPosição em {_day(end - _days(1))}",
        pools.columns([["Consorciado(a)", pools.person(rng, "br")], ["Grupo / cota", f"{pools.digits(rng, 4)} / {pools.digits(rng, 3)}-0"], ["Bem de referência", good], ["Valor do crédito", _brl(credit)], ["Prazo do grupo", f"{term} meses"], ["Situação", rng.choice(("Ativo, não contemplado", "Ativo, não contemplado", "Contemplado por sorteio, crédito não usado"))]]),
        "Pagamentos recebidos\n" + pools.columns(rows, align="llrrrr"),
        pools.columns([["Percentual amortizado", f"{_dec(share, 4)}%"], ["Percentual a amortizar", f"{_dec(100 - share, 4)}%"], ["Fundo comum acumulado", _brl(fund * paid)]], align="lr"),
        maybe(rng, 0.7, f"Última assembleia: {_day(_month(end, -1) + _days(rng.randint(14, 24)))}. Contemplações: {rng.randint(1, 2)} por sorteio e {rng.randint(1, 4)} por lance. Menor lance vencedor: {_dec(rng.uniform(18, 55), 2)}%."),
        rng.choice(
            (
                "Documento apenas informativo. Os valores seguem o preço do bem de referência na data de cada assembleia.",
                "Este extrato mostra o que já foi creditado na sua cota. Os boletos são enviados à parte.",
            )
        ),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("extrato consorcio", "consórcio cota", "posicao consorcio"))))  # fmt: skip


def _toll_tag_statement(rng: random.Random) -> Doc:
    first = pools.date(rng).replace(day=1)
    last = _month(first, 1) - _days(1)
    roads = rng.sample(("Rodovia das Araucárias, km 48", "Rodovia dos Canaviais, km 112", "Contorno Norte, km 7", "Rodovia Serra Azul, km 201", "Rodovia do Litoral, km 33", "Ponte do Rio Largo"), 3)  # fmt: skip
    prices = {road: rng.randrange(390, 1890, 10) for road in roads}
    shops = (("Shopping Mirante", 1600), ("Estacionamento do aeroporto, 1 diária", 3450), ("Garagem Central", 2200))  # fmt: skip
    balance = rng.randrange(3_000, 15_000, 5)
    opening = balance
    rows = [["Data", "Hora", "Descrição", "Valor", "Saldo"]]
    used = added = 0
    for day in sorted(rng.sample(range(last.day), rng.randint(6, 13))):
        when = first + _days(day)
        if balance < 4_000:
            balance += 10_000
            added += 10_000
            rows.append([_day(when), "05:00", "Recarga automática", "+100,00", _bare(balance)])
        if rng.random() < 0.8:
            name = rng.choice(roads)
            cents = prices[name]
        else:
            name, cents = rng.choice(shops)
        balance -= cents
        used += cents
        rows.append([_day(when), _clock(rng, 5, 23), name, _bare(-cents), _bare(balance)])
    text = page(
        f"{pools.brand(rng, 'br')} Tag\n{rng.choice(('Extrato de passagens', 'Extrato de uso da tag', 'Movimentação da tag'))}",
        f"Período: {_day(first)} a {_day(last)}",
        pools.columns([["Titular", pools.person(rng, "br")], ["Plano", rng.choice(("Pré-pago, recarga automática", "Recarga automática de R$ 100,00"))], ["Tag", pools.digits(rng, 10)], ["Veículo", f"{_plate(rng)}, categoria 1"]]),
        pools.columns([["Saldo no início", _brl(opening)], ["Recargas", _brl(added)], ["Passagens e estacionamentos", _brl(-used)], ["Saldo no fim", _brl(balance)]], align="lr"),
        pools.columns(rows, align="lllrr"),
        rng.choice(
            (
                "Uma passagem pode levar até três dias para aparecer aqui.",
                "Não reconhece uma passagem? Conteste pelo aplicativo em até 90 dias.",
                "As tarifas são definidas por cada concessionária.",
            )
        ),
        maybe(rng, 0.4, "Desconto de usuário frequente aplicado nas praças participantes."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("extrato tag", "pedagios", f"tag {_MONTHS[first.month - 1]}"))))  # fmt: skip


def _shareholder_position(rng: random.Random) -> Doc:
    year = rng.randint(2019, 2025)
    end = dt.date(year, 12, 31)
    issuer, kinds = pools.brand(rng, "br"), rng.choice((("ON",), ("PN",), ("ON", "PN")))
    held = {kind: rng.randrange(100, 9_000, rng.choice((1, 100))) for kind in kinds}
    rows = [["Pagamento", "Provento", "Espécie", "Quantidade", "Bruto", "IR retido", "Líquido"]]
    gross_total = net_total = 0
    for month in sorted(rng.sample(range(2, 13), rng.randint(2, 4))):
        kind = rng.choice(kinds)
        interest = rng.random() < 0.5
        gross = round(held[kind] * rng.uniform(8, 95))
        tax = round(gross * 0.15) if interest else 0
        gross_total, net_total = gross_total + gross, net_total + gross - tax
        rows.append([_day(_weekday(dt.date(year, month, rng.randint(5, 25)))), "Juros sobre capital próprio" if interest else "Dividendo", kind, _thousands(held[kind]), _bare(gross), _bare(tax), _bare(gross - tax)])  # fmt: skip
    branch, account = pools.bank_account(rng, "br")
    text = page(
        f"{pools.brand(rng, 'br')} Escrituração de Ativos\nInstituição depositária das ações de {issuer} S.A.",
        rng.choice(("EXTRATO DE AÇÕES ESCRITURAIS", "POSIÇÃO ACIONÁRIA E PROVENTOS", "Informe ao acionista")),
        pools.columns([["Acionista", pools.person(rng, "br")], ["CPF", pools.cpf(rng)], ["Código do acionista", pools.digits(rng, 8)], ["Período", f"01/01/{year} a {_day(end)}"]]),
        f"Ações em {_day(end)}\n" + pools.columns([["Espécie", "Livres", "Bloqueadas"], *[[kind, _thousands(count), "0"] for kind, count in held.items()]], align="lrr"),
        f"Proventos pagos em {year}\n" + pools.columns(rows, align="lllrrrr"),
        pools.columns([["Total bruto", _brl(gross_total)], ["Total líquido creditado", _brl(net_total)]], align="lr"),
        f"Crédito na conta {account}, agência {branch}.",
        maybe(rng, 0.5, "As ações escriturais não têm certificado em papel. A propriedade é provada por este registro."),
        maybe(rng, 0.5, "Mantenha o endereço e a conta atualizados: proventos não reclamados em três anos voltam para a companhia."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("acoes escriturais", "posicao acionista", f"proventos {year}"))))  # fmt: skip


# --- contracts -----------------------------------------------------------------------------


def _building_works(rng: random.Random) -> Doc:
    day, place = _weekday(pools.date(rng)), pools.address(rng, "br")
    owner, builder = pools.person(rng, "br"), pools.person(rng, "br", False)
    work, steps = rng.choice(
        (
            (
                "a reforma de um banheiro e da área de serviço",
                (
                    "demolição do revestimento antigo",
                    "troca dos canos",
                    "impermeabilização do piso",
                    "assentamento de azulejos",
                    "instalação de louças e metais",
                ),
            ),
            (
                "a construção de um muro de divisa com 22 metros",
                (
                    "escavação e sapatas",
                    "levantamento em bloco de concreto",
                    "pilares e cinta",
                    "chapisco e reboco",
                ),
            ),
            (
                "a construção de uma edícula de 28 m² nos fundos do terreno",
                (
                    "fundação",
                    "alvenaria",
                    "cobertura com telha cerâmica",
                    "instalação elétrica e hidráulica",
                    "reboco e pintura",
                ),
            ),
            (
                "a troca completa do telhado da casa",
                (
                    "retirada das telhas",
                    "substituição do madeiramento comprometido",
                    "manta térmica",
                    "telhas novas",
                    "calhas e rufos",
                ),
            ),
        )
    )
    price = rng.randrange(900_000, 9_500_000, 50_000)
    down = rng.choice((20, 25, 30))
    first = price * down // 100
    material = rng.choice(("CONTRATANTE", "CONTRATADO"))
    span = rng.choice((30, 45, 60, 90, 120))
    clauses = [
        f"OBJETO. O CONTRATADO executará, por empreitada {'de mão de obra' if material == 'CONTRATANTE' else 'global, com material'}, {work}, no imóvel da {place.street}, {place.district}, {place.city}/{place.state}.",
        "ETAPAS. A obra compreende: " + "; ".join(steps) + ".",
        f"MATERIAL. A compra e a entrega do material no local cabem ao {material}, conforme a lista aprovada pelas partes.",
        f"PREÇO. O preço certo e total é de {_brl(price)}, sendo {_brl(first)} na assinatura e o restante, {_brl(price - first)}, em {rng.choice(('duas parcelas iguais, na metade e na entrega da obra', 'medições quinzenais, conforme o serviço executado', 'parcela única, na entrega da obra'))}.",
        f"PRAZO. A obra começa em {_day(_weekday(day + _days(rng.randint(3, 20))))} e dura {span} dias corridos. Chuva forte e falta de material de responsabilidade do CONTRATANTE prorrogam o prazo pelo mesmo número de dias.",
        f"ATRASO. O atraso sem justificativa gera multa de {_brl(rng.choice((5_000, 10_000, 15_000, 20_000)))} por dia, até o limite de 10% do preço.",
        "EQUIPE. Os ajudantes são contratados pelo CONTRATADO, que responde por salários, encargos, equipamento de proteção e acidentes no canteiro.",
        "MUDANÇAS. Serviço que não esteja na cláusula 2 depende de acordo escrito, com preço e prazo próprios, antes da execução.",
        "GARANTIA. O CONTRATADO responde pela solidez e pela segurança da obra por cinco anos e corrige sem custo os defeitos apontados nesse período.",
        "LIMPEZA. O entulho é retirado pelo CONTRATADO ao fim de cada etapa.",
        "RESCISÃO. Quem abandonar o contrato sem motivo paga à outra parte 10% do valor ainda não executado.",
    ]
    kept = clauses[:5] + sorted(rng.sample(clauses[5:], rng.randint(3, 6)), key=clauses.index)
    kept.append(
        f"FORO. Fica eleito o foro da comarca de {place.city} para resolver qualquer questão."
    )
    text = page(
        rng.choice(("CONTRATO DE EMPREITADA", "CONTRATO DE EMPREITADA PARA OBRA RESIDENCIAL", "INSTRUMENTO PARTICULAR DE CONTRATO DE EMPREITADA")),
        f"CONTRATANTE: {owner}, CPF {pools.cpf(rng)}, residente em {place.city}/{place.state}.",
        f"CONTRATADO: {builder}, {rng.choice(('pedreiro', 'mestre de obras', 'empreiteiro'))}, " + rng.choice((f"CPF {pools.cpf(rng)}", f"inscrito no CNPJ {pools.cnpj(rng)}")) + ", com endereço na mesma cidade.",
        rng.choice(("As partes acima ajustam a execução da obra nas condições seguintes.", "Pelo presente instrumento, as partes têm entre si, justo e combinado, o que segue.")),
        *(f"CLÁUSULA {index}ª - {clause}" for index, clause in enumerate(kept, 1)),
        f"{place.city}, {_long(day)}.",
        "_________________________\nContratante\n\n_________________________\nContratado",
        maybe(rng, 0.7, "Testemunhas:\n1. _________________________\n2. _________________________"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("contrato empreitada", "contrato obra", "empreitada reforma")), rng.choice(("pdf", "docx"))))  # fmt: skip


def _farm_lease(rng: random.Random) -> Doc:
    day, place = _weekday(pools.date(rng)), pools.address(rng, "br")
    owner, farmer = _people(rng, 2)
    farm = f"{rng.choice(('Fazenda', 'Sítio', 'Chácara'))} {rng.choice(('Boa Esperança', 'Água Limpa', 'Três Coqueiros', 'Recanto do Ipê', 'Santa Clara', 'Barro Preto'))}"
    area = rng.randint(6, 240)
    crop, bag, years = rng.choice((("soja e milho safrinha", "soja", 3), ("feijão e milho", "milho", 3), ("pastagem para gado de corte", "", 5), ("hortaliças", "", 3), ("cana-de-açúcar", "", 6)))  # fmt: skip
    rate = rng.randrange(60_000, 260_000, 5_000)
    start = dt.date(day.year, rng.choice((7, 8, 9)), 1) if day.month < 7 else _month(day, 1)
    end = _month(start, years * 12) - _days(1)
    payment = f"O arrendatário pagará {_brl(rate)} por hectare ao ano, ou {_brl(rate * area)} pela área toda, até o dia {rng.choice((10, 20, 30))} de {rng.choice(('abril', 'maio', 'junho'))} de cada ano."  # fmt: skip
    if bag and rng.random() < 0.6:
        payment += f" Se as partes quiserem, o valor pode ser entregue em sacas de {bag}, pelo preço do dia na cooperativa da região."  # fmt: skip
    clauses = [
        f"O arrendador cede ao arrendatário o uso de {area} hectares da {farm}, situada no município de {place.city}/{place.state}, matrícula {_thousands(rng.randint(1200, 48_000))} do Registro de Imóveis, dentro das divisas mostradas no mapa anexo.",
        f"A área será usada somente para {crop}. Outro uso depende de autorização por escrito.",
        f"O arrendamento vai de {_day(start)} a {_day(end)}. Se houver plantação por colher no fim do prazo, ele se estende até o término da colheita.",
        payment,
        "O arrendatário fará o plantio em nível, conservará os terraços e não deixará o solo descoberto entre as safras.",
        "É proibido derrubar mata, usar fogo e plantar na faixa de preservação ao longo do córrego.",
        "Cercas, porteiras e estradas internas serão devolvidas como foram recebidas, salvo o desgaste natural.",
        "Benfeitorias úteis só serão indenizadas se o arrendador tiver concordado com elas por escrito.",
        "O arrendatário não pode ceder nem subarrendar a terra sem consentimento do arrendador.",
        "Em caso de venda da propriedade, o arrendatário tem preferência na compra, nas mesmas condições oferecidas a terceiros.",
        "O imposto territorial é pago pelo arrendador; licenças, sementes, adubo e pessoal correm por conta do arrendatário.",
        "Quem quiser retomar ou deixar a área no fim do prazo avisará a outra parte com seis meses de antecedência.",
    ]
    kept = clauses[:4] + sorted(rng.sample(clauses[4:], rng.randint(4, 7)), key=clauses.index)
    text = page(
        rng.choice(("CONTRATO DE ARRENDAMENTO RURAL", "Contrato de arrendamento de terra para exploração agropecuária" if not bag else "Contrato de arrendamento de imóvel rural para lavoura")),
        f"ARRENDADOR(A): {owner}, {rng.choice(('produtor(a) rural', 'aposentado(a)', 'agricultor(a)'))}, CPF {pools.cpf(rng)}.\nARRENDATÁRIO(A): {farmer}, {rng.choice(('agricultor(a)', 'pecuarista', 'produtor(a) rural'))}, CPF {pools.cpf(rng)}.",
        "Os dois firmam este contrato, regido pelo Estatuto da Terra e pelo decreto que o regulamenta, com as cláusulas abaixo.",
        *(f"{index}. {clause}" for index, clause in enumerate(kept, 1)),
        f"{len(kept) + 1}. Fica escolhido o foro de {place.city} para as questões que surgirem.",
        f"Assinado em duas vias em {place.city}, {_long(day)}.",
        f"{owner}\n{farmer}",
        maybe(rng, 0.6, "Testemunhas: " + " e ".join(_people(rng, 2))),
    )  # fmt: skip
    if rng.random() < 0.35:
        text = noise.ocr_noise(text, rng, 0.012)
    return Doc(text, pools.filename(rng, _PT, rng.choice(("arrendamento", "contrato arrendamento rural", "contrato terra"))))  # fmt: skip


def _debt_acknowledgement(rng: random.Random) -> Doc:
    day, place = _weekday(pools.date(rng)), pools.address(rng, "br")
    if rng.random() < 0.6:
        creditor = f"{pools.company(rng, 'br')}, CNPJ {pools.cnpj(rng)}, com sede em {place.city}"
    else:
        creditor = f"{pools.person(rng, 'br')}, CPF {pools.cpf(rng)}, residente em {place.city}"
    debtor, one, two = _people(rng, 3)
    count = rng.choice((4, 6, 8, 10, 12, 18, 24))
    instalment = rng.randrange(18_000, 140_000, 500)
    total = instalment * count
    old = total + rng.randrange(20_000, 250_000, 1000)
    first = _month(day, 1).replace(day=rng.choice((5, 10, 15)))
    origin = rng.choice(
        (
            "mercadorias compradas e não pagas",
            "mensalidades em aberto de um curso já concluído",
            f"serviços prestados entre {_month_name(_month(day, -14))} e {_month_name(_month(day, -8))}",
            "um empréstimo feito em dinheiro, sem documento anterior",
            "parcelas em atraso de um acordo que deixou de ser cumprido",
        )
    )
    clauses = [
        f"O(A) DEVEDOR(A) reconhece que deve ao CREDOR, em caráter irrevogável, {_brl(old)}, valor que tem origem em {origin}.",
        f"Por este acordo, o CREDOR aceita receber {_brl(total)} para dar a dívida por encerrada, desde que o parcelamento seja cumprido.",
        f"O pagamento será feito em {count} parcelas mensais de {_brl(instalment)}, a primeira em {_day(first)} e as demais no mesmo dia dos meses seguintes, por {rng.choice(('transferência para a conta do CREDOR', 'Pix', 'boleto enviado por e-mail'))}.",
        f"O atraso de {rng.choice(('uma parcela por mais de 15 dias', 'duas parcelas, seguidas ou não', 'qualquer parcela por mais de 30 dias'))} faz vencer todas as outras e devolve a dívida ao valor da cláusula primeira, descontado o que já tiver sido pago.",
        "Sobre a parcela atrasada correm multa de 2%, juros de 1% ao mês e correção pelo IPCA.",
        "Este documento vale como título executivo extrajudicial, nos termos do Código de Processo Civil.",
        "A tolerância com um atraso não muda o que foi combinado aqui nem cria uma nova dívida.",
        "Com a última parcela, o CREDOR entregará a quitação e pedirá a retirada do nome do(a) DEVEDOR(A) dos cadastros de proteção ao crédito em até cinco dias úteis.",
    ]
    if rng.random() < 0.4:
        clauses.insert(5, f"{pools.person(rng, 'br')}, CPF {pools.cpf(rng)}, assina como fiador(a) e responde pela dívida junto com o(a) DEVEDOR(A).")  # fmt: skip
    ordinals = ("PRIMEIRA", "SEGUNDA", "TERCEIRA", "QUARTA", "QUINTA", "SEXTA", "SÉTIMA", "OITAVA", "NONA")  # fmt: skip
    kept = clauses if rng.random() < 0.5 else [clause for clause in clauses if "tolerância" not in clause]  # fmt: skip
    text = page(
        rng.choice(("INSTRUMENTO PARTICULAR DE CONFISSÃO DE DÍVIDA", "TERMO DE CONFISSÃO E PARCELAMENTO DE DÍVIDA", "CONFISSÃO DE DÍVIDA COM ACORDO DE PAGAMENTO")),
        f"CREDOR: {creditor}.",
        f"DEVEDOR(A): {debtor}, CPF {pools.cpf(rng)}, {place.street}, {place.district}, {place.city}/{place.state}.",
        *(f"CLÁUSULA {ordinals[index]}. {clause}" for index, clause in enumerate(kept)),
        f"Para as questões deste termo, vale o foro de {place.city}.",
        f"{place.city}, {_long(day)}.",
        f"Credor: ____________________\nDevedor(a): ____________________\nTestemunhas: {one}, CPF {pools.cpf(rng)}; {two}, CPF {pools.cpf(rng)}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("confissao de divida", "acordo divida", "termo confissão")), rng.choice(("pdf", "pdf", "docx"))))  # fmt: skip


# --- identity ------------------------------------------------------------------------------


def _union_certificate(rng: random.Random) -> Doc:
    place = pools.address(rng, "br")
    registered = _weekday(pools.date(rng))
    issued = _weekday(registered + _days(rng.choice((0, 1, 4, rng.randint(30, 1500)))))
    couple = _people(rng, 2)
    parents = _people(rng, 4)
    born = [registered - _days(rng.randint(8_500, 21_000)) for _ in couple]
    since = max(max(born) + _days(6_800), registered - _days(rng.randint(400, 5_500)))
    jobs = rng.sample(("professor(a)", "comerciante", "enfermeiro(a)", "motorista", "contador(a)", "autônomo(a)", "técnico(a) em eletrônica"), 2)  # fmt: skip
    blocks = [
        f"{name}, brasileiro(a), {job}, nascido(a) em {_day(birth)}, natural de {pools.address(rng, 'br').city}, CPF {pools.cpf(rng)}, filho(a) de {parents[index * 2]} e de {parents[index * 2 + 1]}"
        for index, (name, job, birth) in enumerate(zip(couple, jobs, born, strict=True))
    ]  # fmt: skip
    title = rng.choice((f"Escritura pública lavrada no {rng.randint(1, 5)}º Tabelionato de Notas desta comarca", "Termo declaratório firmado perante este oficial", f"Sentença do Juízo da {rng.randint(1, 4)}ª Vara de Família"))  # fmt: skip
    text = page(
        "REPÚBLICA FEDERATIVA DO BRASIL\nREGISTRO CIVIL DAS PESSOAS NATURAIS",
        "CERTIDÃO DE UNIÃO ESTÁVEL",
        f"Livro E-{rng.randint(1, 90)}    Folha {rng.randint(1, 300)}    Termo {pools.digits(rng, 5)}",
        f"Certifico que, em {_long(registered)}, foi registrada neste ofício a união estável dos companheiros:",
        f"1) {blocks[0]};",
        f"2) {blocks[1]}.",
        pools.columns([["Início da união", _day(since)], ["Título registrado", title], ["Regime de bens", rng.choice(("Comunhão parcial de bens", "Separação total de bens", "Comunhão parcial de bens", "Comunhão universal de bens"))], ["Nomes após o registro", rng.choice(("Os companheiros mantiveram os nomes", f"{couple[0]} passou a usar também o sobrenome {couple[1].split()[-1]}"))]]),
        "Averbações e anotações: " + rng.choice(("nada consta.", "nada consta.", "retificação do nome de um dos pais, feita por ordem do oficial.")),
        maybe(rng, 0.5, "O registro da união estável não produz os efeitos da conversão em casamento."),
        f"O conteúdo da certidão é verdadeiro. Dou fé.\n{place.city} - {place.state}, {_long(issued)}.",
        f"{pools.person(rng, 'br')}\n{rng.choice(('Oficial de Registro Civil', 'Escrevente autorizado(a)', 'Oficial substituto(a)'))}",
        maybe(rng, 0.5, f"Selo {_code(rng, 4)} {_code(rng, 6)}"),
    )  # fmt: skip
    if rng.random() < 0.5:
        text = noise.ocr_noise(text, rng, 0.015)
    return Doc(text, pools.filename(rng, _PT, rng.choice(("uniao estavel", "certidao uniao", "certidão união estável"))))  # fmt: skip


_SHORT_MONTHS = ("JAN/JAN", "FEV/FEB", "MAR/MAR", "ABR/APR", "MAIO/MAY", "JUN/JUN", "JUL/JUL", "AGO/AUG", "SET/SEP", "OUT/OCT", "NOV/NOV", "DEZ/DEC")  # fmt: skip


def _wrong_check(text: str) -> str:
    """The digit a passport reader would refuse after `text`."""
    values = [0 if char == "<" else int(char) if char.isdigit() else ord(char) - 55 for char in text]  # fmt: skip
    return str((sum(v * (7, 3, 1)[i % 3] for i, v in enumerate(values)) + 1) % 10)


def _passport_page(rng: random.Random) -> Doc:
    issued = pools.date(rng)
    expires = dt.date(issued.year + 10, issued.month, min(issued.day, 28)) - _days(1)
    born = issued - _days(rng.randint(6_800, 24_000))
    female = rng.random() < 0.5
    first, *rest = pools.person(rng, "br", female).split()
    surname = " ".join(rest)
    number = f"{''.join(rng.choices('BCDFGHJKLMNPRSTVWXYZ', k=2))}{pools.digits(rng, 6)}"
    place = pools.address(rng, "br")
    mother, father = pools.person(rng, "br", True), pools.person(rng, "br", False)

    def stamp(day: dt.date) -> str:
        return f"{day.day:02d} {_SHORT_MONTHS[day.month - 1]} {day.year}"

    plain = pools.unaccent(surname).upper().replace(" ", "<")
    top = f"P<BRA{plain}<<{pools.unaccent(first).upper()}".ljust(44, "<")[:44]
    code, birth, expiry = f"{number}<", f"{born:%y%m%d}", f"{expires:%y%m%d}"
    low = f"{code}{_wrong_check(code)}BRA{birth}{_wrong_check(birth)}{'F' if female else 'M'}{expiry}{_wrong_check(expiry)}"  # fmt: skip
    low = low.ljust(43, "<") + _wrong_check(low)
    text = page(
        "REPÚBLICA FEDERATIVA DO BRASIL\nPASSAPORTE    PASSPORT",
        pools.columns([["TIPO/TYPE", "PAÍS EMISSOR/ISSUING COUNTRY", "PASSAPORTE Nº/PASSPORT No."], ["P", "BRA", number]]),
        f"SOBRENOME/SURNAME\n{surname.upper()}",
        f"NOME/GIVEN NAMES\n{first.upper()}",
        "NACIONALIDADE/NATIONALITY\nBRASILEIRO(A)",
        pools.columns([["DATA DE NASCIMENTO/DATE OF BIRTH", "SEXO/SEX"], [stamp(born), "F" if female else "M"]]),
        f"NATURALIDADE/PLACE OF BIRTH\n{place.city.upper()} - {place.state}",
        maybe(rng, 0.7, f"FILIAÇÃO/FILIATION\n{father.upper()}\n{mother.upper()}"),
        pools.columns([["DATA DE EXPEDIÇÃO/DATE OF ISSUE", "VÁLIDO ATÉ/DATE OF EXPIRY"], [stamp(issued), stamp(expires)]]),
        f"AUTORIDADE/AUTHORITY\n{rng.choice(('SR/PF/', 'DPF/'))}{place.state}",
        maybe(rng, 0.5, "ASSINATURA DO TITULAR/BEARER'S SIGNATURE"),
        f"{top}\n{low}",
    )  # fmt: skip
    if rng.random() < 0.7:
        text = noise.ocr_noise(text, rng, 0.02)
    return Doc(text, pools.filename(rng, _PT, rng.choice(("passaporte", f"passaporte {first}", "passaporte pagina de dados"))))  # fmt: skip


def _military_dispensation(rng: random.Random) -> Doc:
    issued = _weekday(pools.date(rng))
    born = dt.date(issued.year - rng.choice((18, 18, 19)), rng.randint(1, 12), rng.randint(1, 28))
    place = pools.address(rng, "br")
    reason = rng.choice(("por excesso de contingente", "por residir em município não tributário", "por ser arrimo de família", "por excesso de contingente"))  # fmt: skip
    fields = [
        ["Nome", pools.person(rng, "br", False).upper()],
        ["Nº de RA", f"{pools.digits(rng, 2)}.{pools.digits(rng, 3)}.{pools.digits(rng, 6)}-{rng.randrange(10)}"],
        ["Pai", pools.person(rng, "br", False).upper()],
        ["Mãe", pools.person(rng, "br", True).upper()],
        ["Data de nascimento", _day(born)],
        ["Naturalidade", f"{place.city} - {place.state}"],
        ["CPF", pools.cpf(rng)],
    ]  # fmt: skip
    text = page(
        "MINISTÉRIO DA DEFESA\n" + rng.choice(("EXÉRCITO BRASILEIRO", "SERVIÇO MILITAR")),
        "CERTIFICADO DE DISPENSA DE INCORPORAÇÃO",
        pools.columns(fields),
        rng.choice(
            (
                f"Certifico que o cidadão acima, da classe de {born.year}, foi dispensado do serviço militar inicial em {_day(issued)}, {reason}.",
                f"Dispensado da incorporação em {_day(issued)}, {reason}, de acordo com a Lei do Serviço Militar. Classe: {born.year}.",
            )
        ),
        maybe(rng, 0.6, "Está em dia com as obrigações militares. Este certificado é válido em todo o território nacional."),
        f"{place.city}, {_day(issued)}",
        f"{rng.randint(1, 30)}ª Circunscrição de Serviço Militar    Junta {rng.randint(1, 200):03d}",
        maybe(rng, 0.5, "Assinatura do dispensado    Impressão do polegar direito"),
        f"{pools.person(rng, 'br')}\n{rng.choice(('Presidente da Junta de Serviço Militar', 'Delegado de Serviço Militar', 'Secretário da Junta'))}",
    )  # fmt: skip
    if rng.random() < 0.7:
        text = noise.ocr_noise(text, rng, 0.02)
    return Doc(text, pools.filename(rng, _PT, rng.choice(("dispensa militar", "CDI", "certificado exercito"))))  # fmt: skip


# --- manuals -------------------------------------------------------------------------------


def _pressure_cooker(rng: random.Random) -> Doc:
    brand, litres = pools.brand(rng, "br"), rng.choice(("3", "4,5", "6", "7", "10"))
    lid = rng.choice(("externa", "interna"))
    tips = [
        "Nunca force a tampa. Se ela não se move, ainda há pressão lá dentro.",
        "Não use a panela para fritar com a tampa fechada.",
        "Mantenha crianças longe do fogão enquanto a válvula estiver chiando.",
        "Não coloque a panela no forno, nem com o cabo protegido.",
        "Se o vapor sair pela válvula de segurança, desligue o fogo, espere esfriar e leve a panela à assistência antes de usar outra vez.",
        "Troque a borracha de vedação uma vez por ano, ou antes, se estiver dura ou rachada.",
    ]
    times = (("Feijão deixado de molho", "20 a 25 min"), ("Grão-de-bico", "30 a 35 min"), ("Carne para cozido", "35 a 40 min"), ("Batata inteira", "8 a 10 min"), ("Mandioca", "15 a 20 min"), ("Frango em pedaços", "12 a 15 min"), ("Beterraba", "20 min"))  # fmt: skip
    text = page(
        f"{brand}\nPanela de pressão {litres} litros, tampa {lid}\n{rng.choice(('Instruções de uso', 'Manual do usuário', 'Guia de uso e cuidados'))}",
        "Leia tudo antes de usar a panela pela primeira vez e guarde este folheto.",
        "Conheça as partes\nCorpo de alumínio, tampa, borracha de vedação, válvula de pressão (o peso que gira), válvula de segurança, cabos.",
        "Antes do primeiro uso\nLave todas as peças com água morna e detergente. Ferva água na panela por dez minutos, sem alimento, e descarte a água.",
        "Como cozinhar\n"
        "1. Verifique se o furo do pino central está limpo. Olhe contra a luz.\n"
        f"2. Coloque o alimento e a água. Encha no máximo {rng.choice(('dois terços', '2/3'))} da panela, ou metade se for feijão, arroz ou outro alimento que cresce.\n"
        "3. Encaixe a borracha, feche a tampa até alinhar os cabos e ponha a válvula no pino.\n"
        "4. Leve ao fogo alto. Quando a válvula começar a chiar, baixe o fogo e conte o tempo.\n"
        "5. Desligue o fogo e deixe a pressão sair sozinha. " + rng.choice(("Se tiver pressa, passe a panela fechada debaixo da torneira de água fria, sem molhar a válvula.", "Não levante a válvula com garfo ou colher para apressar.")) + "\n"
        "6. Só abra quando a válvula parar de soltar vapor.",
        "Segurança\n" + "\n".join(f"- {tip}" for tip in rng.sample(tips, rng.randint(3, 5))),
        maybe(rng, 0.8, "Tempos de cozimento, contados depois que a válvula chia\n" + pools.columns([list(row) for row in rng.sample(times, rng.randint(4, 6))])),
        "Limpeza\nLave com esponja macia. Retire a borracha e seque à parte. " + rng.choice(("Não use lava-louças.", "A palha de aço risca o polimento externo.")),
        maybe(rng, 0.6, "Problemas comuns\nVapor pelas laterais: borracha suja, gasta ou fora do lugar.\nA válvula não gira: pouca água, fogo fraco ou pino entupido."),
        maybe(rng, 0.7, f"Garantia de {rng.choice((2, 3, 5))} anos contra defeito de fabricação. Peças de reposição e assistência: {pools.phone(rng, 'br')}."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("panela de pressao manual", "manual panela", f"panela {brand}"))))  # fmt: skip


def _gate_motor(rng: random.Random) -> Doc:
    brand, model = pools.brand(rng, "br"), f"{rng.choice(('DZ', 'KD', 'PR', 'GT'))} {rng.choice((300, 400, 500, 700))}"  # fmt: skip
    weight, volts = rng.choice((300, 400, 500, 800)), rng.choice(("127 V ou 220 V, por chave", "127 V", "220 V", "bivolt automático"))  # fmt: skip
    faults = (
        ("O motor ronca e não anda", "Portão travado ou capacitor com defeito. Destrave e empurre com a mão para conferir."),
        ("O portão não para no fim", "Ímã do fim de curso caído, invertido ou longe do sensor."),
        ("O controle não responde", "Pilha fraca ou controle apagado da memória. Grave de novo."),
        ("Abre quando deveria fechar", "Inverta os dois fios do motor na placa e os fios do fim de curso."),
        ("Fecha e volta a abrir", "Fotocélula suja ou desalinhada, ou força ajustada muito baixa."),
    )  # fmt: skip
    text = page(
        f"{brand} {model}\nMotor para portão deslizante\nMANUAL DE INSTALAÇÃO",
        rng.choice(("Este produto deve ser instalado por profissional habilitado.", "Leia o manual inteiro antes de começar. A instalação errada pode causar ferimentos graves.")),
        "1. Dados técnicos\n" + pools.columns([["Peso máximo do portão", f"{weight} kg"], ["Alimentação", volts], ["Velocidade", f"{rng.choice((9, 12, 16, 20))} m/min"], ["Ciclos por hora", str(rng.choice((25, 30, 40, 60)))], ["Frequência do controle", "433,92 MHz"]]),
        "2. Antes de instalar\nO portão precisa correr leve, sem pontos de atrito, e ter batente no começo e no fim do trilho. Se for preciso fazer força para mover o portão com a mão, conserte as roldanas primeiro.",
        f"3. Fixação do motor\nFaça uma base de concreto de {rng.choice(('30 x 20', '35 x 25', '40 x 25'))} cm, nivelada com o trilho. Chumbe os parafusos, espere a cura e prenda o motor sem apertar por completo.",
        "4. Cremalheira\nEncoste a cremalheira na engrenagem e parafuse no portão a cada 40 cm. Deixe uma folga de 2 mm entre os dentes em todo o percurso. O peso do portão nunca pode ficar apoiado no motor.",
        "5. Fim de curso\nPrenda os ímãs nas duas pontas da cremalheira. Mova o portão e confira se ele para uns 3 cm antes de cada batente.",
        "6. Ligação elétrica\nDesligue o disjuntor. Use fio de 2,5 mm² em circuito próprio, com aterramento. Ligue fase e neutro nos bornes indicados e a botoeira nos bornes BOT e GND.",
        "7. Gravar um controle\nAperte e solte a tecla GRAVA da placa: o led acende. Segure o botão do controle até o led piscar. Aperte GRAVA outra vez para sair. " + rng.choice(("A memória guarda até 60 controles.", "Para apagar todos, segure GRAVA por dez segundos.")),
        maybe(rng, 0.8, "8. Ajustes da placa\nPAUSA: tempo que o portão fica aberto antes de fechar sozinho.\nFORÇA: aumente aos poucos, só até vencer o peso do portão.\nRAMPA: distância em que o motor reduz a velocidade."),
        maybe(rng, 0.7, "Falta de energia\nGire a chave na tampa e puxe a alavanca para soltar a engrenagem. O portão passa a correr com a mão."),
        "Defeitos e soluções\n" + "\n".join(f"{name}: {cure}" for name, cure in rng.sample(faults, rng.randint(2, 4))),
        maybe(rng, 0.5, "A cada seis meses, limpe o trilho, reaperte a cremalheira e verifique a fotocélula. Não passe graxa nos dentes."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("manual motor portao", f"motor {model}", "portão eletrônico instalação"))))  # fmt: skip


def _hair_dye_leaflet(rng: random.Random) -> Doc:
    brand = pools.brand(rng, "br")
    shade = rng.choice(("4.0 Castanho Médio", "5.3 Castanho Claro Dourado", "6.6 Louro Escuro Vermelho", "7.1 Louro Médio Acinzentado", "1.0 Preto", "8.3 Louro Claro Dourado"))  # fmt: skip
    minutes, volume = rng.choice((30, 35, 40)), rng.choice((20, 30))
    text = page(
        f"{brand} Color\nColoração permanente em creme\n{shade}",
        rng.choice(("COMO APLICAR", "MODO DE USAR", "Passo a passo da coloração")),
        f"Na caixa: 1 bisnaga de creme colorante de 50 g, 1 frasco de água oxigenada de {volume} volumes, 1 par de luvas, 1 sachê de creme para depois da cor.",
        "48 HORAS ANTES: PROVA DE TOQUE\nMisture um pouco do creme com a água oxigenada e passe atrás da orelha, com um cotonete. Não lave por 48 horas. Se houver coceira, vermelhidão ou inchaço, enxágue e não use o produto. Repita a prova a cada coloração, mesmo que você já use esta marca.",
        "PREPARE\n1. Não lave os cabelos no dia. Penteie os fios secos.\n2. Proteja os ombros com uma toalha velha e passe creme na testa e nas orelhas.\n3. Vista as luvas. Em um pote que não seja de metal, misture a bisnaga e o frasco até ficar uniforme. Use na hora.",
        "APLIQUE\n"
        + rng.choice(
            (
                f"Primeira vez: comece a dois dedos da raiz e vá até as pontas. Espere 15 minutos, passe o restante na raiz e aguarde mais {minutes - 15} minutos.\nRetoque: aplique só na raiz crescida, espere {minutes - 10} minutos e penteie para as pontas nos últimos 10.",
                f"Divida o cabelo em quatro partes. Comece pela nuca e pelos fios brancos. Deixe agir por {minutes} minutos no total, sem passar de {minutes + 10}.",
            )
        ),
        "ENXÁGUE\nMolhe com água morna, massageie e lave até a água sair limpa. Aplique o creme do sachê, espere três minutos e enxágue.",
        "ATENÇÃO\nPode causar reação alérgica. Não use em sobrancelhas ou cílios: há risco de cegueira. Em contato com os olhos, lave com muita água. Não aplique se o couro cabeludo estiver irritado ou ferido. Mantenha fora do alcance de crianças.",
        maybe(rng, 0.5, "Quem fez tatuagem de hena preta tem mais chance de alergia."),
        maybe(rng, 0.6, "Resultado: a cor final depende da cor natural. Fios já tingidos ou descoloridos podem ficar mais escuros do que na embalagem."),
        maybe(rng, 0.5, "Alisou ou relaxou o cabelo? Aguarde 15 dias para colorir."),
        maybe(rng, 0.7, f"Jogue fora a sobra da mistura: o frasco fechado pode estourar.\nAtendimento: {pools.phone(rng, 'br')}"),
    )  # fmt: skip
    if rng.random() < 0.3:
        text = noise.ocr_noise(text, rng, 0.015)
    return Doc(text, pools.filename(rng, _PT, rng.choice(("bula tintura", "coloracao folheto", "tinta cabelo como usar"))))  # fmt: skip


# --- reading -------------------------------------------------------------------------------


def _folk_tale(rng: random.Random) -> Doc:
    town, collector = rng.choice(_TOWNS), pools.person(rng, "br")
    teller = rng.choice(("Dona Zefa", "Seu Tonico", "Tia Bilu", "Mestre Quirino", "Dona Miúda"))
    if rng.random() < 0.5:
        proud, small = rng.choice((("a onça", "o tatu"), ("a onça", "o sagui"), ("a onça", "o cágado")))  # fmt: skip
        title = f"{proud.capitalize()}, {small} e o caroço da lua"
        body = [
            f"Diz que no tempo em que os bichos falavam a lua deixou cair um caroço no meio do cerrado. Quem achou primeiro foi {small}, que não sabia o que era aquilo, mas gostou do brilho e enterrou bem fundo.",
            f"Na mesma noite apareceu {proud}, com fome e com má vontade. Perguntou que claridade era aquela saindo do chão. \"É a minha janta, que ainda está cozinhando\", respondeu {small}. \"Se a senhora quiser, pode esperar.\"",
            f"{proud.capitalize()} deitou e esperou. Esperou até o galo cantar, e o chão continuava claro. \"Falta sal\", disse {small}. \"Sal só tem do outro lado do rio.\" E lá se foi {proud}, resmungando, atravessar a água fria.",
            "Quando voltou, com a boca cheia de sal e o pelo pingando, o sol já tinha nascido e não havia clarão nenhum. \"A senhora demorou\", disse o pequeno, palitando os dentes. \"Comi sozinho.\"",
            f"Desde esse dia {proud} olha para a lua com raiva e bebe água de madrugada, para tirar o gosto de sal. E o caroço, se ninguém mexeu, ainda está enterrado.",
        ]  # fmt: skip
    else:
        name = rng.choice(("João Meia-Légua", "Pedro Sem-Pressa", "Zé do Embornal", "Chico Catavento"))  # fmt: skip
        title = f"{name} e a Morte de folga"
        body = [
            f"{name} era um homem tão devagar que, no dia em que a Morte foi buscá-lo, ele ainda não tinha acabado de almoçar. \"Sente um pouco, comadre\", pediu ele. \"Deixe eu terminar este prato.\"",
            f"A Morte nunca tinha recebido convite para sentar. Achou a cadeira boa, o café cheiroso e a sombra melhor ainda. {name} servia mais um gole, contava mais um caso, e a tarde foi passando.",
            "Naquele dia não morreu ninguém no sertão. Nem velho, nem galinha. A cozinheira do coronel torceu o pescoço do frango três vezes, e o frango saiu andando, ofendido.",
            f"De noite, a Morte deu um pulo: \"Valha-me, perdi o dia!\" Abriu a caderneta e viu que a página de {name} tinha vencido à meia-noite. \"E agora?\" \"Agora\", disse ele, \"a comadre volta quando tiver outra vaga.\"",
            f"Contam que ela volta todo ano, na mesma data, e que ele põe sempre a mesa. Quem passa por {town} e vê duas xícaras na varanda não deve perguntar de quem é a segunda.",
        ]  # fmt: skip
    notes = (
        f"Ouvida de {teller}, em {town}, numa noite sem luz elétrica. A pessoa que contava parava antes do final para ver quem ainda estava acordado.",
        f"Há quem conte esta história com outro final. {teller} dizia que o final triste era para criança que não queria dormir.",
        f"Em {town} a história é contada na colheita do milho. Mudei apenas a ordem de duas passagens.",
    )  # fmt: skip
    text = page(
        f"{collector}\n{rng.choice(('Histórias de beira de fogão', 'O que se conta na varanda', 'Contos do fim da estrada'))}",
        f"{rng.randint(2, 19)}\n{title}",
        *body,
        f"Nota\n{rng.choice(notes)}",
        maybe(rng, 0.5, "O leitor vai encontrar outra versão deste caso no fim do volume, com bichos no lugar de gente." if "Morte" in title else "Os contadores da região trocam o bicho esperto conforme a plateia. O bobo, esse, é sempre o mais forte."),
        str(rng.randint(20, 180)),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("contos populares", "livro de contos", title[:18]))))  # fmt: skip


def _magazine_interview(rng: random.Random) -> Doc:
    who = pools.person(rng, "br")
    first = who.split()[0]
    town, age, years = rng.choice(_TOWNS), rng.randint(41, 78), rng.randint(15, 38)
    trade, intro, talk = rng.choice(
        (
            (
                "luthier",
                "faz violas e rabecas com madeira de demolição",
                (
                    ("Como a madeira de uma casa velha vira instrumento?", "Primeiro ela descansa. Uma viga de peroba levou oitenta anos para secar no telhado de alguém, e eu não vou estragar isso com pressa. Corto, deixo na oficina e escuto. Bato com o nó do dedo. Se responde, serve."),
                    ("O senhor ou a senhora recusa encomenda?", "Recuso quando a pessoa quer para pendurar na parede. Instrumento parado racha. Prefiro vender mais barato a quem toca na feira."),
                    ("O que mudou desde o começo?", "Antes eu ia atrás do músico. Hoje ele me acha pelo celular, manda um áudio e pede o som que ouviu num vídeo. O ouvido das pessoas melhorou. A paciência, não."),
                    ("Quem vai continuar a oficina?", "Tenho duas aprendizes, uma de dezenove e outra de cinquenta e quatro anos. A mais velha é a mais teimosa, então aposto nela."),
                    ("Qual foi o erro mais caro?", "Colei um tampo em dia de chuva. Seis meses de trabalho abriram de noite, com um estalo. Acordei a casa inteira. Desde então, tenho um medidor de umidade em cada canto."),
                ),
            ),
            (
                "meteorologista",
                "passou a carreira explicando a chuva a agricultores",
                (
                    ("Por que as pessoas desconfiam da previsão?", "Porque lembram do dia em que ela falhou. Ninguém liga para agradecer o guarda-chuva que levou na bolsa. A previsão de três dias de hoje acerta mais do que a de um dia acertava quando comecei."),
                    ("O que quer dizer 40% de chance de chuva?", "Que, em dez dias parecidos com aquele, choveu em quatro. Não é que vai chover em 40% da cidade. Já expliquei isso até em festa de casamento."),
                    ("O conhecimento popular ajuda?", "Ajuda a prestar atenção. Formiga mudando de lugar não prevê a estação, mas quem repara em formiga repara também no vento e na nuvem. Os melhores observadores que conheci nunca tinham visto um barômetro."),
                    ("E o clima, já mudou na região?", "A chuva do ano é quase a mesma, só que vem em menos dias. Para quem planta, isso é outro clima. O solo não bebe tudo de uma vez."),
                    ("Do que sente falta?", "De olhar o céu sem dar satisfação a ninguém."),
                ),
            ),
            (
                "intérprete de Libras",
                "trabalha em hospitais, tribunais e shows",
                (
                    ("O que é mais difícil: um julgamento ou um show?", "O hospital. No show eu ensaio. No tribunal há um rito. No hospital alguém recebe uma notícia pelas minhas mãos, e eu não posso escolher uma palavra mais macia do que a do médico."),
                    ("Como se traduz uma piada?", "Às vezes não se traduz, se troca. Se a graça está no som, eu procuro outra que esteja no gesto. O tempo é que tem de ser o mesmo: a pessoa surda precisa rir junto com a plateia."),
                    ("Por que o rosto se mexe tanto?", "Porque o rosto é gramática. A sobrancelha faz a pergunta. Se eu ficar com cara de estátua, falo com sotaque de robô."),
                    ("O que o público ouvinte ainda não entendeu?", "Que não somos ajudantes. Somos o caminho por onde a conversa passa, nos dois sentidos."),
                    ("Quando percebeu que seria essa a profissão?", "Aos nove anos, na padaria, pedindo pão para a minha tia. Ela me corrigiu o sinal na frente de todo mundo."),
                ),
            ),
        )
    )  # fmt: skip
    day = pools.date(rng)
    picked = sorted(rng.sample(talk, rng.randint(3, 5)), key=talk.index)
    magazine = pools.brand(rng, "br")
    label = rng.choice(("Revista", "P.", magazine))
    answer = first if label != "P." else "R."
    text = page(
        f"{magazine}    edição {rng.randint(12, 320)}    {_month_name(day)}",
        rng.choice(("ENTREVISTA", "PÁGINAS VERDES-CLARAS", "CONVERSA")) + f"\n{who}",
        f"\"{rng.choice([reply.split('. ')[0] for _, reply in picked])}\"",
        f"Aos {age} anos, {who} {intro}. Há {years} anos na profissão de {trade}, recebeu a revista em casa, em {town}, numa conversa de quase três horas, interrompida duas vezes pelo cachorro.",
        maybe(rng, 0.5, "Fala baixo, pensa antes de responder e desconfia de elogio. A seguir, os principais trechos."),
        *(f"{label}: {question.replace('O senhor ou a senhora recusa', 'Já recusou')}\n{answer}: {reply}" for question, reply in picked),
        maybe(rng, 0.5, "A entrevista foi editada para ficar mais curta e mais clara."),
        f"Por {pools.person(rng, 'br')}" + maybe(rng, 0.6, f"\nFotos de {pools.person(rng, 'br')}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("entrevista", f"entrevista {first}", "revista entrevista"))))  # fmt: skip


def _river_report(rng: random.Random) -> Doc:
    year, town = rng.randint(2019, 2025), rng.choice(_TOWNS)
    river = rng.choice(("Rio das Garças Velhas", "Rio Tabatinga-Una", "Ribeirão do Cipó", "Rio Capivari-Guaçu do Sul"))  # fmt: skip
    points = ("Nascente", "Ponte da estrada velha", "Abaixo da área urbana", "Foz")
    index = [rng.randint(70, 86), rng.randint(56, 71), rng.randint(27, 45), 0]
    index[3] = index[2] + rng.randint(7, 12)
    oxygen = [rng.uniform(7.2, 8.4), rng.uniform(6.0, 7.1), rng.uniform(2.1, 4.4), rng.uniform(4.6, 5.8)]  # fmt: skip
    grades = ["Boa" if value > 51 else "Regular" if value > 36 else "Ruim" for value in index]
    rows = [["Ponto", "Índice médio", "Oxigênio (mg/L)", "Classificação"]]
    rows += [[p, str(i), _dec(o), g] for p, i, o, g in zip(points, index, oxygen, grades, strict=True)]  # fmt: skip
    length, trips = rng.randint(38, 190), rng.choice((4, 6, 12))
    parts = [
        f"2. Como a água foi avaliada\nA equipe fez {trips} campanhas de coleta em {year}, sempre pela manhã e em quatro pontos fixos. O índice reúne nove medidas, entre elas oxigênio dissolvido, coliformes, turbidez, fósforo e temperatura, em uma nota de 0 a 100. Acima de 51 a água é considerada boa; abaixo de 36, ruim.",
        f"4. O que explica a queda\nEntre o segundo e o terceiro ponto o rio recebe o esgoto de parte dos bairros mais novos de {town}. O oxigênio cai porque as bactérias que consomem essa matéria também respiram. Trinta quilômetros abaixo, depois de duas corredeiras, o rio recupera uma parte do que perdeu.",
        "5. Seca e cheia\nA pior nota apareceu em agosto, quando havia menos água para diluir a carga. Em janeiro o problema foi outro: a enxurrada trouxe terra das estradas sem calçamento, e a turbidez multiplicou por seis em dois dias.",
        "6. Peixes e margens\nForam registradas 23 espécies perto da nascente e 9 depois da cidade. A mata ciliar cobre 61% das margens no trecho alto e menos de um quinto no trecho urbano. Onde há árvores, a temperatura da água fica até três graus mais baixa.",
        "7. Limites deste estudo\nQuatro pontos não descrevem um rio inteiro. Não medimos agrotóxicos, por falta de laboratório próximo, e uma das campanhas foi perdida por causa da cheia. As comparações com anos anteriores devem ser lidas com cuidado.",
    ]  # fmt: skip
    kept = sorted(rng.sample(parts[1:], rng.randint(2, 4)), key=parts.index)
    kept = [f"{number}.{part.partition('.')[2]}" for number, part in enumerate(kept, 4)]
    text = page(
        f"{rng.choice(('Comitê da Bacia Hidrográfica do', 'Instituto de Águas e Florestas do', 'Observatório do'))} {river}",
        f"{rng.choice(('A SAÚDE DO', 'QUALIDADE DA ÁGUA DO', 'RETRATO DO'))} {river.upper()}\nRelatório {year}",
        "Resumo\n" + rng.choice(
            (
                f"O {river} nasce limpo e chega à foz cansado. Em {length} km, a nota da água vai de {index[0]} a {index[2]} e sobe para {index[3]} no trecho final. Este relatório mostra onde a perda acontece e o que pode ser feito.",
                f"Dos quatro pontos acompanhados em {year}, o trecho logo abaixo da área urbana teve o pior resultado, com índice {index[2]}. A nascente segue em boas condições, com {index[0]}.",
            )
        ),
        f"1. O rio\nSão {length} km entre a serra e a planície, em uma bacia ocupada por pasto, café e três núcleos urbanos. O maior deles, {town}, capta no rio a água que distribui à população.",
        parts[0],
        "3. Resultados\n" + pools.columns(rows, align="lrrl"),
        *kept,
        "Recomendações\n" + rng.choice(("Ligar os bairros novos à rede coletora, recompor a mata nas duas margens do trecho urbano e manter as coletas nos mesmos pontos por pelo menos dez anos.", "O maior ganho vem do esgoto. Tratar o que hoje é lançado entre os pontos 2 e 3 devolveria ao rio boa parte do oxigênio que falta.")),
        maybe(rng, 0.6, f"Equipe: {', '.join(_people(rng, 3))}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("relatorio rio", f"qualidade da agua {year}", "relatório bacia"))))  # fmt: skip


# --- triage --------------------------------------------------------------------------------


def _rental_inspection(rng: random.Random) -> Doc:
    day, place = _weekday(pools.date(rng)), pools.address(rng, "br")
    states = {
        "Paredes": ("pintura nova, cor branco gelo", "pintura em bom estado, com três furos de prego", "mancha de umidade perto do rodapé"),
        "Piso": ("porcelanato sem trincas", "rejunte escurecido perto da porta", "cerâmica com uma peça trincada"),
        "Janela": ("abre e fecha bem, vidros inteiros", "trilho duro, falta o puxador", "persiana com duas lâminas tortas"),
        "Porta": ("fechadura funcionando, duas chaves", "arranhada na parte de baixo", "sem defeitos"),
        "Elétrica": ("tomadas e interruptores funcionando", "um interruptor solto", "sem lâmpada no ponto do teto"),
    }  # fmt: skip
    rooms = ["Sala", "Cozinha", "Quarto 1", "Quarto 2", "Banheiro", "Área de serviço", "Varanda"]
    kept = sorted(rng.sample(rooms, rng.randint(3, 5)), key=rooms.index)
    blocks = []
    for room in kept:
        parts = sorted(rng.sample(list(states), rng.randint(3, 4)), key=list(states).index)
        blocks.append(f"{room.upper()}\n" + "\n".join(f"{part}: {rng.choice(states[part])}" for part in parts))  # fmt: skip
    kind = rng.choice(("entrada", "saída"))
    text = page(
        f"{pools.brand(rng, 'br')} Vistorias",
        f"LAUDO DE VISTORIA DE {kind.upper()}",
        pools.columns([["Imóvel", f"{place.street}, {place.district}, {place.city}/{place.state}"], ["Data da vistoria", f"{_day(day)}, {_clock(rng, 8, 17)}"], ["Vistoriador(a)", pools.person(rng, "br")], ["Locatário(a)", pools.person(rng, "br")], ["Fotos anexas", str(rng.randint(24, 140))]]),
        pools.columns([["Medidor de energia", f"{_thousands(rng.randint(1_000, 60_000))} kWh"], ["Medidor de água", f"{rng.randint(100, 3000)} m³"]]),
        *blocks,
        "Chaves entregues: " + rng.choice(("2 da porta, 1 do portão, 1 controle da garagem", "3 da porta e 1 da caixa de correio", "2 da porta")),
        rng.choice(
            (
                "O locatário tem 10 dias, a contar do recebimento das chaves, para apontar por escrito qualquer defeito não descrito aqui.",
                "O imóvel deve ser devolvido no estado registrado neste laudo, salvo o desgaste do uso normal.",
            )
        ),
        maybe(rng, 0.6, "Não foram verificadas as partes internas das paredes nem a rede de gás."),
        maybe(rng, 0.6, "Vistoriador(a): ________________    Locatário(a): ________________"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("vistoria", f"laudo vistoria {kind}", "vistoria apartamento"))))  # fmt: skip


def _credit_score(rng: random.Random) -> Doc:
    day, score = pools.date(rng), rng.randint(310, 980)
    band = "Muito bom" if score > 700 else "Bom" if score > 500 else "Regular"
    reasons = (
        ("Contas em dia no cadastro positivo", "ajuda"),
        ("Tempo de relacionamento com bancos", "ajuda"),
        ("Muitos pedidos de crédito nos últimos 90 dias", "atrapalha"),
        ("Pouco histórico de crédito", "atrapalha"),
        ("Dados cadastrais atualizados", "ajuda"),
        ("Uso alto do limite do cartão", "atrapalha"),
    )
    seen = [[_day(day - _days(n)), f"{pools.brand(rng, 'br')} {rng.choice(('Financeira', 'Banco', 'Lojas', 'Telecom'))}"] for n in sorted(rng.sample(range(2, 170), rng.randint(1, 4)))]  # fmt: skip
    text = page(
        f"{pools.brand(rng, 'br')} Birô de Crédito\n{rng.choice(('Relatório do CPF', 'Minha pontuação', 'Consulta completa do CPF'))}",
        pools.columns([["Nome", pools.person(rng, "br")], ["CPF", pools.cpf(rng)], ["Situação do CPF", "Regular"], ["Consulta feita em", f"{_day(day)} {_clock(rng, 0, 23)}"]]),
        f"Sua pontuação: {score} de 1000\nFaixa: {band}",
        maybe(rng, 0.6, f"Há seis meses: {max(100, min(990, score + rng.randint(-90, 60)))}"),
        "Dívidas e pendências\nNenhuma dívida negativada, protesto ou cheque sem fundo encontrado neste CPF.",
        "O que pesa na sua pontuação\n" + pools.columns([[name, effect] for name, effect in rng.sample(reasons, rng.randint(3, 5))]),
        "Quem consultou seu CPF\n" + pools.columns(seen),
        maybe(rng, 0.6, f"Cadastro positivo: aberto. Empresas que enviam dados: {rng.randint(2, 9)}."),
        rng.choice(
            (
                "A pontuação indica a chance de pagar as contas em dia nos próximos 12 meses. Cada empresa decide sozinha se concede crédito.",
                "Pontuação alta não garante a aprovação. Desconfie de quem promete aumentar sua nota em troca de dinheiro.",
            )
        ),
        maybe(rng, 0.4, "Encontrou um dado errado? Peça a correção pelo aplicativo. A resposta sai em até dez dias."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("score", "consulta cpf", "relatorio cpf"))))  # fmt: skip


def _claim_opened(rng: random.Random) -> Doc:
    seen = pools.date(rng)
    told = _weekday(seen + _days(rng.randint(0, 6)))
    kind, story, papers = rng.choice(
        (
            ("Automóvel, colisão", "Batida na traseira em semáforo, sem feridos", ("boletim de ocorrência", "fotos do veículo", "habilitação de quem dirigia", "documento do carro")),
            ("Residência, dano elétrico", "Queima de geladeira e televisor após queda de energia", ("laudo do técnico", "nota fiscal dos aparelhos", "fotos dos aparelhos")),
            ("Residência, vendaval", "Telhado parcialmente arrancado e infiltração em um quarto", ("fotos do local", "três orçamentos do conserto", "boletim meteorológico ou notícia do temporal")),
            ("Celular, roubo", "Aparelho levado na saída do trabalho", ("boletim de ocorrência com o IMEI", "nota fiscal do aparelho", "comprovante de bloqueio da linha")),
            ("Viagem, mala extraviada", "Bagagem não entregue na chegada", ("relatório da companhia aérea", "cartão de embarque", "lista do conteúdo da mala")),
        )
    )  # fmt: skip
    name = pools.person(rng, "br")
    text = page(
        f"{pools.brand(rng, 'br')} Seguros",
        rng.choice(("Recebemos o seu aviso de sinistro", "AVISO DE SINISTRO REGISTRADO", "Abertura de sinistro")),
        f"Olá, {name.split()[0]}.",
        rng.choice(("Sentimos muito pelo ocorrido. Seu aviso foi registrado e já está com a equipe de análise.", "O seu pedido foi aberto. Veja abaixo os dados e o que ainda falta enviar.")),
        pools.columns([["Número do sinistro", f"{told.year}.{pools.digits(rng, 7)}"], ["Apólice", pools.digits(rng, 10)], ["Tipo", kind], ["Data do ocorrido", _day(seen)], ["Data do aviso", _day(told)], ["Segurado(a)", name]]),
        f"Relato: {story}.",
        "Documentos que precisamos receber\n" + "\n".join(f"- {paper}" for paper in rng.sample(papers, rng.randint(2, len(papers)))) + "\n- dados bancários do segurado",
        rng.choice(
            (
                "O prazo para a resposta é de até 30 dias e começa quando recebermos o último documento. Se pedirmos algo novo, a contagem para e depois continua.",
                "Depois que todos os documentos chegarem, temos até 30 dias para concluir a análise.",
            )
        ),
        "Este aviso não significa que a indenização foi aprovada." if rng.random() < 0.7 else "A cobertura e a franquia serão confirmadas no fim da análise.",
        maybe(rng, 0.5, f"Perito(a) responsável: {pools.person(rng, 'br')}\nVisita prevista: {_day(_weekday(told + _days(rng.randint(3, 12))))}"),
        maybe(rng, 0.6, "Não conserte nem descarte nada antes da perícia, a não ser para evitar um dano maior."),
        f"Acompanhe pelo aplicativo ou ligue {pools.phone(rng, 'br')}.",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("aviso de sinistro", "sinistro", "seguro protocolo"))))  # fmt: skip


def _salon_prices(rng: random.Random) -> Doc:
    groups = {
        "Cabelo": (("Corte feminino", 9000), ("Corte masculino", 5000), ("Escova", 6000), ("Hidratação", 8000), ("Coloração de raiz", 14_000), ("Luzes", 32_000), ("Penteado para festa", 18_000), ("Progressiva", 28_000)),
        "Unhas": (("Mão", 3500), ("Pé", 4000), ("Pé e mão", 7000), ("Esmaltação em gel", 9000), ("Alongamento em fibra", 17_000)),
        "Sobrancelhas e cílios": (("Design", 4500), ("Design com hena", 6000), ("Extensão de cílios", 16_000)),
        "Depilação": (("Buço", 2000), ("Meia perna", 4000), ("Perna inteira", 7000), ("Axila", 2500)),
    }  # fmt: skip
    factor = rng.choice((0.7, 0.8, 1.0, 1.2, 1.5))
    blocks = []
    for group in sorted(rng.sample(list(groups), rng.randint(2, 4)), key=list(groups).index):
        rows = [[name, ("a partir de " if cents > 15_000 else "") + _brl(round(cents * factor / 500) * 500)] for name, cents in groups[group] if rng.random() < 0.85]  # fmt: skip
        blocks.append(f"{group}\n" + pools.columns(rows, align="lr") if rows else "")
    place = pools.address(rng, "br")
    text = page(
        f"{pools.brand(rng, 'br')} {rng.choice(('Studio de Beleza', 'Cabelo e Estética', 'Salão'))}",
        rng.choice(("TABELA DE PREÇOS", "Nossos serviços e valores", "Menu de serviços")) + maybe(rng, 0.5, f" - {_month_name(pools.date(rng))}"),
        *blocks,
        maybe(rng, 0.6, f"PACOTE {rng.choice(('NOIVA', 'DIA DE FOLGA', 'AMIGAS'))}\nEscova, pé e mão e design por {_brl(round(17_000 * factor / 500) * 500)}"),
        rng.choice(("Cabelos longos ou volumosos podem ter acréscimo. Avaliação sem compromisso.", "Valores sujeitos a mudança conforme o comprimento do cabelo.")),
        f"Atendemos de terça a sábado, das {rng.choice((8, 9, 10))}h às {rng.choice((18, 19, 20))}h, com hora marcada.",
        maybe(rng, 0.6, "Aceitamos Pix, dinheiro e cartão. Faltou sem avisar? Na próxima vez pedimos um sinal de 30%."),
        f"{place.street}, {place.district} - {place.city}\nWhatsApp {pools.phone(rng, 'br')}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("tabela de preços", "precos salao", "valores salão"))))  # fmt: skip


def _stock_count(rng: random.Random) -> Doc:
    day = pools.date(rng)
    goods = rng.choice(
        (
            (("Arroz 5 kg", "pct"), ("Feijão preto 1 kg", "pct"), ("Óleo de soja 900 ml", "un"), ("Café 500 g", "pct"), ("Açúcar 1 kg", "pct"), ("Macarrão espaguete", "pct"), ("Molho de tomate", "un"), ("Sabão em pó 800 g", "cx"), ("Papel higiênico 12 rolos", "fd")),
            (("Parafuso 4x40", "cx"), ("Bucha 8 mm", "cx"), ("Fita isolante", "un"), ("Lixa 120", "fl"), ("Tinta acrílica 18 L", "lt"), ("Rolo de lã", "un"), ("Cabo 2,5 mm²", "rl"), ("Tomada 10 A", "un"), ("Joelho 25 mm", "un")),
            (("Camiseta básica P", "un"), ("Camiseta básica M", "un"), ("Camiseta básica G", "un"), ("Calça jeans 38", "un"), ("Calça jeans 42", "un"), ("Meia cano curto", "par"), ("Boné", "un"), ("Cinto", "un")),
        )
    )  # fmt: skip
    rows = [
        [rng.choice(("Contagem de estoque", "Inventário", "Inventário geral")), "Data", _day(day)],
        ["Loja", pools.brand(rng, "br"), "Contado por", pools.person(rng, "br")],
        ["Código", "Produto", "Unidade", "Local", "Saldo no sistema", "Contagem 1", "Contagem 2", "Diferença", "Observação"],
    ]  # fmt: skip
    missing = 0
    for name, unit in rng.sample(goods, rng.randint(6, len(goods))):
        system = rng.randint(4, 240)
        gap = rng.choice((0, 0, 0, -1, -2, 1, -5))
        missing += gap != 0
        note = rng.choice(("", "embalagem rasgada", "etiqueta trocada", "achado no depósito", "conferir a nota de entrada")) if gap else ""  # fmt: skip
        rows.append([pools.digits(rng, 5), name, unit, f"{rng.choice('ABC')}{rng.randint(1, 9)}", str(system), str(system + gap), str(system + gap), str(gap), note])  # fmt: skip
    rows += [["Itens com diferença", str(missing)], ["Conferido por", pools.person(rng, "br")]]
    if rng.random() < 0.5:
        rows.append(["Recontar os itens com diferença antes de ajustar o sistema."])
    return Doc(_sheet(rows), pools.filename(rng, _PT, rng.choice(("contagem estoque", "inventario", "estoque")), "xlsx"))  # fmt: skip


def _academic_calendar(rng: random.Random) -> Doc:
    year, half = rng.randint(2020, 2026), rng.choice((1, 2))
    start = _weekday(dt.date(year, 2 if half == 1 else 8, rng.randint(1, 14)))
    events = [
        (-24, 9, "Rematrícula pelo portal do aluno"),
        (-12, 3, "Ajuste de disciplinas"),
        (0, 0, "Início das aulas"),
        (4, 3, "Recepção dos calouros"),
        (28, 0, "Último dia para trancar disciplina"),
        (52, 6, "Primeira avaliação bimestral"),
        (66, 0, "Entrega das notas do primeiro bimestre"),
        (80, 4, "Semana de iniciação científica. Não haverá aula nos dias do evento"),
        (112, 6, "Segunda avaliação bimestral"),
        (124, 4, "Exame final"),
        (131, 0, "Fim do período letivo"),
        (136, 0, "Prazo para lançar notas e faltas"),
    ]
    dropped = rng.sample((3, 4, 6, 7, 11), rng.randint(1, 3))
    rows, seen = [], ""
    for index, (offset, span, what) in enumerate(events):
        if index in dropped:
            continue
        first = _weekday(start + _days(offset))
        month = _MONTHS[first.month - 1].upper()
        if month != seen:
            rows.append([month, ""])
            seen = month
        last = _weekday(first + _days(span))
        rows.append([f"{first:%d/%m}" + (f" a {last:%d/%m}" if span else ""), what])
    school = f"{rng.choice(('Centro Universitário', 'Faculdade', 'Universidade'))} {pools.brand(rng, 'br')}"  # fmt: skip
    text = page(
        f"{school}\nPró-Reitoria de Graduação",
        f"CALENDÁRIO ACADÊMICO {year}.{half}",
        maybe(rng, 0.5, "Cursos presenciais de graduação, turnos da manhã e da noite"),
        pools.columns(rows),
        "Feriados e recessos: " + ("Carnaval, Sexta-feira Santa, Tiradentes, Dia do Trabalho e Corpus Christi." if half == 1 else "Independência, Nossa Senhora Aparecida, Finados e Proclamação da República."),
        pools.columns([["Dias letivos no semestre", str(rng.randint(100, 104))], ["Sábados letivos", str(rng.randint(2, 6))]]),
        maybe(rng, 0.6, f"Aprovado pelo Conselho de Ensino em {_day(_weekday(start - _days(rng.randint(60, 120))))}."),
        rng.choice(("As datas podem mudar. Consulte sempre a versão publicada no portal.", "Dúvidas: secretaria acadêmica, das 9h às 21h.")),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("calendario academico", f"calendário {year}-{half}", "calendario faculdade"))))  # fmt: skip


def _hearing_exam(rng: random.Random) -> Doc:
    day = _weekday(pools.date(rng))
    tones = (250, 500, 1000, 2000, 3000, 4000, 6000, 8000)
    worse = rng.random() < 0.6
    female = rng.random() < 0.5
    doctor = f"{'Dra.' if female else 'Dr.'} {pools.person(rng, 'br', female)}"
    right = [rng.randrange(5, 25, 5) for _ in tones]
    left = [level + (rng.randrange(15, 45, 5) if worse and tone >= 3000 else 0) for level, tone in zip(right, tones, strict=True)]  # fmt: skip
    rows = [["Frequência (Hz)", *map(str, tones)], ["Orelha direita (dB)", *map(str, right)], ["Orelha esquerda (dB)", *map(str, left)]]  # fmt: skip
    speech = [f"{round(sum(ear[1:4]) / 15) * 5 + 5} dB" for ear in (right, left)]
    place = pools.address(rng, "br")
    text = page(
        f"{pools.brand(rng, 'br')} {rng.choice(('Clínica de Otorrinolaringologia', 'Fonoaudiologia', 'Centro Auditivo'))}\n{place.city} - {place.state}",
        rng.choice(("AUDIOMETRIA TONAL E VOCAL", "EXAME DE AUDIOMETRIA", "Avaliação audiológica")),
        pools.columns([["Paciente", pools.person(rng, "br")], ["Idade", f"{rng.randint(19, 79)} anos"], ["Data", _day(day)], ["Pedido por", doctor], ["Repouso auditivo", rng.choice(("14 horas", "mais de 14 horas"))]]),
        maybe(rng, 0.6, "Queixa: " + rng.choice(("zumbido à esquerda há alguns meses", "dificuldade de entender conversa em lugar cheio", "exame periódico do trabalho", "ouvido tampado depois de um resfriado")) + "."),
        "Meatoscopia: " + rng.choice(("sem alteração nas duas orelhas.", "pequena quantidade de cera à direita, sem impedir o exame.")),
        "Via aérea\n" + pools.columns(rows, align="l" + "r" * len(tones)),
        pools.columns([["", "Direita", "Esquerda"], ["Limiar de fala", *speech], ["Reconhecimento de monossílabos", f"{rng.randrange(92, 101, 4)}%", f"{rng.randrange(80 if worse else 92, 101, 4)}%"]], align="lrr"),
        "Conclusão\n" + ("Orelha direita: audição dentro dos padrões de normalidade.\nOrelha esquerda: perda auditiva neurossensorial nas frequências agudas." if worse else "Audição dentro dos padrões de normalidade nas duas orelhas."),
        maybe(rng, 0.5, "Curva timpanométrica tipo A nas duas orelhas. Reflexos presentes."),
        maybe(rng, 0.5, f"Audiômetro {_code(rng, 6)}, calibrado em {_day(day - _days(rng.randint(20, 330)))}"),
        f"{pools.person(rng, 'br')}\nFonoaudiólogo(a), CRFa {rng.randint(1, 9)}-{pools.digits(rng, 5)}",
        maybe(rng, 0.5, "Leve este resultado ao médico que pediu o exame."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("audiometria", "exame audiometria", "exame ouvido"))))  # fmt: skip


def _astrological_chart(rng: random.Random) -> Doc:
    signs = ("Áries", "Touro", "Gêmeos", "Câncer", "Leão", "Virgem", "Libra", "Escorpião", "Sagitário", "Capricórnio", "Aquário", "Peixes")  # fmt: skip
    starts = ((3, 21), (4, 20), (5, 21), (6, 21), (7, 23), (8, 23), (9, 23), (10, 23), (11, 22), (12, 22), (1, 20), (2, 19))  # fmt: skip
    born = pools.date(rng) - _days(rng.randint(7_000, 19_000))
    today = (born.month, born.day)
    sun = max((start for start in enumerate(starts) if start[1] <= today), key=lambda s: s[1], default=(9, (12, 22)))[0]  # fmt: skip
    ascendant, name = rng.randrange(12), pools.person(rng, "br").split()[0]
    moon, venus = rng.randrange(12), (sun + rng.choice((-1, 0, 1))) % 12
    spots = [("Sol", sun), ("Lua", moon), ("Mercúrio", (sun + rng.choice((-1, 0, 0, 1))) % 12), ("Vênus", venus), ("Marte", rng.randrange(12)), ("Júpiter", rng.randrange(12)), ("Saturno", rng.randrange(12))]  # fmt: skip
    rows = [["Planeta", "Signo", "Grau", "Casa"]]
    begun = dt.date(born.year - (today < (1, 20)), *starts[sun])
    rows += [[planet, signs[sign], f"{min(29, (born - begun).days) if planet == 'Sol' else rng.randrange(30)}°{rng.randrange(60):02d}'", f"{(sign - ascendant) % 12 + 1}ª"] for planet, sign in spots]  # fmt: skip
    readings = {
        "sol": f"Sol em {signs[sun]}\nO Sol fala do que faz você se sentir por inteiro. Aqui ele pede que você assuma as próprias escolhas e pare de se desculpar por elas.",
        "lua": f"Lua em {signs[moon]}\nA Lua mostra o que acalma. Você precisa de um canto só seu e percebe o clima de uma sala antes de alguém falar.",
        "venus": f"Vênus em {signs[venus]}\nNo amor, você repara nos detalhes. Gosta de quem cumpre o que diz e se afasta em silêncio quando se cansa.",
        "asc": f"Ascendente em {signs[ascendant]}\nÉ a primeira impressão que você causa. Muita gente só descobre o resto do mapa depois de algum tempo de convivência.",
    }  # fmt: skip
    kept = [readings[key] for key in sorted(rng.sample(list(readings), rng.randint(2, 4)))]
    place = pools.address(rng, "br")
    text = page(
        f"{pools.brand(rng, 'br')} Astrologia",
        f"{rng.choice(('Mapa astral de', 'Seu mapa natal,', 'O céu de'))} {name}",
        pools.columns([["Nascimento", f"{_day(born)}, às {_clock(rng, 0, 23)}"], ["Local", f"{place.city} - {place.state}"], ["Ascendente", signs[ascendant]], ["Sistema de casas", "signos inteiros"]]),
        pools.columns(rows, align="llrr"),
        *kept,
        maybe(rng, 0.6, "Aspectos em destaque\n" + "\n".join(rng.sample(("Lua em trígono com Vênus", "Sol em quadratura com Saturno", "Marte em oposição a Júpiter", "Mercúrio em sextil com Marte"), 2))),
        maybe(rng, 0.5, "Se não souber a hora exata, confira na certidão. Dez minutos podem mudar o ascendente."),
        maybe(rng, 0.4, "Quer ir mais fundo? Marque uma leitura ao vivo de uma hora."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("mapa astral", f"mapa {name}", "mapa natal"))))  # fmt: skip


def _football_pool(rng: random.Random) -> Doc:
    teams = ["Atlético do Porto", "União da Serra", "Operário Mineral", "Náutica FC", "Ferroviários", "Real Cerrado", "Estrela do Vale", "Independente da Praia", "Guarani do Morro", "Comercial da Várzea"]  # fmt: skip
    rng.shuffle(teams)
    games = [(teams[index], teams[index + 1]) for index in range(0, rng.choice((6, 8, 10)), 2)]
    players = [name.split()[0] for name in _people(rng, rng.randint(4, 7))]
    players = list(dict.fromkeys(players))
    first = pools.date(rng)
    rows = [["Jogo", *players]]
    for home, away in games:
        rows.append([f"{home} x {away}", *(f"{rng.randint(0, 3)}x{rng.randint(0, 2)}" for _ in players)])  # fmt: skip
    points = sorted(((rng.randint(8, 74), name) for name in players), reverse=True)
    office = rng.choice(
        ("da firma", "da família", "do churrasco", "da turma do futsal", "do prédio")
    )
    round_ = rng.randint(3, 30)
    text = page(
        f"BOLÃO {office.upper()}\nRodada {round_} - {_day(first)}",
        "Palpites\n" + pools.columns(rows, align="l" + "r" * len(players)),
        f"Classificação até a rodada {round_ - 1}\n" + pools.columns([[f"{place}º", name, f"{score} pts"] for place, (score, name) in enumerate(points, 1)], align="rlr"),
        "Regras\n" + rng.choice(("Placar exato: 5 pontos. Só o vencedor ou o empate: 2 pontos. Errou tudo: zero.", "Acertou em cheio: 10 pontos. Acertou quem ganhou e o saldo: 6. Só quem ganhou: 3.")),
        rng.choice(("Palpite só até uma hora antes do primeiro jogo. Depois disso, nem com choro.", "Quem não mandar palpite fica com 0x0 em todos os jogos.")),
        maybe(rng, 0.6, f"Prêmio: {rng.choice(('quem ficar em último paga o churrasco', 'uma camisa oficial', 'o troféu de plástico e o direito de reclamar do juiz'))}."),
        maybe(rng, 0.4, f"Dúvidas com {pools.person(rng, 'br').split()[0]}, que não aceita suborno."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("bolao", f"bolão rodada {round_}", "palpites")), rng.choice(("pdf", "docx"))))  # fmt: skip


TEMPLATES = [
    Template(id="pt/receipts/notary-fees", lang="pt", category="receipts", imitates="Recibo de emolumentos de um tabelionato, com selo e repasses", hard=False, held_out=True, render=_notary_fees),
    Template(id="pt/receipts/repair-order-paid", lang="pt", category="receipts", imitates="Ordem de serviço de assistência técnica, encerrada e paga", hard=True, held_out=True, render=_repair_order_paid),
    Template(id="pt/receipts/phone-topup", lang="pt", category="receipts", imitates="Comprovante de recarga de celular feita no aplicativo do banco", hard=True, held_out=True, render=_phone_topup),
    Template(id="pt/bills/health-plan", lang="pt", category="bills", imitates="Fatura mensal de plano de saúde, com coparticipação", hard=False, held_out=True, render=_health_plan_bill),
    Template(id="pt/bills/rent-charge", lang="pt", category="bills", imitates="Aviso de cobrança de aluguel e encargos, feito por imobiliária", hard=False, held_out=True, render=_rent_charge),
    Template(id="pt/bills/traffic-fine", lang="pt", category="bills", imitates="Notificação de multa de trânsito, com valor e vencimento", hard=True, held_out=True, render=_traffic_fine),
    Template(id="pt/statements/consortium", lang="pt", category="statements", imitates="Extrato da cota de um consórcio", hard=False, held_out=True, render=_consortium_statement),
    Template(id="pt/statements/toll-tag", lang="pt", category="statements", imitates="Extrato pré-pago de uma tag de pedágio", hard=True, held_out=True, render=_toll_tag_statement),
    Template(id="pt/statements/shareholder", lang="pt", category="statements", imitates="Extrato de ações escriturais e proventos", hard=True, held_out=True, render=_shareholder_position),
    Template(id="pt/contracts/building-works", lang="pt", category="contracts", imitates="Contrato de empreitada para obra em casa", hard=False, held_out=True, render=_building_works),
    Template(id="pt/contracts/farm-lease", lang="pt", category="contracts", imitates="Contrato de arrendamento de terra", hard=False, held_out=True, render=_farm_lease),
    Template(id="pt/contracts/debt-acknowledgement", lang="pt", category="contracts", imitates="Confissão de dívida com parcelamento", hard=True, held_out=True, render=_debt_acknowledgement),
    Template(id="pt/identity/stable-union", lang="pt", category="identity", imitates="Certidão de união estável do registro civil", hard=False, held_out=True, render=_union_certificate),
    Template(id="pt/identity/passport", lang="pt", category="identity", imitates="Página de dados do passaporte brasileiro, digitalizada", hard=True, held_out=True, render=_passport_page),
    Template(id="pt/identity/military-dispensation", lang="pt", category="identity", imitates="Certificado de dispensa do serviço militar, digitalizado", hard=True, held_out=True, render=_military_dispensation),
    Template(id="pt/manuals/pressure-cooker", lang="pt", category="manuals", imitates="Folheto de uso de uma panela de pressão", hard=False, held_out=True, render=_pressure_cooker),
    Template(id="pt/manuals/gate-motor", lang="pt", category="manuals", imitates="Manual de instalação de motor de portão", hard=False, held_out=True, render=_gate_motor),
    Template(id="pt/manuals/hair-dye", lang="pt", category="manuals", imitates="Folheto que vem na caixa de uma tintura de cabelo", hard=True, held_out=True, render=_hair_dye_leaflet),
    Template(id="pt/reading/folk-tale", lang="pt", category="reading", imitates="Conto de um livro de histórias populares", hard=False, held_out=True, render=_folk_tale),
    Template(id="pt/reading/interview", lang="pt", category="reading", imitates="Entrevista de revista em perguntas e respostas", hard=True, held_out=True, render=_magazine_interview),
    Template(id="pt/reading/river-report", lang="pt", category="reading", imitates="Relatório de qualidade da água de um rio", hard=True, held_out=True, render=_river_report),
    Template(id="pt/triage/rental-inspection", lang="pt", category=TRIAGE, imitates="Laudo de vistoria de um imóvel alugado", hard=True, held_out=True, render=_rental_inspection),
    Template(id="pt/triage/credit-score", lang="pt", category=TRIAGE, imitates="Consulta de pontuação de crédito, sem dívidas", hard=True, held_out=True, render=_credit_score),
    Template(id="pt/triage/claim-opened", lang="pt", category=TRIAGE, imitates="Aviso de que um sinistro foi aberto na seguradora", hard=True, held_out=True, render=_claim_opened),
    Template(id="pt/triage/salon-prices", lang="pt", category=TRIAGE, imitates="Tabela de preços de um salão de beleza", hard=True, held_out=True, render=_salon_prices),
    Template(id="pt/triage/stock-count", lang="pt", category=TRIAGE, imitates="Planilha de contagem de estoque de uma loja", hard=True, held_out=True, render=_stock_count),
    Template(id="pt/triage/academic-calendar", lang="pt", category=TRIAGE, imitates="Calendário do semestre de uma faculdade", hard=False, held_out=True, render=_academic_calendar),
    Template(id="pt/triage/hearing-exam", lang="pt", category=TRIAGE, imitates="Resultado de uma audiometria", hard=False, held_out=True, render=_hearing_exam),
    Template(id="pt/triage/astrological-chart", lang="pt", category=TRIAGE, imitates="Mapa astral com leitura dos planetas", hard=False, held_out=True, render=_astrological_chart),
    Template(id="pt/triage/football-pool", lang="pt", category=TRIAGE, imitates="Folha de palpites de um bolão de futebol", hard=False, held_out=True, render=_football_pool),
]  # fmt: skip
