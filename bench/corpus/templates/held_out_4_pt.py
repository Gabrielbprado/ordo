"""Brazilian Portuguese documents held out, fourth set: for scoring, never for tuning.

If you write a classifier, its keywords or its thresholds, do not read this module.  It was
written after the first three held-out sets had been used to score one, so that the next
score has documents nobody has been marked on.  `python -m bench.score --held-out
held_out_4` scores this set alone.  See "The criterion" in bench/README.md.
"""

from __future__ import annotations

import datetime as dt
import random
import re

from bench.corpus import noise, pools
from bench.corpus.api import TRIAGE, Doc, Lang, Template
from bench.corpus.pools import maybe, page

_PT: Lang = "pt"
_WEEKDAYS = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado", "domingo")  # fmt: skip
#: Towns that are on no map, for a page that reports facts about one.
_TOWNS = ("Santa Rita do Cedro", "Pedra do Gavião-Mirim", "Morro das Andorinhas", "Lagoa do Umbuzal", "Rio Manso da Serra", "Itaporã das Águas")  # fmt: skip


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


def _date_since(rng: random.Random, first: dt.date) -> dt.date:
    """A date of the corpus that is not before `first`, for a document that did not exist earlier."""
    day = pools.date(rng)
    while day < first:
        day = pools.date(rng)
    return day


def _month(year: int, month: int) -> tuple[int, int]:
    """`month` counted from the January of `year`, whatever year it falls in."""
    return year + (month - 1) // 12, (month - 1) % 12 + 1


def _month_end(year: int, month: int) -> dt.date:
    following = dt.date(*_month(year, month + 1), 1)
    return following - _days(1)


def _weekday(day: dt.date) -> dt.date:
    """`day`, or the Monday after it when it falls on a weekend."""
    return day + _days(max(0, 7 - day.weekday())) if day.weekday() > 4 else day


def _clock(rng: random.Random, first: int = 7, last: int = 21) -> str:
    return f"{rng.randint(first, last):02d}:{rng.randrange(60):02d}"


def _minutes(count: int) -> str:
    return f"{count // 60 % 24:02d}:{count % 60:02d}"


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


