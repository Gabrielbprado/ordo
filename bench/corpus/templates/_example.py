"""Two worked templates, one per language.  Read them before writing your own.

This module is not part of the corpus: its name starts with an underscore, so the registry
skips it.  It is still checked, with `python -m bench.corpus check --only _example`, and
`python -m bench.corpus show en/bills/broadband-bill --seed 3` prints what it produces.

What the two show, and what a reviewer will look for in yours:

* **The label follows from the page.**  The receipt says what was paid and how; the bill
  names an amount and the day it falls due.  bench/TAXONOMY.md decides, and a document it
  cannot decide does not belong here.
* **A different seed is a different document, not the same one with new names.**  Sections
  come and go, independent blocks change places, and a label is worded the several ways
  real issuers word it.  Two renders should look like two companies' paperwork.
* **The text is what the extractor hands over.**  The bill is a digital PDF, so it is laid
  out with `pools.columns` the way `pdftotext -layout` would leave it.  The receipt is a
  scan, so it is plain lines put through `noise.ocr_noise`, and it is marked `hard`.
* **The arithmetic is right.**  Amounts are whole cents and the total is their sum.
* **Names, numbers and file names come from `pools`.**  The template supplies only what
  makes the document the kind of document it is.
"""

from __future__ import annotations

import datetime as dt
import random

from bench.corpus import noise, pools
from bench.corpus.api import Doc, Template

# --- pt: a pharmacy's till receipt, scanned ------------------------------------------------

#: `(description as the till prints it, unit price in cents)`.
_PHARMACY_ITEMS = (
    ("DIPIRONA SODICA 500MG 10CPR", 890),
    ("PARACETAMOL 750MG 20CPR", 1490),
    ("SORO FISIOLOGICO 0,9% 500ML", 990),
    ("VITAMINA C 1G EFERV 10CPR", 2290),
    ("PROTETOR SOLAR FPS50 200ML", 5990),
    ("FIO DENTAL 100M", 1290),
    ("SABONETE LIQ INFANTIL 200ML", 1890),
    ("CURATIVO TRANSPARENTE C/10", 790),
    ("ALCOOL GEL 70% 500ML", 1390),
    ("ESCOVA DENTAL MACIA", 1190),
    ("LOSARTANA POTASSICA 50MG 30CPR", 1990),
    ("OMEPRAZOL 20MG 28CAPS", 2490),
)
_COUPON_TITLES = (
    "Documento Auxiliar da Nota Fiscal de Consumidor Eletrônica",
    "DANFE NFC-e - Documento Auxiliar da Nota Fiscal de Consumidor Eletrônica",
    "CUPOM FISCAL ELETRÔNICO - SAT",
)


