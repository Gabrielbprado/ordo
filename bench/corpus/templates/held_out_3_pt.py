"""Brazilian Portuguese documents held out, third set: for scoring, never for tuning.

If you write a classifier, its keywords or its thresholds, do not read this module.  It was
written after the first two held-out sets had been used to score one, so that the next score
has documents nobody has been marked on.  `python -m bench.score --held-out held_out_3`
scores this set alone.  See "The criterion" in bench/README.md.
"""

from __future__ import annotations

import datetime as dt
import random

from bench.corpus import noise, pools
from bench.corpus.api import TRIAGE, Doc, Lang, Template
from bench.corpus.pools import maybe, page

_PT: Lang = "pt"
_MONTHS = ("Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro")  # fmt: skip
#: Towns that are on no map, for a page that reports facts about one.
_TOWNS = ("Serra das Garças", "Porto do Ipê", "São Tomé do Riacho", "Vale das Paineiras", "Barra do Jequiá", "Nova Araúna", "Campos do Sabiá")  # fmt: skip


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


def _minutes(count: int) -> str:
    return f"{count // 60 % 24:02d}:{count % 60:02d}"


def _dec(value: float, places: int = 1) -> str:
    return f"{value:.{places}f}".replace(".", ",")


def _thousands(value: int) -> str:
    return f"{value:,}".replace(",", ".")


# --- receipts ------------------------------------------------------------------------------