def _renavam(rng: random.Random) -> str:
    """Eleven digits in the shape of a vehicle registration, the last one always wrong."""
    numbers = [rng.randrange(10) for _ in range(10)]
    weights = (3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
    right = sum(n * weight for n, weight in zip(numbers, weights, strict=True)) * 10 % 11 % 10
    return "".join(map(str, [*numbers, (right + 1) % 10]))


def _health_number(rng: random.Random) -> str:
    """Fifteen digits in the shape of a national health number, neither that nor a card."""
    while True:
        numbers = [7, *(rng.randrange(10) for _ in range(14))]
        weighted = sum(n * (15 - index) for index, n in enumerate(numbers))
        doubled = [sum(divmod(n * 2, 10)) for n in numbers[-2::-2]]
        if weighted % 11 and (sum(numbers[::-2]) + sum(doubled)) % 10:
            text = "".join(map(str, numbers))
            return f"{text[:3]} {text[3:7]} {text[7:11]} {text[11:]}"


def _has_card_number(text: str) -> bool:
    """Whether 13 to 19 digits in `text`, in groups or not, pass the checksum of a card."""
    for found in re.findall(r"\d(?:[ -]?\d){12,18}", text):
        numbers = [int(char) for char in reversed(found) if char.isdigit()]
        doubled = [sum(divmod(number * 2, 10)) for number in numbers[1::2]]
        if (sum(numbers[::2]) + sum(doubled)) % 10 == 0:
            return True
    return False


def _voter_number(rng: random.Random, state: str) -> str:
    """Twelve digits in the shape of a voter registration of `state`, the last one always wrong."""
    codes = ("SP", "MG", "RJ", "RS", "BA", "PR", "CE", "PE", "SC", "GO", "MA", "PB", "PA", "ES", "PI", "RN", "AL", "MT", "MS", "DF", "SE", "AM")  # fmt: skip
    code = f"{codes.index(state) + 1:02d}"
    serial = pools.digits(rng, 8)
    first = sum(int(n) * weight for n, weight in zip(serial, range(2, 10), strict=True)) % 11 % 10
    second = (int(code[0]) * 7 + int(code[1]) * 8 + first * 9) % 11 % 10
    # Two states write 1 where the others write 0, so one step away could still be right.
    text = f"{serial}{code}{first}{(second + 2) % 10}"
    return f"{text[:4]} {text[4:8]} {text[8:]}"


def _instalment(principal: int, rate: float, months: int) -> int:
    return round(principal * rate / (1 - (1 + rate) ** -months))


def _true_rate(received: int, instalment: int, months: int) -> float:
    """The monthly rate at which the instalments are worth what was received."""
    low, high = 0.0001, 0.2
    for _ in range(60):
        middle = (low + high) / 2
        if _instalment(received, middle, months) < instalment:
            low = middle
        else:
            high = middle
    return low


# --- receipts ------------------------------------------------------------------------------


def _health_receipt(rng: random.Random) -> Doc:
    paid = _date_since(rng, dt.date(2024, 4, 1))
    issued = paid + _days(rng.choice((0, 0, 0, 1, 3)))
    trade, council, service = rng.choice(
        (
            ("Psicólogo(a)", "CRP", "Sessões de psicoterapia realizadas no mês"),
            ("Dentista", "CRO", "Tratamento de canal em um dente, segunda parcela"),
            ("Dentista", "CRO", "Limpeza e restauração"),
            ("Fisioterapeuta", "CREFITO", "Pacote de fisioterapia para o joelho"),
            ("Fonoaudiólogo(a)", "CRFa", "Terapia de fala, quatro atendimentos"),
            ("Médico(a)", "CRM", "Consulta médica em consultório"),
            ("Terapeuta ocupacional", "CREFITO", "Atendimento de terapia ocupacional"),
        )
    )
    payer = pools.person(rng, "br")
    same = rng.random() < 0.5
    patient = payer if same else pools.person(rng, "br")
    place = pools.address(rng, "br")
    value = rng.randrange(18_000, 150_000, 500)
    text = page(
        rng.choice(("RECEITA SAÚDE", "Receita Federal\nReceita Saúde")) + "\n" + rng.choice(("Recibo Eletrônico de Serviços de Saúde", "Recibo eletrônico de prestação de serviço de saúde")),
        pools.columns([["Número do recibo", pools.digits(rng, 12)], ["Data de emissão", f"{_day(issued)} {_clock(rng)}"], ["Data do pagamento", _day(paid)]]),
        "Dados do profissional\n"
        + pools.columns([["Nome", pools.person(rng, "br")], ["CPF", pools.cpf(rng)], ["Profissão", trade], ["Registro profissional", f"{council}/{place.state} 9{pools.digits(rng, 5)}"]]),
        "Quem pagou\n" + pools.columns([["Nome", payer], ["CPF", pools.cpf(rng)]]),
        "Quem foi atendido\n" + ("O próprio pagador" if same else pools.columns([["Nome", patient], ["CPF", pools.cpf(rng)]])),
        f"Valor recebido    {_brl(value)}",
        maybe(rng, 0.8, f"Descrição do serviço\n{service}"),
        rng.choice(
            (
                "O valor acima foi recebido de pessoa física e entra na conta mensal do imposto do profissional.",
                "Este recibo já está nos sistemas da Receita e poderá aparecer na declaração pré-preenchida de quem pagou.",
                "Não é preciso guardar o papel: o recibo fica disponível no aplicativo para o profissional e para quem pagou.",
            )
        ),
        maybe(rng, 0.4, "Situação do recibo: válido, sem cancelamento"),
        f"{place.city} - {place.state}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("recibo saude", "receita saúde recibo", f"recibo {trade.split('(')[0]}"))))  # fmt: skip


def _delivery_order(rng: random.Random) -> Doc:
    day, app = pools.date(rng), pools.brand(rng, "br")
    kitchen, dishes = rng.choice(
        (
            ("Cantina", (("Lasanha à bolonhesa", 4200), ("Nhoque ao sugo", 3800), ("Suco de uva 300 ml", 900), ("Pudim", 1200), ("Salada verde", 1700))),
            ("Pizzaria", (("Pizza grande meia calabresa, meia mussarela", 6200), ("Borda recheada", 1000), ("Refrigerante 2 litros", 1400), ("Pizza doce pequena", 3400))),
            ("Lanches", (("X-salada", 2300), ("X-bacon", 2700), ("Batata frita média", 1600), ("Milk-shake de morango", 1700), ("Refrigerante lata", 700))),
            ("Marmitaria", (("Marmita de frango grelhado", 2200), ("Marmita de carne de panela", 2600), ("Farofa à parte", 400), ("Água sem gás", 400))),
            ("Culinária Japonesa", (("Combinado 20 peças", 6900), ("Temaki de salmão", 3200), ("Yakisoba de legumes", 3600), ("Chá gelado", 900))),
        )
    )  # fmt: skip
    start = rng.choice((rng.randint(11 * 60, 14 * 60), rng.randint(18 * 60, 22 * 60)))
    rows, subtotal = [], 0
    for name, cents in rng.sample(dishes, rng.randint(1, 3)):
        count = rng.choice((1, 1, 1, 2))
        subtotal += count * cents
        rows.append([f"{count}x {name}", _brl(count * cents)])
    delivery = rng.choice((0, 499, 690, 899, 1190))
    service, tip = rng.choice((99, 199, 0)), rng.choice((0, 0, 300, 500))
    coupon = rng.choice((0, 0, 500, 1000))
    total = subtotal + delivery + service + tip - coupon
    costs = [["Subtotal", _brl(subtotal)], ["Taxa de entrega", _brl(delivery) if delivery else "Grátis"]]  # fmt: skip
    costs += [["Taxa de serviço", _brl(service)]] if service else []
    costs += [["Gorjeta para quem entregou", _brl(tip)]] if tip else []
    costs += [["Cupom", _brl(-coupon)]] if coupon else []
    paid = rng.choice(("Pix", "Vale-refeição", f"Cartão de crédito com final {pools.digits(rng, 4)}", f"Cartão de débito com final {pools.digits(rng, 4)}", "Dinheiro, pago ao entregador"))  # fmt: skip
    place = pools.address(rng, "br")
    text = page(
        f"{app}\n{rng.choice(('Pedido entregue', 'Seu pedido chegou. Bom apetite!', 'Resumo do pedido concluído'))}",
        f"{kitchen} {pools.brand(rng, 'br')}\nPedido nº {pools.digits(rng, 4)} · {_day(day)} às {_minutes(start)}",
        pools.columns(rows, align="lr"),
        maybe(rng, 0.35, "Observação: " + rng.choice(("sem cebola", "tirar o picles", "mandar talheres", "ponto da carne bem passado"))),
        pools.columns([*costs, ["Total", _brl(total)]], align="lr"),
        f"Pago com {paid}",
        f"Entregue às {_minutes(start + rng.randint(25, 75))}\n{place.street} - {place.district}, {place.city} - {place.state}",
        maybe(rng, 0.5, f"Quem entregou: {pools.person(rng, 'br').split()[0]}, de {rng.choice(('moto', 'bicicleta', 'carro'))}"),
        rng.choice(("Como foi o pedido? Dê uma nota para o restaurante.", "Precisa de ajuda com este pedido? Abra Pedidos e toque em Ajuda.", "Este resumo não substitui a nota fiscal do restaurante.")),
        maybe(rng, 0.3, f"{app} Entregas Ltda. CNPJ {pools.cnpj(rng)}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("pedido entregue", "recibo pedido delivery", "resumo do pedido")), rng.choice(("pdf", "html"))))  # fmt: skip


def _card_slip(rng: random.Random) -> Doc:
    day, place = pools.date(rng), pools.address(rng, "br")
    shop = rng.choice(("Padaria", "Auto Posto", "Farmácia", "Pet Shop", "Papelaria", "Mercadinho", "Ótica", "Barbearia"))  # fmt: skip
    cents = rng.randint(650, 48_000)
    kind = rng.choice(("DÉBITO À VISTA", "CRÉDITO À VISTA", "CRÉDITO PARCELADO LOJA", "VOUCHER"))
    lines = [
        pools.brand(rng, "br").upper() + " PAGAMENTOS",
        maybe(rng, 0.5, "REIMPRESSÃO"),
        rng.choice(("VIA CLIENTE", "VIA DO CLIENTE", "2ª VIA - CLIENTE")),
        f"{shop} {pools.brand(rng, 'br')}".upper(),
        f"CNPJ: {pools.cnpj(rng)}",
        f"{place.street} - {place.city}/{place.state}".upper(),
        f"TERM: {pools.digits(rng, 8)}   ESTAB: {pools.digits(rng, 9)}",
        f"{day:%d/%m/%y}  {_clock(rng, 7, 22)}   DOC: {pools.digits(rng, 6)}",
        f"CARTÃO: **** **** **** {pools.digits(rng, 4)}",
        kind,
    ]
    if kind == "CRÉDITO PARCELADO LOJA":
        parts = rng.randint(2, 6)
        cents -= cents % parts
        lines.append(f"{parts} PARCELAS DE {_brl(cents // parts)}")
    lines += [
        f"VALOR APROVADO: {_brl(cents)}",
        f"AUT: {pools.digits(rng, 6)}   NSU: {pools.digits(rng, 9)}",
        rng.choice(("TRANSAÇÃO AUTORIZADA MEDIANTE SENHA", "APROVADO POR APROXIMAÇÃO", "VENDA APROVADA COM SENHA")),
        maybe(rng, 0.5, "SALDO SUJEITO A CONSULTA NO APLICATIVO"),
        rng.choice(("OBRIGADO, VOLTE SEMPRE", "GUARDE ESTE COMPROVANTE", "NÃO É DOCUMENTO FISCAL")),
    ]  # fmt: skip
    text = noise.ocr_noise("\n".join(line for line in lines if line), rng, rng.choice((0.01, 0.03, 0.05)))  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("comprovante maquininha", "comprovante cartao", "via cliente"))))  # fmt: skip


# --- bills ---------------------------------------------------------------------------------


def _gas_bill(rng: random.Random) -> Doc:
    read = pools.date(rng)
    before = read - _days(rng.randint(28, 33))
    due = read + _days(rng.randint(12, 22))
    old, used = rng.randint(200, 9000), rng.randint(3, 48)
    factor, heat = rng.randint(9_600, 10_300) / 10_000, rng.randint(9_200, 9_600)
    billed = used * factor * heat / 9_400
    fixed, unit = rng.randint(900, 1_900), rng.randint(620, 1_050)
    gas = round(billed * unit)
    other = rng.choice((0, 0, rng.randint(200, 900)))
    total = fixed + gas + other
    firm = f"{pools.brand(rng, 'br')} Gás {rng.choice(('Natural', 'Canalizado'))}"
    place = pools.address(rng, "br")
    history = [(_month(read.year, read.month - back), max(1, used + rng.randint(-6, 6))) for back in range(1, rng.randint(5, 9))]  # fmt: skip
    head = [["Código do usuário", pools.digits(rng, 8)], ["Medidor", f"G{pools.digits(rng, 7)}"], ["Referência", f"{read:%m/%Y}"], ["VENCIMENTO", _day(due)], ["TOTAL A PAGAR", _brl(total)]]  # fmt: skip
    reading = [
        ["Leitura anterior", _day(before), _thousands(old)],
        ["Leitura atual", _day(read), _thousands(old + used)],
        ["Consumo medido (m³)", "", str(used)],
        ["Fator de correção", "", _dec(factor, 4)],
        ["Poder calorífico (kcal/m³)", "", _thousands(heat)],
        ["Consumo faturado (m³)", "", _dec(billed, 2)],
        ["Próxima leitura", _day(read + _days(30)), ""],
    ]
    charges = [["Termo fixo", _bare(fixed)], [f"Gás consumido {_dec(billed, 2)} m³", _bare(gas)]]
    charges += [[rng.choice(("Religação", "Multa da conta anterior", "Seguro do lar")), _bare(other)]] if other else []  # fmt: skip
    safety = rng.choice(
        (
            "Sentiu cheiro de gás? Feche o registro, abra as janelas e não acenda a luz. Ligue para a emergência, que atende 24 horas.",
            "O aquecedor precisa de revisão uma vez por ano. A chama deve ser azul; amarela é sinal de problema.",
            "Nunca tampe a grade de ventilação da cozinha e da área de serviço.",
        )
    )
    text = page(
        f"{firm} S.A.\nCNPJ {pools.cnpj(rng)}\n{rng.choice(('Conta de gás', 'Nota Fiscal Conta de Gás', 'Fatura de fornecimento de gás canalizado'))}",
        pools.side_by_side("\n".join((pools.person(rng, "br"), *place.lines)), pools.columns(head)),
        f"Segmento: {rng.choice(('Residencial individual', 'Residencial', 'Residencial, aquecimento de água'))}",
        pools.columns(reading, align="llr"),
        "Valores da fatura (R$)\n" + pools.columns([*charges, ["Total", _bare(total)]], align="lr"),
        maybe(rng, 0.7, "Consumo dos últimos meses (m³)\n" + "  ".join(f"{month:02d}/{year % 100:02d}: {amount}" for (year, month), amount in history)),
        maybe(rng, 0.8, safety),
        maybe(rng, 0.4, "Depois do vencimento há multa de 2% e juros de 1% ao mês, cobrados na conta seguinte."),
        maybe(rng, 0.4, f"Constam contas em aberto? {rng.choice(('Não. Agradecemos a pontualidade.', 'Não há débitos anteriores.'))}"),
        pools.linha_digitavel(rng, utility=True),
        f"Vencimento {_day(due)}    Valor {_brl(total)}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("conta de gas", "fatura gás", f"gas {read:%m-%Y}"))))  # fmt: skip


def _vehicle_tax(rng: random.Random) -> Doc:
    year = rng.randint(2020, 2026)
    state, parts, first = rng.choice((("SP", 5, 1), ("RJ", 3, 1), ("MG", 3, 2)))
    name = {"SP": "São Paulo", "RJ": "Rio de Janeiro", "MG": "Minas Gerais"}[state]
    place = pools.address(rng, "br")
    while place.state != state:
        place = pools.address(rng, "br")
    worth = rng.randrange(1_800_000, 13_000_000, 30_000)
    tax = worth * 4 // 100
    due = dt.date(year, first, rng.randint(9, 26))
    plate = _plate(rng)
    car = rng.choice(("HATCH 1.0 FLEX", "SEDÃ 1.6 FLEX", "PICAPE 2.0 FLEX", "UTILITÁRIO 1.8 FLEX", "SEDÃ 2.0 GASOLINA"))  # fmt: skip
    model = rng.randint(year - 12, year - 1)
    options = [["Opção", "Vencimento", "Valor"], ["Cota única com 3% de desconto", _day(due), _brl(tax * 97 // 100)]]  # fmt: skip
    options += [[f"{part + 1}ª parcela", _day(due.replace(month=first + part)), _brl(tax // parts)] for part in range(parts)]  # fmt: skip
    single = rng.random() < 0.6
    now = tax * 97 // 100 if single else tax // parts
    text = page(
        f"GOVERNO DO ESTADO {'DO' if state == 'RJ' else 'DE'} {name.upper()}\nSecretaria de Estado {rng.choice(('da Fazenda', 'de Fazenda'))}",
        rng.choice((f"IPVA {year}\nImposto sobre a Propriedade de Veículos Automotores", f"Guia de arrecadação do IPVA - exercício {year}")),
        pools.columns([["Proprietário", pools.person(rng, "br")], ["Placa", plate], ["Renavam", _renavam(rng)], ["Marca/modelo", f"{rng.choice(('ALTAVIA', 'JEQUITIBÁ', 'LUMIAR', 'PIONEIRA'))} {car}"], ["Ano do modelo", str(model)], ["Município", f"{place.city} - {state}"]]),
        pools.columns([["Valor venal", _brl(worth)], ["Alíquota", "4%"], ["Imposto do ano", _brl(tax)]], align="lr"),
        pools.columns(options, align="llr"),
        rng.choice((f"Quem perder a data da cota única pode pagar em {parts} vezes, sem desconto.", "O pagamento em atraso tem multa por dia e juros.", "O calendário muda conforme o final da placa.")),
        maybe(rng, 0.5, f"Sem quitar o IPVA não é possível licenciar o veículo em {year}."),
        maybe(rng, 0.3, "Verifique o endereço do site antes de pagar: há páginas falsas que imitam a da Secretaria."),
        f"{'COTA ÚNICA' if single else '1ª PARCELA'}    PAGAR ATÉ {_day(due)}    {_brl(now)}",
        pools.linha_digitavel(rng, utility=True),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice((f"ipva {year}", "guia ipva", f"IPVA {plate}"))))  # fmt: skip


def _exam_fee_slip(rng: random.Random) -> Doc:
    issued = pools.date(rng)
    due = issued + _days(rng.randint(2, 25))
    fee = rng.choice((5500, 8000, 9500, 11000, 12000, 15000, 18000))
    purpose = rng.choice(
        (
            "Inscrição no concurso público para técnico-administrativo",
            "Inscrição no concurso para professor substituto",
            "Taxa do processo seletivo do mestrado",
            "Inscrição no vestibular de inverno",
        )
    )
    unit = f"{rng.choice(('UNIVERSIDADE', 'INSTITUTO'))} FEDERAL DE {rng.choice(_TOWNS).upper()}"
    person = pools.person(rng, "br")
    rows = [
        ["Código de recolhimento", f"{pools.digits(rng, 5)}-{pools.digits(rng, 1)}"],
        ["Número de referência", pools.digits(rng, rng.randint(6, 10))],
        ["Competência", f"{due:%m/%Y}"],
        ["Vencimento", _day(due)],
        ["CPF do contribuinte", pools.cpf(rng)],
        ["Unidade gestora / gestão", f"{pools.digits(rng, 6)} / {pools.digits(rng, 5)}"],
        ["(=) Valor principal", _bare(fee)],
        ["(-) Descontos/abatimentos", ""],
        ["(+) Mora/multa", ""],
        ["(=) Valor total", _bare(fee)],
    ]
    notes = [
        purpose,
        "A inscrição só vale depois que o banco confirmar o pagamento, o que leva até três dias úteis.",
        "Não haverá devolução da taxa, salvo se a prova for cancelada.",
        "Não aceitar depois do vencimento.",
    ]
    text = page(
        "MINISTÉRIO DA FAZENDA\nSECRETARIA DO TESOURO NACIONAL\nGuia de Recolhimento da União - GRU",
        f"Nome do contribuinte / recolhedor\n{person}",
        f"Unidade favorecida\n{unit}",
        pools.columns(rows, align="lr"),
        "Instruções: as informações desta guia são de responsabilidade de quem a preencheu; em caso de dúvida, procure a unidade favorecida.",
        "\n".join(notes[: rng.randint(2, 4)]),
        rng.choice(("GRU SIMPLES\nPagável em qualquer agência da rede bancária autorizada", "GRU COBRANÇA\nPagável em qualquer banco até o vencimento")),
        pools.linha_digitavel(rng, utility=True),
        maybe(rng, 0.4, "- - - - - - - - - corte aqui - - - - - - - - -"),
        maybe(rng, 0.3, f"Emitida em {_day(issued)}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("GRU inscricao", "guia de recolhimento", "gru concurso", "boleto inscrição"))))  # fmt: skip


# --- statements ----------------------------------------------------------------------------


def _private_pension(rng: random.Random) -> Doc:
    end = pools.date(rng)
    year, month = end.year, end.month
    span = rng.choice((3, 6, 6, 12))
    plan = rng.choice(("PGBL", "VGBL"))
    fund = f"{pools.brand(rng, 'br')} {rng.choice(('Renda Fixa', 'Multimercado', 'Data-alvo 2045', 'Conservador'))} Prev"  # fmt: skip
    monthly = rng.randrange(10_000, 200_000, 5_000)
    opening = balance = rng.randint(300_000, 24_000_000)
    rows = [["Mês", "Contribuição", "Rendimento", "Saldo no fim do mês"]]
    earned_total = paid_total = 0
    for back in range(span - 1, -1, -1):
        when = _month(year, month - back)
        extra = monthly * 3 if when[1] == 12 and rng.random() < 0.4 else 0
        paid = monthly + extra
        earned = balance * rng.randint(-20, 115) // 10_000
        balance += paid + earned
        paid_total += paid
        earned_total += earned
        rows.append([f"{when[1]:02d}/{when[0]}", _bare(paid), _bare(earned), _bare(balance)])
    first = dt.date(*_month(year, month - span + 1), 1)
    joined = first - _days(rng.randint(400, 5000))
    summary = [
        [f"Saldo em {_day(first - _days(1))}", _brl(opening)],
        ["Contribuições no período", _brl(paid_total)],
        ["Resgates e portabilidades", _brl(0)],
        ["Rendimento líquido da taxa", _brl(earned_total)],
        [f"Saldo em {_day(_month_end(year, month))}", _brl(balance)],
    ]
    heirs = _people(rng, 2)
    text = page(
        f"{pools.brand(rng, 'br')} Previdência S.A.\n{rng.choice(('Extrato do seu plano de previdência', 'EXTRATO DE PREVIDÊNCIA PRIVADA', 'Extrato periódico do participante'))}",
        pools.columns([["Participante", pools.person(rng, "br")], ["CPF", pools.cpf(rng)], ["Plano", plan], ["Certificado", pools.digits(rng, 9)], ["Regime de tributação", rng.choice(("Progressivo", "Regressivo"))], ["Entrada no plano", _day(joined)], ["Período", f"{_day(first)} a {_day(_month_end(year, month))}"]]),
        pools.columns(summary, align="lr"),
        pools.columns(rows, align="lrrr"),
        f"Onde está o seu dinheiro\nFundo {fund}    100%\nTaxa de administração: {_dec(rng.choice((0.7, 0.9, 1.0, 1.5, 2.0)))}% ao ano",
        maybe(rng, 0.5, f"Beneficiários indicados\n{heirs[0]}    50%\n{heirs[1]}    50%"),
        maybe(rng, 0.5, f"Idade escolhida para a aposentadoria: {rng.choice((55, 60, 62, 65))} anos"),
        rng.choice(("Rentabilidade passada não é garantia de rentabilidade futura.", "As contribuições são debitadas em conta; nenhuma providência é necessária.", "Os valores acima ainda não descontam o imposto de renda, que só é cobrado no resgate.")),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("extrato previdencia", f"extrato {plan}", "previdência privada"))))  # fmt: skip


def _airline_miles(rng: random.Random) -> Doc:
    end = pools.date(rng)
    club = f"{pools.brand(rng, 'br')} {rng.choice(('Milhas', 'Fidelidade', 'Mais Pontos'))}"
    opening = balance = rng.randrange(1_200, 90_000, 10)
    cities = rng.sample(("São Paulo", "Recife", "Porto Alegre", "Manaus", "Lisboa", "Salvador", "Brasília", "Belém"), 4)  # fmt: skip
    kinds = (
        (f"Voo {cities[0]} - {cities[1]}", 300, 2600),
        (f"Voo {cities[1]} - {cities[0]}", 300, 2600),
        ("Pontos transferidos do cartão de crédito", 2000, 30_000),
        ("Clube de assinatura, crédito do mês", 1000, 5000),
        ("Compra em loja parceira", 80, 1900),
        ("Bônus de transferência", 1000, 12_000),
        (f"Resgate de passagem {cities[2]} - {cities[3]}", -40_000, -6000),
        ("Resgate: diária de hotel", -20_000, -5000),
        ("Pontos vencidos", -3000, -100),
    )
    day = end - _days(rng.randint(100, 300))
    start = day
    rows = [["Data", "Descrição", "Pontos", "Saldo"]]
    for _ in range(rng.randint(5, 12)):
        name, low, high = rng.choice(kinds)
        amount = rng.randrange(low, high, 10)
        if balance + amount < 0:
            continue
        balance += amount
        sign = "+" if amount > 0 else "-"
        rows.append([_day(day), name, f"{sign}{_thousands(abs(amount))}", _thousands(balance)])
        day = min(end, day + _days(rng.randint(3, 25)))
    expiring = balance * rng.randint(5, 40) // 100
    text = page(
        f"{club}\nExtrato de pontos",
        pools.columns([["Cliente", pools.person(rng, "br")], ["Número de fidelidade", pools.digits(rng, 9)], ["Categoria", rng.choice(("Azul", "Prata", "Ouro", "Diamante"))], ["Período", f"{_day(start)} a {_day(end)}"]]),
        f"Saldo anterior: {_thousands(opening)} pontos\nSaldo atual: {_thousands(balance)} pontos",
        pools.columns(rows, align="llrr"),
        maybe(rng, 0.7, f"Pontos a vencer\n{_day(_month_end(*_month(end.year, end.month + 3)))}    {_thousands(expiring)}"),
        maybe(rng, 0.5, f"Trechos voados no ano: {rng.randint(0, 24)}. Faltam {rng.randint(2, 20)} para a próxima categoria."),
        rng.choice(("Os pontos de voos aparecem em até cinco dias depois do embarque.", "Pontos bônus não contam para subir de categoria.", "Faltou algum voo? Peça o crédito em até seis meses, com o cartão de embarque.")),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("extrato de pontos", "extrato milhas", "milhas")), rng.choice(("pdf", "pdf", "html"))))  # fmt: skip


def _benefit_history(rng: random.Random) -> Doc:
    year = rng.choice((2024, 2025, 2026))
    floor = {2024: 141_200, 2025: 151_800, 2026: 162_100}[year]
    gross = floor if rng.random() < 0.5 else floor * rng.randint(105, 260) // 100
    last = rng.randint(3, 5 if year == 2026 else 12)
    first = rng.randint(1, last - 2)
    loan = gross * rng.randint(4, 30) // 100 if rng.random() < 0.7 else 0
    fee = gross * 2 // 100 if year == 2024 and rng.random() < 0.5 else 0
    kind = rng.choice(("41 - APOSENTADORIA POR IDADE", "42 - APOSENTADORIA POR TEMPO DE CONTRIBUIÇÃO", "21 - PENSÃO POR MORTE PREVIDENCIÁRIA", "32 - APOSENTADORIA POR INCAPACIDADE PERMANENTE"))  # fmt: skip
    blocks = []
    for month in range(first, last + 1):
        credited = _weekday(dt.date(*_month(year, month + 1), rng.randint(1, 7)))
        lines = [["101 VALOR TOTAL DO PERÍODO", _brl(gross)]]
        lines += [["216 CONSIGNAÇÃO EMPRÉSTIMO BANCÁRIO", _brl(-loan)]] if loan else []
        lines += [["CONTRIBUIÇÃO ASSOCIATIVA", _brl(-fee)]] if fee else []
        blocks.append(
            f"Competência {month:02d}/{year}    Período {_day(dt.date(year, month, 1))} a {_day(_month_end(year, month))}\n"
            + pools.columns(lines, align="lr")
            + f"\nValor líquido {_brl(gross - loan - fee)}    Situação: PAGO    Crédito em {_day(credited)}"
        )
    branch, account = pools.bank_account(rng, "br")
    # No benefit has been numbered from 900 up, as far as public documents show.
    number = f"9{pools.digits(rng, 2)}.{pools.digits(rng, 3)}.{pools.digits(rng, 3)}-{pools.digits(rng, 1)}"  # fmt: skip
    text = page(
        f"INSS - INSTITUTO NACIONAL DO SEGURO SOCIAL\n{rng.choice(('HISTÓRICO DE CRÉDITOS', 'HISCRE - Histórico de Créditos'))}",
        pools.columns([["Nome:", pools.person(rng, "br").upper()], ["CPF:", pools.cpf(rng)], ["Número do benefício:", number], ["Espécie:", kind], ["Meio de pagamento:", f"Conta corrente, agência {branch}, conta {account}"]]),
        f"Competência inicial: {first:02d}/{year}    Competência final: {last:02d}/{year}",
        *blocks,
        maybe(rng, 0.4, f"Margem para empréstimos ainda disponível: {_brl(max(0, gross * 35 // 100 - loan))}"),
        maybe(rng, 0.6, "Este histórico foi emitido pelo Meu INSS e pode ser conferido pelo código de autenticação " + "".join(rng.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=10)) + "."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("historico de creditos", "extrato inss", "hiscre"))))  # fmt: skip


# --- contracts -----------------------------------------------------------------------------


def _payroll_loan(rng: random.Random) -> Doc:
    signed = pools.date(rng)
    bank = f"Banco {pools.brand(rng, 'br')} S.A."
    client, place = pools.person(rng, "br"), pools.address(rng, "br")
    received = rng.randrange(200_000, 2_500_000, 1_000)
    tax = received * 3 // 100
    months, rate = rng.choice((48, 60, 72, 84)), rng.randint(150, 185) / 10_000
    part = _instalment(received + tax, rate, months)
    true = _true_rate(received, part, months)
    first = dt.date(*_month(signed.year, signed.month + 2), 7)
    last = dt.date(*_month(first.year, first.month + months - 1), 7)
    source = rng.choice(("do benefício do INSS", "da folha de pagamento do órgão público em que trabalha", "do salário pago pela empresa empregadora"))  # fmt: skip
    clauses = [
        f"O CLIENTE toma emprestado do BANCO o valor descrito no quadro acima e se obriga a devolvê-lo em {months} parcelas mensais, iguais e seguidas.",
        f"O CLIENTE autoriza, até a quitação, que cada parcela seja descontada diretamente {source}, dentro da margem permitida em lei.",
        "Se o desconto não puder ser feito, por falta de margem ou por fim do vínculo, a parcela continuará devida e o CLIENTE deverá pagá-la por outro meio oferecido pelo BANCO.",
        "O CLIENTE pode desistir do empréstimo em até 7 (sete) dias corridos a contar do recebimento do dinheiro, devolvendo o valor recebido.",
        "A dívida pode ser quitada antes do prazo, no todo ou em parte, com redução proporcional dos juros.",
        "Em caso de atraso incidem juros de mora de 1% (um por cento) ao mês e multa de 2% (dois por cento) sobre a parcela vencida.",
        "O CLIENTE pode levar a dívida para outra instituição a qualquer momento, sem custo de transferência.",
    ]
    chosen = clauses[:3] + rng.sample(clauses[3:], rng.randint(2, 4))
    text = page(
        f"{bank.upper()}\nCNPJ {pools.cnpj(rng)}",
        rng.choice(("CONTRATO DE EMPRÉSTIMO COM CONSIGNAÇÃO EM PAGAMENTO", "CÉDULA DE CRÉDITO BANCÁRIO\nEmpréstimo consignado", "CONTRATO DE EMPRÉSTIMO CONSIGNADO")) + f"\nNº {pools.digits(rng, 9)}",
        pools.columns([["CLIENTE", client], ["CPF", pools.cpf(rng)], ["Endereço", str(place)]]),
        "QUADRO DO EMPRÉSTIMO\n" + pools.columns([["Valor liberado ao cliente", _brl(received)], ["IOF financiado", _brl(tax)], ["Valor total financiado", _brl(received + tax)], ["Quantidade de parcelas", str(months)], ["Valor da parcela", _brl(part)], ["Taxa de juros", f"{_dec(rate * 100, 2)}% ao mês"], ["Custo efetivo total (CET)", f"{_dec(true * 100, 2)}% ao mês - {_dec(((1 + true) ** 12 - 1) * 100, 2)}% ao ano"], ["Primeiro desconto", _day(first)], ["Último desconto", _day(last)]], align="lr"),
        *(f"{number}. {clause}" for number, clause in enumerate(chosen, 1)),
        f"Fica eleito o foro do domicílio do CLIENTE, {place.city}/{place.state}.",
        f"{place.city}, {_long(signed)}",
        rng.choice(
            (
                f"Assinado eletronicamente por {client}, com biometria facial, em {_day(signed)} às {_clock(rng)}.",
                f"____________________________\n{client}\nCLIENTE\n\n____________________________\n{bank}",
            )
        ),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("contrato consignado", "emprestimo consignado", "CCB assinada"))))  # fmt: skip


def _trial_employment(rng: random.Random) -> Doc:
    start = pools.date(rng)
    first, second = rng.choice(((45, 45), (30, 60), (30, 30), (45, 30)))
    firm, worker = pools.company(rng, "br"), pools.person(rng, "br")
    site, home = pools.address(rng, "br"), pools.address(rng, "br")
    job, duties = rng.choice(
        (
            ("Auxiliar de cozinha", "preparar alimentos, lavar utensílios e manter a cozinha limpa"),
            ("Atendente de loja", "atender clientes, repor mercadorias e operar o caixa"),
            ("Auxiliar administrativo(a)", "organizar arquivos, atender o telefone e lançar notas no sistema"),
            ("Ajudante de carga e descarga", "carregar, descarregar e conferir mercadorias"),
            ("Recepcionista", "receber visitantes, marcar horários e transferir ligações"),
        )
    )  # fmt: skip
    pay = rng.randrange(165_000, 320_000, 1_000)
    clauses = [
        f"O(A) EMPREGADO(A) é admitido(a) na função de {job}, cabendo-lhe {duties}.",
        f"O salário será de {_brl(pay)} por mês, pago até o quinto dia útil do mês seguinte ao trabalhado.",
        f"A jornada é de 44 horas semanais, {rng.choice(('de segunda a sexta, das 8h às 17h48, com uma hora de almoço', 'de segunda a sábado, em horário a ser combinado, com uma hora de intervalo', 'em escala de seis dias de trabalho por um de folga'))}.",
        f"Este contrato é de experiência e dura {first} dias, de {_day(start)} a {_day(start + _days(first - 1))}, podendo ser prorrogado uma única vez por mais {second} dias.",
        "Se as partes continuarem a relação depois do prazo, sem novo ajuste, o contrato passa a valer por tempo indeterminado.",
        "Quem encerrar o contrato antes do fim, sem justa causa, indenizará a outra parte na forma dos artigos 479 e 480 da CLT.",
        "O(A) EMPREGADO(A) autoriza o desconto de danos que causar de propósito e se compromete a seguir o regulamento da empresa.",
        "O(A) EMPREGADO(A) usará os equipamentos de proteção que receber e os devolverá ao sair.",
        "A EMPREGADORA poderá transferir o(a) EMPREGADO(A) de setor ou de horário, respeitados os limites da lei.",
    ]
    chosen = clauses[:5] + [clause for clause in clauses[5:] if rng.random() < 0.65]
    text = page(
        "CONTRATO DE TRABALHO " + rng.choice(("A TÍTULO DE EXPERIÊNCIA", "POR PRAZO DETERMINADO - EXPERIÊNCIA", "DE EXPERIÊNCIA")),
        f"EMPREGADORA: {firm}, inscrita no CNPJ sob o nº {pools.cnpj(rng)}, com sede em {site}.",
        f"EMPREGADO(A): {worker}, CPF nº {pools.cpf(rng)}, residente em {home.street} - {home.district}, {site.city}/{site.state}.",
        "As partes acima firmam o presente contrato, regido pela Consolidação das Leis do Trabalho e pelas cláusulas a seguir:",
        *(f"{number}ª - {clause}" for number, clause in enumerate(chosen, 1)),
        "E por estarem de acordo, assinam este instrumento em duas vias de igual teor.",
        f"{site.city}, {_long(start)}",
        pools.side_by_side(f"_______________________\n{firm}\nEmpregadora", f"_______________________\n{worker}\nEmpregado(a)"),
        maybe(rng, 0.5, f"PRORROGAÇÃO\nPor acordo, o prazo acima fica estendido por mais {second} dias, até {_day(start + _days(first + second - 1))}."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("contrato de experiencia", "contrato de trabalho", f"contrato {worker.split()[0]}")), rng.choice(("pdf", "docx"))))  # fmt: skip


