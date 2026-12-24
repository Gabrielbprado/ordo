"""English documents, from the United States and the United Kingdom, to tune a classifier on.

The other half is in `held_out_en.py`.  Whoever writes a classifier may read this module and
must not read that one: see "The criterion" in bench/README.md.
"""

from __future__ import annotations

import datetime as dt
import random

from bench.corpus import noise, pools
from bench.corpus.api import TRIAGE, Doc, Lang, Template
from bench.corpus.pools import maybe, page

_EN: Lang = "en"

_GOODS = (
    ("Desk lamp, black", 2499), ("USB-C cable 2 m", 1299), ("Office chair", 18900), ("Cordless drill 18V", 8900),
    ("Notebook A5, pack of 3", 850), ("Stainless steel kettle", 3999), ("Wireless keyboard", 4500), ("Garden hose 15 m", 2750),
)  # fmt: skip


# --- receipts ------------------------------------------------------------------------------


def _store_receipt(rng: random.Random) -> Doc:
    region = pools.region(rng, _EN)
    items = [
        (name, rng.randint(1, 3), price) for name, price in rng.sample(_GOODS, rng.randint(1, 6))
    ]
    net = sum(count * price for _, count, price in items)
    tax = net * rng.randint(5, 9) // 100
    cash = rng.random() < 0.3
    total = net + tax if region == "us" else net
    given = -(-total // 2000) * 2000 if cash else total
    lines = [
        pools.brand(rng, region).upper(),
        *pools.address(rng, region).lines,
        f"{pools.date_text(pools.date(rng), region)} {rng.randint(8, 21):02d}:{rng.randrange(60):02d}  TILL {rng.randint(1, 12)}  TRANS {pools.digits(rng, 6)}",
        *(f"{count} {name} {pools.money(count * price, region)}" for name, count, price in items),
        f"SALES TAX {pools.money(tax, region)}"
        if region == "us"
        else f"INCLUDES VAT {pools.money(net // 6, region)}",
        f"TOTAL {pools.money(total, region)}",
        f"CASH {pools.money(given, region)}\nCHANGE {pools.money(given - total, region)}"
        if cash
        else f"CARD ************{pools.digits(rng, 4)} {pools.money(total, region)}\nAPPROVED",
        maybe(rng, 0.6, "Returns accepted within 30 days with this receipt"),
        maybe(rng, 0.6, "THANK YOU FOR SHOPPING WITH US"),
    ]
    text = noise.ocr_noise("\n".join(line for line in lines if line), rng, rng.uniform(0.01, 0.05))
    return Doc(text, pools.filename(rng, _EN, rng.choice(("receipt", "till receipt"))))


def _order_confirmation(rng: random.Random) -> Doc:
    region, day = pools.region(rng, _EN), pools.date(rng)
    items = [
        (name, rng.randint(1, 3), price) for name, price in rng.sample(_GOODS, rng.randint(1, 4))
    ]
    goods, postage = sum(count * price for _, count, price in items), rng.choice((0, 499, 799))
    rows = [["Item", "Qty", "Price"]] + [
        [name, str(count), pools.money(count * price, region)] for name, count, price in items
    ]
    rows += [
        ["Delivery", "", pools.money(postage, region) if postage else "FREE"],
        ["Order total", "", pools.money(goods + postage, region)],
    ]
    blocks = [
        f"{rng.choice(('Delivering to', 'Shipping address'))}\n{pools.person(rng, region)}\n{pools.address(rng, region)}",
        f"{rng.choice(('Payment method', 'Paid with'))}\nCard ending in {pools.digits(rng, 4)}. Your card has been charged.",
        maybe(
            rng,
            0.6,
            f"Estimated delivery: {pools.date_text(day + dt.timedelta(days=rng.randint(2, 9)), region, 'long')}",
        ),
    ]
    rng.shuffle(blocks)
    text = page(
        pools.brand(rng, region),
        f"{rng.choice(('Thank you for your order', 'Order confirmation', 'We have received your order'))}\n"
        f"Order {pools.reference(rng)}   Placed on {pools.date_text(day, region, 'long')}",
        pools.columns(rows, align="lrr"),
        *blocks,
    )
    return Doc(
        text,
        pools.filename(
            rng,
            _EN,
            rng.choice(("order confirmation", "order")),
            rng.choice(("pdf", "pdf", "html")),
        ),
    )


# --- bills ---------------------------------------------------------------------------------


def _energy_bill(rng: random.Random) -> Doc:
    region, day = pools.region(rng, _EN), pools.date(rng)
    due = day + dt.timedelta(days=rng.randint(14, 28))
    used, rate, standing = rng.randint(120, 1400), rng.randint(12, 34), rng.randint(900, 2600)
    total = used * rate + standing
    facts = pools.columns(
        [
            ["Account number", pools.digits(rng, 10)],
            [rng.choice(("Bill date", "Statement date")), pools.date_text(day, region, "long")],
            [
                rng.choice(("Payment due", "Due date", "Please pay by")),
                pools.date_text(due, region, "long"),
            ],
            [rng.choice(("Total amount due", "Amount due")), pools.money(total, region)],
        ]
    )
    charges = pools.columns(
        [
            [f"Electricity used {used} kWh", pools.money(used * rate, region)],
            [rng.choice(("Standing charge", "Customer charge")), pools.money(standing, region)],
            ["Total charges this period", pools.money(total, region)],
        ],
        align="lr",
    )
    blocks = [
        "Your charges\n" + charges,
        maybe(
            rng,
            0.6,
            f"Meter {pools.digits(rng, 8)}   Previous reading {used * 9}   Current reading {used * 10}",
        ),
        maybe(
            rng,
            0.5,
            f"A late fee of {pools.money(rng.randint(5, 15) * 100, region)} applies if we do not receive your payment by the due date.",
        ),
        maybe(
            rng,
            0.5,
            "How to pay\nOnline, by phone, by direct debit or by mail with the slip below.",
        ),
    ]
    rng.shuffle(blocks)
    customer = "\n".join((pools.person(rng, region), *pools.address(rng, region).lines))
    text = page(
        f"{pools.brand(rng, region)} {rng.choice(('Power & Light', 'Energy', 'Electric'))}\n{rng.choice(('Your electricity bill', 'Electric bill', 'Electric service statement'))}",
        pools.side_by_side(customer, facts, gap=12),
        *blocks,
        f"Questions? Call {pools.phone(rng, region)}",
    )
    return Doc(
        text, pools.filename(rng, _EN, rng.choice(("electric bill", f"energy bill {day:%b %Y}")))
    )


def _invoice(rng: random.Random) -> Doc:
    region, day = pools.region(rng, _EN), pools.date(rng)
    term = rng.choice((14, 30, 45))
    jobs = rng.sample(
        (
            "Website maintenance",
            "Bookkeeping services",
            "Copywriting",
            "On-site repair",
            "Photography, half day",
            "Translation",
        ),
        rng.randint(1, 4),
    )
    rows, total = [["Description", "Hours", "Rate", "Amount"]], 0
    for job in jobs:
        hours, rate = rng.randint(1, 30), rng.randint(30, 160) * 100
        total += hours * rate
        rows.append([job, str(hours), pools.money(rate, region), pools.money(hours * rate, region)])
    tax = total * 20 // 100 if region == "uk" else 0
    rows += [["VAT 20%", "", "", pools.money(tax, region)]] if tax else []
    rows += [
        [
            rng.choice(("Balance due", "Total due", "Amount due")),
            "",
            "",
            pools.money(total + tax, region),
        ]
    ]
    branch, account = pools.bank_account(rng, region)
    text = page(
        pools.side_by_side(
            "\n".join((pools.company(rng, region), *pools.address(rng, region).lines)),
            f"INVOICE\nInvoice no. {pools.reference(rng, day.year)}\nDate {pools.date_text(day, region)}\nDue {pools.date_text(day + dt.timedelta(days=term), region)}",
            gap=14,
        ),
        f"Bill to\n{pools.company(rng, region)}\n{pools.address(rng, region)}",
        pools.columns(rows, align="lrrr"),
        f"{rng.choice(('Terms', 'Payment terms'))}: net {term} days.",
        maybe(
            rng,
            0.7,
            f"Please pay by bank transfer. {'Sort code' if region == 'uk' else 'Routing'} {branch}, account {account}.",
        ),
        maybe(rng, 0.3, "Interest of 1.5% per month is charged on overdue amounts."),
    )
    return Doc(
        text, pools.filename(rng, _EN, rng.choice(("invoice", f"INV {pools.digits(rng, 4)}")))
    )


# --- statements ----------------------------------------------------------------------------


def _bank_statement(rng: random.Random) -> Doc:
    region, start = pools.region(rng, _EN), pools.date(rng).replace(day=1)
    end = start + dt.timedelta(days=27)
    branch, account = pools.bank_account(rng, region)
    opening = balance = rng.randint(50000, 900000)
    rows = [
        [
            "Date",
            rng.choice(("Description", "Details")),
            rng.choice(("Amount", "Paid in / out")),
            "Balance",
        ]
    ]
    for offset in sorted(rng.randrange(28) for _ in range(rng.randint(8, 24))):
        name, sign = rng.choice(
            (
                ("DIRECT DEBIT", -1),
                ("CARD PURCHASE", -1),
                ("PAYROLL DEPOSIT", 1),
                ("ATM WITHDRAWAL", -1),
                ("TRANSFER IN", 1),
                ("INTEREST PAID", 1),
                ("CHECK" if region == "us" else "CHEQUE", -1),
            )
        )
        amount = sign * rng.randint(300, 200000)
        balance += amount
        rows.append(
            [
                pools.date_text(start + dt.timedelta(days=offset), region),
                f"{name} {pools.brand(rng, region).upper()}",
                pools.money(amount, region, symbol=False),
                pools.money(balance, region, symbol=False),
            ]
        )
    summary = pools.columns(
        [
            ["Opening balance", pools.money(opening, region)],
            ["Closing balance", pools.money(balance, region)],
        ],
        align="lr",
    )
    blocks = [
        summary,
        rng.choice(("Transactions", "Account activity")) + "\n" + pools.columns(rows, align="llrr"),
    ]
    rng.shuffle(blocks)
    text = page(
        f"{pools.brand(rng, region)} Bank\n{rng.choice(('Statement of account', 'Checking account statement' if region == 'us' else 'Current account statement', 'Your monthly statement'))}",
        f"{pools.person(rng, region)}\n{pools.address(rng, region)}\n{'Sort code' if region == 'uk' else 'Routing number'} {branch}   Account {account}\n"
        f"Statement period {pools.date_text(start, region, 'long')} to {pools.date_text(end, region, 'long')}",
        *blocks,
        maybe(rng, 0.5, "Please check this statement and tell us about any error within 60 days."),
    )
    return Doc(
        text, pools.filename(rng, _EN, rng.choice(("bank statement", f"statement {start:%Y-%m}")))
    )


def _brokerage(rng: random.Random) -> Doc:
    region, day = pools.region(rng, _EN), pools.date(rng)
    rows, total = [["Holding", "Quantity", "Price", "Market value"]], 0
    for name in rng.sample(
        (
            "Total World Equity ETF",
            "Government Bond Fund",
            "Small Cap Index Fund",
            "Property Income Trust",
            "Cash",
        ),
        rng.randint(2, 5),
    ):
        count, price = rng.randint(5, 400), rng.randint(900, 30000)
        total += count * price
        rows.append(
            [name, str(count), pools.money(price, region), pools.money(count * price, region)]
        )
    blocks = [
        "Holdings\n" + pools.columns(rows, align="lrrr"),
        f"Activity\n{pools.date_text(day, region, 'abbr')}  {rng.choice(('Dividend reinvested', 'Buy', 'Contribution'))}  {pools.money(rng.randint(1000, 90000), region)}",
        maybe(
            rng,
            0.5,
            f"Change in value this quarter {pools.money(rng.randint(-200000, 400000), region)}",
        ),
    ]
    rng.shuffle(blocks)
    text = page(
        f"{pools.brand(rng, region)} {rng.choice(('Investments', 'Brokerage', 'Wealth'))}\n{rng.choice(('Quarterly account statement', 'Portfolio statement', 'Investment statement'))}",
        f"{pools.person(rng, region)}   Account {pools.digits(rng, 8)}   As of {pools.date_text(day, region, 'long')}\nTotal account value {pools.money(total, region)}",
        *blocks,
        maybe(rng, 0.6, "Investments can fall as well as rise in value."),
    )
    return Doc(
        text, pools.filename(rng, _EN, rng.choice(("portfolio statement", "brokerage statement")))
    )


# --- contracts -----------------------------------------------------------------------------


def _lease(rng: random.Random) -> Doc:
    region, day = pools.region(rng, _EN), pools.date(rng)
    rent, months = rng.randint(6, 40) * 10000, rng.choice((6, 12, 24))
    owner, renter = ("Landlord", "Tenant")
    clauses = [
        f"Premises. The {owner} lets to the {renter} the property at {pools.address(rng, region)}.",
        f"Term. The tenancy runs for {months} months from {pools.date_text(day, region, 'long')}.",
        f"Rent. The {renter} shall pay {pools.money(rent, region)} per month, in advance, on the first day of each month.",
        *rng.sample(
            (
                f"Deposit. The {renter} has paid a security deposit of {pools.money(rent, region)}.",
                f"Repairs. The {owner} shall keep the structure and exterior in repair.",
                f"Pets. No animal may be kept without the written consent of the {owner}.",
                f"Subletting. The {renter} shall not assign or sublet the premises.",
                "Notice. Either party may end this agreement by giving two months' written notice.",
                f"Utilities. The {renter} is responsible for gas, water and electricity.",
            ),
            rng.randint(2, 6),
        ),
    ]
    text = page(
        rng.choice(
            (
                "RESIDENTIAL LEASE AGREEMENT",
                "ASSURED SHORTHOLD TENANCY AGREEMENT" if region == "uk" else "HOUSE LEASE",
                "TENANCY AGREEMENT",
            )
        ),
        f'This agreement is made on {pools.date_text(day, region, "long")} between {pools.person(rng, region)} (the "{owner}") and {pools.person(rng, region)} (the "{renter}").',
        *(f"{n}. {clause}" for n, clause in enumerate(clauses, 1)),
        f"Signed by the parties\n{owner}: ______________\n{renter}: ______________",
    )
    return Doc(
        text,
        pools.filename(
            rng, _EN, rng.choice(("lease", "tenancy agreement")), rng.choice(("pdf", "docx"))
        ),
    )


def _services_agreement(rng: random.Random) -> Doc:
    region, day = pools.region(rng, _EN), pools.date(rng)
    clauses = [
        f"Services. The Contractor shall provide {rng.choice(('cleaning', 'software development', 'marketing', 'security'))} services as set out in Schedule 1.",
        f"Fees. The Client shall pay the Contractor {pools.money(rng.randint(5, 300) * 10000, region)} {rng.choice(('per month', 'on completion of each milestone'))}.",
        *rng.sample(
            (
                "Term and termination. Either party may terminate this Agreement on thirty days' written notice.",
                "Confidentiality. Each party shall keep the other's confidential information secret.",
                "Intellectual property. All work product is assigned to the Client on payment.",
                "Limitation of liability. Neither party is liable for indirect or consequential loss.",
                "Independent contractor. Nothing in this Agreement creates an employment relationship.",
                "Entire agreement. This Agreement supersedes all prior understandings.",
            ),
            rng.randint(3, 6),
        ),
        f"Governing law. This Agreement is governed by the laws of {'England and Wales' if region == 'uk' else 'the State of ' + pools.address(rng, region).state}.",
    ]
    text = page(
        rng.choice(
            ("SERVICES AGREEMENT", "MASTER SERVICES AGREEMENT", "INDEPENDENT CONTRACTOR AGREEMENT")
        ),
        f'Effective {pools.date_text(day, region, "long")}, by and between {pools.company(rng, region)} ("Client") and {pools.company(rng, region)} ("Contractor").',
        maybe(
            rng,
            0.5,
            "WHEREAS the Client wishes to engage the Contractor, the parties agree as follows:",
        ),
        *(f"{n}. {clause}" for n, clause in enumerate(clauses, 1)),
        maybe(rng, 0.6, "IN WITNESS WHEREOF the parties have executed this Agreement."),
    )
    return Doc(
        text,
        pools.filename(
            rng, _EN, rng.choice(("services agreement", "contract")), rng.choice(("pdf", "docx"))
        ),
    )


# --- identity ------------------------------------------------------------------------------


def _passport(rng: random.Random) -> Doc:
    region, issued = pools.region(rng, _EN), pools.date(rng).replace(day=10)
    name, country = pools.person(rng, region).upper().split(), "USA" if region == "us" else "GBR"
    born = pools.date(rng).replace(year=rng.randint(1950, 2004), day=rng.randint(1, 28))
    number = pools.digits(rng, 8)
    lines = [
        "UNITED STATES OF AMERICA"
        if region == "us"
        else "UNITED KINGDOM OF GREAT BRITAIN AND NORTHERN IRELAND",
        f"PASSPORT  Type P  Code {country}  Passport No. {number}",
        f"Surname {name[-1]}",
        f"Given names {' '.join(name[:-1])}",
        f"Nationality {'UNITED STATES OF AMERICA' if region == 'us' else 'BRITISH CITIZEN'}",
        f"Date of birth {pools.date_text(born, 'uk', 'abbr').upper()}  Sex {rng.choice('MF')}  Place of birth {pools.address(rng, region).city.upper()}",
        f"Date of issue {pools.date_text(issued, 'uk', 'abbr').upper()}  Date of expiry {pools.date_text(issued.replace(year=issued.year + 10), 'uk', 'abbr').upper()}",
    ]
    text = noise.ocr_noise("\n".join(lines), rng, rng.uniform(0.01, 0.06))
    zone = f"P<{country}{name[-1]}<<{'<'.join(name[:-1])}".ljust(44, "<")
    return Doc(
        f"{text}\n{zone}", pools.filename(rng, _EN, rng.choice(("passport", "passport scan")))
    )


def _birth_certificate(rng: random.Random) -> Doc:
    region, born = pools.region(rng, _EN), pools.date(rng)
    place = pools.address(rng, region)
    fields = [
        f"Name of child  {pools.person(rng, region)}",
        f"Date of birth  {pools.date_text(born, region, 'long')}",
        f"Place of birth  {place.city}",
        f"Mother's maiden name  {pools.person(rng, region, female=True)}",
        f"Father's name  {pools.person(rng, region, female=False)}",
        f"Date of registration  {pools.date_text(born + dt.timedelta(days=rng.randint(2, 40)), region, 'long')}",
    ]
    rng.shuffle(fields)
    head = (
        ("CERTIFIED COPY OF AN ENTRY OF BIRTH", "General Register Office")
        if region == "uk"
        else (
            "CERTIFICATE OF LIVE BIRTH",
            f"State of {place.state}, Department of Health, Office of Vital Records",
        )
    )
    text = page(
        "\n".join(head),
        "\n".join(fields),
        f"{rng.choice(('Registrar', 'Local registrar'))}: {pools.person(rng, region)}   No. {pools.digits(rng, 7)}",
        maybe(rng, 0.6, "This is a true copy of the record on file in this office."),
    )
    return Doc(text, pools.filename(rng, _EN, "birth certificate"))


# --- manuals -------------------------------------------------------------------------------


def _appliance_manual(rng: random.Random) -> Doc:
    product, steps = rng.choice(
        (
            ("Dishwasher", ("Load the racks with the largest items at the bottom.", "Fill the detergent dispenser.", "Choose a programme and press Start.")),
            ("Coffee Maker", ("Fill the tank with cold water up to the MAX line.", "Place a filter and ground coffee in the basket.", "Switch on and wait for the light to turn green.")),
            ("Vacuum Cleaner", ("Attach the hose until it clicks.", "Pull out the cord and plug it in.", "Press the pedal to switch on and turn the dial to adjust the suction.")),
        )
    )  # fmt: skip
    blocks = [
        "Cleaning and care\nUnplug the appliance and wipe it with a damp cloth. Do not use abrasive cleaners.",
        "Troubleshooting\nThe appliance does not start: check that it is plugged in.\nIt makes a loud noise: check that it stands level.",
        f"Technical data\nVoltage {rng.choice(('120 V', '230 V'))}   Power {rng.randint(6, 24) * 100} W   Weight {rng.randint(2, 45)} kg",
        "Limited warranty\nThis product is guaranteed for one year from the date of purchase. Keep your receipt.",
    ]
    rng.shuffle(blocks)
    text = page(
        f"{pools.brand(rng, 'us')}\n{product} {rng.choice('KLMX')}{rng.randint(100, 990)}\n{rng.choice(('User Manual', 'Instruction Manual', 'Owner’s Guide', 'Use and Care Guide'))}",
        maybe(
            rng,
            0.7,
            "Read all instructions before using this appliance and keep them for future reference.",
        ),
        "Important safety instructions\n- Do not operate with a damaged cord.\n- Keep children away.\n- Never immerse the appliance in water.",
        "Operation\n" + "\n".join(f"{n}. {step}" for n, step in enumerate(steps, 1)),
        *blocks[: rng.randint(2, 4)],
    )
    return Doc(text, pools.filename(rng, _EN, rng.choice(("user manual", f"{product} manual"))))


def _api_docs(rng: random.Random) -> Doc:
    tool = pools.brand(rng, "us").lower().replace(" ", "-")
    blocks = [
        f"## Authentication\n\nSend your key in the `Authorization` header. Keys are created with `{tool} keys create`.",
        "## Errors\n\n| Code | Meaning |\n| --- | --- |\n| 401 | the key is missing or revoked |\n| 429 | too many requests, retry later |",
        f"## Configuration\n\n`{tool}.toml` accepts `timeout` (seconds, default {rng.randint(5, 60)}) and `retries` (default {rng.randint(0, 5)}).",
        "## Pagination\n\nPass `cursor` from the previous response to read the next page.",
        f"## Upgrading\n\nRun `{tool} migrate` after installing a new version.",
    ]
    rng.shuffle(blocks)
    text = page(
        f"# {tool} {rng.choice(('documentation', 'API reference', 'developer guide'))}",
        f"## Installation\n\n    pip install {tool}\n\nRequires Python 3.{rng.randint(9, 13)} or later.",
        maybe(
            rng,
            0.6,
            f"## Quick start\n\n    import {tool.replace('-', '_')}\n    client = {tool.replace('-', '_')}.Client()\n    client.items.list(limit={rng.randint(5, 100)})",
        ),
        *blocks[: rng.randint(3, 5)],
    )
    return Doc(
        text,
        pools.filename(rng, _EN, rng.choice(("README", f"{tool} docs")), rng.choice(("md", "txt"))),
    )


# --- reading -------------------------------------------------------------------------------


def _paper(rng: random.Random) -> Doc:
    topic, finding = rng.choice(
        (
            ("Street Trees and Summer Temperature in Mid-Sized Cities", "shaded blocks were up to three degrees cooler"),
            ("Sleep Duration and Recall in Older Adults", "recall improved with regular sleep rather than with longer sleep"),
            ("Soil Moisture under Reduced Tillage", "moisture was retained for longer in untilled plots"),
            ("Reading Aloud and Vocabulary Growth", "children who were read to daily learned more new words"),
        )
    )  # fmt: skip
    year, count = pools.date(rng).year, rng.randint(30, 2000)
    authors = [pools.person(rng, "uk") for _ in range(rng.randint(1, 4))]
    intro = (
        f"Interest in this question has grown since {authors[0].split()[-1]} et al. ({year - rng.randint(2, 9)}). Earlier work relied on small groups and "
        "short observation periods, and its findings are difficult to compare. We address both limitations."
    )
    left = "Abstract\n" + f"We studied {count} cases over\ntwo years. We found that\n{finding}."
    text = page(
        f"{topic}\n{', '.join(authors)}\n{rng.choice(('Department of Statistics', 'School of Environment', 'Institute of Public Health'))}, University of {pools.address(rng, 'uk').city}",
        maybe(
            rng,
            0.5,
            f"Journal of {pools.brand(rng, 'uk')} Studies {rng.randint(3, 60)} ({year}) {rng.randint(1, 200)}-{rng.randint(201, 400)}",
        ),
        left
        if rng.random() < 0.5
        else pools.side_by_side(left, "Keywords\nfield study\nregression\npublic policy"),
        f"1 Introduction\n{intro}",
        f"2 Methods\nData were collected from {count} participants and analysed with a mixed-effects model.",
        maybe(
            rng,
            0.7,
            f"3 Results\nOverall, {finding} (p < 0.0{rng.randint(1, 5)}), and the effect held across sites.",
        ),
        maybe(
            rng,
            0.5,
            f"References\n[1] {pools.person(rng, 'uk')}. A survey of the field. {year - 3}.\n[2] {pools.person(rng, 'uk')}. Methods revisited. {year - 5}.",
        ),
    )
    return Doc(text, pools.filename(rng, _EN, rng.choice(("paper", topic))))


_SCENES = (
    "The harbour lights went out one by one, as if somebody were counting them.",
    "She had never liked the house, but she knew every board that creaked in it.",
    "By noon the road had turned to dust and nobody spoke of going back.",
    "He kept the letter in his coat for eleven years and never once unfolded it.",
    "Rain came in from the west, slow and grey and entirely without malice.",
    "It was the kind of silence that follows a door being closed with care.",
    "The orchard belonged to no one now, and so the children had taken it.",
    "Somewhere below them a train crossed the valley, late as always.",
)


def _novel(rng: random.Random) -> Doc:
    title = f"The {rng.choice(('Last', 'Quiet', 'Hollow', 'Winter'))} {rng.choice(('Orchard', 'Harbour', 'Ledger', 'Road'))}"
    text = page(
        f"{title}\n{pools.person(rng, 'uk')}",
        maybe(
            rng,
            0.6,
            f"{pools.brand(rng, 'uk')} Press\nFirst published {pools.date(rng).year}\nAll rights reserved.",
        ),
        maybe(rng, 0.4, f"For {pools.person(rng, 'uk').split()[0]}"),
        rng.choice(("Chapter One", "1", "PROLOGUE", "Part One")),
        *(" ".join(rng.sample(_SCENES, rng.randint(3, 6))) for _ in range(rng.randint(3, 7))),
    )
    return Doc(text, pools.filename(rng, _EN, title, rng.choice(("pdf", "pdf", "txt"))))


# --- distractors ---------------------------------------------------------------------------


def _cv(rng: random.Random) -> Doc:
    region, year = pools.region(rng, _EN), pools.date(rng).year
    job = rng.choice(
        ("Account Manager", "Registered Nurse", "Software Engineer", "Warehouse Supervisor")
    )
    blocks = [
        "Experience\n"
        + "\n".join(
            f"{job}, {pools.company(rng, region)}, {year - n - 3} to {year - n}\n- {rng.choice(('Prepared invoices and monthly reports.', 'Led a team of six.', 'Negotiated supplier contracts.'))}"
            for n in (0, 3)
        ),
        f"Education\n{rng.choice(('BA Economics', 'BSc Computer Science', 'Diploma in Nursing'))}, {year - 8}",
        "Skills\n"
        + ", ".join(
            rng.sample(
                (
                    "spreadsheets",
                    "scheduling",
                    "customer service",
                    "Python",
                    "first aid",
                    "Spanish",
                ),
                4,
            )
        ),
        maybe(rng, 0.5, "References available on request."),
    ]
    rng.shuffle(blocks)
    text = page(
        f"{pools.person(rng, region)}\n{pools.address(rng, region)}\n{pools.phone(rng, region)}",
        maybe(rng, 0.6, f"Profile\n{job} with {rng.randint(3, 20)} years of experience."),
        *blocks,
    )
    return Doc(
        text, pools.filename(rng, _EN, rng.choice(("CV", "resume")), rng.choice(("pdf", "docx")))
    )


def _estimate(rng: random.Random) -> Doc:
    region, day = pools.region(rng, _EN), pools.date(rng)
    rows, total = [["Work", "Cost"]], 0
    for name in rng.sample(
        (
            "Remove old tiles",
            "Supply and fit kitchen units",
            "Paint two bedrooms",
            "Replace guttering",
            "Rewire garage",
        ),
        rng.randint(2, 4),
    ):
        cost = rng.randint(10, 500) * 1000
        total += cost
        rows.append([name, pools.money(cost, region)])
    text = page(
        f"{pools.company(rng, region)}\n{pools.phone(rng, region)}",
        f"{rng.choice(('ESTIMATE', 'QUOTATION', 'Quote'))} {pools.reference(rng)}\nDate {pools.date_text(day, region)}\nPrepared for {pools.person(rng, region)}",
        pools.columns([*rows, ["Estimated total", pools.money(total, region)]], align="lr"),
        f"This {rng.choice(('quote', 'estimate'))} is valid for {rng.choice((14, 30, 60))} days. This is not an invoice.",
        maybe(rng, 0.5, "To accept, reply in writing. A 30% deposit is payable on acceptance."),
    )
    return Doc(text, pools.filename(rng, _EN, rng.choice(("quote", "estimate"))))


def _payslip(rng: random.Random) -> Doc:
    region, day = pools.region(rng, _EN), pools.date(rng)
    gross = rng.randint(150, 900) * 1000
    tax, other = gross * 15 // 100, gross * 7 // 100
    rows = [
        ["Earnings", "Amount", "Deductions", "Amount"],
        [
            "Basic pay",
            pools.money(gross, region),
            "Income tax" if region == "uk" else "Federal income tax",
            pools.money(tax, region),
        ],
        [
            "",
            "",
            "National Insurance" if region == "uk" else "Social Security and Medicare",
            pools.money(other, region),
        ],
    ]
    text = page(
        f"{pools.company(rng, region)}\n{rng.choice(('PAYSLIP', 'Pay advice')) if region == 'uk' else rng.choice(('EARNINGS STATEMENT', 'Pay stub'))}",
        f"Employee {pools.person(rng, region)}   Employee no. {pools.digits(rng, 5)}   Pay date {pools.date_text(day, region)}",
        pools.columns(rows, align="lrlr"),
        f"Net pay {pools.money(gross - tax - other, region)}",
        maybe(
            rng,
            0.6,
            f"Year to date: gross {pools.money(gross * day.month, region)}, tax {pools.money(tax * day.month, region)}",
        ),
    )
    return Doc(text, pools.filename(rng, _EN, rng.choice(("payslip", f"pay {day:%b %Y}"))))


def _recipe(rng: random.Random) -> Doc:
    dish, things, steps = rng.choice(
        (
            ("Lentil Soup", ("1 cup red lentils", "2 carrots, diced", "1 onion", "4 cups stock", "1 tsp cumin"), ("Soften the onion and carrots.", "Add lentils, stock and cumin.", "Simmer for 25 minutes and season.")),
            ("Banana Bread", ("3 ripe bananas", "2 cups flour", "1/2 cup sugar", "2 eggs", "1 tsp baking soda"), ("Heat the oven to 350 F.", "Mash the bananas and stir in the rest.", "Bake for an hour until a skewer comes out clean.")),
            ("Roast Potatoes", ("1 kg potatoes", "4 tbsp oil", "sea salt", "rosemary"), ("Parboil the potatoes for eight minutes.", "Shake them in the pan to roughen the edges.", "Roast in hot oil until crisp.")),
        )
    )  # fmt: skip
    text = page(
        f"{maybe(rng, 0.5, pools.person(rng, 'us').split()[0] + '’s ')}{dish}",
        f"Serves {rng.randint(2, 10)}   Prep {rng.randint(1, 6) * 5} minutes   Cook {rng.randint(4, 14) * 5} minutes",
        "Ingredients\n" + "\n".join(rng.sample(things, len(things))),
        f"{rng.choice(('Method', 'Directions'))}\n"
        + "\n".join(f"{n}. {step}" for n, step in enumerate(steps, 1)),
        maybe(rng, 0.4, "Keeps for three days in the fridge."),
    )
    return Doc(text, pools.filename(rng, _EN, dish, rng.choice(("pdf", "docx", "txt"))))


def _minutes(rng: random.Random) -> Doc:
    region, day = pools.region(rng, _EN), pools.date(rng)
    topics = rng.sample(
        (
            "Budget for next year",
            "Renewal of the cleaning contract",
            "Overdue invoices",
            "New website",
            "Summer event",
            "Staff training",
        ),
        rng.randint(3, 5),
    )
    text = page(
        f"{rng.choice(('Minutes of the meeting', 'MEETING MINUTES', 'Board meeting notes'))}\n{pools.brand(rng, region)} {rng.choice(('Residents Association', 'Committee', 'Project Team'))}\n{pools.date_text(day, region, 'long')}",
        "Present: " + ", ".join(pools.person(rng, region) for _ in range(rng.randint(3, 6))),
        maybe(rng, 0.5, f"Apologies: {pools.person(rng, region)}"),
        *(
            f"{n}. {topic}\n{rng.choice(('Discussed. No decision was taken.', 'Agreed unanimously.', 'Action: ' + pools.person(rng, region).split()[0] + ' to report back.'))}"
            for n, topic in enumerate(topics, 1)
        ),
        f"Next meeting: {pools.date_text(day + dt.timedelta(days=28), region, 'long')}",
    )
    return Doc(text, pools.filename(rng, _EN, "meeting minutes", rng.choice(("docx", "pdf"))))


def _lab_report(rng: random.Random) -> Doc:
    region = pools.region(rng, _EN)
    rows = [
        [
            "Haemoglobin" if region == "uk" else "Hemoglobin",
            f"{rng.randint(110, 170) / 10:.1f} g/dL",
            "12.0 - 16.0",
        ],
        ["Glucose, fasting", f"{rng.randint(70, 130)} mg/dL", "70 - 99"],
        ["Cholesterol, total", f"{rng.randint(130, 260)} mg/dL", "under 200"],
        ["TSH", f"{rng.randint(5, 60) / 10:.1f} mIU/L", "0.4 - 4.5"],
        ["Creatinine", f"{rng.randint(5, 14) / 10:.1f} mg/dL", "0.6 - 1.2"],
    ]
    text = page(
        f"{pools.brand(rng, region)} Laboratories\n{rng.choice(('LABORATORY REPORT', 'Blood results'))}",
        f"Patient {pools.person(rng, region)}   Ordering physician Dr {pools.person(rng, region)}\nCollected {pools.date_text(pools.date(rng), region)}   Accession {pools.digits(rng, 8)}",
        pools.columns(
            [["Analyte", "Result", "Reference range"], *rng.sample(rows, rng.randint(2, 5))]
        ),
        maybe(rng, 0.5, "Results should be interpreted by your doctor."),
    )
    return Doc(text, pools.filename(rng, _EN, rng.choice(("lab results", "blood results"))))


TEMPLATES = [
    Template(id="en/receipts/store-receipt", lang="en", category="receipts", imitates="shop till receipt, scanned", hard=True, render=_store_receipt),
    Template(id="en/receipts/order-confirmation", lang="en", category="receipts", imitates="online shop order confirmation, already charged", hard=False, render=_order_confirmation),
    Template(id="en/bills/energy-bill", lang="en", category="bills", imitates="monthly electricity bill, digital PDF", hard=False, render=_energy_bill),
    Template(id="en/bills/invoice", lang="en", category="bills", imitates="freelancer's unpaid invoice with payment terms", hard=False, render=_invoice),
    Template(id="en/statements/bank-statement", lang="en", category="statements", imitates="monthly bank account statement", hard=False, render=_bank_statement),
    Template(id="en/statements/brokerage", lang="en", category="statements", imitates="quarterly brokerage statement", hard=False, render=_brokerage),
    Template(id="en/contracts/lease", lang="en", category="contracts", imitates="residential lease", hard=False, render=_lease),
    Template(id="en/contracts/services", lang="en", category="contracts", imitates="services agreement between companies", hard=False, render=_services_agreement),
    Template(id="en/identity/passport", lang="en", category="identity", imitates="passport data page, scanned", hard=True, render=_passport),
    Template(id="en/identity/birth-certificate", lang="en", category="identity", imitates="certified copy of a birth certificate", hard=False, render=_birth_certificate),
    Template(id="en/manuals/appliance", lang="en", category="manuals", imitates="household appliance manual, first pages", hard=False, render=_appliance_manual),
    Template(id="en/manuals/api-docs", lang="en", category="manuals", imitates="software documentation in Markdown", hard=False, render=_api_docs),
    Template(id="en/reading/paper", lang="en", category="reading", imitates="academic paper, first pages", hard=False, render=_paper),
    Template(id="en/reading/novel", lang="en", category="reading", imitates="novel, first pages", hard=True, render=_novel),
    Template(id="en/triage/cv", lang="en", category=TRIAGE, imitates="CV or resume", hard=False, render=_cv),
    Template(id="en/triage/estimate", lang="en", category=TRIAGE, imitates="builder's estimate, not accepted yet", hard=True, render=_estimate),
    Template(id="en/triage/payslip", lang="en", category=TRIAGE, imitates="payslip or pay stub", hard=True, render=_payslip),
    Template(id="en/triage/recipe", lang="en", category=TRIAGE, imitates="cooking recipe", hard=False, render=_recipe),
    Template(id="en/triage/minutes", lang="en", category=TRIAGE, imitates="meeting minutes", hard=True, render=_minutes),
    Template(id="en/triage/lab-results", lang="en", category=TRIAGE, imitates="blood results from a laboratory", hard=False, render=_lab_report),
]  # fmt: skip