def _pharmacy_coupon(rng: random.Random) -> Doc:
    def brl(cents: int) -> str:
        return pools.money(cents, "br", symbol=False)

    shop = f"{rng.choice(('Drogaria', 'Farmácia', 'Drogarias'))} {pools.brand(rng, 'br')}"
    place = pools.address(rng, "br")
    when = pools.date(rng)
    clock = f"{rng.randrange(8, 22):02d}:{rng.randrange(60):02d}:{rng.randrange(60):02d}"

    items = rng.sample(_PHARMACY_ITEMS, rng.randint(1, 6))
    bought = [(name, rng.randint(1, 3), price) for name, price in items]
    total = sum(quantity * price for _, quantity, price in bought)
    discount = rng.choice((0, 0, total // 20, total // 10))
    paid = total - discount

    head = [
        f"{shop.upper()} {rng.choice(('LTDA', 'S.A.', 'LTDA ME'))}",
        f"CNPJ: {pools.cnpj(rng)}  IE: {pools.digits(rng, 12)}",
        *place.lines,
        rng.choice(_COUPON_TITLES),
    ]

    # A till prints each item on two lines, and a scan has no columns to keep anyway.
    lines = [rng.choice(("# CODIGO DESCRICAO QTD UN VL UNIT VL TOTAL", "ITEM CÓDIGO DESCRIÇÃO"))]
    for number, (name, quantity, price) in enumerate(bought, start=1):
        lines.append(f"{number:03d} {pools.digits(rng, 13)} {name}")
        lines.append(f"{quantity} UN x {brl(price)}  {brl(quantity * price)}")

    sums = [f"QTD. TOTAL DE ITENS {len(bought)}", f"VALOR TOTAL R$ {brl(total)}"]
    if discount:
        sums.append(f"{rng.choice(('DESCONTOS', 'Desconto'))} R$ {brl(discount)}")
        sums.append(f"VALOR A PAGAR R$ {brl(paid)}")
    sums.append("FORMA DE PAGAMENTO  VALOR PAGO R$")
    how = rng.choice(("Cartão de Débito", "Cartão de Crédito", "PIX", "Dinheiro"))
    if how == "Dinheiro":
        handed = (paid // 1000 + 1) * 1000
        sums += [f"Dinheiro  {brl(handed)}", f"Troco R$ {brl(handed - paid)}"]
    else:
        sums.append(f"{how}  {brl(paid)}")

    fiscal = [
        f"NFC-e nº {pools.digits(rng, 9)} Série {rng.randint(1, 9):03d}",
        f"Emissão: {pools.date_text(when, 'br')} {clock}",
        "Consulte pela Chave de Acesso em",
        f"www.nfce.fazenda.{place.state.lower()}.gov.br/consulta",
        " ".join(pools.digits(rng, 4) for _ in range(11)),
        f"Protocolo de Autorização: {pools.digits(rng, 15)}",
    ]

    # The fiscal block is always there.  What a chain prints around it, and in which
    # order, is its own business: optional pieces, shuffled.
    extras = [
        f"CONSUMIDOR - CPF {pools.cpf(rng)}"
        if rng.random() < 0.6
        else "CONSUMIDOR NÃO IDENTIFICADO"
    ]
    if rng.random() < 0.7:
        tax = total * rng.randint(9, 31) // 100
        extras.append(f"Tributos Totais Incidentes (Lei Federal 12.741/2012): R$ {brl(tax)}")
    if rng.random() < 0.4:
        operator = pools.person(rng, "br").split()[0]
        extras.append(
            f"Operador: {operator}  PDV {rng.randint(1, 12):02d}  Loja {rng.randint(1, 240):03d}"
        )
    if rng.random() < 0.4:
        extras.append(
            "Trocas somente com este cupom, em até 30 dias.\nMedicamentos não podem ser trocados."
        )
    if discount and rng.random() < 0.5:
        extras.append(f"Você economizou R$ {brl(discount)} nesta compra!")
    rng.shuffle(extras)

    page = "\n".join([*head, *lines, *sums, *fiscal, *extras])
    # Thermal paper scans badly: somewhere between a clean read and a poor one.
    text = noise.ocr_noise(page, rng, rng.uniform(0.01, 0.05))

    hint = rng.choice(
        ("cupom farmácia", "nota farmacia", "comprovante drogaria", f"farmacia {when:%d-%m-%Y}")
    )
    return Doc(text, pools.filename(rng, "pt", hint))


# --- en: a home broadband bill, as a digital PDF -------------------------------------------

_PLANS = ("Home 300", "Unlimited 500", "Essential 100", "Gigabit Plus", "Superfast 80")
#: `{post}` and `{cheque}` are filled in the way the document's country spells them.
_WAYS_TO_PAY = (
    "Online: sign in to your account and choose Pay my bill.",
    "By phone: call the number below and follow the payment option, any time.",
    "By {post}: send a {cheque} with the slip from this page. Do not send cash.",
    "At your bank: quote your account number as the payment reference.",
    "Automatic payments: set them up once and each bill is collected on its due date.",
)


def _broadband_bill(rng: random.Random) -> Doc:
    where = pools.region(rng, "en")

    def cash(cents: int) -> str:
        return pools.money(cents, where)

    provider = (
        f"{pools.brand(rng, where)} {rng.choice(('Broadband', 'Internet', 'Telecom', 'Connect'))}"
    )
    home = pools.address(rng, where)
    issued = pools.date(rng)
    due = issued + dt.timedelta(days=rng.randint(14, 28))

    charges = [
        (f"{rng.choice(_PLANS)} monthly service", rng.choice((2999, 3999, 4999, 5999, 7499)))
    ]
    if rng.random() < 0.5:
        charges.append(
            (rng.choice(("Wi-Fi router rental", "Equipment rental")), rng.choice((500, 800, 1000)))
        )
    if rng.random() < 0.3:
        charges.append(("Static IP address", 500))
    if rng.random() < 0.2:
        charges.append(("Late payment charge", rng.choice((500, 750, 1000))))
    subtotal = sum(amount for _, amount in charges)
    tax_label, tax_rate = (
        ("VAT at 20%", 20) if where == "uk" else ("Taxes and surcharges", rng.randint(5, 9))
    )
    total = subtotal + subtotal * tax_rate // 100

    # One wording per document for the two facts that make this a bill.
    owed = rng.choice(("Amount due", "Total due", "Total amount due", "Please pay"))
    pay_by = rng.choice(("Due date", "Payment due", "Pay by", "Due on"))

    # Two blocks that sit side by side on the page share their lines in the extracted text.
    sender = "\n".join((provider, *pools.address(rng, where).lines))
    facts = "\n".join(
        (
            rng.choice(("Your bill", "Bill", "Invoice", "Monthly bill")),
            f"Account number: {pools.digits(rng, rng.randint(8, 12))}",
            f"Bill date: {pools.date_text(issued, where, 'long')}",
            f"Invoice number: {pools.reference(rng, issued.year)}",
            "Page 1 of 2",
        )
    )
    blocks = [
        pools.side_by_side(sender, facts, gap=rng.randint(8, 20)),
        "\n".join((pools.person(rng, where), *home.lines)),
        pools.columns(
            [
                [owed, cash(total)],
                [pay_by, pools.date_text(due, where, rng.choice(("long", "abbr", "numeric")))],
            ],
            gap=rng.randint(4, 12),
        ),
    ]

    # A bill may say what became of the last one and still be a bill: it asks for money
    # by a date.  TAXONOMY.md, tie-break 1.
    if rng.random() < 0.5:
        previous = total + rng.randint(-600, 600)
        rows = [
            ["Previous balance", cash(previous)],
            ["Payment received, thank you", cash(-previous)],
            ["Balance brought forward", cash(0)],
        ]
        blocks.append(pools.columns(rows, align="lr", gap=rng.randint(6, 24)))

    rows = [
        ["Charges for this period"],
        *[[label, cash(amount)] for label, amount in charges],
        ["Subtotal", cash(subtotal)],
        [tax_label, cash(total - subtotal)],
        [owed, cash(total)],
    ]
    blocks.append(pools.columns(rows, align="lr", gap=rng.randint(6, 24)))

    # Below the charges it is furniture: which pieces a provider prints, and in which
    # order, changes from one to the next.
    spelling = (
        {"post": "post", "cheque": "cheque"}
        if where == "uk"
        else {"post": "mail", "cheque": "check"}
    )
    ways = [way.format(**spelling) for way in rng.sample(_WAYS_TO_PAY, rng.randint(2, 4))]
    furniture = ["Ways to pay\n" + "\n".join(f"- {way}" for way in ways)]
    if rng.random() < 0.5:
        furniture.append(
            f"Your usage\nData used this period: {rng.randint(40, 900)} GB\n"
            f"Average download speed: {rng.randint(60, 940)} Mbps"
        )
    if rng.random() < 0.4:
        furniture.append(
            f"If we do not receive payment by {pools.date_text(due, where, 'long')}, a late payment charge "
            "may be added to your next bill and your service may be restricted."
        )
    if rng.random() < 0.6:
        furniture.append(f"Service address: {home}")
    rng.shuffle(furniture)
    furniture.append(
        f"Questions about this bill? Call {pools.phone(rng, where)}, Monday to Friday, 8am to 8pm."
    )

    hint = rng.choice(
        ("broadband bill", "internet bill", f"{provider} invoice", f"bill {issued:%Y-%m}")
    )
    return Doc("\n\n".join(blocks + furniture), pools.filename(rng, "en", hint))


TEMPLATES = [
    Template(
        id="pt/receipts/pharmacy-coupon",
        lang="pt",
        category="receipts",
        imitates="cupom fiscal eletrônico (NFC-e) de farmácia, papel térmico escaneado e lido por OCR",
        hard=True,
        render=_pharmacy_coupon,
    ),
    Template(
        id="en/bills/broadband-bill",
        lang="en",
        category="bills",
        imitates="monthly home broadband bill from an internet provider, digital PDF",
        hard=False,
        render=_broadband_bill,
    ),
]