def _event_photography(rng: random.Random) -> Doc:
    signed = pools.date(rng)
    event = signed + _days(rng.randint(40, 330))
    event += _days(5 - event.weekday())
    kind, moments = rng.choice(
        (
            ("casamento", "preparativos, cerimônia e recepção"),
            ("festa de 15 anos", "ensaio antes da festa, valsa e recepção"),
            ("aniversário infantil", "decoração, brincadeiras e parabéns"),
            ("formatura", "colação de grau e baile"),
            ("batizado", "cerimônia na igreja e almoço da família"),
        )
    )
    client, artist = _people(rng, 2)
    place, home = pools.address(rng, "br"), pools.address(rng, "br")
    price = rng.randrange(120_000, 900_000, 10_000)
    deposit = price * rng.choice((30, 40, 50)) // 100
    hours, photos = rng.randint(4, 10), rng.randrange(150, 700, 50)
    delivery = rng.choice((30, 45, 60, 90))
    sections = [
        ("DO OBJETO", f"O(A) FOTÓGRAFO(A) fará a cobertura do evento \"{kind}\", em {_long(event)}, em {place.street} - {place.district}, {home.city}/{home.state}, registrando {moments}, por até {hours} horas."),
        ("DO PREÇO", f"Pelo serviço, o(a) CONTRATANTE pagará {_brl(price)}: {_brl(deposit)} na assinatura, para reservar a data, e {_brl(price - deposit)} até a véspera do evento."),
        ("DA ENTREGA", f"Serão entregues no mínimo {photos} fotos tratadas, em alta resolução, por link para baixar, em até {delivery} dias depois do evento."),
        ("DAS HORAS EXTRAS", f"Cada hora além do combinado custará {_brl(rng.randrange(20_000, 60_000, 1_000))}, se houver disponibilidade."),
        ("DO CANCELAMENTO", f"Se o(a) CONTRATANTE desistir, o sinal não será devolvido. Se o(a) FOTÓGRAFO(A) desistir, devolverá tudo o que recebeu, mais multa de {rng.choice((10, 20, 30))}% do preço."),
        ("DO USO DAS IMAGENS", rng.choice(("O(A) CONTRATANTE autoriza o uso de até vinte fotos no portfólio e nas redes do(a) FOTÓGRAFO(A).", "Nenhuma foto será publicada pelo(a) FOTÓGRAFO(A) sem autorização escrita do(a) CONTRATANTE."))),
        ("DA ALIMENTAÇÃO", "O(A) CONTRATANTE oferecerá uma refeição à equipe quando a cobertura passar de cinco horas."),
        ("DOS IMPREVISTOS", "Em caso de doença ou acidente, o(a) FOTÓGRAFO(A) indicará profissional de mesmo nível ou devolverá o valor pago."),
    ]  # fmt: skip
    chosen = [one for index, one in enumerate(sections) if index in (0, 1, 2, 4) or rng.random() < 0.6]  # fmt: skip
    text = page(
        "CONTRATO DE PRESTAÇÃO DE SERVIÇOS " + rng.choice(("FOTOGRÁFICOS", "DE FOTOGRAFIA", "DE COBERTURA FOTOGRÁFICA")),
        f"CONTRATANTE: {client}, CPF {pools.cpf(rng)}, telefone {pools.phone(rng, 'br')}, morador(a) de {home}.",
        f"FOTÓGRAFO(A): {artist}, {rng.choice((f'CNPJ {pools.cnpj(rng)}', f'CPF {pools.cpf(rng)}'))}, telefone {pools.phone(rng, 'br')}.",
        *(f"CLÁUSULA {number} - {title}\n{body}" for number, (title, body) in enumerate(chosen, 1)),
        f"Para resolver qualquer questão deste contrato, fica escolhido o foro de {home.city}/{home.state}.",
        f"{home.city}, {_long(signed)}",
        f"{client}\nContratante\n\n{artist}\nFotógrafo(a)",
        maybe(rng, 0.4, "Testemunhas:\n1. ______________________\n2. ______________________"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("contrato fotografia", "contrato fotógrafo", f"contrato {kind}")), rng.choice(("pdf", "docx"))))  # fmt: skip