def _ride_receipt(rng: random.Random) -> Doc:
    day, app = pools.date(rng), pools.brand(rng, "br")
    start, spent = rng.randint(6 * 60, 22 * 60), rng.randint(7, 55)
    metres = spent * rng.randint(280, 620)
    here, there = pools.address(rng, "br"), pools.address(rng, "br")
    rows = [
        ("Tarifa mínima de embarque", rng.randrange(250, 600, 5)),
        (f"Distância ({_dec(metres / 1000, 2)} km)", metres * rng.randint(120, 190) // 1000),
        (f"Duração ({spent} min)", spent * rng.randint(18, 40)),
        ("Taxa da plataforma", rng.randrange(75, 300, 5)),
    ]
    if rng.random() < 0.3:
        rows.append(("Pedágio", rng.choice((490, 620, 870))))
    if rng.random() < 0.25:
        rows.append(("Espera no local de partida", rng.randrange(50, 400, 10)))
    if rng.random() < 0.3:
        rows.append(("Cupom promocional", -rng.randrange(200, 600, 50)))
    total = sum(cents for _, cents in rows)
    paid = rng.choice(("Pix", "Dinheiro", f"Cartão de crédito •••• {pools.digits(rng, 4)}", "Saldo da carteira"))  # fmt: skip
    driver = pools.person(rng, "br").split()[0]
    plate = f"{''.join(rng.choices('ABCDEFGHJKLMNPQRSTUVWXYZ', k=3))}{rng.randrange(10)}{rng.choice('ABCDEFGHIJ')}{pools.digits(rng, 2)}"
    car = rng.choice(("Sedã prata", "Hatch branco", "Hatch vermelho", "Sedã preto", "SUV cinza"))
    text = page(
        f"{app}\n{_long(day)}",
        rng.choice(
            (
                f"{pools.person(rng, 'br').split()[0]}, obrigado por viajar com a gente!",
                f"Seu recibo de {('segunda', 'terça', 'quarta', 'quinta', 'sexta', 'sábado', 'domingo')[day.weekday()]}",
                "Recibo da corrida",
            )
        ),
        f"Total    {_brl(total)}",
        pools.columns([[name, _brl(cents)] for name, cents in rows], align="lr"),
        f"Pago com\n{paid}    {_brl(total)}\n{_day(day)} {_minutes(start + spent + 1)}",
        f"Você foi com {driver}\n{car} · {plate}" + maybe(rng, 0.5, f"\nNota {_dec(rng.randint(470, 500) / 100, 2)}"),
        f"{_dec(metres / 1000, 2)} quilômetros | {spent} min\n{_minutes(start)}  {here.street} - {here.district}, {here.city} - {here.state}\n{_minutes(start + spent)}  {there.street} - {there.district}, {here.city} - {here.state}",
        maybe(rng, 0.5, "Esqueceu alguma coisa no carro? Fale com o motorista pelo aplicativo em até 24 horas."),
        maybe(rng, 0.4, f"{app} Mobilidade {rng.choice(('Ltda.', 'S.A.'))} - CNPJ {pools.cnpj(rng)}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("recibo corrida", "recibo viagem app", "sua corrida")), rng.choice(("pdf", "pdf", "html"))))  # fmt: skip


def _yearly_clearance(rng: random.Random) -> Doc:
    issued = pools.date(rng)
    year = issued.year - 1
    issued = dt.date(issued.year, rng.randint(1, 5), rng.randint(2, 28))
    firm, service, code, label = rng.choice(
        (
            ("Saneamento", "abastecimento de água e coleta de esgoto", pools.digits(rng, 8), "Ligação"),
            ("Internet", "conexão de internet por fibra", pools.reference(rng), "Contrato"),
            ("Colégio", "mensalidade escolar", pools.digits(rng, 6), "Matrícula do aluno"),
            ("Odonto", "assistência odontológica", pools.digits(rng, 9), "Carteirinha"),
            ("Condomínio Residencial", "quotas de condomínio", f"{rng.randint(1, 18)}{rng.randint(1, 4):02d}", "Apartamento"),
        )
    )  # fmt: skip
    name = f"{firm} {pools.brand(rng, 'br')}"
    client, place = pools.person(rng, "br"), pools.address(rng, "br")
    body = rng.choice(
        (
            f"Informamos que, nesta data, não há nenhuma conta em aberto de {service} em nome da pessoa identificada acima, considerados todos os vencimentos do ano de {year}.",
            f"{name} dá quitação de todas as cobranças de {service} vencidas ao longo de {year}, que foram pagas por {client}.",
            f"Todas as contas de {service} que venceram em {year} estão pagas. Nada mais é devido pelo cliente em relação a esse período.",
        )
    )
    keep = rng.choice(
        (
            f"Guarde este documento: ele vale no lugar dos doze comprovantes de {year}.",
            f"Com esta declaração, os recibos mensais de {year} e dos anos anteriores podem ser descartados.",
        )
    )
    text = page(
        f"{name.upper()}\nCNPJ {pools.cnpj(rng)}",
        rng.choice(("DECLARAÇÃO DE QUITAÇÃO ANUAL DE DÉBITOS", "Declaração Anual de Quitação", "QUITAÇÃO ANUAL")) + f"\nAno de referência: {year}",
        pools.columns([["Cliente:", client], ["CPF:", pools.cpf(rng)], [f"{label}:", code], ["Endereço:", str(place)]]),
        body,
        keep,
        maybe(rng, 0.7, "Documento emitido em atendimento à Lei nº 12.007, de 29 de julho de 2009."),
        maybe(rng, 0.4, "Débitos que estejam em discussão na Justiça não fazem parte desta declaração."),
        f"{place.city}, {_long(issued)}",
        rng.choice(("Departamento de Contas a Receber", "Atendimento ao Cliente", "Setor Financeiro")),
        maybe(rng, 0.3, f"Dúvidas: {pools.phone(rng, 'br')}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("declaracao quitacao anual", "quitação de débitos", f"quitacao {year}"))))  # fmt: skip


def _slip_payment_proof(rng: random.Random) -> Doc:
    paid = pools.date(rng)
    late = rng.choice((0, 0, 0, rng.randint(1, 25)))
    due = paid - _days(late) if late else paid + _days(rng.randint(0, 9))
    value = rng.randint(3_500, 380_000)
    fine, interest = (value * 2 // 100, value * late // 3000) if late else (0, 0)
    discount = 0 if late or rng.random() < 0.7 else value * 5 // 100
    total = value + fine + interest - discount
    branch, account = pools.bank_account(rng, "br")
    bank = f"Banco {pools.brand(rng, 'br')}"
    rows = [
        ["Beneficiário", pools.company(rng, "br")],
        ["CNPJ do beneficiário", pools.cnpj(rng)],
        ["Pagador", pools.person(rng, "br")],
        ["Vencimento", _day(due)],
        ["Data do pagamento", _day(paid)],
        ["Valor do boleto", _brl(value)],
        ["Desconto", _brl(discount)],
        ["Juros", _brl(interest)],
        ["Multa", _brl(fine)],
        ["Valor pago", _brl(total)],
    ]
    if not (late or discount) and rng.random() < 0.6:
        rows = rows[:6] + rows[9:]
    text = page(
        f"{bank}\n" + rng.choice(("Comprovante de pagamento de boleto", "Comprovante de Pagamento\nBoleto de outros bancos", "Pagamento realizado")),
        maybe(rng, 0.5, f"{_day(paid)} às {_clock(rng)}"),
        f"Conta debitada\nAgência {branch}    Conta {account}",
        "Código de barras\n" + pools.linha_digitavel(rng),
        pools.columns(rows),
        maybe(rng, 0.4, "Descrição: " + rng.choice(("curso de inglês", "material da reforma", "parcela do sofá", "escola", "consórcio"))),
        "Autenticação\n" + ".".join("".join(rng.choices("0123456789ABCDEF", k=4)) for _ in range(rng.choice((4, 6, 8)))),
        rng.choice(("Pagamento efetuado pelo aplicativo.", "Operação concluída. Este comprovante pode ser consultado no internet banking.", "Transação sujeita a confirmação do banco recebedor.")),
        maybe(rng, 0.4, f"Ouvidoria {bank}: atendimento em dias úteis, das 9h às 18h."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("comprovante boleto", "comprovante de pagamento", "boleto pago")), rng.choice(("pdf", "pdf", "txt"))))  # fmt: skip


# --- bills ---------------------------------------------------------------------------------


def _condominium_fee(rng: random.Random) -> Doc:
    due = pools.date(rng).replace(day=rng.choice((5, 8, 10, 15)))
    home = pools.address(rng, "br")
    building = f"{rng.choice(('Condomínio Edifício', 'Condomínio Residencial', 'Residencial'))} {pools.brand(rng, 'br')}"
    base = rng.randrange(28_000, 140_000, 50)
    reserve = rng.choice((5, 10))
    water = rng.randint(4, 22)
    rows = [("Cota ordinária", base), (f"Fundo de reserva ({reserve}%)", base * reserve // 100)]
    rows.append((f"Água individualizada ({water} m³)", water * rng.randint(720, 1450)))
    if rng.random() < 0.4:
        rows.append((f"Gás ({rng.randint(2, 14)} m³)", rng.randint(1_800, 9_900)))
    if rng.random() < 0.45:
        part = rng.randint(1, 6)
        rows.append((f"Rateio {rng.choice(('pintura da fachada', 'reforma dos elevadores', 'impermeabilização', 'portaria remota'))} {part}/{rng.randint(part, 12)}", rng.randrange(5_000, 30_000, 100)))  # fmt: skip
    if rng.random() < 0.2:
        rows.append(("Reserva do salão de festas", rng.choice((8_000, 12_000, 15_000))))
    total = sum(cents for _, cents in rows)
    unit, meter = f"{rng.randint(1, 18)}{rng.randint(1, 4):02d}", rng.randint(120, 900)
    notes = rng.sample(
        [
            "Após o vencimento: multa de 2% e juros de 1% ao mês.",
            "O pagamento deste boleto não comprova a quitação de cotas de meses anteriores.",
            f"Assembleia geral no dia {_day(due + _days(rng.randint(8, 20)))}, às 19h30, no salão de festas.",
            "Unidades com mais de duas cotas em atraso serão encaminhadas ao jurídico.",
            "Prefere receber por e-mail? Avise a administradora.",
            "Limpeza da caixa d'água neste mês: haverá falta de água das 9h às 15h, em dia a ser avisado no elevador.",
        ],
        rng.randint(2, 4),
    )
    text = page(
        f"{building}\nCNPJ {pools.cnpj(rng)}\n{home.street} - {home.district} - {home.city}/{home.state}",
        f"Administradora: {pools.brand(rng, 'br')} Administração de Imóveis",
        pools.columns(
            [
                ["Unidade", "Competência", "Vencimento", "Valor a pagar"],
                [unit, pools.date_text(due, "br", "month"), _day(due), _brl(total)],
            ]
        ),
        f"Condômino: {pools.person(rng, 'br')}",
        "COMPOSIÇÃO DA COBRANÇA\n" + pools.columns([*([name, _bare(cents)] for name, cents in rows), ["TOTAL", _bare(total)]], align="lr"),
        maybe(rng, 0.6, f"Leitura do hidrômetro: anterior {meter}   atual {meter + water}   consumo {water} m³"),
        "Avisos\n" + "\n".join(f"- {note}" for note in notes),
        maybe(rng, 0.5, "Pague com Pix usando o QR Code ao lado."),
        f"Pagável em qualquer banco até o vencimento\n{pools.linha_digitavel(rng)}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("boleto condominio", "condomínio", f"cond {due.month:02d}-{due.year}"))))  # fmt: skip


def _tuition_slip(rng: random.Random) -> Doc:
    due = pools.date(rng).replace(day=rng.choice((5, 7, 10)))
    school = f"{rng.choice(('Faculdade', 'Centro Universitário', 'Universidade', 'Colégio'))} {pools.brand(rng, 'br')}"
    child = school.startswith("Colégio")
    value = rng.randrange(48_000, 260_000, 10)
    percent = rng.choice((5, 10, 15, 20))
    course = rng.choice(("7º ano do Ensino Fundamental", "2ª série do Ensino Médio", "4º ano do Ensino Fundamental") if child else ("Fisioterapia - Noturno", "Ciências Contábeis - EAD", "Arquitetura e Urbanismo - Matutino", "Psicologia - Noturno", "Análise de Sistemas - EAD"))  # fmt: skip
    student = pools.person(rng, "br")
    payer = pools.person(rng, "br") if child else student
    # A school year has twelve instalments and a university term has six.
    parcel = f"{due.month}/12" if child else f"{(due.month - 1) % 6 + 1}/6"
    before = due - _days(rng.choice((2, 4, 5)))
    rows = [["Valor da mensalidade", _bare(value)]]
    scholarship = 0
    if rng.random() < 0.35:
        scholarship = value * rng.choice((10, 25, 30)) // 100
        rows.append([rng.choice(("Bolsa convênio empresa", "Bolsa mérito", "Desconto irmãos" if child else "Bolsa ENEM")), f"-{_bare(scholarship)}"])  # fmt: skip
    owed = value - scholarship
    rows.append(["Valor a pagar", _bare(owed)])
    text = page(
        f"{school.upper()}\nTesouraria - {rng.choice(('Setor de Cobrança', 'Central de Atendimento ao Aluno'))}",
        rng.choice(("BOLETO DE MENSALIDADE", "Mensalidade escolar", "Parcela da semestralidade" if not child else "Parcela da anuidade")),
        pools.columns(
            [
                ["Aluno(a):", student],
                ["RA:" if not child else "Matrícula:", pools.digits(rng, rng.choice((6, 8)))],
                ["Curso:" if not child else "Turma:", course],
                ["Responsável financeiro:", payer],
                ["Parcela:", f"{parcel} - {pools.date_text(due, 'br', 'month')}"],
                ["Vencimento:", _day(due)],
            ]
        ),
        pools.columns(rows, align="lr"),
        f"Instruções\nPagando até {_day(before)}: {percent}% de desconto, total de {_brl(owed - owed * percent // 100)}.\nDepois do vencimento, cobrar multa de 2% mais {_brl(max(owed // 3000, 1))} por dia.",
        maybe(rng, 0.5, "Não receber após 30 dias do vencimento. Procure a tesouraria para uma segunda via."),
        maybe(rng, 0.4, f"Rematrículas abertas de {_day(due + _days(20))} a {_day(due + _days(45))}. O aluno com parcelas em atraso não poderá renovar."),
        f"Linha digitável: {pools.linha_digitavel(rng)}\nNosso número: {pools.digits(rng, 9)}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("mensalidade", "boleto faculdade", "mensalidade escola")) if not child else rng.choice(("mensalidade escola", "boleto colegio"))))  # fmt: skip


#: The monthly INSS share of an MEI: 5% of the minimum wage of the year, in centavos.
_MEI_INSS = {2020: 5225, 2021: 5500, 2022: 6060, 2024: 7060, 2025: 7590}


def _mei_tax_slip(rng: random.Random) -> Doc:
    year = rng.choice(tuple(_MEI_INSS))
    month = rng.randint(2, 11)
    due = dt.date(year, month + 1, 20)
    while due.weekday() > 4:
        due += _days(1)
    icms, iss = rng.choice(((100, 0), (0, 500), (100, 500)))
    total = _MEI_INSS[year] + icms + iss
    cnpj = pools.cnpj(rng)
    number = f"07.{rng.randint(10, 29)}.{year % 100}{pools.digits(rng, 3)}.{pools.digits(rng, 7)}-{rng.randrange(10)}"
    parts = [["INSS - contribuição do empreendedor", _bare(_MEI_INSS[year])]]
    if icms:
        parts.append(["ICMS - comércio e indústria", _bare(icms)])
    if iss:
        parts.append(["ISS - prestação de serviços", _bare(iss)])
    text = page(
        rng.choice(("Documento de Arrecadação do Simples Nacional\nDAS - MEI", "DAS\nSimples Nacional - Microempreendedor Individual")),
        pools.columns(
            [
                ["CNPJ", "Nome empresarial"],
                [cnpj, f"{cnpj[:10]} {pools.person(rng, 'br').upper()}"],
            ]
        ),
        pools.columns(
            [
                ["Período de apuração", "Vencimento", "Número do documento", "Pagar até"],
                [f"{_MONTHS[month - 1]}/{year}", _day(due), number, _day(due)],
            ]
        ),
        "Tributos deste documento\n" + pools.columns([["", "Principal", "Multa", "Juros", "Total"], *([name, value, "0,00", "0,00", value] for name, value in parts), ["Valor total", _bare(total), "0,00", "0,00", _bare(total)]], align="lrrrr"),
        f"Valor total do documento    {_bare(total)}",
        maybe(rng, 0.5, "Pague pelo aplicativo do seu banco, com o código de barras ou com o Pix abaixo."),
        maybe(rng, 0.4, "O atraso no recolhimento pode causar a perda da cobertura previdenciária."),
        pools.linha_digitavel(rng, utility=True),
        maybe(rng, 0.5, f"Emitido em {_day(due - _days(rng.randint(2, 18)))} às {_clock(rng)}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("DAS MEI", "das mei " + _MONTHS[month - 1].lower(), "guia mei"))))  # fmt: skip


# --- statements ----------------------------------------------------------------------------


def _meal_card_statement(rng: random.Random) -> Doc:
    first = pools.date(rng).replace(day=1)
    kind = rng.choice(("Alimentação", "Refeição"))
    shops = ("Supermercado da Ladeira", "Padaria Flor do Trigo", "Hortifruti Quintal", "Açougue do Nando", "Mercearia Dona Cida", "Atacado Ponto Certo") if kind == "Alimentação" else ("Restaurante Panela de Barro", "Lanchonete Esquina 12", "Cantina da Nena", "Sushi da Praça", "Quilo e Sabor", "Café do Largo")  # fmt: skip
    balance = opening = rng.randint(0, 9_000)
    credit = rng.randrange(40_000, 120_000, 1_000)
    credited = rng.randint(1, 5)
    rows = [["Data", "Descrição", "Valor (R$)", "Saldo (R$)"]]
    balance += credit
    rows.append([_day(first.replace(day=credited)), "Crédito do benefício", f"+{_bare(credit)}", _bare(balance)])  # fmt: skip
    spent = 0
    for number in sorted(rng.sample(range(credited, 28), rng.randint(5, 13))):
        cents = rng.randint(1_200, 9_500 if kind == "Alimentação" else 6_500)
        if cents > balance:
            break
        balance -= cents
        spent += cents
        rows.append([_day(first.replace(day=number)), rng.choice(shops), f"-{_bare(cents)}", _bare(balance)])  # fmt: skip
    text = page(
        f"{pools.brand(rng, 'br')} Benefícios\nExtrato do cartão {kind}",
        pools.columns(
            [
                ["Portador:", pools.person(rng, "br")],
                ["Cartão:", f"final {pools.digits(rng, 4)}"],
                ["Empresa:", pools.company(rng, "br")],
                ["Período:", f"{_day(first)} a {_day(first.replace(day=28))}"],
            ]
        ),
        f"Saldo anterior: {_brl(opening)}",
        pools.columns(rows, align="llrr"),
        f"Total de créditos: {_brl(credit)}\nTotal de compras: {_brl(spent)}\nSaldo disponível: {_brl(balance)}",
        maybe(rng, 0.5, f"Próxima recarga prevista para {_day((first + _days(32)).replace(day=rng.randint(1, 5)))}."),
        maybe(rng, 0.5, f"Este cartão só pode ser usado para comprar {'alimentos em supermercados e similares' if kind == 'Alimentação' else 'refeições prontas'}. Perdeu o cartão? Bloqueie no aplicativo."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice((f"extrato vale {kind.lower()}", "extrato cartao beneficio", "extrato VA VR"))))  # fmt: skip


def _nit(rng: random.Random) -> str:
    """A worker's NIT with a check digit that is always wrong, as `pools.cpf` does."""
    plain = f"1{pools.digits(rng, 9)}"
    total = sum(int(n) * weight for n, weight in zip(plain, (3, 2, 9, 8, 7, 6, 5, 4, 3, 2), strict=True))  # fmt: skip
    right = -total % 11 % 10
    return f"{plain[:3]}.{plain[3:8]}.{plain[8:]}-{(right + 1) % 10}"


def _social_security_history(rng: random.Random) -> Doc:
    issued = pools.date(rng)
    woman = rng.random() < 0.5
    born = issued - _days(rng.randint(28 * 365, 42 * 365))
    nit = _nit(rng)
    blocks, start = [], born + _days(rng.randint(18 * 365, 22 * 365))
    for number in range(1, rng.randint(3, 6)):
        end = start + _days(rng.randint(200, 2_400))
        ongoing = end >= issued - _days(60)
        solo = rng.random() < 0.25
        wage = rng.randint(141_200, 620_000)
        month = start.replace(day=1)
        months: list[str] = []
        while month < min(end, issued - _days(60)) and len(months) < 6:
            months.append(f"{month:%m/%Y}  {_bare(wage + rng.randint(-9_000, 9_000))}")
            month = (month + _days(32)).replace(day=1)
        if not months:
            break
        blocks.append(
            page(
                pools.columns(
                    [
                        ["Seq.", "NIT", "Código Emp.", "Origem do Vínculo", "Data Início", "Data Fim", "Tipo Filiado no Vínculo", "Últ. Remun."],
                        [str(number), nit, "" if solo else pools.cnpj(rng), "RECOLHIMENTO" if solo else pools.company(rng, "br").upper(), _day(start), "" if ongoing else _day(end), "Contribuinte Individual" if solo else "Empregado", "" if ongoing else f"{end:%m/%Y}"],
                    ]
                ),
                ("Contribuições" if solo else "Remunerações") + "\n" + "\n".join("    ".join(months[at : at + 3]) for at in range(0, len(months), 3)),
                maybe(rng, 0.25, f"Indicadores: {rng.choice(('PREM-EXT', 'IREM-INDPEND', 'PEXT'))}"),
            )
        )  # fmt: skip
        if ongoing:
            break
        start = end + _days(rng.randint(20, 500))
        if start > issued - _days(120):
            break
    text = page(
        f"INSS\nCNIS - Cadastro Nacional de Informações Sociais\n{rng.choice(('Extrato Previdenciário', 'Extrato de Contribuições'))}\n{_day(issued)} {_clock(rng)}:{rng.randrange(60):02d}",
        "Identificação do Filiado\n" + pools.columns(
            [
                [f"NIT: {nit}", f"CPF: {pools.cpf(rng)}", f"Nome: {pools.person(rng, 'br', woman).upper()}"],
                [f"Data de nascimento: {_day(born)}", f"Nome da mãe: {pools.person(rng, 'br', True).upper()}"],
            ]
        ),
        "Relações Previdenciárias",
        *blocks,
        maybe(rng, 0.5, "Confira se todos os seus empregos aparecem nesta lista. Para corrigir um dado, peça a atualização do cadastro ao INSS e apresente os documentos que comprovem o vínculo."),
        "Página 1 de " + str(rng.randint(2, 7)),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("CNIS", "extrato cnis", "extrato previdenciario"))))  # fmt: skip


def _crypto_statement(rng: random.Random) -> Doc:
    day = pools.date(rng).replace(day=1)
    first = day
    price = rng.randint(120_000, 620_000)
    coin, price = rng.choice((("BTC", price), ("ETH", price // 18)))
    reais, coins = rng.randint(0, 40_000), rng.randint(0, 900_000)  # centavos, and 1e-8 of a coin
    rows = [["Data e hora", "Operação", "Quantidade", "Valor (R$)", "Taxa (R$)", "Saldo em reais"]]
    opening = f"{_brl(reais)} e {_dec(coins / 1e8, 8)} {coin}"
    for number in sorted(rng.sample(range(1, 29), rng.randint(5, 10))):
        deposit = rng.randrange(10_000, 300_000, 5_000)
        price = round(price * rng.uniform(0.95, 1.06))
        amount, value, fee = "", deposit, 0
        if reais < 15_000:
            kind, sign = rng.choice(("Depósito via Pix", "Depósito via TED")), 1
        elif rng.random() < 0.6 or coins < 100_000:
            kind, sign = "Compra", -1
            value = reais * rng.randint(30, 90) // 100
            fee = max(value * 5 // 1000, 1)
            bought = value * 10**6 // price
            coins += bought
            amount = f"+{_dec(bought / 1e8, 8)} {coin}"
        elif rng.random() < 0.6:
            kind, sign = "Venda", 1
            sold = coins * rng.randint(10, 60) // 100
            coins -= sold
            value = sold * price // 10**6
            fee = max(value * 5 // 1000, 1)
            amount = f"-{_dec(sold / 1e8, 8)} {coin}"
        else:
            kind, sign = "Saque para conta bancária", -1
            value = reais // 2
        reais += sign * value - fee
        rows.append([f"{_day(day.replace(day=number))} {_clock(rng, 0, 23)}", kind, amount or "-", f"{'+' if sign > 0 else '-'}{_bare(value)}", _bare(fee), _bare(reais)])  # fmt: skip
    house = f"{pools.brand(rng, 'br')} {rng.choice(('Cripto', 'Exchange', 'Ativos Digitais'))}"
    text = page(
        f"{house}\n{rng.choice(('Extrato da conta', 'Extrato de movimentações', 'Histórico de operações'))}",
        f"Cliente: {pools.person(rng, 'br')}\nCPF: {pools.cpf(rng)}\nPeríodo: {_day(first)} a {_day(first.replace(day=28))}",
        f"Saldo inicial: {opening}",
        pools.columns(rows, align="llrrrr"),
        "Posição no fim do período\n" + pools.columns(
            [
                ["Reais", _brl(reais)],
                [coin, f"{_dec(coins / 1e8, 8)}  (≈ {_brl(coins * price // 10**6)})"],
            ]
        ),
        maybe(rng, 0.5, "Cotações do momento de cada operação. Criptoativos variam de preço e não contam com a garantia do FGC."),
        maybe(rng, 0.4, "Guarde este extrato para a sua declaração de bens e direitos."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("extrato cripto", "extrato corretora", "historico operacoes")), rng.choice(("pdf", "pdf", "pdf", "csv"))))  # fmt: skip


# --- contracts -----------------------------------------------------------------------------


def _property_sale(rng: random.Random) -> Doc:
    day, home = pools.date(rng), pools.address(rng, "br")
    seller, buyer = pools.person(rng, "br"), pools.person(rng, "br")
    price = rng.randrange(18_000_000, 95_000_000, 500_000)
    down = price * rng.choice((10, 15, 20)) // 100
    middle = price * rng.choice((10, 20)) // 100
    keys = day + _days(rng.choice((30, 60, 90)))
    roles = rng.choice((("PROMITENTE VENDEDOR(A)", "PROMITENTE COMPRADOR(A)"), ("VENDEDOR(A)", "COMPRADOR(A)")))  # fmt: skip
    jobs = ("comerciante", "servidor(a) público(a)", "professor(a)", "aposentado(a)", "engenheiro(a)", "autônomo(a)")  # fmt: skip

    def party(role: str, name: str) -> str:
        return f"{role}: {name}, brasileiro(a), {rng.choice(('casado(a)', 'solteiro(a)', 'divorciado(a)'))}, {rng.choice(jobs)}, CPF {pools.cpf(rng)}, com domicílio em {pools.address(rng, 'br')}."

    kind, called = rng.choice(
        (
            ("apartamento", "do apartamento situado"),
            ("casa", "da casa situada"),
            ("terreno", "do terreno situado"),
        )
    )
    where, extent = str(home), "área total" if kind == "terreno" else "área privativa"
    if kind == "terreno":  # a plot of land has no flat number
        number = ", ".join(home.street.split(", ")[:2])
        where = where.replace(home.street, number)
    area = rng.randint(42, 360)
    clauses = [
        f"DO IMÓVEL. O(A) {roles[0]} é dono(a) {called} em {where}, com {area} m² de {extent}, matrícula nº {_thousands(rng.randint(10_000, 199_000))} do {rng.randint(1, 8)}º Cartório de Registro de Imóveis de {home.city}, e declara que sobre o bem não pesa hipoteca, penhora ou dívida.",
        f"DO PREÇO. O preço combinado é de {_brl(price)}, que o(a) {roles[1]} pagará assim: (a) {_brl(down)} no ato, como sinal; (b) {_brl(middle)} em {_day(day + _days(30))}; (c) o saldo de {_brl(price - down - middle)} por meio de {rng.choice(('financiamento bancário', 'recursos próprios na data da escritura', 'carta de crédito de consórcio'))}.",
        f"DA POSSE. O imóvel será entregue até {_day(keys)}, livre de pessoas e coisas. Até essa data, IPTU e contas de consumo correm por conta de quem vende.",
        "DA ESCRITURA. Pago todo o preço, as partes assinarão a escritura definitiva em até trinta dias. Imposto de transmissão, taxas de cartório e registro cabem a quem compra.",
        f"DA DESISTÊNCIA. Se o(a) {roles[1]} desistir, perde o sinal; se a desistência for do(a) {roles[0]}, o sinal será devolvido em dobro, corrigido pelo IPCA.",
        f"DO ATRASO. Parcela paga fora do prazo terá multa de {rng.choice((2, 5, 10))}% e juros de 1% ao mês, calculados dia a dia.",
        f"DA CORRETAGEM. A comissão de {rng.choice((5, 6))}% é devida à imobiliária {pools.brand(rng, 'br')} e será paga por quem vende.",
        "DOS HERDEIROS. O que foi ajustado aqui obriga também os herdeiros e sucessores das partes.",
    ]  # fmt: skip
    head, tail = clauses[:4], clauses[4:]
    chosen = head + [clause for clause in tail if rng.random() < 0.75]
    ordinals = ("PRIMEIRA", "SEGUNDA", "TERCEIRA", "QUARTA", "QUINTA", "SEXTA", "SÉTIMA", "OITAVA")
    text = page(
        rng.choice(("COMPROMISSO DE COMPRA E VENDA DE IMÓVEL", "INSTRUMENTO PARTICULAR DE PROMESSA DE COMPRA E VENDA", "CONTRATO DE PROMESSA DE VENDA DE BEM IMÓVEL")),
        party(roles[0], seller),
        party(roles[1], buyer),
        "As partes acima resolvem firmar este compromisso, com as condições a seguir:",
        *(f"CLÁUSULA {ordinal} - {clause}" for ordinal, clause in zip(ordinals, chosen, strict=False)),
        f"Para qualquer disputa, fica escolhido o foro de {home.city}.",
        f"{home.city}, {_long(day)}.",
        f"_____________________________\n{seller}\n\n_____________________________\n{buyer}",
        maybe(rng, 0.7, f"Testemunhas:\n1. {pools.person(rng, 'br')}\n2. {pools.person(rng, 'br')}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("contrato compra e venda imovel", "promessa compra e venda", "contrato apto" if kind == "apartamento" else f"contrato {kind}")), rng.choice(("pdf", "docx"))))  # fmt: skip


_TRADES = (
    ("Confecções", "a fabricação e a venda de roupas e acessórios"),
    ("Alimentos", "o preparo e o comércio de refeições congeladas"),
    ("Consultoria", "serviços de apoio à gestão de pequenos negócios"),
    ("Marcenaria", "a produção e a montagem de móveis sob medida"),
    ("Clínica Veterinária", "o atendimento clínico e cirúrgico de animais"),
    ("Papelaria", "o comércio varejista de papelaria e presentes"),
)


def _company_articles(rng: random.Random) -> Doc:
    day, seat = pools.date(rng), pools.address(rng, "br")
    trade, aim = rng.choice(_TRADES)
    name = f"{pools.brand(rng, 'br')} {trade} Ltda."
    partners = [pools.person(rng, "br") for _ in range(rng.choice((2, 2, 3)))]
    each = rng.randrange(5_000, 60_000, 1_000)
    shares = [each * rng.choice((1, 1, 2)) for _ in partners]
    capital = sum(shares)
    boss = rng.choice(partners)
    people = [
        f"{partner}, brasileiro(a), empresário(a), {rng.choice(('casado(a) em comunhão parcial de bens', 'solteiro(a)', 'divorciado(a)'))}, CPF {pools.cpf(rng)}, com endereço em {pools.address(rng, 'br')};"
        for partner in partners
    ]  # fmt: skip
    split = pools.columns(
        [
            ["Sócio(a)", "Quotas", "Valor"],
            *([partner, _thousands(share), f"R$ {_thousands(share)},00"] for partner, share in zip(partners, shares, strict=True)),
            ["Total", _thousands(capital), f"R$ {_thousands(capital)},00"],
        ],
        align="lrr",
    )  # fmt: skip
    clauses = [
        f"Nome e sede. A sociedade adota o nome {name} e funciona em {seat}, podendo abrir filiais por decisão dos sócios.",
        f"Atividade. O objeto da empresa é {aim}.",
        f"Capital. O capital social é de R$ {_thousands(capital)},00, em quotas de R$ 1,00 cada, já integralizadas em dinheiro e divididas assim:\n\n{split}",
        "Responsabilidade. Cada sócio responde até o valor de suas quotas, e todos respondem juntos pela integralização do capital.",
        f"Administração. A empresa será administrada por {boss}, que assina sozinho(a) pela sociedade e não pode dar aval ou fiança em nome dela.",
        "Retirada mensal. Os sócios poderão fixar um pró-labore, respeitada a situação do caixa.",
        "Contas. O exercício termina em 31 de dezembro, quando será levantado o balanço; lucros e perdas são repartidos na proporção das quotas.",
        "Saída e falecimento. Quem quiser sair oferecerá suas quotas primeiro aos demais sócios. A morte de um sócio não encerra a empresa, que seguirá com os herdeiros, se todos concordarem.",
        "Duração. O prazo da sociedade é indeterminado.",
        f"Foro. As partes escolhem o foro de {seat.city}/{seat.state}.",
    ]
    if rng.random() < 0.4:
        clauses.pop(5)
    text = page(
        f"{rng.choice(('CONTRATO SOCIAL', 'CONTRATO DE CONSTITUIÇÃO DE SOCIEDADE LIMITADA', 'INSTRUMENTO DE CONSTITUIÇÃO DE SOCIEDADE EMPRESÁRIA LIMITADA'))}\n{name.upper()}",
        "\n".join(people),
        "constituem entre si uma sociedade limitada, regida pelas cláusulas abaixo e pelo Código Civil:",
        *(f"{index}ª - {clause}" for index, clause in enumerate(clauses, 1)),
        maybe(rng, 0.6, "O(A) administrador(a) declara não estar impedido(a) por lei ou condenação de exercer a administração de empresas."),
        f"{seat.city}, {_long(day)}",
        "\n\n".join(f"______________________________\n{partner}" for partner in partners),
        maybe(rng, 0.4, f"Junta Comercial do Estado - {seat.state}\nRegistro nº {pools.digits(rng, 9)} em {_day(day + _days(rng.randint(3, 25)))}\nNIRE {pools.digits(rng, 9)}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("contrato social", "contrato social registrado", "constituicao empresa")), rng.choice(("pdf", "docx"))))  # fmt: skip


def _gym_membership(rng: random.Random) -> Doc:
    day = pools.date(rng)
    gym = f"{rng.choice(('Academia', 'Studio', 'Centro de Treinamento'))} {pools.brand(rng, 'br')}"
    fee = rng.randrange(6_990, 24_990, 1_000)
    months = rng.choice((6, 12, 12))
    exit_fee = rng.choice((10, 20, 30))
    member = pools.person(rng, "br")
    rules = [
        f"Vigência: {months} meses a partir de {_day(day)}. No fim do prazo o plano segue por tempo indeterminado, até que uma das partes avise.",
        f"Pagamento: {months} parcelas de {_brl(fee)}, lançadas no cartão ou debitadas em conta no dia {rng.choice((5, 10, 15))} de cada mês.",
        f"Cancelamento: o(a) aluno(a) pode sair quando quiser, avisando na recepção com {rng.choice((15, 30))} dias. Antes do fim do prazo, a academia cobrará {exit_fee}% das parcelas que faltarem.",
        "Arrependimento: quem se matricular pela internet pode desistir em sete dias e recebe tudo de volta.",
        f"Trancamento: até {rng.choice((30, 60))} dias por ano, por férias ou por motivo de saúde, sem cobrança no período.",
        "Saúde: o(a) aluno(a) responde pelas informações que deu no questionário de saúde e avisará se algo mudar.",
        "Conduta: use toalha, devolva os pesos ao lugar e não filme outras pessoas sem autorização.",
        "Armários: são de uso diário. A academia se responsabiliza por objetos guardados neles somente quando houver falha de segurança do local.",
        "Imagem: a academia não usará fotos do(a) aluno(a) em propaganda sem autorização por escrito.",
    ]
    chosen = rules[:3] + sorted(rng.sample(rules[3:], rng.randint(3, 5)), key=rules.index)
    text = page(
        f"{gym}\n{rng.choice(('CONTRATO DE ADESÃO', 'Contrato de Matrícula e Prestação de Serviços', 'TERMO DE ADESÃO AO PLANO'))}",
        pools.columns(
            [
                ["Aluno(a):", member],
                ["CPF:", pools.cpf(rng)],
                ["Plano:", f"{rng.choice(('Fidelidade', 'Livre Acesso', 'Musculação + Aulas', 'Horário Reduzido'))} {months} meses"],
                ["Taxa de matrícula:", rng.choice(("isenta", _brl(rng.choice((4_900, 7_900, 9_900)))))],
                ["Contato de emergência:", f"{pools.person(rng, 'br').split()[0]} {pools.phone(rng, 'br')}"],
            ]
        ),
        f"De um lado {gym}, CNPJ {pools.cnpj(rng)}, e de outro o(a) aluno(a) acima contratam o que segue.",
        "\n".join(f"{index}. {rule}" for index, rule in enumerate(chosen, 1)),
        maybe(rng, 0.6, "Li e concordo com todas as condições deste contrato."),
        f"{_day(day)}\n\n__________________________      __________________________\nAluno(a)                        {gym}",
        maybe(rng, 0.4, f"Aceite eletrônico em {_day(day)} às {_clock(rng)}, código {pools.digits(rng, 8)}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("contrato academia", "matricula academia", "termo de adesao"))))  # fmt: skip


# --- identity ------------------------------------------------------------------------------


def _death_certificate(rng: random.Random) -> Doc:
    woman = rng.random() < 0.5
    died, place = pools.date(rng), pools.address(rng, "br")
    age = rng.randint(48, 97)
    born = died - _days(age * 365 + age // 4 + rng.randint(10, 340))
    filed = died + _days(rng.randint(1, 6))
    name = pools.person(rng, "br", woman)
    o, a = ("a", "a") if woman else ("o", "o")
    state = rng.choice(("viúv", "casad", "solteir", "divorciad")) + a
    number = f"{pools.digits(rng, 6)} 01 55 {filed.year} 4 {pools.digits(rng, 5)} {rng.randint(1, 300):03d} {pools.digits(rng, 7)} {pools.digits(rng, 2)}"
    cause = rng.choice(("infarto agudo do miocárdio", "insuficiência respiratória; pneumonia", "acidente vascular cerebral hemorrágico", "falência de múltiplos órgãos; neoplasia de pâncreas", "insuficiência cardíaca congestiva"))  # fmt: skip
    where = rng.choice((f"Hospital {pools.brand(rng, 'br')}, {place.city} - {place.state}", f"em domicílio, {place.street}, {place.city} - {place.state}"))  # fmt: skip
    text = page(
        "REPÚBLICA FEDERATIVA DO BRASIL\nREGISTRO CIVIL DAS PESSOAS NATURAIS",
        "CERTIDÃO DE ÓBITO",
        f"Nome\n{name.upper()}",
        f"CPF    {pools.cpf(rng)}\nMatrícula\n{number}",
        pools.columns(
            [
                ["Sexo", "Cor", "Estado civil e idade"],
                ["feminino" if woman else "masculino", rng.choice(("branca", "parda", "preta", "amarela")), f"{state}, {age} anos"],
            ]
        ),
        pools.columns([["Naturalidade", "Data de nascimento"], [f"{pools.address(rng, 'br').city}", _day(born)]]),
        f"Filiação e residência\nfilh{o} de {pools.person(rng, 'br', False)} e de {pools.person(rng, 'br', True)}; residia em {place}",
        f"Data e hora do falecimento\n{_long(died)}, às {_clock(rng, 0, 23)}",
        f"Local do falecimento\n{where}",
        f"Causa da morte\n{cause}",
        pools.columns(
            [
                ["Sepultamento / cremação", "Declarante"],
                [f"Cemitério {rng.choice(('Municipal', 'da Saudade', 'Parque das Flores'))}, {place.city}", pools.person(rng, "br")],
            ]
        ),
        f"Médico(a) que atestou o óbito\n{pools.person(rng, 'br')}, CRM {pools.digits(rng, 5)}/{place.state}",
        f"Averbações e anotações\n{rng.choice(('Nada consta.', f'Deixou {rng.randint(1, 6)} filho(s) e bens a inventariar.', 'Era eleitor(a). Não deixou testamento conhecido.'))}",
        f"O conteúdo da certidão é verdadeiro. Dou fé.\n{place.city}, {_long(filed)}\n{pools.person(rng, 'br')}\nOficial de Registro",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("certidao de obito", "certidão óbito " + name.split()[0]))))  # fmt: skip


_FOREIGN = (
    ("VENEZUELANA", ("Yuleisy", "Wilmer", "Marbelis", "Jhonatan"), ("Quintero", "Rondón", "Villasmil", "Urdaneta")),
    ("HAITIANA", ("Wideline", "Jean Robert", "Mirlande", "Frantz"), ("Desrosiers", "Beauvil", "Estimable", "Charlot")),
    ("BOLIVIANA", ("Nilda", "Rubén", "Maribel", "Edwin"), ("Mamani", "Choque", "Quisbert", "Condori")),
    ("PORTUGUESA", ("Matilde", "Afonso", "Leonor", "Duarte"), ("Queirós", "Ferreira", "Falcão", "Sequeira")),
    ("ANGOLANA", ("Edna", "Osvaldo", "Yara", "Nelson"), ("Kiala", "Domingos", "Cassoma", "Tchipilica")),
)  # fmt: skip


def _migrant_card(rng: random.Random) -> Doc:
    issued = pools.date(rng)
    country, given, surnames = rng.choice(_FOREIGN)
    name = f"{rng.choice(given)} {' '.join(rng.sample(surnames, 2))}".upper()
    born = issued - _days(rng.randint(19 * 365, 70 * 365))
    kind = rng.choice(("RESIDENTE", "TEMPORÁRIO", "PERMANENTE"))
    until = "INDETERMINADA" if kind == "PERMANENTE" else _day(issued + _days(rng.choice((730, 1826, 3287))))  # fmt: skip
    rows = [
        [f"RNM  {rng.choice('FGV')}{pools.digits(rng, 6)}-{rng.choice('0123456789X')}", f"CLASSIFICAÇÃO  {kind}"],
        [f"NOME  {name}"],
        [f"FILIAÇÃO  {rng.choice(given).upper()} {rng.choice(surnames).upper()}"],
        [f"NACIONALIDADE  {country}", f"NASCIMENTO  {_day(born)}"],
        [f"CPF  {pools.cpf(rng)}", f"VALIDADE  {until}"],
    ]  # fmt: skip
    back = pools.columns(
        [
            [f"EXPEDIÇÃO  {_day(issued)}", f"ÓRGÃO  POLÍCIA FEDERAL/{pools.address(rng, 'br').state}"],
            [f"AMPARO LEGAL  {rng.choice(('ART. 30, LEI 13.445/2017', 'ACORDO DE RESIDÊNCIA', 'ART. 37, LEI 13.445/2017'))}"],
        ]
    )  # fmt: skip
    text = page(
        f"REPÚBLICA FEDERATIVA DO BRASIL\n{rng.choice(('POLÍCIA FEDERAL', 'MINISTÉRIO DA JUSTIÇA E SEGURANÇA PÚBLICA'))}",
        "CARTEIRA DE REGISTRO NACIONAL MIGRATÓRIO",
        pools.columns(rows),
        maybe(rng, 0.7, back),
        maybe(rng, 0.4, "ASSINATURA DO TITULAR"),
    )
    text = noise.ocr_noise(text, rng, rng.choice((0.01, 0.02, 0.04)))
    return Doc(text, pools.filename(rng, _PT, rng.choice(("CRNM", "crnm frente e verso", "rnm " + name.split()[0].lower()))))  # fmt: skip


def _council_card(rng: random.Random) -> Doc:
    issued, home = pools.date(rng), pools.address(rng, "br")
    council, short, role = rng.choice(
        (
            ("ENFERMAGEM", "COREN", "ENFERMEIRO(A)"),
            ("ENGENHARIA E AGRONOMIA", "CREA", "ENGENHEIRO(A) CIVIL"),
            ("CONTABILIDADE", "CRC", "CONTADOR(A)"),
            ("FARMÁCIA", "CRF", "FARMACÊUTICO(A)"),
            ("PSICOLOGIA", "CRP", "PSICÓLOGO(A)"),
            ("EDUCAÇÃO FÍSICA", "CREF", "BACHAREL EM EDUCAÇÃO FÍSICA"),
        )
    )
    name = pools.person(rng, "br")
    born = issued - _days(rng.randint(22 * 365, 60 * 365))
    text = page(
        f"CONSELHO REGIONAL DE {council}\n{short}-{home.state}",
        rng.choice(("CARTEIRA DE IDENTIDADE PROFISSIONAL", "CÉDULA DE IDENTIDADE PROFISSIONAL")),
        pools.columns(
            [
                ["Nome", name.upper()],
                ["Registro", f"{_thousands(rng.randint(10_000, 699_000))}"],
                ["Categoria", role],
                ["Filiação", f"{pools.person(rng, 'br', False)} / {pools.person(rng, 'br', True)}"],
                ["Nascimento", _day(born)],
                ["Naturalidade", f"{home.city}-{home.state}"],
                ["CPF", pools.cpf(rng)],
                ["Emissão", _day(issued)],
                *([["Validade", _day(issued + _days(1826))]] if rng.random() < 0.6 else []),
            ]
        ),
        maybe(rng, 0.5, f"Tipo sanguíneo {rng.choice(('O+', 'A+', 'B-', 'AB+'))}    Doador(a) de órgãos: {rng.choice(('sim', 'não'))}"),
        maybe(rng, 0.7, "Tem fé pública e serve como identidade em todo o país - Lei 6.206/1975"),
        maybe(rng, 0.5, f"{pools.person(rng, 'br')}\nPresidente do {short}-{home.state}"),
    )  # fmt: skip
    if rng.random() < 0.6:
        text = noise.ocr_noise(text, rng, rng.choice((0.01, 0.03)))
    return Doc(text, pools.filename(rng, _PT, rng.choice((f"carteira {short.lower()}", "carteira profissional", f"{short.lower()} digital"))))  # fmt: skip


# --- manuals -------------------------------------------------------------------------------


def _motorcycle_manual(rng: random.Random) -> Doc:
    size = rng.choice((110, 125, 150, 160, 190, 250))
    model = f"{pools.brand(rng, 'br')} {rng.choice(('Trilha', 'Urbana', 'Sport', 'Street'))} {size}"
    front, rear = rng.choice(((25, 29), (28, 32), (29, 33)))
    oil = rng.choice(("0,9", "1,0", "1,2"))
    first, every = 1_000, rng.choice((5_000, 6_000))
    chapters = [
        "ANTES DE PILOTAR\nTodos os dias, antes de sair, confira:\n• nível do óleo, com a moto na vertical sobre piso plano;\n• folga e lubrificação da corrente;\n• funcionamento do farol, da lanterna, das setas e da buzina;\n• curso dos freios dianteiro e traseiro;\n• estado e pressão dos pneus.",
        "PARTIDA DO MOTOR\n1. Gire a chave para a posição ON.\n2. Verifique se a luz verde de ponto morto está acesa.\n3. Aperte a embreagem e pressione o botão de partida, sem acelerar.\n4. Deixe o motor funcionar por alguns segundos antes de sair.\nNão mantenha o botão de partida pressionado por mais de cinco segundos.",
        "AMACIAMENTO\nNos primeiros 1.000 km, evite acelerações bruscas e não rode por muito tempo na mesma velocidade. As peças novas ainda estão se ajustando, e esse cuidado aumenta a vida útil do motor.",
        "PNEUS (frios)\n" + pools.columns([["", "Só piloto", "Piloto e garupa"], ["Dianteiro", f"{front} psi", f"{front} psi"], ["Traseiro", f"{rear} psi", f"{rear + 4} psi"]]) + "\nTroque o pneu quando o desgaste atingir o indicador TWI.",
        "CORRENTE DE TRANSMISSÃO\nCom o motor desligado e em ponto morto, meça a folga no meio da corrente. O correto é de 20 a 30 mm. Se estiver fora disso, solte a porca do eixo traseiro e gire os dois ajustadores por igual. Lubrifique a cada 500 km e depois de rodar na chuva.",
        f"ÓLEO DO MOTOR\nCapacidade na troca: {oil} litro. Use óleo 10W-30 para motocicletas, classificação JASO MA. Óleo de carro pode fazer a embreagem patinar.",
        "LAVAGEM\nEspere o motor esfriar. Use água em baixa pressão e detergente neutro, sem jato direto no painel, no escapamento e nos cubos das rodas. Seque e lubrifique a corrente.",
        "MOTO PARADA POR MUITO TEMPO\nSe a motocicleta ficar mais de um mês sem uso, encha o tanque, retire a bateria e guarde-a em local seco, e apoie a moto no cavalete central.",
    ]  # fmt: skip
    plan = pools.columns(
        [
            ["Item", f"{_thousands(first)} km", f"{_thousands(every)} km", f"{_thousands(every * 2)} km"],
            ["Óleo do motor", "Trocar", "Trocar", "Trocar"],
            ["Filtro de ar", "-", "Limpar", "Trocar"],
            ["Vela de ignição", "-", "Verificar", "Trocar"],
            ["Pastilhas de freio", "Verificar", "Verificar", "Verificar"],
            ["Folga das válvulas", "Ajustar", "Verificar", "Verificar"],
        ]
    )  # fmt: skip
    chosen = sorted(rng.sample(chapters, rng.randint(4, 7)), key=chapters.index)
    text = page(
        f"{model}\n{rng.choice(('Manual do Proprietário', 'MANUAL DO PROPRIETÁRIO', 'Manual do Condutor'))}",
        maybe(rng, 0.7, "Este manual acompanha a motocicleta e deve ser entregue ao novo dono em caso de venda."),
        maybe(rng, 0.5, "ATENÇÃO: capacete para piloto e garupa é obrigatório. Alterar o escapamento ou a parte elétrica anula a garantia."),
        *chosen,
        maybe(rng, 0.8, "TABELA DE MANUTENÇÃO\n" + plan),
        maybe(rng, 0.5, f"ESPECIFICAÇÕES\nMotor: monocilíndrico, 4 tempos, {size} cm³\nTanque: {rng.randint(9, 15)} litros\nBateria: 12 V"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("manual moto", "manual do proprietario", f"manual {model}"))))  # fmt: skip


def _drill_manual(rng: random.Random) -> Doc:
    watts, chuck = rng.choice(((550, 10), (650, 13), (750, 13), (850, 13)))
    name = f"Furadeira de impacto {pools.brand(rng, 'br')} {watts} W"
    speed = rng.choice((2_800, 3_000, 3_100))
    safety = [
        "Use óculos de proteção, protetor auricular e máscara contra pó.",
        "Tire a ferramenta da tomada antes de trocar a broca.",
        "Não use luvas largas, correntes ou mangas soltas perto da broca girando.",
        "Procure canos e fios escondidos na parede antes de furar.",
        "Segure a furadeira com as duas mãos e use a empunhadura lateral.",
        "Não trabalhe em lugar molhado nem debaixo de chuva.",
    ]
    steps = [
        "Coloque a broca até o fundo do mandril e aperte com a chave nos três furos.",
        "Gire a empunhadura lateral para a posição mais confortável e trave.",
        "Regule a haste de profundidade, se quiser furos com a mesma medida.",
        "Escolha o modo: broca para madeira e metal, martelo para alvenaria e concreto.",
        "Apoie a ponta no local marcado e aperte o gatilho devagar.",
        "Retire a broca do furo com o motor ainda girando.",
    ]
    faults = [
        [
            "O motor não liga",
            "Verifique a tomada; se houver energia, as escovas de carvão podem estar gastas",
        ],
        ["A broca escapa", "Reaperte o mandril com a chave"],
        [
            "Fura devagar na parede",
            "Confira se o seletor está no modo impacto e se a broca é de vídea",
        ],
        ["Esquenta demais", "Deixe girar sem carga por um minuto e desobstrua as entradas de ar"],
    ]
    text = page(
        f"{name}\n{rng.choice(('MANUAL DE INSTRUÇÕES', 'Manual do usuário', 'Instruções de operação e segurança'))}",
        "Segurança\n" + "\n".join(f"- {line}" for line in rng.sample(safety, rng.randint(4, 6))),
        "Dados técnicos\n" + pools.columns(
            [
                ["Tensão", rng.choice(("127 V~", "220 V~"))],
                ["Potência", f"{watts} W"],
                ["Rotação sem carga", f"0 a {_thousands(speed)} rpm"],
                ["Mandril", f"{chuck} mm"],
                ["Capacidade em concreto", f"{chuck} mm"],
                ["Capacidade em madeira", f"{rng.choice((20, 25, 30))} mm"],
                ["Peso", f"{_dec(rng.uniform(1.5, 2.4))} kg"],
            ]
        ),
        "Como usar\n" + "\n".join(f"{index}) {step}" for index, step in enumerate(steps, 1)),
        maybe(rng, 0.7, "Conservação\nLimpe as aberturas de ventilação com pincel seco. Não passe solvente na carcaça. A troca das escovas de carvão deve ser feita aos pares, em assistência autorizada."),
        maybe(rng, 0.7, "Se algo der errado\n" + pools.columns(rng.sample(faults, rng.randint(2, 4)))),
        maybe(rng, 0.5, "Descarte\nNão jogue a ferramenta no lixo comum. Leve-a a um ponto de coleta de eletrônicos."),
        maybe(rng, 0.5, f"Garantia de {rng.choice((6, 12))} meses contra defeito de fabricação. Peças de desgaste natural, como escovas e mandril, não entram na garantia."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("manual furadeira", "furadeira instruções", "manual"))))  # fmt: skip


def _portal_guide(rng: random.Random) -> Doc:
    name, who, code, tasks = rng.choice(
        (
            (
                "Portal do Aluno",
                "estudantes",
                "número de matrícula",
                [
                    ("Consultar notas e faltas", ["No menu da esquerda, abra Vida Acadêmica.", "Escolha o período letivo na lista do alto.", "Clique no nome da disciplina para ver cada avaliação."]),
                    ("Pedir uma declaração", ["Abra Secretaria > Solicitações.", "Clique em Nova solicitação e marque o tipo de declaração.", "Acompanhe o andamento na mesma tela; o arquivo aparece ali quando ficar pronto."]),
                    ("Fazer a rematrícula", ["Entre em Matrícula durante o prazo do calendário.", "Marque as disciplinas desejadas e confira se há choque de horário.", "Clique em Confirmar e salve o protocolo."]),
                ],
            ),
            (
                "Portal do Paciente",
                "pacientes",
                "número do prontuário",
                [
                    ("Agendar uma consulta", ["Toque em Agenda e depois em Novo agendamento.", "Escolha a especialidade, o profissional e o dia.", "Confirme. Um aviso será enviado por mensagem na véspera."]),
                    ("Baixar o resultado de um exame", ["Abra a aba Exames.", "Os que já têm laudo aparecem com um círculo verde.", "Clique na seta ao lado do nome para salvar o arquivo."]),
                    ("Incluir um dependente", ["Vá em Meu Cadastro > Dependentes.", "Preencha o nome e a data de nascimento.", "Envie a foto de um documento e espere a liberação em até dois dias úteis."]),
                ],
            ),
            (
                "Portal do Colaborador",
                "funcionários",
                "número do crachá",
                [
                    ("Marcar férias", ["Clique em Tempo e Ausências.", "Informe a data de início e a quantidade de dias.", "Envie para o seu gestor e aguarde a aprovação."]),
                    ("Corrigir o ponto", ["Abra o espelho do mês.", "Clique no dia com o sinal amarelo.", "Digite o horário certo, escreva o motivo e salve."]),
                    ("Atualizar o endereço", ["Entre em Meus Dados.", "Clique no lápis ao lado do endereço.", "Anexe um comprovante de residência recente e confirme."]),
                ],
            ),
        )
    )  # fmt: skip
    place = pools.brand(rng, "br")
    login = [
        "Abra o endereço do portal no navegador do computador ou do celular.",
        f"Digite o seu {code} e a senha provisória recebida por e-mail.",
        "Crie uma senha nova, com pelo menos oito caracteres, letras e números.",
        "Clique em Entrar.",
    ]
    chosen = rng.sample(tasks, rng.randint(2, 3))
    sections = [("Primeiro acesso", login), *chosen]
    figure = rng.random() < 0.5
    body = []
    for index, (title, steps) in enumerate(sections, 1):
        lines = [
            f"{index}. {title}",
            *(f"   {index}.{n} {step}" for n, step in enumerate(steps, 1)),
        ]
        if figure:
            lines.append(f'Figura {index} - Tela "{title}"')
        body.append("\n".join(lines))
    text = page(
        f"{name}\n{rng.choice(('Guia passo a passo', 'Tutorial de uso', 'Guia rápido de acesso'))}\n{place} - versão {rng.randint(1, 4)}.{rng.randrange(10)}",
        rng.choice((f"Este guia mostra aos {who} como entrar no portal e fazer as tarefas mais procuradas.", f"Aqui os {who} aprendem a usar o portal pela primeira vez.")),
        maybe(rng, 0.4, "Sumário\n" + "\n".join(f"{index}. {title} .......... {index + 1}" for index, (title, _) in enumerate(sections, 1))),
        *body,
        maybe(rng, 0.7, "Esqueci a senha. E agora?\nNa tela de entrada, clique em \"Não consigo entrar\". Um código chegará ao e-mail cadastrado e vale por 15 minutos."),
        maybe(rng, 0.5, "A página não abre?\nAtualize o navegador, limpe os dados de navegação e tente de novo. Se continuar, escreva para o suporte e envie uma captura da tela."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("tutorial portal", name.lower() + " guia", "passo a passo acesso")), rng.choice(("pdf", "pdf", "docx"))))  # fmt: skip


# --- reading -------------------------------------------------------------------------------


def _epidemiological_bulletin(rng: random.Random) -> Doc:
    day, town = pools.date(rng), rng.choice(_TOWNS)
    day = dt.date(day.year, rng.randint(2, 6), rng.randint(1, 28))  # the months of the disease
    week, year = day.isocalendar().week, day.isocalendar().year
    people = rng.randrange(48_000, 420_000, 100)
    areas = rng.sample(
        ("Centro", "Norte", "Sul", "Leste", "Oeste", "Zona Rural"), rng.randint(4, 6)
    )
    rows, reported, confirmed = [], 0, 0
    for area in areas:
        seen = rng.randint(12, people // 900)
        sure = seen * rng.randint(20, 75) // 100
        reported, confirmed = reported + seen, confirmed + sure
        rows.append([area, _thousands(seen), _thousands(sure), _thousands(seen - sure)])
    rate = reported * 100_000 / people
    level = "baixa" if rate < 100 else "média" if rate <= 300 else "alta"
    deaths = rng.choice((0, 0, 1, 2))
    hot = max(rows, key=lambda row: int(row[1].replace(".", "")))[0]
    moved = f"{rng.choice(('subiram', 'caíram'))} {rng.randint(6, 45)}%"
    trend = rng.choice(
        (
            f"Em relação às quatro semanas anteriores, as notificações {moved}.",
            "A curva segue o padrão dos anos anteriores para estes meses.",
        )
    )
    text = page(
        f"Prefeitura de {town}\nSecretaria Municipal de Saúde - Vigilância Epidemiológica",
        f"BOLETIM EPIDEMIOLÓGICO nº {rng.randint(2, 40)}/{year}\nDengue - Semana Epidemiológica {week}",
        f"1. Situação no município\nDa primeira semana do ano até a semana {week}, foram notificados {_thousands(reported)} casos prováveis de dengue entre moradores de {town}, dos quais {_thousands(confirmed)} já têm confirmação. A incidência acumulada é de {_dec(rate)} casos por 100 mil habitantes, considerada {level}. {('Não houve mortes pela doença no período.' if not deaths else 'Uma morte foi confirmada.' if deaths == 1 else f'Foram confirmadas {deaths} mortes.')}",
        "Tabela 1. Casos por região de residência\n" + pools.columns([["Região", "Notificados", "Confirmados", "Em investigação"], *rows, ["Total", _thousands(reported), _thousands(confirmed), _thousands(reported - confirmed)]], align="lrrr"),
        f"2. Análise\nA região {hot} concentra o maior número de registros. {trend} A faixa etária mais atingida é a de {rng.choice(('20 a 39', '40 a 59', '10 a 19'))} anos.",
        maybe(rng, 0.7, f"3. Vetor\nNo último levantamento, as equipes acharam larvas do mosquito em {_dec(rng.uniform(0.6, 5.8))}% dos imóveis visitados. Pratos de plantas, calhas e caixas d'água sem tampa foram os criadouros mais comuns."),
        maybe(rng, 0.6, "Recomendações às unidades de saúde\nNotificar todo caso suspeito em até 24 horas, classificar o risco na chegada e orientar hidratação e retorno em caso de dor abdominal, vômito persistente ou sangramento."),
        maybe(rng, 0.5, f"Nota metodológica: os dados foram extraídos em {_day(day)} e podem mudar com a revisão das fichas. População de referência: {_thousands(people)} habitantes."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("boletim epidemiologico", f"boletim dengue SE{week}", "boletim SMS"))))  # fmt: skip


def _news_article(rng: random.Random) -> Doc:
    day, town = pools.date(rng), rng.choice(_TOWNS)
    source, neighbour = pools.person(rng, "br", True), pools.person(rng, "br")
    count = rng.randint(3, 14)
    section, headline, deck, body = rng.choice(
        (
            (
                "Cidade",
                f"Ciclovia da orla de {town} ganha mais {count} quilômetros",
                "Trecho novo liga o mercado municipal ao terminal de ônibus e fica aberto dia e noite",
                [
                    f"Quem pedala em {town} já pode ir do mercado municipal ao terminal de ônibus sem dividir a pista com os carros. O trecho entregue nesta semana tem {count} quilômetros, piso de concreto e iluminação própria.",
                    f"\"A gente saía de casa rezando\", conta {neighbour}, que usa a bicicleta para trabalhar há mais de dez anos. \"Agora levo até a minha filha.\"",
                    f"Segundo {source}, responsável pela obra na prefeitura, o traçado mudou duas vezes a pedido dos comerciantes, que temiam perder vagas em frente às lojas. No acordo final, o estacionamento passou para as ruas transversais.",
                    "Falta resolver o cruzamento da avenida principal, onde o semáforo para bicicletas ainda não foi ligado. A previsão é que funcione no mês que vem.",
                ],
            ),
            (
                "Cultura",
                f"Fechada havia {count} anos, biblioteca de {town} reabre com sala para crianças",
                "Prédio de 1938 passou por reforma no telhado e recebeu elevador",
                [
                    f"As portas de madeira da biblioteca municipal de {town} voltaram a se abrir na manhã de ontem, depois de {count} anos de tapumes. A fila dobrou a esquina antes das nove.",
                    f"O acervo, que passou esse tempo em um galpão, perdeu cerca de um décimo dos volumes para a umidade. \"Salvamos os jornais antigos, que eram o mais difícil\", diz {source}, que dirige a casa.",
                    f"A novidade é a sala infantil, no térreo, com estantes baixas e almofadas. {neighbour}, de 71 anos, levou o neto. \"Fiz a minha carteirinha aqui quando era criança. Hoje ele fez a dele.\"",
                    "A biblioteca abre de terça a sábado. O auditório, ainda sem cadeiras, só deve receber público no segundo semestre.",
                ],
            ),
            (
                "Meio ambiente",
                f"Moradores plantam {count} mil mudas e nascente volta a correr em {town}",
                "Mutirão começou com seis vizinhos e hoje reúne escolas e agricultores",
                [
                    f"O filete de água que some e reaparece no sítio de {neighbour} não parece grande coisa. Para os vizinhos, porém, é a prova de que o trabalho valeu: a nascente estava seca havia oito verões.",
                    f"O mutirão que cercou a área e plantou {count} mil mudas nativas começou com seis pessoas. \"No primeiro ano, as formigas comeram quase tudo\", lembra {source}, bióloga de formação e voluntária desde o início.",
                    "Com o tempo, o grupo aprendeu a plantar primeiro as espécies de crescimento rápido, que fazem sombra para as demais. As escolas da região adotaram canteiros e fazem a contagem das plantas a cada estação.",
                    "O próximo passo é repetir a experiência em outras quatro nascentes, todas em terras particulares. Dois proprietários já toparam.",
                ],
            ),
        )
    )  # fmt: skip
    paper = f"{rng.choice(('Jornal', 'Folha', 'Gazeta', 'Diário'))} {pools.brand(rng, 'br')}"
    links = rng.sample(
        (
            "Feira do livro usado movimenta a praça no domingo",
            "Previsão do tempo: frente fria chega na quinta",
            "Time da cidade empata fora de casa e segue na briga",
            "Receita da semana: bolo de fubá da vó",
            "Obras mudam o trânsito perto da rodoviária",
        ),
        3,
    )
    text = page(
        maybe(rng, 0.7, f"{paper}\nInício   Cidade   Esportes   Cultura   Opinião   Assine"),
        maybe(rng, 0.3, "Usamos cookies para melhorar a sua navegação. Aceitar"),
        f"{section}\n{headline}\n{deck}",
        f"Por {pools.person(rng, 'br')}\n{_day(day)} {_clock(rng).replace(':', 'h')}" + maybe(rng, 0.4, f" - Atualizado há {rng.randint(2, 20)} horas"),
        maybe(rng, 0.5, "Compartilhe   Copiar link   Ouvir a notícia"),
        *body[: rng.randint(3, 4)],
        maybe(rng, 0.6, "Leia também\n" + "\n".join(links)),
        maybe(rng, 0.4, f"© {day.year} {paper}. Reprodução proibida sem autorização."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice((headline[:40], f"noticia {section.lower()}", paper)), rng.choice(("pdf", "html"))))  # fmt: skip


_FOCUS_CHAPTERS = (
    (
        "Por que o dia não rende",
        "Quase ninguém perde a tarde inteira de uma vez. Perdemos sete minutos aqui, doze ali, e às seis da tarde sobra a sensação de ter corrido muito sem sair do lugar. O problema raramente é preguiça. É a troca constante de assunto, que obriga a cabeça a recomeçar do zero várias vezes por hora.",
        "Durante três dias, anote o que fez a cada meia hora. Não mude nada, só observe. No fim da semana você terá um retrato honesto, e ele costuma surpreender.",
    ),
    (
        "A lista curta",
        "Listas de vinte itens não organizam o trabalho, apenas mostram o tamanho da culpa. Escolha três coisas que, se ficarem prontas hoje, farão o dia valer. O resto vai para outra folha, que você só abre depois do almoço.",
        'Repare que as três nunca são "responder mensagens". Mensagem é o meio pelo qual a prioridade dos outros entra na sua agenda.',
    ),
    (
        "Blocos de silêncio",
        "Marque na agenda um encontro com você mesmo e trate-o como trataria uma consulta médica. Uma hora com o telefone em outro cômodo vale por três com ele ao lado do teclado.",
        "Se a sua casa é barulhenta, combine um sinal: uma luminária acesa, um boné, uma porta encostada. As pessoas respeitam o que conseguem enxergar.",
    ),
    (
        "Aprender a dizer não",
        "Todo sim ocupa um lugar no calendário, mesmo quando é dito por educação. Antes de aceitar um convite, pergunte de qual tarefa ele vai tirar tempo. Se a resposta incomodar, você já sabe o que dizer.",
        "Um não curto e gentil é mais respeitoso do que um talvez que se arrasta por semanas.",
    ),
    (
        "Descanso também é método",
        "O corpo cobra o que a planilha ignora. Quem dorme pouco trabalha mais horas para produzir a mesma coisa, com mais erros. Pausas breves, uma caminhada e um horário para encerrar o expediente fazem parte do plano, não são o prêmio por cumpri-lo.",
        "Escolha hoje a hora em que o computador será desligado amanhã.",
    ),
)


def _productivity_ebook(rng: random.Random) -> Doc:
    author = pools.person(rng, "br")
    title, subtitle = rng.choice(
        (
            ("O Dia Cabe", "um jeito mais leve de organizar o seu tempo"),
            ("Menos Pressa", "como terminar o que importa e largar o resto"),
            ("Agenda Possível", "pequenos hábitos para quem vive sem tempo"),
        )
    )
    chapters = sorted(rng.sample(_FOCUS_CHAPTERS, rng.randint(3, 5)), key=_FOCUS_CHAPTERS.index)
    text = page(
        f"{title.upper()}\n{subtitle}\n\n{author}",
        maybe(rng, 0.5, f"E-book gratuito\n{pools.brand(rng, 'br')} Editora, {pools.date(rng).year}"),
        "Sumário\n" + "\n".join(f"Capítulo {index} - {name}" for index, (name, _, _) in enumerate(chapters, 1)),
        maybe(rng, 0.6, "Para começar\nEscrevi estas páginas para ler no ônibus, na fila ou antes de dormir. Não há fórmula aqui, e desconfie de quem vende uma. Há apenas o que funcionou comigo e com as pessoas que acompanhei nos últimos anos. Leia um capítulo por dia e experimente antes de passar ao seguinte."),
        *(f"Capítulo {index}\n{name}\n\n{first}\n\n{second}" for index, (name, first, second) in enumerate(chapters, 1)),
        maybe(rng, 0.5, f"Sobre quem escreve\n{author} dá aulas e oficinas sobre organização pessoal e mora em {pools.address(rng, 'br').city}."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice((title, f"ebook {title}", "ebook produtividade"))))  # fmt: skip


# --- triage --------------------------------------------------------------------------------


def _medical_leave(rng: random.Random) -> Doc:
    day, place = pools.date(rng), pools.address(rng, "br")
    count = rng.choice((1, 2, 3, 5, 7, 10, 14))
    words = {1: "um", 2: "dois", 3: "três", 5: "cinco", 7: "sete", 10: "dez", 14: "quatorze"}
    patient = pools.person(rng, "br")
    span = f"{count} ({words[count]}) {'dia' if count == 1 else 'dias'}"
    came = _clock(rng, 7, 18)
    body = rng.choice(
        (
            f"Atesto que {patient}, CPF {pools.cpf(rng)}, passou por consulta hoje, às {came}, e deve ficar {span} em repouso, sem trabalhar, a partir desta data.",
            f"Atesto, a pedido do(a) paciente {patient}, que ele(a) esteve sob meus cuidados nesta data e precisa de {span} de afastamento de suas atividades.",
            f"Paciente: {patient}\nAtendido(a) às {came}. Recomendo afastamento do trabalho e da escola por {span}, de {_day(day)} a {_day(day + _days(count - 1))}.",
        )
    )
    text = page(
        f"{rng.choice(('Clínica', 'Hospital', 'Pronto Atendimento'))} {pools.brand(rng, 'br')}\n{place}\nTel. {pools.phone(rng, 'br')}",
        rng.choice(("ATESTADO MÉDICO", "Atestado", "ATESTADO")),
        body,
        maybe(rng, 0.5, f"CID {rng.choice(('J11', 'M54.5', 'A09', 'S93.4', 'H10', 'G43'))} (informado com autorização do(a) paciente)"),
        f"{place.city}, {_long(day)}",
        f"Dr(a). {pools.person(rng, 'br')}\n{rng.choice(('Clínica Médica', 'Ortopedia', 'Medicina de Família', 'Oftalmologia'))}\nCRM-{place.state} {pools.digits(rng, 6)}" + maybe(rng, 0.5, f"  RQE {pools.digits(rng, 5)}"),
        maybe(rng, 0.3, "Assinado digitalmente. Confira a validade lendo o código ao lado."),
    )  # fmt: skip
    if rng.random() < 0.35:
        text = noise.ocr_noise(text, rng, rng.choice((0.01, 0.03)))
    return Doc(text, pools.filename(rng, _PT, rng.choice(("atestado", "atestado medico", "atestado trabalho"))))  # fmt: skip


def _report_card(rng: random.Random) -> Doc:
    year = pools.date(rng).year
    terms = rng.randint(1, 4)
    subjects = ("Língua Portuguesa", "Matemática", "Ciências", "História", "Geografia", "Arte", "Educação Física", "Língua Inglesa")  # fmt: skip
    rows = [["Componente curricular", *(f"{n}º bim" for n in range(1, terms + 1)), "Faltas", *(["Média"] if terms == 4 else [])]]  # fmt: skip
    lowest = 10.0
    for subject in subjects:
        grades = [rng.randint(9, 20) / 2 for _ in range(terms)]
        mean = sum(grades) / terms
        lowest = min(lowest, mean)
        rows.append([subject, *(_dec(grade) for grade in grades), str(rng.randint(0, 7)), *([_dec(mean)] if terms == 4 else [])])  # fmt: skip
    result = "APROVADO(A)" if lowest >= 6 else "EM RECUPERAÇÃO"
    child = pools.person(rng, "br")
    text = page(
        f"{rng.choice(('Escola Municipal', 'Colégio', 'Escola Estadual'))} {pools.brand(rng, 'br')}\n{rng.choice(('BOLETIM ESCOLAR', 'Boletim do aluno', 'BOLETIM DE NOTAS E FALTAS'))} {year}",
        pools.columns(
            [
                [f"Aluno(a): {child}", f"Nº {rng.randint(1, 38)}"],
                [f"Turma: {rng.randint(5, 9)}º ano {rng.choice('ABC')} - {rng.choice(('manhã', 'tarde'))}", f"Prof(a). regente: {pools.person(rng, 'br')}"],
            ]
        ),
        pools.columns(rows, align="lrrrrrr"),
        maybe(rng, 0.7, "Média para aprovação: 6,0. Frequência mínima: 75% das aulas."),
        f"Situação: {result}" if terms == 4 else "Situação: cursando",
        maybe(rng, 0.5, "Observação do conselho de classe: " + rng.choice(("participa bem das aulas, mas precisa entregar as tarefas no prazo.", "mostrou grande avanço na leitura.", "conversa em excesso durante as explicações."))),
        maybe(rng, 0.5, "Ciência do responsável: ____________________________"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("boletim", f"boletim escolar {year}", f"boletim {child.split()[0]}"))))  # fmt: skip


def _song_chords(rng: random.Random) -> Doc:
    key, chords = rng.choice(
        (
            ("G", ("G", "D/F#", "Em7", "C9")),
            ("D", ("D", "A/C#", "Bm7", "G")),
            ("C", ("C", "G/B", "Am7", "F7M")),
            ("A", ("A", "E/G#", "F#m7", "D")),
        )
    )
    title, verses, chorus = rng.choice(
        (
            (
                "Janela do Trem",
                (("Deixei um bilhete na mesa da sala", "e a chave debaixo do vaso de flor"), ("O trem apitou, eu guardei minha fala", "no bolso rasgado do velho andador")),
                (("Ô, janela, me leva contigo", "que a serra é comprida e o céu é meu abrigo"),),
            ),
            (
                "Varanda de Junho",
                (("A lua chegou sem bater na porta", "sentou na varanda, pediu um café"), ("Falou que a saudade é uma linha torta", "que a gente costura sem saber como é")),
                (("E eu fico, eu fico, até clarear", "contando as estrelas pra não te ligar"),),
            ),
            (
                "Barco de Papel",
                (("Menino da rua de pedra molhada", "soltou na enxurrada um barco de papel"), ("Levou seu recado, sua carta dobrada", "pro lado de lá, onde o rio encontra o céu")),
                (("Vai, barquinho, não olha pra trás", "que a chuva que leva também satisfaz"),),
            ),
        )
    )  # fmt: skip

    def sung(pairs: tuple[tuple[str, str], ...]) -> str:
        lines = []
        for first, second in pairs:
            for line, (left, right) in ((first, chords[:2]), (second, chords[2:])):
                lines += [f"{left}{' ' * (len(line) // 2)}{right}", line]
        return "\n".join(lines)

    capo = rng.choice((0, 0, 2, 3))
    text = page(
        f"{title}\n{pools.person(rng, 'br')}" + maybe(rng, 0.4, f" e {pools.person(rng, 'br')}"),
        f"Tom: {key}" + (f"\nCapotraste na {capo}ª casa" if capo else ""),
        maybe(rng, 0.6, "Intro: " + "  ".join(chords * rng.randint(1, 2))),
        f"[Primeira parte]\n{sung(verses[:1])}",
        f"[Segunda parte]\n{sung(verses[1:])}",
        f"[Refrão]\n{sung(chorus)}",
        maybe(rng, 0.5, "[Solo]\nE|-----------3-2-0-----|\nB|-----0-3---------3---|\nG|---0-----------------|\nD|---------------------|"),
        rng.choice(("(repete o refrão 2x)", "Final: " + chords[0], "Batida: ↓ ↓↑ ↑↓↑")),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice((f"{title} cifra", f"cifra {title}", title)), rng.choice(("pdf", "txt", "docx"))))  # fmt: skip


def _workout_sheet(rng: random.Random) -> Doc:
    day = pools.date(rng)
    groups = {
        "Peito e tríceps": ("Supino reto com barra", "Supino inclinado com halteres", "Crucifixo na máquina", "Tríceps na corda", "Tríceps francês"),
        "Costas e bíceps": ("Puxada na frente", "Remada baixa", "Remada curvada", "Rosca direta", "Rosca martelo"),
        "Pernas": ("Agachamento livre", "Leg press 45°", "Cadeira extensora", "Mesa flexora", "Panturrilha em pé"),
        "Ombros e abdômen": ("Desenvolvimento com halteres", "Elevação lateral", "Remada alta", "Prancha", "Abdominal infra"),
    }  # fmt: skip
    names = rng.sample(list(groups), rng.randint(2, 4))
    blocks = []
    for letter, name in zip("ABCD", names, strict=False):
        rows = [["Exercício", "Séries", "Repetições", "Carga", "Descanso"]]
        for move in rng.sample(groups[name], rng.randint(3, 5)):
            still = move == "Prancha"
            rows.append([move, str(rng.choice((3, 4))), "40 s" if still else rng.choice(("8 a 10", "10 a 12", "12", "15")), "-" if still else f"{rng.randrange(6, 80, 2)} kg", f"{rng.choice((45, 60, 90))} s"])  # fmt: skip
        blocks.append(f"TREINO {letter} - {name}\n{pools.columns(rows)}")
    text = page(
        rng.choice(("FICHA DE TREINO", "Ficha de musculação", "Treino " + "ABCD"[: len(names)])),
        f"Aluno(a): {pools.person(rng, 'br')}\nProfessor(a): {pools.person(rng, 'br')}\nInício: {_day(day)}   Trocar em: {_day(day + _days(rng.choice((42, 56, 60))))}\nObjetivo: {rng.choice(('ganho de massa', 'emagrecimento', 'condicionamento', 'fortalecimento dos joelhos'))}",
        maybe(rng, 0.6, f"Aquecimento: {rng.choice((5, 8, 10))} minutos de {rng.choice(('esteira', 'bicicleta', 'elíptico'))}"),
        *blocks,
        maybe(rng, 0.5, "Aumente a carga quando completar todas as repetições com folga."),
        maybe(rng, 0.4, "Dor nas articulações? Pare e chame o professor."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("treino", "ficha treino", "treino academia")), rng.choice(("pdf", "docx"))))  # fmt: skip


def _household_budget(rng: random.Random) -> Doc:
    year = pools.date(rng).year
    income = rng.sample(("Salário", "Salário do cônjuge", "Aluguel recebido", "Freelas", "13º salário", "Pensão"), rng.randint(2, 4))  # fmt: skip
    fixed = rng.sample(("Aluguel", "Condomínio", "Luz", "Água", "Internet", "Escola das crianças", "Plano de saúde", "Seguro do carro", "Financiamento do carro"), rng.randint(5, 8))  # fmt: skip
    varied = rng.sample(("Mercado", "Farmácia", "Combustível", "Lazer", "Roupas", "Presentes", "Delivery", "Salão", "Pet"), rng.randint(4, 7))  # fmt: skip
    months = [month[:3] for month in _MONTHS]
    if rng.random() < 0.4:
        months = [_MONTHS[rng.randrange(12)]]
    # A sheet comes out as its distinct pieces of text, a line each, with no numbers.
    cells = [
        rng.choice(
            (f"Orçamento familiar {year}", "Orçamento da casa", f"Planilha de gastos {year}")
        ),
        *months,
        "Receitas",
        *income,
        "Total de receitas",
        "Despesas fixas",
        *fixed,
        "Despesas variáveis",
        *varied,
        "Total de despesas",
        rng.choice(("Sobra do mês", "Saldo", "Receitas - despesas")),
        *(("Previsto", "Realizado", "Diferença") if rng.random() < 0.6 else ()),
        *(("Meta: guardar 10% todo mês",) if rng.random() < 0.4 else ()),
        *(("Rever o plano do celular",) if rng.random() < 0.3 else ()),
    ]
    return Doc("\n".join(cells), pools.filename(rng, _PT, rng.choice(("orcamento familiar", f"gastos {year}", "planilha orçamento")), rng.choice(("xlsx", "xlsx", "ods"))))  # fmt: skip


def _resignation_letter(rng: random.Random) -> Doc:
    day, place = pools.date(rng), pools.address(rng, "br")
    worker, firm = pools.person(rng, "br"), pools.company(rng, "br")
    role = rng.choice(("auxiliar administrativo", "vendedor(a)", "analista de sistemas", "recepcionista", "motorista", "assistente de compras"))  # fmt: skip
    serves = rng.random() < 0.6
    last = day + _days(30 if serves else 0)
    opening = rng.choice(
        (
            f"Venho comunicar que decidi deixar o cargo de {role} que ocupo nesta empresa.",
            f"Por esta carta, peço demissão da função de {role}, por motivos pessoais.",
            f"Escrevo para informar a minha saída da empresa, onde trabalho como {role}.",
        )
    )
    notice = (
        f"Cumprirei o aviso prévio de 30 dias, e meu último dia de trabalho será {_day(last)}."
        if serves
        else "Peço, se possível, a dispensa do aviso prévio, pois tenho data para assumir um novo compromisso."
    )
    text = page(
        maybe(rng, 0.6, f"{place.city}, {_long(day)}"),
        rng.choice((f"À {firm}\nA/C Recursos Humanos", f"Prezado(a) {pools.person(rng, 'br')},", f"Ao Departamento de Pessoal da {firm}")),
        maybe(rng, 0.6, rng.choice(("Assunto: pedido de demissão", "CARTA DE DEMISSÃO"))),
        opening,
        notice,
        maybe(rng, 0.7, rng.choice(("Agradeço a confiança e tudo o que aprendi com a equipe nesse período.", "Fico à disposição para passar o serviço a quem for me substituir.", "Levo daqui bons amigos e muito aprendizado."))),
        rng.choice(("Atenciosamente,", "Cordialmente,", "Sem mais,")),
        f"{worker}\nCPF {pools.cpf(rng)}",
        maybe(rng, 0.4, "Recebido em ____/____/______\n\n____________________________\nEmpregador"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("carta de demissao", "pedido de demissão", "carta rh")), rng.choice(("docx", "docx", "pdf"))))  # fmt: skip


def _lesson_slides(rng: random.Random) -> Doc:
    subject, title, slides = rng.choice(
        (
            (
                "Biologia",
                "Fotossíntese",
                [
                    "O que vamos ver hoje\nOnde acontece\nFase clara e fase escura\nO que muda com luz, água e temperatura",
                    "Onde acontece?\nNo cloroplasto\nTilacoides: captam a luz\nEstroma: monta o açúcar",
                    "A conta da planta\n6 CO₂ + 6 H₂O → C₆H₁₂O₆ + 6 O₂",
                    "Fase clara\nPrecisa de luz\nQuebra a água\nLibera oxigênio\nProduz ATP e NADPH",
                    "Ciclo de Calvin\nNão depende da luz diretamente\nUsa o ATP e o NADPH\nFixa o gás carbônico",
                    "Para pensar\nPor que uma planta no escuro fica amarela?",
                ],
            ),
            (
                "História",
                "Revolução Industrial",
                [
                    "Roteiro da aula\nInglaterra, século XVIII\nDa oficina à fábrica\nVida operária",
                    "Por que a Inglaterra?\nCarvão e ferro\nCercamento dos campos\nPortos e colônias",
                    "Máquinas\nTear mecânico\nMáquina a vapor\nLocomotiva",
                    "O outro lado\nJornadas de 14 horas\nTrabalho infantil\nCidades sem esgoto",
                    "Reações\nQuebra de máquinas\nPrimeiros sindicatos\nLeis de fábrica",
                    "Debate\nO que mudou e o que continua igual no trabalho de hoje?",
                ],
            ),
            (
                "Matemática",
                "Porcentagem no dia a dia",
                [
                    "Começo de conversa\nOnde você viu o símbolo % nesta semana?",
                    "Três jeitos de escrever\n25% = 25/100 = 0,25",
                    "Desconto\nPreço: 80 reais\n15% de 80 = 12\nPaga 68",
                    "Aumento\nMultiplique por 1,10 para somar 10%",
                    "Cuidado!\nSubir 10% e depois cair 10% não volta ao mesmo valor",
                    "Em duplas\nCaderno, página 47, questões 1 a 6",
                ],
            ),
        )
    )  # fmt: skip
    chosen = sorted(rng.sample(slides, rng.randint(4, 6)), key=slides.index)
    text = page(
        f"{title}\n{subject} - {rng.randint(6, 9)}º ano\nProf(a). {pools.person(rng, 'br')}",
        *chosen,
        maybe(rng, 0.5, "Para casa\n" + rng.choice(("Resumo de uma página", "Trazer uma notícia sobre o tema", "Terminar a lista de exercícios"))),
        maybe(rng, 0.5, rng.choice(("Dúvidas?", "Obrigado(a)!", "Até a próxima aula"))),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice((f"aula {title.lower()}", f"slides {subject.lower()}", title)), rng.choice(("pptx", "pptx", "odp"))))  # fmt: skip


def _parcel_code(rng: random.Random) -> str:
    """A postal tracking code with a check digit that is always wrong, so it is no parcel's."""
    serial = pools.digits(rng, 8)
    total = sum(int(n) * weight for n, weight in zip(serial, (8, 6, 4, 2, 3, 5, 9, 7), strict=True))
    right = {0: 5, 1: 0}.get(total % 11, 11 - total % 11)
    return f"{''.join(rng.choices('ABCDEFGHJKLNOPQRS', k=2))}{serial}{(right + 1) % 10}BR"


def _parcel_tracking(rng: random.Random) -> Doc:
    posted = pools.date(rng)
    origin, target = pools.address(rng, "br"), pools.address(rng, "br")
    code = _parcel_code(rng)
    # Never as far as the door: a delivery that is confirmed would be a receipt.
    events = [
        ("Objeto postado", f"{origin.city} - {origin.state}"),
        ("Em trânsito para a unidade de tratamento", f"{origin.city} - {origin.state}"),
        ("Chegou à unidade de tratamento", f"{target.city} - {target.state}"),
        ("Saiu para o endereço do destinatário", f"{target.city} - {target.state}"),
        ("Ninguém em casa: haverá nova tentativa no próximo dia útil", f"{target.city} - {target.state}"),
    ][: rng.randint(2, 5)]  # fmt: skip
    when, lines = posted, []
    for index, (event, where) in enumerate(events):
        when += _days(rng.randint(1, 3) if index else 0)
        lines.append(f"{_day(when)} {_clock(rng)}\n{event}\n{where}")
    text = page(
        f"{pools.brand(rng, 'br')} {rng.choice(('Entregas', 'Encomendas', 'Transportes'))}\nRastreamento",
        f"Código do objeto\n{code}",
        f"{rng.choice(('Situação atual', 'Último status'))}: {events[-1][0]}\nPrevisão: até {_day(when + _days(rng.randint(2, 8)))}",
        "\n\n".join(reversed(lines)),
        maybe(rng, 0.5, "Quer receber avisos? Cadastre seu celular."),
        maybe(rng, 0.4, "O prazo conta em dias úteis e pode mudar em áreas de difícil acesso."),
        maybe(rng, 0.4, "Rastrear outro objeto    Ajuda    Agências próximas"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("rastreamento", f"rastreio {code}", "minha encomenda")), rng.choice(("html", "pdf"))))  # fmt: skip


def _financing_simulation(rng: random.Random) -> Doc:
    day = pools.date(rng)
    price = rng.randrange(18_000_000, 80_000_000, 1_000_000)
    down = price * rng.choice((20, 25, 30, 40)) // 100
    loan = price - down
    count = rng.choice((180, 240, 300, 360, 420))
    yearly = rng.randint(880, 1290) / 100
    monthly = (1 + yearly / 100) ** (1 / 12) - 1
    sac = rng.random() < 0.6
    cover = loan * rng.randint(16, 30) // 100_000  # death and disability
    damage = price * 8 // 100_000
    owed, rows, first = float(loan), [], 0
    for number in range(1, 5):
        interest = owed * monthly
        paid = loan / count if sac else loan * monthly / (1 - (1 + monthly) ** -count) - interest
        owed -= paid
        due = round(interest) + round(paid) + cover + damage
        rows.append([str(number), _bare(round(paid)), _bare(round(interest)), _bare(cover + damage), _bare(due), _bare(round(owed))])  # fmt: skip
        if number == 1:
            first = due
    text = page(
        f"Banco {pools.brand(rng, 'br')}\n{rng.choice(('Simulação de financiamento imobiliário', 'Simulador habitacional - Resultado', 'SUA SIMULAÇÃO'))}",
        pools.columns(
            [
                ["Valor do imóvel", _brl(price)],
                ["Entrada", _brl(down)],
                ["Valor financiado", _brl(loan)],
                ["Prazo", f"{count} meses"],
                ["Sistema de amortização", "SAC" if sac else "Price"],
                ["Juros", f"{_dec(yearly, 2)}% ao ano + TR"],
                ["CET estimado", f"{_dec(yearly + rng.randint(45, 130) / 100, 2)}% ao ano"],
            ]
        ),
        "Primeiras parcelas\n" + pools.columns([["Nº", "Amortização", "Juros", "Seguros", "Parcela", "Saldo devedor"], *rows], align="rrrrrr"),
        f"Primeira parcela: {_brl(first)}\nRenda familiar necessária: {_brl(first * 10 // 3)}",
        maybe(rng, 0.7, "Seguros: morte e invalidez permanente (MIP) e danos físicos ao imóvel (DFI)."),
        rng.choice(("Os valores são estimativas e não garantem a aprovação do crédito.", "Isto é apenas uma simulação. As condições finais dependem da análise de crédito e da avaliação do imóvel.", "Simulação sem compromisso, válida somente para consulta.")),
        maybe(rng, 0.6, f"Simulado em {_day(day)} às {_clock(rng)}"),
        maybe(rng, 0.4, "Gostou? Leve RG, comprovante de renda e certidão de estado civil a uma agência."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _PT, rng.choice(("simulacao financiamento", "simulação apto", "simulador habitacional"))))  # fmt: skip


TEMPLATES = [
    Template(id="pt/receipts/ride-hailing-trip", lang="pt", category="receipts", imitates="recibo de corrida por aplicativo, recebido por e-mail", hard=False, held_out=True, render=_ride_receipt),
    Template(id="pt/receipts/yearly-clearance", lang="pt", category="receipts", imitates="declaração anual de quitação de débitos de uma prestadora de serviço", hard=True, held_out=True, render=_yearly_clearance),
    Template(id="pt/receipts/boleto-payment-proof", lang="pt", category="receipts", imitates="comprovante bancário de pagamento de boleto, com vencimento e linha digitável", hard=True, held_out=True, render=_slip_payment_proof),
    Template(id="pt/bills/condominium-fee", lang="pt", category="bills", imitates="boleto de condomínio com a composição da cota e avisos aos moradores", hard=False, held_out=True, render=_condominium_fee),
    Template(id="pt/bills/tuition", lang="pt", category="bills", imitates="mensalidade de escola ou faculdade com desconto por pontualidade", hard=False, held_out=True, render=_tuition_slip),
    Template(id="pt/bills/mei-monthly-tax", lang="pt", category="bills", imitates="guia DAS mensal do microempreendedor individual", hard=True, held_out=True, render=_mei_tax_slip),
    Template(id="pt/statements/meal-card", lang="pt", category="statements", imitates="extrato de cartão de vale-alimentação ou refeição", hard=False, held_out=True, render=_meal_card_statement),
    Template(id="pt/statements/social-security-history", lang="pt", category="statements", imitates="extrato previdenciário CNIS com vínculos e remunerações", hard=True, held_out=True, render=_social_security_history),
    Template(id="pt/statements/crypto-account", lang="pt", category="statements", imitates="extrato de conta em corretora de criptoativos", hard=False, held_out=True, render=_crypto_statement),
    Template(id="pt/contracts/property-sale-promise", lang="pt", category="contracts", imitates="promessa de compra e venda de imóvel entre particulares", hard=False, held_out=True, render=_property_sale),
    Template(id="pt/contracts/company-articles", lang="pt", category="contracts", imitates="contrato social de sociedade limitada", hard=False, held_out=True, render=_company_articles),
    Template(id="pt/contracts/gym-membership", lang="pt", category="contracts", imitates="contrato de adesão de academia, com regras de uso e parcelas", hard=True, held_out=True, render=_gym_membership),
    Template(id="pt/identity/death-certificate", lang="pt", category="identity", imitates="certidão de óbito de cartório de registro civil", hard=False, held_out=True, render=_death_certificate),
    Template(id="pt/identity/migrant-registration-card", lang="pt", category="identity", imitates="carteira de registro nacional migratório digitalizada, com ruído de OCR", hard=True, held_out=True, render=_migrant_card),
    Template(id="pt/identity/professional-council-card", lang="pt", category="identity", imitates="carteira de identidade profissional de um conselho regional", hard=True, held_out=True, render=_council_card),
    Template(id="pt/manuals/motorcycle", lang="pt", category="manuals", imitates="manual do proprietário de motocicleta", hard=False, held_out=True, render=_motorcycle_manual),
    Template(id="pt/manuals/power-drill", lang="pt", category="manuals", imitates="manual de furadeira de impacto", hard=False, held_out=True, render=_drill_manual),
    Template(id="pt/manuals/portal-guide", lang="pt", category="manuals", imitates="passo a passo para usar um portal na internet", hard=True, held_out=True, render=_portal_guide),
    Template(id="pt/reading/epidemiological-bulletin", lang="pt", category="reading", imitates="boletim epidemiológico municipal sobre dengue", hard=False, held_out=True, render=_epidemiological_bulletin),
    Template(id="pt/reading/news-article", lang="pt", category="reading", imitates="notícia de jornal salva da internet, com menus em volta", hard=True, held_out=True, render=_news_article),
    Template(id="pt/reading/productivity-ebook", lang="pt", category="reading", imitates="e-book curto sobre organização do tempo", hard=False, held_out=True, render=_productivity_ebook),
    Template(id="pt/triage/medical-leave-note", lang="pt", category=TRIAGE, imitates="atestado médico de afastamento", hard=False, held_out=True, render=_medical_leave),
    Template(id="pt/triage/school-report-card", lang="pt", category=TRIAGE, imitates="boletim escolar com notas e faltas", hard=True, held_out=True, render=_report_card),
    Template(id="pt/triage/song-chords", lang="pt", category=TRIAGE, imitates="letra de música com cifra para violão", hard=False, held_out=True, render=_song_chords),
    Template(id="pt/triage/workout-sheet", lang="pt", category=TRIAGE, imitates="ficha de treino de musculação", hard=False, held_out=True, render=_workout_sheet),
    Template(id="pt/triage/household-budget", lang="pt", category=TRIAGE, imitates="planilha de orçamento familiar, só com os textos das células", hard=True, held_out=True, render=_household_budget),
    Template(id="pt/triage/resignation-letter", lang="pt", category=TRIAGE, imitates="carta de demissão com aviso prévio", hard=True, held_out=True, render=_resignation_letter),
    Template(id="pt/triage/lesson-slides", lang="pt", category=TRIAGE, imitates="slides de uma aula do ensino fundamental", hard=False, held_out=True, render=_lesson_slides),
    Template(id="pt/triage/parcel-tracking", lang="pt", category=TRIAGE, imitates="página de rastreamento de encomenda ainda a caminho", hard=False, held_out=True, render=_parcel_tracking),
    Template(id="pt/triage/mortgage-simulation", lang="pt", category=TRIAGE, imitates="simulação de financiamento imobiliário, sem compromisso", hard=True, held_out=True, render=_financing_simulation),
]  # fmt: skip
