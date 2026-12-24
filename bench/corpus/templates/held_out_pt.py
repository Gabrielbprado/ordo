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


TEMPLATES = [
    Template(id="pt/receipts/service-receipt", lang="pt", category="receipts", imitates="recibo de prestação de serviço de pessoa física", hard=False, held_out=True, render=_service_receipt),
    Template(id="pt/receipts/grocery-coupon", lang="pt", category="receipts", imitates="cupom fiscal de supermercado, escaneado", hard=True, held_out=True, render=_grocery_coupon),
    Template(id="pt/bills/credit-card", lang="pt", category="bills", imitates="fatura de cartão de crédito, com lista de compras", hard=True, held_out=True, render=_credit_card_bill),
    Template(id="pt/bills/property-tax", lang="pt", category="bills", imitates="carnê de IPTU de prefeitura", hard=False, held_out=True, render=_property_tax),
    Template(id="pt/statements/fgts", lang="pt", category="statements", imitates="extrato do FGTS do trabalhador", hard=False, held_out=True, render=_fgts),
    Template(id="pt/statements/investments", lang="pt", category="statements", imitates="extrato mensal de investimentos de corretora", hard=False, held_out=True, render=_investments),
    Template(id="pt/contracts/nda", lang="pt", category="contracts", imitates="acordo de confidencialidade", hard=False, held_out=True, render=_nda),
    Template(id="pt/contracts/insurance-policy", lang="pt", category="contracts", imitates="apólice de seguro de automóvel, prêmio quitado", hard=True, held_out=True, render=_insurance),
    Template(id="pt/identity/rg", lang="pt", category="identity", imitates="carteira de identidade (RG) escaneada, frente e verso", hard=True, held_out=True, render=_rg_scan),
    Template(id="pt/identity/marriage-certificate", lang="pt", category="identity", imitates="certidão de casamento, PDF digital", hard=False, held_out=True, render=_marriage_certificate),
    Template(id="pt/manuals/furniture-assembly", lang="pt", category="manuals", imitates="folheto de montagem de móvel", hard=False, held_out=True, render=_furniture_assembly),
    Template(id="pt/manuals/router-quick-start", lang="pt", category="manuals", imitates="guia rápido de roteador, uma página", hard=True, held_out=True, render=_router_quick_start),
    Template(id="pt/reading/market-report", lang="pt", category="reading", imitates="relatório setorial de instituto de pesquisa", hard=False, held_out=True, render=_market_report),
    Template(id="pt/reading/money-article", lang="pt", category="reading", imitates="reportagem de revista sobre finanças pessoais", hard=True, held_out=True, render=_money_article),
    Template(id="pt/triage/boarding-pass", lang="pt", category=TRIAGE, imitates="cartão de embarque", hard=False, held_out=True, render=_boarding_pass),
    Template(id="pt/triage/prescription", lang="pt", category=TRIAGE, imitates="receita médica escaneada", hard=True, held_out=True, render=_prescription),
    Template(id="pt/triage/course-certificate", lang="pt", category=TRIAGE, imitates="certificado de conclusão de curso", hard=True, held_out=True, render=_course_certificate),
    Template(id="pt/triage/homework", lang="pt", category=TRIAGE, imitates="lista de exercícios escolares", hard=False, held_out=True, render=_homework),
    Template(id="pt/triage/chat-export", lang="pt", category=TRIAGE, imitates="conversa exportada de aplicativo de mensagens", hard=True, held_out=True, render=_chat_export),
    Template(id="pt/triage/blank-form", lang="pt", category=TRIAGE, imitates="ficha de inscrição em branco", hard=True, held_out=True, render=_blank_form),
]  # fmt: skip