# --- identity ------------------------------------------------------------------------------


def _health_card(rng: random.Random) -> Doc:
    issued = pools.date(rng)
    born = issued - _days(rng.randint(200, 30_000))
    place = pools.address(rng, "br")
    female = rng.random() < 0.5
    name = pools.person(rng, "br", female).upper()
    # Since September 2025 the card is printed with the CPF in the place of its own number.
    new = issued >= dt.date(2025, 9, 16)
    lines = [
        rng.choice(("SUS", "Sistema Único de Saúde", "MINISTÉRIO DA SAÚDE")),
        rng.choice(("CARTÃO NACIONAL DE SAÚDE", "Cartão Nacional de Saúde")),
        name,
        f"Data de nascimento: {_day(born)}",
        f"Sexo: {'Feminino' if female else 'Masculino'}",
        f"CPF: {pools.cpf(rng)}" if new else _health_number(rng),
        maybe(rng, 0.6, f"Nome da mãe: {pools.person(rng, 'br', True).upper()}"),
        maybe(rng, 0.6, f"Município de residência: {place.city} - {place.state}"),
        maybe(rng, 0.4, f"Emitido em {_day(issued)}"),
        rng.choice(("Este cartão é pessoal e intransferível.", "Apresente este cartão nas unidades de saúde do SUS.", "Disque Saúde 136")),
        maybe(rng, 0.4, "O atendimento é um direito, mesmo sem o cartão em mãos."),
    ]  # fmt: skip
    text = "\n".join(line for line in lines if line)
    if rng.random() < 0.7:
        clean, rate = text, rng.choice((0.01, 0.02, 0.04))
        text = noise.ocr_noise(clean, rng, rate)
        while _has_card_number(text):
            text = noise.ocr_noise(clean, rng, rate)
    return Doc(text, pools.filename(rng, _PT, rng.choice(("cartao sus", "cartão nacional de saúde", "carteirinha do sus"))))  # fmt: skip


def _electoral_clearance(rng: random.Random) -> Doc:
    issued = pools.date(rng)
    born = issued - _days(rng.randint(6700, 25_000))
    place = pools.address(rng, "br")
    codes = " ".join("".join(rng.choices("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+/", k=4)) for _ in range(4))  # fmt: skip
    parents = [pools.person(rng, "br", True).upper(), pools.person(rng, "br", False).upper()]
    text = page(
        rng.choice(("JUSTIÇA ELEITORAL\nTRIBUNAL SUPERIOR ELEITORAL", "JUSTIÇA ELEITORAL")) + "\nCERTIDÃO DE QUITAÇÃO ELEITORAL",
        rng.choice(
            (
                f"Certificamos que, até {_day(issued)}, a pessoa abaixo identificada está em dia com a Justiça Eleitoral.",
                "Consta do cadastro nacional, nesta data, que o(a) eleitor(a) abaixo não tem pendência com a Justiça Eleitoral.",
            )
        ),
        pools.columns([["Eleitor(a):", pools.person(rng, "br").upper()], ["Inscrição:", _voter_number(rng, place.state)], ["Zona:", pools.digits(rng, 3)], ["Seção:", pools.digits(rng, 4)], ["Município:", f"{place.city.upper()}/{place.state}"], ["Data de nascimento:", _day(born)], ["Domicílio desde:", _day(born + _days(rng.randint(5900, 6600)))], ["Filiação:", parents[0]], ["", parents[1]]]),
        maybe(rng, 0.8, "A quitação eleitoral reúne o gozo dos direitos políticos, o voto regular, o atendimento às convocações para mesário e a ausência de multa em aberto."),
        maybe(rng, 0.4, "Quem não votou e justificou no prazo também está quite."),
        f"Certidão emitida às {_clock(rng, 0, 23)} de {_day(issued)}",
        f"Código de validação: {codes}",
        rng.choice(("Documento gratuito, válido sem assinatura.", "Confira a autenticidade no site da Justiça Eleitoral com o código acima.")),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("quitacao eleitoral", "certidão quitação eleitoral", "certidao tse"))))  # fmt: skip


def _student_card(rng: random.Random) -> Doc:
    issued = _date_since(rng, dt.date(2021, 1, 1))
    school, course = rng.choice(
        (
            (f"Universidade {pools.brand(rng, 'br')}", rng.choice(("Enfermagem", "Direito", "Engenharia Civil", "Pedagogia", "Letras"))),
            (f"Escola Estadual {pools.brand(rng, 'br')}", "Ensino médio"),
            (f"Colégio {pools.brand(rng, 'br')}", "Ensino médio"),
            (f"Faculdade {pools.brand(rng, 'br')}", rng.choice(("Administração", "Educação Física", "Análise de Sistemas"))),
        )
    )  # fmt: skip
    young = course == "Ensino médio"
    born = issued - _days(rng.randint(5500, 6700) if young else rng.randint(6700, 11_000))
    place = pools.address(rng, "br")
    lines = [
        rng.choice(("CARTEIRA DE IDENTIFICAÇÃO ESTUDANTIL", "CIE - Carteira de Identificação Estudantil", "Documento Nacional do Estudante")),
        str(issued.year),
        rng.choice(("União dos Estudantes", "Diretório Central dos Estudantes", "Federação Estudantil")) + f" de {place.city}",
        f"Nome: {pools.person(rng, 'br').upper()}",
        f"Data de nascimento: {_day(born)}",
        f"CPF: {pools.cpf(rng)}",
        f"Instituição: {school}",
        f"Curso: {course}",
        f"Grau: {'Médio' if young else 'Superior'}",
        maybe(rng, 0.6, f"Matrícula: {pools.digits(rng, 8)}"),
        f"Validade: 31/03/{issued.year + 1}",
        f"Código de uso: {''.join(rng.choices('ABCDEFGHJKLMNPQRSTUVWXYZ23456789', k=8))}",
        maybe(rng, 0.6, "Válida em todo o território nacional. Lei nº 12.933/2013."),
        maybe(rng, 0.5, "Dá direito à meia-entrada em cinemas, teatros, shows e jogos."),
        maybe(rng, 0.4, "Autenticidade: aponte a câmera para o código QR."),
    ]  # fmt: skip
    text = "\n".join(line for line in lines if line)
    if rng.random() < 0.5:
        text = noise.ocr_noise(text, rng, rng.choice((0.01, 0.03)))
    return Doc(text, pools.filename(rng, _PT, rng.choice(("carteirinha estudante", "carteira estudantil", "CIE"))))  # fmt: skip


# --- manuals -------------------------------------------------------------------------------


def _car_seat_manual(rng: random.Random) -> Doc:
    maker, model = pools.brand(rng, "br"), f"{rng.choice(('Viagem', 'Conforto', 'Passeio'))} {rng.choice(('Plus', '360', 'Fix', 'Kids'))}"  # fmt: skip
    group, weight, facing = rng.choice(
        (
            ("0+ e 1", "do nascimento até 18 kg", True),
            ("1, 2 e 3", "de 9 a 36 kg", False),
            ("1", "de 9 a 18 kg", False),
        )
    )
    warnings = [
        *(
            [
                "Não use a cadeira em banco com airbag frontal ligado se a criança for de costas para o movimento."
            ]
            if facing
            else []
        ),
        "Leia tudo antes de instalar e guarde este manual dentro da capa da cadeira.",
        "Troque a cadeira depois de um acidente, mesmo que não haja dano visível.",
        "Não coloque almofadas, casacos grossos ou toalhas entre a criança e os cintos.",
        "Nunca deixe a criança sozinha no carro.",
        "Prenda malas e objetos soltos: numa freada eles machucam.",
    ]
    steps = [
        "Coloque a cadeira no banco de trás, encostada no encosto, sem folga.",
        "Passe o cinto do carro pelas guias " + ("azuis, com a criança de costas, ou vermelhas, de frente." if facing else "vermelhas, dos dois lados da base."),
        "Encaixe a fivela até ouvir o clique e puxe o cinto para tirar a sobra.",
        "Balance a cadeira pela base. Se ela andar mais de 2,5 cm, refaça a instalação.",
        "Prenda a alça superior no ponto de ancoragem do veículo, se houver.",
    ]  # fmt: skip
    harness = [
        "Afrouxe as tiras apertando o botão central e puxando as duas juntas.",
        "Sente a criança com as costas bem apoiadas.",
        f"Ajuste a altura das tiras: {'no nível do ombro ou logo abaixo, de costas; ' if facing else ''}no nível do ombro ou logo acima, de frente.",
        "Feche a fivela e puxe a tira de ajuste. Entre o cinto e o peito deve caber só um dedo.",
    ]
    text = page(
        f"{maker} Baby\nCadeira para automóvel {model}\nManual de instruções",
        f"Grupos {group} ({weight})" + maybe(rng, 0.6, "\nProduto certificado conforme a ABNT NBR 14400"),
        "ATENÇÃO\n" + "\n".join(f"- {one}" for one in rng.sample(warnings, rng.randint(3, 5))),
        maybe(rng, 0.6, "Partes da cadeira\n1 Encosto de cabeça    2 Tiras do ombro    3 Fivela    4 Botão de ajuste    5 Guias do cinto    6 Base"),
        "Como instalar no carro\n" + "\n".join(f"{number}. {step}" for number, step in enumerate(steps, 1)),
        "Como prender a criança\n" + "\n".join(f"{number}. {step}" for number, step in enumerate(harness, 1)),
        f"Reclinação\nA cadeira tem {rng.randint(3, 6)} posições. Puxe a alavanca da frente e deslize o assento.",
        "Limpeza\n" + rng.choice(("Retire a capa e lave à mão com sabão neutro. Seque à sombra. Não use alvejante nem ferro.", "A capa pode ir à máquina, em água fria, dentro de um saco. Limpe o plástico e a fivela com pano úmido.")),
        maybe(rng, 0.5, f"Garantia de {rng.choice((3, 6, 12))} meses contra defeito de fabricação. Atendimento: {pools.phone(rng, 'br')}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("manual cadeirinha", "cadeira auto manual", f"manual {model}"))))  # fmt: skip


def _printer_manual(rng: random.Random) -> Doc:
    maker = pools.brand(rng, "br")
    model = f"{rng.choice(('MX', 'JT', 'PR'))}-{rng.randrange(1100, 4900, 10)}"
    laser = rng.random() < 0.35
    supply = "toner" if laser else rng.choice(("cartucho", "tanque de tinta"))
    sections = [
        ("Colocar papel", "1. Puxe a bandeja para fora.\n2. Abra as guias e coloque até " + str(rng.choice((60, 100, 150, 250))) + " folhas, com o lado de impressão para baixo.\n3. Encoste as guias no papel, sem dobrar.\n4. Empurre a bandeja até travar."),
        ("Ligar à rede sem fio", "1. No painel, abra Configurações > Rede > Assistente.\n2. Escolha o nome da sua rede.\n3. Digite a senha com as setas e confirme em OK.\n4. Espere a luz azul parar de piscar."),
        (f"Trocar o {supply}", "1. Com a impressora ligada, abra a tampa da frente.\n2. " + ("Retire o conjunto e abaixe a trava verde para soltar o toner vazio." if laser else "Espere o carro parar no centro e solte a peça vazia.") + "\n3. Tire o lacre da peça nova e encaixe até ouvir um clique.\n4. Feche a tampa. A máquina se prepara por cerca de dois minutos."),
        ("Digitalizar", "1. Coloque o original virado para o vidro, no canto marcado.\n2. Aperte Digitalizar e escolha PDF ou imagem.\n3. Selecione o computador de destino e aperte Iniciar."),
        ("Tirar cópia", "1. Coloque o original no vidro.\n2. Escolha o número de cópias, de 1 a 99.\n3. Aperte Cópia em preto ou Cópia em cores."),
        ("Papel preso", "1. Desligue a máquina da tomada.\n2. Abra a tampa de trás e puxe o papel devagar, com as duas mãos.\n3. Confira se não ficou nenhum pedaço no rolo.\n4. Feche a tampa e ligue de novo."),
    ]  # fmt: skip
    if laser:
        sections[4] = ("Tirar cópia", "1. Coloque o original no vidro.\n2. Escolha o número de cópias, de 1 a 99.\n3. Aperte Cópia.")  # fmt: skip
    chosen = sections[:3] + rng.sample(sections[3:], rng.randint(1, 3))
    faults = [
        ["A impressão sai com listras", "Faça a limpeza " + ("do fio corona" if laser else "das cabeças") + " em Manutenção"],
        ["Aparece \"Sem papel\"", "Recoloque a pilha e confira as guias"],
        ["O computador não acha a impressora", "Desligue o roteador por um minuto e refaça a rede"],
        ["Folhas entram juntas", "Folheie o maço antes de colocar na bandeja"],
    ]  # fmt: skip
    text = page(
        f"{maker}\nMultifuncional {'a laser' if laser else 'jato de tinta'} {model}\n{rng.choice(('Guia do usuário', 'Manual do usuário', 'Manual básico'))}",
        maybe(rng, 0.6, "Conteúdo\n" + "\n".join(f"{title} {'.' * 20} {3 + 2 * index}" for index, (title, _) in enumerate(chosen))),
        maybe(rng, 0.7, "Segurança\nUse só o cabo que veio na caixa. Não coloque a máquina perto da janela nem de água." + (" As partes internas ficam muito quentes: espere dez minutos antes de mexer." if laser else "")),
        *(f"{title}\n{body}" for title, body in chosen),
        "Solução de problemas\n" + pools.columns([["Problema", "O que fazer"], *rng.sample(faults, rng.randint(2, 4))]),
        maybe(rng, 0.5, pools.columns([["Velocidade", f"{rng.randint(8, 34)} páginas por minuto"], ["Papel", "A4, carta e ofício"], ["Tensão", rng.choice(("127 V", "220 V", "Bivolt"))]])),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("manual impressora", f"manual {model}", "guia do usuario impressora"))))  # fmt: skip


def _apartment_manual(rng: random.Random) -> Doc:
    builder = f"{pools.brand(rng, 'br')} Construtora"
    building = f"{rng.choice(('Residencial', 'Edifício', 'Condomínio'))} {pools.brand(rng, 'br')}"
    place = pools.address(rng, "br")
    systems = [
        ("Instalação elétrica", "O quadro de luz fica atrás da porta da cozinha e cada disjuntor tem uma etiqueta. O chuveiro precisa de disjuntor próprio. Não troque um disjuntor que desarma por outro mais forte: o fio pode pegar fogo.", ("Apertar as conexões do quadro", "a cada ano", "eletricista")),
        ("Água e esgoto", "Os registros ficam atrás do vaso e embaixo da pia. Feche-os quando for viajar. Não jogue óleo, fio dental nem absorvente na rede.", ("Limpar sifões e ralos", "a cada seis meses", "morador")),
        ("Paredes e furos", "Esta é uma obra de alvenaria estrutural: nenhuma parede pode ser retirada ou aberta. Antes de furar, veja nos desenhos por onde passam os canos.", ("Repintar as paredes internas", "a cada três anos", "pintor")),
        ("Impermeabilização", "Banheiro, sacada e área de serviço têm uma manta embaixo do piso. Trocar o piso sem refazer a manta causa vazamento no vizinho.", ("Conferir o rejunte dos pisos", "a cada ano", "morador")),
        ("Esquadrias de alumínio", "Limpe com pano úmido e sabão neutro. Palha de aço e produtos ácidos mancham o acabamento.", ("Limpar os trilhos e os furos de drenagem", "a cada três meses", "morador")),
        ("Gás", "Só ligue o fogão com mangueira metálica ou certificada. A grade de ventilação da cozinha não pode ser fechada.", ("Verificar a mangueira e o registro", "a cada ano", "empresa especializada")),
    ]  # fmt: skip
    chosen = [systems[index] for index in sorted(rng.sample(range(6), rng.randint(3, 6)))]
    terms = [["Fechaduras e metais", "1 ano"], ["Rejunte e pintura", "2 anos"], ["Impermeabilização", "5 anos"], ["Estrutura do prédio", "5 anos"]]  # fmt: skip
    text = page(
        f"{builder.upper()}\n{rng.choice(('MANUAL DO PROPRIETÁRIO', 'Manual de Uso, Operação e Manutenção do Apartamento', 'MANUAL DO MORADOR'))}\n{building}\n{place.district} - {place.city}/{place.state}",
        rng.choice(("Parabéns pela casa nova. Aqui você encontra como usar cada parte do apartamento e o que fazer para que ele dure.", "Este manual explica o funcionamento do imóvel e os cuidados que cabem a quem mora nele. Entregue-o ao próximo morador.")),
        *(f"{number}. {title}\n{body}" for number, (title, body, _) in enumerate(chosen, 1)),
        "Programa de manutenção\n" + pools.columns([["O que fazer", "Quando", "Quem faz"], *(list(task) for _, _, task in chosen)]),
        maybe(rng, 0.7, "Prazos de garantia, contados da entrega das chaves\n" + pools.columns(terms)),
        "A garantia deixa de valer se houver reforma sem projeto ou se a manutenção não for feita.",
        maybe(rng, 0.5, f"Assistência técnica da construtora: {pools.phone(rng, 'br')}, em dias úteis, das 8h às 17h."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("manual do proprietario", "manual apartamento", f"manual {building}"))))  # fmt: skip


# --- reading -------------------------------------------------------------------------------


def _travel_guide(rng: random.Random) -> Doc:
    town = rng.choice(_TOWNS)
    founded, height, people = rng.randint(1740, 1910), rng.randrange(420, 1380, 10), rng.randrange(6_000, 48_000, 100)  # fmt: skip
    saint = rng.choice(("do Rosário", "da Penha", "de Santana", "das Mercês"))
    sights = [
        ("Centro velho", f"Comece pela praça da Matriz. A igreja {saint}, erguida em {founded + rng.randint(5, 40)}, tem o forro pintado por um artista que assinou apenas com as iniciais. Ao lado, o casarão da antiga câmara virou museu e guarda ferramentas, retratos e uma prensa que ainda funciona."),
        ("Cachoeira do Sino", f"São {_dec(rng.randint(12, 68) / 10)} km de caminhada leve, quase toda na sombra. O poço é fundo no meio e raso nas beiradas. Vá cedo: depois do meio-dia o sol sai do vale e a água fica gelada."),
        ("Mercado municipal", "O melhor café da manhã da cidade se toma de pé, no balcão do mercado: broa de fubá, queijo da serra e café coado na hora. Aos sábados há música de viola e fila para o pastel."),
        ("Mirante do Cruzeiro", f"A subida tem {rng.randint(180, 540)} degraus e vale cada um. De lá se veem o rio, os telhados e, nos dias limpos, a serra inteira. O pôr do sol junta gente com cadeira de praia e garrafa térmica."),
        ("Rota dos engenhos", "Quatro engenhos antigos abrem a porteira para quem quer ver a moagem. Em dois deles é possível almoçar no fogão a lenha, desde que se avise na véspera."),
        ("Estação e ferrovia", "O trem parou de passar há décadas, mas a estação foi restaurada. A sala de espera virou biblioteca e o leito dos trilhos, um caminho plano para bicicletas."),
    ]  # fmt: skip
    chosen = sights[:1] + rng.sample(sights[1:], rng.randint(3, 5))
    season = rng.choice(
        (
            "De maio a agosto chove pouco e as noites são frias: leve casaco. Entre dezembro e fevereiro as cachoeiras estão cheias, mas as estradas de terra podem fechar.",
            "A alta temporada vai de julho à festa da padroeira, em outubro. Quem prefere sossego encontra a cidade quase vazia em março.",
        )
    )
    text = page(
        f"{rng.choice(('Guia de viagem', 'Roteiros a pé', 'Guia do visitante'))}\n{town}\n{rng.choice(('O que ver em três dias', 'Caminhos, sabores e histórias', 'Um fim de semana na serra'))}",
        maybe(rng, 0.5, "Neste guia\n" + "\n".join(f"{title}    {4 + 3 * index}" for index, (title, _) in enumerate(chosen))),
        f"Uma cidade para andar devagar\nFundada em {founded} por tropeiros que buscavam um lugar para descansar os animais, {town} fica a {height} metros de altitude e tem cerca de {_thousands(people)} moradores. As ruas do centro seguem o desenho do rio, e por isso nenhuma é reta. O visitante apressado se irrita; o outro descobre que toda curva termina numa janela aberta, num quintal ou numa conversa.",
        *(f"{title}\n{body}" for title, body in chosen),
        f"Quando ir\n{season}",
        rng.choice(("Onde comer\nPeça o frango com ora-pro-nóbis e, de sobremesa, o doce de figo. As cozinhas fecham cedo durante a semana.", "Onde comer\nA comida é de roça: feijão tropeiro, couve, torresmo e carne de lata. Quase todo restaurante serve à vontade no domingo.")),
        maybe(rng, 0.6, f"Como chegar\nDe carro, são {rng.randint(90, 420)} km desde a capital, os últimos {rng.randint(8, 35)} em estrada sinuosa. Há dois ônibus por dia, um de manhã e outro à noite."),
        maybe(rng, 0.4, f"Textos de {pools.person(rng, 'br')}. Fotografias de {pools.person(rng, 'br')}."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice((f"guia {town}", "guia de viagem", "roteiros a pé"))))  # fmt: skip


def _chronicle(rng: random.Random) -> Doc:
    author = pools.person(rng, "br")
    street, neighbour = pools.address(rng, "br").street.split(",")[0], pools.person(rng, "br").split()[0]  # fmt: skip
    object_, title, detail = rng.choice(
        (
            ("guarda-chuva", "O guarda-chuva da firma", "preto, com uma vareta torta que apontava para o céu como quem pede a palavra"),
            ("banco de madeira", "O banco da esquina", "de ripas gastas, com o nome de um vereador que ninguém lembrava ter eleito"),
            ("relógio", "Dez para as quatro", "parado havia tantos anos que o bairro já marcava encontros pela hora errada"),
            ("rádio de pilha", "O rádio do portão", "de antena remendada com esparadrapo, sintonizado sempre na mesma estação"),
        )
    )  # fmt: skip
    opening = rng.choice(
        (
            f"Há uma hora da tarde em que a {street} desiste de ser rua e vira corredor de casa. As portas ficam abertas, os rádios conversam entre si e quem passa pede licença sem perceber.",
            f"Mudei-me para a {street} num dia de chuva, e só por isso reparei no que os moradores antigos já não viam.",
            f"Toda cidade grande guarda uma cidade pequena no bolso, e é preciso estar sem pressa para encontrá-la. A minha fica na {street}.",
        )
    )
    middles = [
        f"Foi ali que conheci o tal {object_}: {detail}. Perguntei de quem era. {neighbour}, que varria a calçada, respondeu que era de quem precisasse, e continuou varrendo, como se a resposta não tivesse nada de extraordinário.",
        "Passei a semana pensando naquilo. No escritório onde trabalho, até as canetas têm dono. Existe uma planilha das canetas. Alguém foi pago para fazê-la, e outra pessoa, para conferir.",
        f"No domingo, voltei disposto a entender o arranjo. {neighbour} me explicou com a paciência que se tem com os estrangeiros: ninguém combinou nada. Um dia deixaram, no outro usaram, no terceiro consertaram. Quando alguém perguntou pela regra, já era costume.",
        "Pensei em escrever ao jornal, mas o jornal sou eu, duas vezes por mês, neste canto de página. E o que eu diria? Que vi uma coisa funcionar sem chefe? O leitor ia pedir o endereço, e logo haveria uma placa, um horário e um cadeado.",
        "Minha avó dizia que o que é de todos só dura enquanto ninguém percebe. Ela falava da jabuticabeira do quintal, que alimentou três gerações de meninos até o dia em que puseram uma cerca. No ano seguinte, a árvore não deu fruta. Dizem que foi a seca.",
    ]  # fmt: skip
    ending = rng.choice(
        (
            f'Ontem o {object_} não estava lá. Ninguém se afligiu. "Deve estar servindo a alguém", disse {neighbour}. Fui para casa com a sensação de ter perdido uma discussão que nem comecei.',
            "Não descobri quem começou. Desconfio que a pergunta é que estava errada. Certas coisas não começam: a gente é que chega atrasado.",
            "Voltei a pé, devagar, e no caminho cumprimentei três desconhecidos. Dois responderam. É um começo, ou um costume.",
        )
    )
    chosen = [middles[0], *(one for one in middles[1:] if rng.random() < 0.75)]
    text = page(
        rng.choice((f"{title}\n{author}", f"CRÔNICAS DO BAIRRO\n{author}\n\n{title}", f"{author}\nPequenas demoras e outras crônicas\n\n{rng.randint(11, 140)}\n\n{title}")),
        opening,
        *chosen,
        ending,
        maybe(rng, 0.3, f"Do livro de crônicas publicado pela Editora {pools.brand(rng, 'br')}, {pools.date(rng).year}."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice((title, "cronicas", f"cronica {author.split()[0]}")), rng.choice(("pdf", "docx", "txt"))))  # fmt: skip


def _encyclopedia_article(rng: random.Random) -> Doc:
    # The birds are on no list: an article about a real one would need real measurements.
    name, latin, look = rng.choice(
        (
            ("Tico-do-brejal", "Paludornis minor", "dorso cinza-oliva, garganta branca e uma faixa escura sobre os olhos"),
            ("João-da-serra", "Montifurnia rufa", "plumagem ferrugínea, mais clara no ventre, e cauda curta de ponta negra"),
            ("Saíra-de-penacho", "Cristangara aurea", "coroa amarela eriçada, peito azul e asas pretas com reflexos verdes"),
            ("Curiango-anão", "Nyctipumilus brevis", "tons de marrom que imitam folhas secas e um colar branco quase escondido"),
        )
    )  # fmt: skip
    size, weight = rng.randint(11, 24), rng.randint(12, 68)
    eggs, brood = rng.randint(2, 5), rng.randint(13, 21)
    year, who = rng.randint(1820, 1935), pools.person(rng, "br").split()[-1]
    biome = rng.choice(("Mata Atlântica", "Cerrado", "Caatinga", "Pantanal"))
    sections = [
        ("Descrição", f"Mede cerca de {size} centímetros de comprimento e pesa em torno de {weight} gramas. Tem {look}. Macho e fêmea são parecidos; os jovens apresentam cores mais apagadas até a primeira muda. [2]"),
        ("Distribuição e habitat", f"Vive no {biome} e em áreas vizinhas, do nível do mar até {rng.randrange(700, 1900, 100)} metros. Prefere bordas de mata e capoeiras perto da água, mas se adapta a pomares e praças arborizadas. [3]" if biome in ("Cerrado", "Pantanal") else f"Vive na {biome} e em áreas vizinhas, do nível do mar até {rng.randrange(700, 1900, 100)} metros. Prefere bordas de mata e capoeiras perto da água, mas se adapta a pomares e praças arborizadas. [3]"),
        ("Alimentação", "Come insetos, aranhas e pequenas sementes, que procura no chão revirando folhas com o bico. Na estação seca inclui frutos na dieta e pode seguir bandos de outras espécies."),
        ("Reprodução", f"O casal constrói o ninho em conjunto, em cerca de duas semanas. A fêmea põe {eggs} ovos, chocados pelos dois durante {brood} dias. Os filhotes deixam o ninho com aproximadamente um mês e ainda recebem alimento por algum tempo. [4]"),
        ("Canto", "O canto é uma sequência de notas curtas que acelera no final, muitas vezes em dueto. É ouvido sobretudo ao amanhecer e depois da chuva."),
        ("Na cultura popular", "Em algumas regiões acredita-se que o canto perto da casa anuncia visita. A ave aparece em cantigas de roda e em nomes de fazendas."),
        ("Conservação", "A espécie não é considerada ameaçada, embora a perda de matas ciliares tenha reduzido populações locais. [5]"),
    ]  # fmt: skip
    chosen = [one for index, one in enumerate(sections) if index in (0, 1, 3) or rng.random() < 0.7]
    text = page(
        maybe(rng, 0.6, "Enciclopédia Livre das Aves\nPágina principal    Artigo    Discussão    Ler    Editar    Ver histórico"),
        f"{name}\nOrigem: Wiki das Aves, a enciclopédia livre.",
        maybe(rng, 0.6, pools.columns([["Reino:", "Animalia"], ["Classe:", "Aves"], ["Ordem:", "Passeriformes" if name != "Curiango-anão" else "Caprimulgiformes"], ["Espécie:", latin]])),
        f"O {name.lower()} ({latin}) é uma ave encontrada no Brasil, descrita em {year} pelo naturalista {who}. É conhecida também por outros nomes, conforme a região. [1]" if not name.startswith("Saíra") else f"A {name.lower()} ({latin}) é uma ave encontrada no Brasil, descrita em {year} pelo naturalista {who}. É conhecida também por outros nomes, conforme a região. [1]",
        maybe(rng, 0.5, "Índice\n" + "\n".join(f"{number} {title}" for number, (title, _) in enumerate(chosen, 1))),
        *(f"{title} [editar]\n{body}" for title, body in chosen),
        "Referências\n" + "\n".join(f"{number}. {pools.person(rng, 'br').split()[-1].upper()}, {rng.choice('ABCDEFGLMR')}. {work}. {pools.brand(rng, 'br')}: {rng.randint(1978, 2018)}." for number, work in enumerate(("Aves do campo e da mata", "Guia de identificação de aves", "Distribuição das aves brasileiras", "Ninhos e ovos", "Lista comentada de espécies"), 1)),
        maybe(rng, 0.6, f"Esta página foi editada pela última vez às {_clock(rng, 0, 23)} de {_long(pools.date(rng))}."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice((name, f"{name} - enciclopedia", "artigo aves")), rng.choice(("pdf", "html"))))  # fmt: skip


# --- triage --------------------------------------------------------------------------------


def _diet_plan(rng: random.Random) -> Doc:
    day = pools.date(rng)
    meals = [
        ("Café da manhã", "07:00", ("1 pão francês sem miolo ou 2 fatias de pão integral", "2 ovos mexidos", "1 fatia média de mamão", "Café sem açúcar", "1 copo de leite desnatado", "1 colher de sopa de aveia")),
        ("Lanche da manhã", "10:00", ("1 fruta da época", "5 castanhas", "1 iogurte natural")),
        ("Almoço", "12:30", ("4 colheres de sopa de arroz integral", "1 concha de feijão", "1 filé de frango ou peixe do tamanho da palma da mão", "Salada de folhas à vontade", "Legumes cozidos, meio prato", "1 fio de azeite")),
        ("Lanche da tarde", "16:00", ("1 tapioca pequena com queijo branco", "1 banana com canela", "1 vitamina de abacate sem açúcar")),
        ("Jantar", "19:30", ("Sopa de legumes com carne magra", "Omelete de 2 ovos com espinafre", "Salada crua", "2 colheres de sopa de arroz")),
        ("Ceia", "21:30", ("Chá de camomila", "1 fatia fina de queijo branco")),
    ]  # fmt: skip
    blocks = [f"{name} ({hour})\n" + "\n".join(f"- {food}" for food in rng.sample(foods, rng.randint(2, len(foods)))) for name, hour, foods in meals if name in ("Café da manhã", "Almoço", "Jantar") or rng.random() < 0.7]  # fmt: skip
    text = page(
        rng.choice(("PLANO ALIMENTAR", "Orientação nutricional", "Plano alimentar individual")),
        f"Paciente: {pools.person(rng, 'br')}\nData: {_day(day)}\nObjetivo: {rng.choice(('perda de peso', 'controle da glicemia', 'ganho de massa muscular', 'redução do colesterol'))}",
        maybe(rng, 0.5, f"Peso {_dec(rng.randint(520, 1100) / 10)} kg    Altura 1,{rng.randint(50, 92)} m    Meta de energia {_thousands(rng.randrange(1400, 2600, 50))} kcal"),
        *blocks,
        maybe(rng, 0.7, "Trocas possíveis\n1 pão francês = 3 colheres de tapioca = 1 fatia de cuscuz\n1 concha de feijão = 1 concha de lentilha ou grão-de-bico\n1 filé = 2 ovos = 3 colheres de carne moída"),
        "Recomendações\n" + "\n".join(f"- {tip}" for tip in rng.sample(("Beba pelo menos 2 litros de água por dia.", "Evite refrigerante, embutido e fritura.", "Coma devagar e longe da televisão.", "Uma refeição livre por semana.", "Prefira temperos naturais ao caldo pronto."), rng.randint(2, 4))),
        f"{pools.person(rng, 'br')}\nNutricionista - CRN 9{pools.digits(rng, 4)}",
        maybe(rng, 0.5, f"Retorno em {rng.choice((30, 45, 60))} dias."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("plano alimentar", "dieta", "cardapio nutricionista")), rng.choice(("pdf", "pdf", "docx"))))  # fmt: skip


def _ultrasound_report(rng: random.Random) -> Doc:
    day = pools.date(rng)
    fatty = rng.random() < 0.4
    exam, findings, conclusions = rng.choice(
        (
            (
                "ULTRASSONOGRAFIA DE ABDOME TOTAL",
                (
                    f"Fígado de dimensões normais, contornos regulares e {'ecogenicidade difusamente aumentada, em grau leve' if fatty else 'ecotextura homogênea'}.",
                    "Vesícula biliar distendida, de paredes finas, sem cálculos.",
                    "Vias biliares sem dilatação.",
                    f"Baço homogêneo, medindo {_dec(rng.randint(82, 118) / 10)} cm no maior eixo.",
                    f"Rim direito com {_dec(rng.randint(95, 118) / 10)} cm e rim esquerdo com {_dec(rng.randint(95, 118) / 10)} cm, sem dilatação.",
                    "Pâncreas parcialmente encoberto por gases.",
                    "Bexiga cheia, de conteúdo anecoico.",
                ),
                ("Sinais de esteatose hepática leve." if fatty else "Exame dentro dos limites da normalidade.",),
            ),
            (
                "ULTRASSONOGRAFIA DA TIREOIDE",
                (
                    f"Lobo direito medindo {_dec(rng.randint(38, 56) / 10)} x {_dec(rng.randint(12, 20) / 10)} x {_dec(rng.randint(11, 19) / 10)} cm.",
                    f"Lobo esquerdo medindo {_dec(rng.randint(38, 56) / 10)} x {_dec(rng.randint(12, 20) / 10)} x {_dec(rng.randint(11, 19) / 10)} cm.",
                    f"Istmo com {_dec(rng.randint(20, 42) / 10)} mm de espessura.",
                    "Parênquima de ecotextura homogênea.",
                    f"Nódulo sólido, isoecoico, de margens regulares, com {_dec(rng.randint(3, 14) / 10)} cm, no lobo direito.",
                    "Linfonodos cervicais de aspecto habitual.",
                ),
                ("Nódulo tireoidiano de baixa suspeição. Sugere-se controle anual.", "Tireoide de volume normal, com nódulo de aspecto benigno."),
            ),
            (
                "ULTRASSONOGRAFIA DO OMBRO DIREITO",
                (
                    "Tendão do supraespinhal espessado e hipoecoico, sem sinais de ruptura.",
                    "Tendões do infraespinhal e do subescapular íntegros.",
                    "Cabo longo do bíceps em posição habitual.",
                    f"Bursa subacromial com {_dec(rng.randint(15, 38) / 10)} mm de espessura.",
                    "Articulação acromioclavicular sem alterações.",
                ),
                ("Tendinopatia do supraespinhal.", "Tendinopatia do supraespinhal e bursite leve."),
            ),
        )
    )  # fmt: skip
    asked = pools.person(rng, "br")
    clinic = f"{pools.brand(rng, 'br')} Diagnóstico por Imagem"
    text = page(
        clinic,
        pools.columns([["Paciente:", pools.person(rng, "br").upper()], ["Idade:", f"{rng.randint(19, 86)} anos"], ["Data do exame:", _day(day)], ["Médico(a) solicitante:", f"Dr(a). {asked}"], *([["Convênio:", "Particular"]] if rng.random() < 0.3 else [])]),
        exam,
        maybe(rng, 0.6, "Técnica\nExame realizado em tempo real, com transdutor multifrequencial."),
        maybe(rng, 0.4, f"Indicação clínica\n{rng.choice(('Dor há três semanas.', 'Rotina.', 'Acompanhamento.'))}"),
        "Relatório\n" + "\n".join(findings),
        f"{rng.choice(('Impressão diagnóstica', 'Conclusão', 'Opinião'))}\n{rng.choice(conclusions)}",
        f"Dr(a). {pools.person(rng, 'br')}\nMédico(a) radiologista - CRM {rng.choice(('SP', 'MG', 'BA', 'PR'))} 9{pools.digits(rng, 5)}",
        maybe(rng, 0.5, "Este resultado deve ser avaliado pelo médico que pediu o exame, junto com o quadro clínico."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("ultrassom", "laudo ultrassonografia", "laudo us"))))  # fmt: skip


def _vacation_notice(rng: random.Random) -> Doc:
    start = pools.date(rng)
    start += _days(-start.weekday() % 7)
    length = rng.choice((30, 30, 20, 15))
    notice = _weekday(start - _days(rng.randint(33, 45)))
    earned_end = start - _days(rng.randint(20, 330))
    if (earned_end.month, earned_end.day) == (2, 28):
        earned_end -= _days(1)
    earned_start = (earned_end + _days(1)).replace(year=earned_end.year - 1)
    if (earned_end.month, earned_end.day) == (12, 31):
        earned_start = dt.date(earned_end.year, 1, 1)
    worker = pools.person(rng, "br")
    firm, place = pools.company(rng, "br"), pools.address(rng, "br")
    body = rng.choice(
        (
            "Comunicamos que suas férias serão concedidas conforme o quadro abaixo. Pedimos que passe suas tarefas ao colega do setor até a véspera e que traga a carteira de trabalho, caso ainda seja em papel, para a anotação.",
            "Em cumprimento ao artigo 135 da CLT, avisamos com a antecedência mínima de trinta dias que você entrará em férias na data indicada a seguir.",
        )
    )
    rows = [
        ["Período aquisitivo", f"{_day(earned_start)} a {_day(earned_end)}"],
        ["Período de gozo", f"{_day(start)} a {_day(start + _days(length - 1))}"],
        ["Dias de descanso", str(length)],
        ["Abono pecuniário", "Sim, 10 dias" if length == 20 else "Não"],
        ["Retorno ao trabalho", _day(_weekday(start + _days(length)))],
    ]
    text = page(
        f"{firm}\nCNPJ {pools.cnpj(rng)}\nRecursos Humanos",
        rng.choice(("AVISO DE FÉRIAS", "AVISO PRÉVIO DE FÉRIAS", "COMUNICADO DE FÉRIAS")),
        f"Ao(À) Sr(a). {worker}\nSetor: {rng.choice(('Expedição', 'Vendas', 'Financeiro', 'Produção', 'Atendimento'))}" + maybe(rng, 0.5, f"\nMatrícula: {pools.digits(rng, 5)}"),
        body,
        pools.columns(rows),
        maybe(rng, 0.5, "Este aviso não é recibo. O comprovante do depósito será entregue em separado, até dois dias antes do início do descanso."),
        maybe(rng, 0.4, "Boas férias!"),
        f"{place.city}, {_long(notice)}",
        pools.side_by_side(f"______________________\n{firm}", f"______________________\nCiente: {worker}\nData: ____/____/______"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("aviso de ferias", "férias", f"aviso ferias {worker.split()[0]}")), rng.choice(("pdf", "docx"))))  # fmt: skip


def _school_trip(rng: random.Random) -> Doc:
    sent = pools.date(rng)
    while sent.month in (1, 6, 7, 11, 12):  # no trip leaves during the holidays
        sent = pools.date(rng)
    trip = sent + _days(rng.randint(8, 25))
    trip += _days((3 - trip.weekday()) % 7)
    place, why = rng.choice(
        (
            ("Museu de Ciências", "ver de perto o que estudamos sobre o sistema solar"),
            ("Jardim Botânico", "observar as plantas do nosso projeto de meio ambiente"),
            ("Zoológico Municipal", "conhecer os animais que desenhamos em sala"),
            ("Fazendinha Pedagógica", "colher verduras e ver como se tira o leite"),
            ("Teatro da Cidade", "assistir à peça do livro que a turma leu"),
        )
    )
    grade = f"{rng.randint(1, 5)}º ano {rng.choice('ABC')}"
    out = rng.randrange(435, 530, 5)
    bring = rng.sample(("lanche e garrafa de água", "boné e protetor solar", "agasalho", "crachá com nome e telefone", "caderno e lápis"), rng.randint(2, 4))  # fmt: skip
    text = page(
        f"{rng.choice(('Escola Municipal', 'Escola Estadual', 'Colégio'))} {pools.brand(rng, 'br')}",
        rng.choice(("BILHETE AOS RESPONSÁVEIS", "Comunicado às famílias", "AUTORIZAÇÃO PARA PASSEIO")),
        f"{rng.choice(('Senhores pais,', 'Queridas famílias,', 'Senhores responsáveis,'))}",
        f"No dia {_long(trip)}, {_WEEKDAYS[trip.weekday()]}, a turma do {grade} vai ao {place} para {why}." if place != "Fazendinha Pedagógica" else f"No dia {_long(trip)}, {_WEEKDAYS[trip.weekday()]}, a turma do {grade} vai à {place} para {why}.",
        f"Saída da escola: {_minutes(out)}\nVolta prevista: {_minutes(out + rng.randrange(210, 331, 5))}\nTransporte: ônibus fretado, com cinto em todos os lugares\nAcompanham: prof(a). {pools.person(rng, 'br')} e mais {rng.randint(2, 4)} adultos",
        "Cada aluno deve trazer:\n" + "\n".join(f"- {one}" for one in bring),
        maybe(rng, 0.5, "O passeio é gratuito. Não é preciso mandar dinheiro."),
        f"Só embarca quem devolver o bilhete assinado até {_day(trip - _days(rng.randint(2, 5)))}. Quem não for terá aula normal.",
        maybe(rng, 0.7, "Avise a escola se a criança enjoa em viagem, toma remédio ou tem alergia."),
        "- - - - - - - - - - - - - - - - - - - - - - -",
        f"Eu, ______________________________, autorizo ______________________________, do {grade}, a participar do passeio.\nTelefone para emergência: ______________________\nAssinatura: ______________________",
        maybe(rng, 0.4, f"Coordenação pedagógica, {_day(sent)}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("bilhete passeio", "autorizacao passeio escolar", "comunicado escola")), rng.choice(("pdf", "docx"))))  # fmt: skip


def _shift_roster(rng: random.Random) -> Doc:
    month = pools.date_text(pools.date(rng), "br", "month")
    place = rng.choice(("Enfermaria", "Recepção", "Portaria", "Cozinha", "Loja do shopping", "Central de atendimento"))  # fmt: skip
    cells = [
        f"{rng.choice(('Escala de trabalho', 'Escala mensal', 'ESCALA DE PLANTÃO'))} - {month}",
        f"Setor: {place}",
        rng.choice(("Colaborador", "Funcionário", "Nome")),
        "Função",
        *rng.choice((("Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"), ("SEG", "TER", "QUA", "QUI", "SEX", "SÁB", "DOM"))),
    ]  # fmt: skip
    jobs = {"Enfermaria": ("Enfermeira", "Técnico de enfermagem"), "Cozinha": ("Cozinheiro", "Auxiliar"), "Portaria": ("Porteiro", "Vigia")}.get(place, ("Atendente", "Líder de turno"))  # fmt: skip
    codes = ("M", "T", "N", "Folga", *rng.sample(("Férias", "Plantão 12h", "Banco de horas", "Atestado"), rng.randint(1, 3)))  # fmt: skip
    seen = list(codes)
    for index, name in enumerate(_people(rng, rng.randint(6, 14))):
        cells.append(name)
        if index < len(jobs):
            cells.append(jobs[index])
        # The office reader gives each distinct cell once, so a code shows where it first appears.
        for _ in range(rng.randint(0, 3)):
            if seen:
                cells.append(seen.pop(0))
    cells += seen
    cells += [
        "Legenda",
        *rng.choice(
            (
                ("M = manhã, 06h às 14h", "T = tarde, 14h às 22h", "N = noite, 22h às 06h"),
                ("M = manhã, 07h às 13h", "T = tarde, 13h às 19h", "N = noite, 19h às 07h"),
            )
        ),
        maybe(rng, 0.7, "Trocas de turno só com aviso de 48 horas e com o acordo dos dois colegas"),
        maybe(rng, 0.5, f"Responsável pela escala: {pools.person(rng, 'br')}"),
        maybe(rng, 0.4, "Feriado"),
    ]
    text = "\n".join(cell for cell in cells if cell)
    return Doc(text, pools.filename(rng, _PT, rng.choice(("escala", f"escala {month}", "escala de plantão")), "xlsx"))  # fmt: skip


def _restaurant_menu(rng: random.Random) -> Doc:
    kinds = {
        "Entradas": (("Bolinho de bacalhau", "seis unidades, com limão"), ("Caldinho de feijão", "com torresmo e cheiro-verde"), ("Pastel de queijo", "quatro unidades"), ("Mandioca frita", "com manteiga de garrafa")),
        "Pratos principais": (("Moqueca de peixe", "arroz, pirão e farofa de dendê; serve duas pessoas"), ("Picanha na chapa", "arroz, vinagrete e batata"), ("Galinha ao molho pardo", "com quiabo e angu"), ("Baião de dois", "com carne de sol e queijo coalho"), ("Risoto de cogumelos", "opção vegetariana")),
        "Massas": (("Talharim ao sugo", "molho da casa"), ("Ravióli de ricota", "com manteiga e sálvia"), ("Espaguete ao alho e óleo", "com pimenta")),
        "Sobremesas": (("Pudim de leite", ""), ("Romeu e Julieta", "queijo e goiabada quente"), ("Mousse de maracujá", ""), ("Sorvete", "duas bolas")),
        "Bebidas": (("Suco natural", "laranja, abacaxi ou acerola"), ("Refrigerante lata", ""), ("Caipirinha", "limão ou caju"), ("Cerveja 600 ml", ""), ("Café coado", "")),
    }  # fmt: skip
    base = {"Entradas": 2200, "Pratos principais": 5200, "Massas": 4400, "Sobremesas": 1500, "Bebidas": 1000}  # fmt: skip
    drinks = {
        "Refrigerante lata": 600,
        "Caipirinha": 1800,
        "Cerveja 600 ml": 1300,
        "Café coado": 400,
    }
    blocks = []
    for kind, dishes in kinds.items():
        if kind == "Massas" and rng.random() < 0.4:
            continue
        rows = []
        for dish, about in rng.sample(dishes, rng.randint(2, len(dishes))):
            least = drinks.get(dish, base[kind])
            price = least + rng.randrange(0, least // 2, 100)
            rows.append([dish, _bare(price)])
            if about:
                rows.append([f"  {about}"])
        blocks.append(f"{kind.upper()}\n" + pools.columns(rows, align="lr"))
    place = pools.address(rng, "br")
    text = page(
        f"{rng.choice(('Restaurante', 'Cantina', 'Bar e Restaurante'))} {pools.brand(rng, 'br')}\n{rng.choice(('CARDÁPIO', 'Cardápio', 'Menu'))}",
        maybe(rng, 0.4, "Comida caseira desde " + str(rng.randint(1962, 2015))),
        *blocks,
        maybe(rng, 0.6, "Preços em reais. A taxa de serviço de 10% é opcional."),
        maybe(rng, 0.6, "Tem alergia? Avise o garçom. Nossa cozinha usa glúten, leite, ovos, amendoim e frutos do mar."),
        maybe(rng, 0.5, "Aberto de terça a domingo, das 11h30 às 15h e das 18h às 23h"),
        maybe(rng, 0.5, f"{place.street} - {place.district}, {place.city}\nReservas: {pools.phone(rng, 'br')}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("cardapio", "cardápio restaurante", "menu"))))  # fmt: skip


def _bus_timetable(rng: random.Random) -> Doc:
    line, ends = f"{rng.randint(100, 899)}", rng.sample(("Terminal Central", "Jardim das Flores", "Hospital Regional", "Vila Nova", "Distrito Industrial", "Universidade", "Rodoviária", "Parque dos Ipês"), 2)  # fmt: skip

    def departures(gap: int) -> list[str]:
        minute, times = rng.randint(4 * 60 + 40, 6 * 60 + 10), []
        while minute < 23 * 60 + 30:
            times.append(_minutes(minute))
            busy = 6 * 60 <= minute < 9 * 60 or 16 * 60 + 30 <= minute < 19 * 60
            minute += gap * (2 if busy else 3) // 3 + rng.randint(-2, 4)
        return times

    def grid(times: list[str]) -> str:
        return "\n".join("  ".join(times[at : at + 8]) for at in range(0, len(times), 8))

    gap = rng.choice((25, 35, 50))
    blocks = []
    for days, factor in (("DIAS ÚTEIS", 1), ("SÁBADOS", 2), ("DOMINGOS E FERIADOS", 3)):
        for end in ends:
            blocks.append(f"{days} - Saídas: {end}\n{grid(departures(gap * factor))}")
    if rng.random() < 0.4:
        blocks = blocks[:4]
    text = page(
        rng.choice((f"Prefeitura Municipal de {rng.choice(_TOWNS)}", f"Viação {pools.brand(rng, 'br')}", f"{pools.brand(rng, 'br')} Transporte Coletivo")) + "\nHORÁRIO DE ÔNIBUS",
        f"Linha {line} - {ends[0]} / {ends[1]}" + maybe(rng, 0.5, f"\nVia {rng.choice(('Avenida Brasil', 'Centro', 'Mercado Municipal'))}"),
        f"Em vigor a partir de {_day(pools.date(rng))}",
        *blocks,
        maybe(rng, 0.6, "Os horários são de saída do ponto inicial e podem atrasar com chuva ou trânsito."),
        maybe(rng, 0.5, f"Viagens das {_minutes(rng.randrange(360, 480, 5))} e das {_minutes(rng.randrange(1020, 1140, 5))}: ônibus com elevador para cadeira de rodas."),
        maybe(rng, 0.4, f"Tempo de percurso: {rng.randint(25, 70)} minutos"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice((f"horario onibus {line}", "horários linha", f"linha {line}"))))  # fmt: skip


def _assembly_call(rng: random.Random) -> Doc:
    sent = pools.date(rng)
    day = _weekday(sent + _days(rng.randint(10, 25)))
    building = f"Condomínio {rng.choice(('Residencial', 'Edifício'))} {pools.brand(rng, 'br')}"
    place, kind = pools.address(rng, "br"), rng.choice(("ORDINÁRIA", "EXTRAORDINÁRIA"))
    first = rng.choice((19 * 60, 19 * 60 + 30, 20 * 60))
    usual = ["Prestação de contas do ano anterior", "Previsão orçamentária para o próximo ano", "Eleição de síndico, subsíndico e conselho"]  # fmt: skip
    special = ["Obra de recuperação da fachada", "Troca do portão da garagem", "Regras para aluguel por temporada", "Individualização dos medidores de água", "Instalação de câmeras nas áreas comuns", "Uso do salão de festas"]  # fmt: skip
    agenda = [*usual, rng.choice(special)] if kind == "ORDINÁRIA" else rng.sample(special, rng.randint(1, 3))  # fmt: skip
    agenda.append("Assuntos gerais")
    text = page(
        f"{building.upper()}\nCNPJ {pools.cnpj(rng)}\n{', '.join(place.street.split(', ')[:2])}, {place.city}/{place.state}",
        f"{rng.choice(('EDITAL DE CONVOCAÇÃO', 'CONVOCAÇÃO'))}\nASSEMBLEIA GERAL {kind}",
        rng.choice(("Senhores condôminos,", "Prezados moradores e proprietários,", "Ficam convocados todos os condôminos:")),
        f"O(A) síndico(a) convida para a assembleia que será realizada em {_long(day)}, {_WEEKDAYS[day.weekday()]}, {rng.choice(('no salão de festas', 'no hall do bloco A', 'por videoconferência, com o link enviado por e-mail'))}, às {_minutes(first)} em primeira convocação, com a presença de mais da metade das unidades, ou às {_minutes(first + 30)} em segunda convocação, com qualquer número.",
        "Ordem do dia\n" + "\n".join(f"{number}) {item}" for number, item in enumerate(agenda, 1)),
        "\n".join(one for one in ("Quem não puder vir pode mandar representante com procuração assinada." if rng.random() < 0.8 else "", "Unidades com quotas em atraso participam, mas não votam." if rng.random() < 0.6 else "", "O que for decidido vale também para quem faltar." if rng.random() < 0.6 else "") if one),
        f"{place.city}, {_long(sent)}",
        f"{pools.person(rng, 'br')}\nSíndico(a)",
        maybe(rng, 0.4, f"Administradora {pools.brand(rng, 'br')} - {pools.phone(rng, 'br')}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("convocacao assembleia", "edital assembleia", "convocação condomínio")), rng.choice(("pdf", "pdf", "docx"))))  # fmt: skip


def _exam_ranking(rng: random.Random) -> Doc:
    town, year = rng.choice(_TOWNS), pools.date(rng).year
    job, vacancies = rng.choice((("Agente Administrativo", 12), ("Professor de Educação Infantil", 20), ("Motorista", 6), ("Técnico em Enfermagem", 15), ("Guarda Municipal", 10)))  # fmt: skip
    second = rng.choice(("Títulos", "Redação", "Prova prática"))
    scores = []
    for name in _people(rng, rng.randint(14, 30)):
        written = rng.randrange(500, 960, 25)
        extra = rng.randrange(0 if second == "Títulos" else 50, 110, 10)
        scores.append((written + extra, written, extra, name, pools.digits(rng, 6)))
    scores.sort(reverse=True)
    vacancies = min(vacancies, len(scores) - 4)
    rows = [["Class.", "Inscrição", "Candidato", "Objetiva", second, "Total", "Situação"]]
    for rank, (total, written, extra, name, number) in enumerate(scores, 1):
        rows.append([str(rank), number, name.upper(), _dec(written / 10, 2), _dec(extra / 10, 2), _dec(total / 10, 2), "Classificado" if rank <= vacancies else "Cadastro reserva"])  # fmt: skip
    text = page(
        f"PREFEITURA MUNICIPAL DE {town.upper()}\nCONCURSO PÚBLICO - EDITAL Nº {rng.randint(1, 9):02d}/{year}",
        rng.choice(("RESULTADO FINAL", "CLASSIFICAÇÃO FINAL", "Lista de classificação final")) + maybe(rng, 0.4, " - AMPLA CONCORRÊNCIA"),
        f"Cargo: {job}\nVagas: {vacancies}",
        pools.columns(rows, align="rllrrrl"),
        maybe(rng, 0.7, "Critérios de desempate: maior idade, maior nota em Língua Portuguesa e maior nota em Conhecimentos Específicos."),
        maybe(rng, 0.5, f"Prazo para recurso: dois dias úteis. Resultado homologado pela Comissão do Concurso em {_day(dt.date(year, rng.randint(1, 12), rng.randint(1, 28)))}."),
        f"Organização: Instituto {pools.brand(rng, 'br')}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("classificacao final", "resultado concurso", f"resultado {job}"))))  # fmt: skip


TEMPLATES = [
    Template(id="pt/receipts/health-receipt", lang="pt", category="receipts", imitates="recibo eletrônico de serviço de saúde emitido pelo profissional", hard=False, held_out=True, render=_health_receipt),
    Template(id="pt/receipts/food-delivery-order", lang="pt", category="receipts", imitates="resumo de pedido de comida por aplicativo, já entregue e pago", hard=False, held_out=True, render=_delivery_order),
    Template(id="pt/receipts/card-machine-slip", lang="pt", category="receipts", imitates="via do cliente da maquininha de cartão, fotografada, com ruído de OCR", hard=True, held_out=True, render=_card_slip),
    Template(id="pt/bills/gas", lang="pt", category="bills", imitates="conta de gás canalizado com leitura do medidor", hard=False, held_out=True, render=_gas_bill),
    Template(id="pt/bills/vehicle-tax", lang="pt", category="bills", imitates="guia do IPVA com cota única e parcelas", hard=False, held_out=True, render=_vehicle_tax),
    Template(id="pt/bills/exam-fee-slip", lang="pt", category="bills", imitates="guia GRU da taxa de inscrição em concurso ou seleção", hard=True, held_out=True, render=_exam_fee_slip),
    Template(id="pt/statements/private-pension", lang="pt", category="statements", imitates="extrato periódico de plano de previdência privada", hard=False, held_out=True, render=_private_pension),
    Template(id="pt/statements/airline-miles", lang="pt", category="statements", imitates="extrato de pontos de programa de fidelidade de companhia aérea", hard=True, held_out=True, render=_airline_miles),
    Template(id="pt/statements/benefit-credit-history", lang="pt", category="statements", imitates="histórico de créditos de benefício do INSS", hard=True, held_out=True, render=_benefit_history),
    Template(id="pt/contracts/payroll-loan", lang="pt", category="contracts", imitates="contrato de empréstimo consignado com quadro de valores", hard=True, held_out=True, render=_payroll_loan),
    Template(id="pt/contracts/trial-employment", lang="pt", category="contracts", imitates="contrato de trabalho por experiência", hard=False, held_out=True, render=_trial_employment),
    Template(id="pt/contracts/event-photography", lang="pt", category="contracts", imitates="contrato de cobertura fotográfica de festa ou casamento", hard=False, held_out=True, render=_event_photography),
    Template(id="pt/identity/health-card", lang="pt", category="identity", imitates="Cartão Nacional de Saúde impresso ou digitalizado", hard=False, held_out=True, render=_health_card),
    Template(id="pt/identity/electoral-clearance", lang="pt", category="identity", imitates="certidão de quitação eleitoral emitida pela internet", hard=True, held_out=True, render=_electoral_clearance),
    Template(id="pt/identity/student-card", lang="pt", category="identity", imitates="carteira de identificação estudantil para meia-entrada", hard=True, held_out=True, render=_student_card),
    Template(id="pt/manuals/child-car-seat", lang="pt", category="manuals", imitates="manual de cadeirinha infantil para carro", hard=False, held_out=True, render=_car_seat_manual),
    Template(id="pt/manuals/printer", lang="pt", category="manuals", imitates="guia do usuário de impressora multifuncional", hard=False, held_out=True, render=_printer_manual),
    Template(id="pt/manuals/apartment-owner", lang="pt", category="manuals", imitates="manual do proprietário de apartamento novo", hard=True, held_out=True, render=_apartment_manual),
    Template(id="pt/reading/travel-guide", lang="pt", category="reading", imitates="guia turístico de uma cidade pequena", hard=True, held_out=True, render=_travel_guide),
    Template(id="pt/reading/chronicle", lang="pt", category="reading", imitates="crônica de livro ou de jornal", hard=False, held_out=True, render=_chronicle),
    Template(id="pt/reading/encyclopedia-article", lang="pt", category="reading", imitates="verbete de enciclopédia na internet sobre uma ave", hard=True, held_out=True, render=_encyclopedia_article),
    Template(id="pt/triage/diet-plan", lang="pt", category=TRIAGE, imitates="plano alimentar entregue por nutricionista", hard=False, held_out=True, render=_diet_plan),
    Template(id="pt/triage/ultrasound-report", lang="pt", category=TRIAGE, imitates="laudo de ultrassonografia", hard=False, held_out=True, render=_ultrasound_report),
    Template(id="pt/triage/vacation-notice", lang="pt", category=TRIAGE, imitates="aviso de férias entregue pela empresa", hard=True, held_out=True, render=_vacation_notice),
    Template(id="pt/triage/school-trip-note", lang="pt", category=TRIAGE, imitates="bilhete da escola com autorização de passeio", hard=True, held_out=True, render=_school_trip),
    Template(id="pt/triage/shift-roster", lang="pt", category=TRIAGE, imitates="planilha de escala de turnos, só com os textos das células", hard=True, held_out=True, render=_shift_roster),
    Template(id="pt/triage/restaurant-menu", lang="pt", category=TRIAGE, imitates="cardápio de restaurante com preços", hard=True, held_out=True, render=_restaurant_menu),
    Template(id="pt/triage/bus-timetable", lang="pt", category=TRIAGE, imitates="tabela de horários de linha de ônibus", hard=False, held_out=True, render=_bus_timetable),
    Template(id="pt/triage/assembly-call", lang="pt", category=TRIAGE, imitates="edital de convocação de assembleia de condomínio", hard=True, held_out=True, render=_assembly_call),
    Template(id="pt/triage/exam-ranking", lang="pt", category=TRIAGE, imitates="lista de classificação final de concurso público", hard=False, held_out=True, render=_exam_ranking),
]  # fmt: skip
