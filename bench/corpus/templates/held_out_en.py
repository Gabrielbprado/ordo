"""English documents held out: they are for scoring, never for tuning.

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

_EN: Lang = "en"


# --- receipts ------------------------------------------------------------------------------


def _paid_invoice(rng: random.Random) -> Doc:
    region, day = pools.region(rng, _EN), pools.date(rng)
    paid = day + dt.timedelta(days=rng.randint(0, 25))
    amount = rng.randint(40, 3000) * 100
    stamp = rng.choice(("PAID", "PAID IN FULL", f"PAID {pools.date_text(paid, region)}"))
    text = page(
        f"{pools.company(rng, region)}\n{pools.address(rng, region)}",
        f"Invoice {pools.reference(rng, day.year)}   {stamp}\nInvoice date {pools.date_text(day, region)}",
        f"To {pools.person(rng, region)}",
        pools.columns(
            [
                [
                    rng.choice(
                        (
                            "Annual subscription",
                            "Boiler service",
                            "Piano lessons, spring term",
                            "Car service",
                        )
                    ),
                    pools.money(amount, region),
                ],
                [f"Payment received {pools.date_text(paid, region)}", pools.money(-amount, region)],
                [
                    rng.choice(("Balance", "Amount outstanding", "Balance due")),
                    pools.money(0, region),
                ],
            ],
            align="lr",
        ),
        maybe(rng, 0.6, "Thank you for your payment. Nothing further is owed."),
    )
    return Doc(text, pools.filename(rng, _EN, rng.choice(("invoice paid", "invoice"))))


def _donation(rng: random.Random) -> Doc:
    region, day = pools.region(rng, _EN), pools.date(rng)
    amount = pools.money(rng.randint(1, 80) * 1000, region)
    text = page(
        f"{pools.brand(rng, region)} {rng.choice(('Foundation', 'Animal Rescue', 'Food Bank'))}\n{rng.choice(('Donation receipt', 'Thank you for your gift', 'Official donation acknowledgement'))}",
        f"Dear {pools.person(rng, region)},",
        f"We gratefully acknowledge your {rng.choice(('gift', 'contribution', 'donation'))} of {amount}, received on {pools.date_text(day, region, 'long')}.",
        "No goods or services were provided in exchange for this contribution. Please keep this letter for your tax records."
        if region == "us"
        else rng.choice(
            (
                "As you are a UK taxpayer we can claim Gift Aid on your donation.",
                "Your donation will help us through the winter.",
            )
        ),
        maybe(
            rng,
            0.6,
            f"Reference {pools.reference(rng)}   Registered charity {pools.digits(rng, 7)}",
        ),
        f"{pools.person(rng, region)}\n{rng.choice(('Director', 'Treasurer'))}",
    )
    return Doc(text, pools.filename(rng, _EN, "donation receipt"))


# --- bills ---------------------------------------------------------------------------------


def _credit_card(rng: random.Random) -> Doc:
    region, closing = pools.region(rng, _EN), pools.date(rng)
    due = closing + dt.timedelta(days=25)
    rows, total = [["Date", "Merchant", "Amount"]], 0
    for back in sorted((rng.randint(1, 29) for _ in range(rng.randint(5, 14))), reverse=True):
        amount = rng.randint(300, 40000)
        total += amount
        rows.append(
            [
                pools.date_text(closing - dt.timedelta(days=back), region),
                pools.brand(rng, region).upper(),
                pools.money(amount, region, symbol=False),
            ]
        )
    summary = pools.columns(
        [
            [rng.choice(("New balance", "Statement balance")), pools.money(total, region)],
            [
                rng.choice(("Minimum payment due", "Minimum payment")),
                pools.money(max(2500, total * 3 // 100), region),
            ],
            ["Payment due date", pools.date_text(due, region, "long")],
        ]
    )
    blocks = [
        "Transactions\n" + pools.columns(rows, align="llr"),
        maybe(
            rng,
            0.6,
            "Late payment warning: if we do not receive your minimum payment by the date listed above, you may have to pay a late fee.",
        ),
        maybe(
            rng,
            0.5,
            f"Credit limit {pools.money(rng.randint(2, 30) * 50000, region)}   Purchase APR {rng.randint(17, 29)}.{rng.randint(10, 99)}%",
        ),
    ]
    rng.shuffle(blocks)
    text = page(
        f"{pools.brand(rng, region)} {rng.choice(('Card Services', 'Rewards Card', 'Credit Card'))}\n{rng.choice(('Your statement', 'Account statement', 'Monthly statement'))}",
        f"{pools.person(rng, region)}   Account ending {pools.digits(rng, 4)}   Closing date {pools.date_text(closing, region)}",
        summary,
        *blocks,
    )
    return Doc(
        text,
        pools.filename(rng, _EN, rng.choice(("credit card statement", f"card {closing:%b %Y}"))),
    )


def _property_tax(rng: random.Random) -> Doc:
    region, day = pools.region(rng, _EN), pools.date(rng)
    place, share = pools.address(rng, region), rng.randint(90, 400) * 100
    if region == "uk":
        count = 10
        head = f"{place.city} City Council\nCOUNCIL TAX {rng.choice(('BILL', 'DEMAND NOTICE'))} {day.year}/{(day.year + 1) % 100:02d}"
        facts = f"Property {place}\nBand {rng.choice('ABCDEFG')}   Account {pools.digits(rng, 9)}"
    else:
        count = 2
        head = f"County Treasurer, {place.city}, {place.state}\n{rng.choice(('REAL ESTATE TAX BILL', 'PROPERTY TAX STATEMENT'))} {day.year}"
        facts = f"Parcel {pools.digits(rng, 3)}-{pools.digits(rng, 2)}-{pools.digits(rng, 3)}   Assessed value {pools.money(rng.randint(80, 900) * 100000, region)}\nProperty {place}"
    first = dt.date(day.year, 4, 1)
    rows = [["Instalment" if region == "uk" else "Installment", "Payable by", "Amount"]]
    rows += [
        [
            str(n),
            pools.date_text(
                dt.date(
                    first.year + (first.month + n * (1 if count > 2 else 6) - 2) // 12,
                    (first.month + n * (1 if count > 2 else 6) - 2) % 12 + 1,
                    1,
                ),
                region,
            ),
            pools.money(share, region),
        ]
        for n in range(1, count + 1)
    ]
    text = page(
        head,
        f"{pools.person(rng, region)}\n{facts}",
        f"{rng.choice(('Total to pay', 'Total tax due'))} {pools.money(share * count, region)}",
        pools.columns(rows, align="llr"),
        maybe(
            rng,
            0.6,
            "If an instalment is missed the full amount may become payable."
            if region == "uk"
            else "A penalty is added to payments received after the due date.",
        ),
    )
    return Doc(text, pools.filename(rng, _EN, "council tax" if region == "uk" else "property tax"))


# --- statements ----------------------------------------------------------------------------


def _pension(rng: random.Random) -> Doc:
    region, day = pools.region(rng, _EN), pools.date(rng)
    opening, yours, theirs, growth = (
        rng.randint(20, 900) * 10000,
        rng.randint(5, 60) * 10000,
        rng.randint(5, 60) * 5000,
        rng.randint(-300000, 900000),
    )
    rows = [
        [
            f"Value on {pools.date_text(day - dt.timedelta(days=365), region)}",
            pools.money(opening, region),
        ],
        ["Your contributions", pools.money(yours, region)],
        ["Employer contributions", pools.money(theirs, region)],
        ["Investment change after charges", pools.money(growth, region)],
        [
            f"Value on {pools.date_text(day, region)}",
            pools.money(opening + yours + theirs + growth, region),
        ],
    ]
    text = page(
        f"{pools.brand(rng, region)} {rng.choice(('Pensions', 'Retirement', 'Life'))}\n{'Your annual pension statement' if region == 'uk' else rng.choice(('401(k) account statement', 'Retirement plan statement'))}",
        f"{pools.person(rng, region)}   Plan {pools.digits(rng, 7)}",
        pools.columns(rows, align="lr"),
        maybe(
            rng,
            0.6,
            f"At age {rng.randint(60, 68)} this could give you an income of {pools.money(rng.randint(200, 2500) * 1000, region)} a year. This is an illustration, not a promise.",
        ),
        maybe(rng, 0.5, "You do not need to do anything. Keep this statement with your records."),
    )
    return Doc(
        text, pools.filename(rng, _EN, rng.choice(("pension statement", "retirement statement")))
    )


def _card_csv(rng: random.Random) -> Doc:
    region, start = pools.region(rng, _EN), pools.date(rng).replace(day=1)
    lines = [
        rng.choice(
            (
                "Transaction Date,Post Date,Description,Category,Type,Amount",
                "Date,Post Date,Merchant,Category,Type,Amount (settled)",
            )
        )
    ]
    for offset in sorted(rng.randrange(28) for _ in range(rng.randint(10, 40))):
        day = start + dt.timedelta(days=offset)
        lines.append(
            f"{pools.date_text(day, region)},{pools.date_text(day + dt.timedelta(days=1), region)},{pools.brand(rng, region).upper()} {pools.digits(rng, 4)},"
            f"{rng.choice(('Groceries', 'Travel', 'Dining', 'Shopping', 'Fuel'))},Sale,{-rng.randint(200, 30000) / 100:.2f}"
        )
    return Doc("\n".join(lines), pools.filename(rng, _EN, "card activity", "csv"))


# --- contracts -----------------------------------------------------------------------------


def _nda(rng: random.Random) -> Doc:
    region, day = pools.region(rng, _EN), pools.date(rng)
    terms = [
        '"Confidential Information" means any non-public information disclosed by one party to the other.',
        "The Recipient shall use the Confidential Information only for the Purpose and shall not disclose it to third parties.",
        f"These obligations survive for {rng.randint(2, 7)} years after disclosure.",
        "On request the Recipient shall return or destroy all copies.",
        "The obligations do not extend to information that is or becomes public without breach.",
        "Damages alone may not be an adequate remedy and the Discloser may seek injunctive relief.",
    ]
    text = page(
        rng.choice(
            ("NON-DISCLOSURE AGREEMENT", "MUTUAL CONFIDENTIALITY AGREEMENT", "Confidentiality deed")
        ),
        f'Dated {pools.date_text(day, region, "long")}\n{pools.company(rng, region)} ("Discloser") and {pools.person(rng, region)} ("Recipient")',
        *(f"{n}. {term}" for n, term in enumerate(rng.sample(terms, rng.randint(4, 6)), 1)),
        "Signature ______________   Name ______________   Date ______________",
    )
    return Doc(
        text,
        pools.filename(
            rng, _EN, rng.choice(("NDA", "confidentiality agreement")), rng.choice(("pdf", "docx"))
        ),
    )


def _terms(rng: random.Random) -> Doc:
    service, region = pools.brand(rng, "us"), pools.region(rng, _EN)
    clauses = [
        f"Your account. You are responsible for everything done with your {service} account.",
        "Subscriptions. Paid plans renew automatically until you cancel.",
        "Acceptable use. You must not resell the service or interfere with other users.",
        "Content. You keep ownership of what you upload and grant us a licence to host it.",
        "Termination. We may suspend an account that breaches these terms.",
        "Liability. The service is provided as is, without warranty of any kind.",
        f"Law. These terms are governed by the laws of {'England and Wales' if region == 'uk' else pools.address(rng, 'us').state}.",
    ]
    when = pools.date_text(pools.date(rng), region, "long")
    text = page(
        f"{service} {rng.choice(('Terms of Service', 'Terms and Conditions', 'User Agreement'))}\n{rng.choice(('Last updated', 'Effective'))} {when}",
        f"By creating an account you agreed to these terms. Accepted by {pools.person(rng, region)} on {when}.",
        *(f"{n}. {clause}" for n, clause in enumerate(rng.sample(clauses, rng.randint(4, 7)), 1)),
    )
    return Doc(
        text, pools.filename(rng, _EN, "terms of service", rng.choice(("html", "html", "pdf")))
    )


# --- identity ------------------------------------------------------------------------------


def _drivers_licence(rng: random.Random) -> Doc:
    region, issued = pools.region(rng, _EN), pools.date(rng).replace(day=5)
    place, name = pools.address(rng, region), pools.person(rng, region).upper().split()
    born = pools.date(rng).replace(year=rng.randint(1950, 2003), day=rng.randint(1, 28))
    fields = [
        f"1. {name[-1]}",
        f"2. {' '.join(name[:-1])}",
        f"3. {pools.date_text(born, region)}"
        + (f" {place.city.upper()}" if region == "uk" else ""),
        f"4a. {pools.date_text(issued, region)}  4b. {pools.date_text(issued.replace(year=issued.year + 8), region)}",
        f"8. {place}",
        f"9. {rng.choice(('B', 'BE', 'AM'))}"
        if region == "uk"
        else f"CLASS {rng.choice('CDM')}  EYES {rng.choice(('BRN', 'BLU', 'GRN'))}  HGT {rng.randint(5, 6)}-{rng.randint(0, 11):02d}",
    ]
    head = (
        "DRIVING LICENCE  UK"
        if region == "uk"
        else f"{place.state}  DRIVER LICENSE  USA  DL {pools.digits(rng, 7)}"
    )
    text = noise.ocr_noise("\n".join((head, *fields)), rng, rng.uniform(0.02, 0.08))
    return Doc(
        text,
        pools.filename(
            rng,
            _EN,
            rng.choice(("driving licence", "license front"))
            if region == "uk"
            else "drivers license",
        ),
    )


def _marriage_certificate(rng: random.Random) -> Doc:
    region, day = pools.region(rng, _EN), pools.date(rng)
    place = pools.address(rng, region)
    rows = [
        f"{pools.person(rng, region, female=False)}, aged {rng.randint(21, 70)}, {rng.choice(('teacher', 'electrician', 'accountant'))}",
        f"{pools.person(rng, region, female=True)}, aged {rng.randint(21, 70)}, {rng.choice(('nurse', 'engineer', 'librarian'))}",
    ]
    rng.shuffle(rows)
    text = page(
        "CERTIFIED COPY OF AN ENTRY OF MARRIAGE"
        if region == "uk"
        else rng.choice(("CERTIFICATE OF MARRIAGE", "MARRIAGE CERTIFICATE")),
        f"Solemnized at {place.city}{', ' + place.state if place.state else ''} on {pools.date_text(day, region, 'long')}",
        "\n".join(rows),
        f"In the presence of {pools.person(rng, region)} and {pools.person(rng, region)}",
        f"{rng.choice(('Registrar', 'Officiant'))} {pools.person(rng, region)}   Entry No. {rng.randint(1, 500)}",
    )
    return Doc(text, pools.filename(rng, _EN, "marriage certificate"))


# --- manuals -------------------------------------------------------------------------------


def _assembly(rng: random.Random) -> Doc:
    parts = [
        ["Part", "Qty"],
        ["A side panel", "2"],
        ["B shelf", str(rng.randint(2, 6))],
        ["C back panel", "1"],
        ["D wooden dowel", str(rng.randint(8, 30))],
        ["E hex bolt", str(rng.randint(8, 24))],
    ]
    steps = [
        "Push the dowels into the side panels.",
        "Join the shelves to one side.",
        "Fit the other side and tighten the bolts with the hex key.",
        "Slide in the back panel.",
        "Fix the unit to the wall.",
    ]
    text = page(
        f"{pools.brand(rng, 'uk').upper()} {rng.choice(('bookcase', 'wardrobe', 'desk', 'TV stand'))}\n{rng.choice(('Assembly instructions', 'How to build it', 'Assembly guide'))}",
        maybe(
            rng,
            0.6,
            f"You will need: a screwdriver, a hammer, {rng.choice(('one other person', 'about an hour'))}.",
        ),
        pools.columns(parts, align="lr"),
        "\n".join(f"Step {n}  {step}" for n, step in enumerate(steps[: rng.randint(3, 5)], 1)),
        maybe(
            rng,
            0.5,
            f"Missing a part? Call {pools.phone(rng, 'uk')}. Do not return the item to the shop.",
        ),
    )
    return Doc(text, pools.filename(rng, _EN, "assembly instructions"))


def _quick_start(rng: random.Random) -> Doc:
    steps = [
        "Charge the {thing} for two hours.",
        "Hold the button until the light blinks blue.",
        "Open Bluetooth on your phone and choose {name}.",
        "Double tap to answer a call.",
    ]
    thing, name = rng.choice(("earbuds", "watch", "speaker")), pools.brand(rng, "us")
    text = page(
        f"{name}\n{rng.choice(('Quick start', 'Get started', 'Start here'))}",
        "\n".join(f"{n} {step.format(thing=thing, name=name)}" for n, step in enumerate(steps, 1)),
        maybe(rng, 0.5, "Will not pair? Turn it off and on again."),
        maybe(
            rng,
            0.4,
            f"In the box: {thing}, charging cable, {rng.choice(('case', 'strap', 'pouch'))}.",
        ),
        maybe(rng, 0.4, "Do not expose the battery to fire or water."),
    )
    return Doc(text, pools.filename(rng, _EN, "quick start"))


# --- reading -------------------------------------------------------------------------------


def _whitepaper(rng: random.Random) -> Doc:
    topic = rng.choice(
        ("Remote Work", "Warehouse Automation", "Rural Broadband", "Passwordless Sign-in")
    )
    parts = [
        f"The challenge\nMost organisations adopted {topic.lower()} in a hurry, and few have measured what it changed.",
        f"What we found\n{rng.randint(41, 78)}% of the {rng.randint(200, 2500)} managers we surveyed expect to spend more on it next year.",
        "Three approaches\nWe compare a gradual rollout, a pilot with volunteers and a full replacement.",
        "Recommendations\nBegin with a narrow goal, publish the results and stop what does not work.",
        "Conclusion\nThe technology is ready. The habits around it are not.",
    ]
    text = page(
        f"{rng.choice(('WHITE PAPER', 'Whitepaper', 'Insight report'))}\n{topic}: {rng.choice(('What Comes Next', 'Beyond the Pilot', 'A Practical View'))}\n{pools.brand(rng, 'us')} Research, {pools.date_text(pools.date(rng), 'us', 'month')}",
        maybe(
            rng,
            0.6,
            "Executive summary\nThis paper looks at where the benefits come from and who receives them.",
        ),
        *rng.sample(parts, rng.randint(3, 5)),
    )
    return Doc(text, pools.filename(rng, _EN, rng.choice(("whitepaper", topic))))


def _magazine(rng: random.Random) -> Doc:
    passages = [
        "The first thing you notice in the archive is the paper: leases, passports, unpaid bills, all in the same brown boxes.",
        f'"People throw away receipts and keep love letters," says {pools.person(rng, "uk")}. "I wish they would do the reverse."',
        "A bank statement from 1931 tells you what a family ate, how they travelled and when the work stopped.",
        "Volunteers come on Thursdays, and most of them stay long after the kettle has gone cold.",
        "Nobody knows how many towns still hold a collection like this one.",
        "Outside, the queue for the bakery reaches the corner. Inside, someone has found a wedding photograph.",
    ]
    text = page(
        f"{pools.brand(rng, 'uk')} Magazine   Issue {rng.randint(10, 300)}   {pools.date_text(pools.date(rng), 'uk', 'month')}",
        f"{rng.choice(('The Paper Keepers', 'What the Boxes Remember', 'Ordinary Records'))}\nWords by {pools.person(rng, 'uk')}   Photographs by {pools.person(rng, 'uk')}",
        *rng.sample(passages, rng.randint(4, 6)),
    )
    return Doc(text, pools.filename(rng, _EN, "magazine"))


# --- distractors ---------------------------------------------------------------------------


def _boarding_pass(rng: random.Random) -> Doc:
    start, end = rng.sample(
        ("London LHR", "Boston BOS", "Denver DEN", "Leeds LBA", "Seattle SEA"), 2
    )
    facts = [
        f"Name {pools.person(rng, 'us').upper()}",
        f"From {start}   To {end}",
        f"Flight {''.join(rng.choices('KQXYZ', k=2))}{rng.randint(100, 9999)}   Date {pools.date_text(pools.date(rng), 'uk', 'abbr')}",
        f"Gate {rng.choice('ABC')}{rng.randint(1, 40)}   Boards {rng.randint(5, 22):02d}:{rng.randrange(0, 60, 5):02d}   Seat {rng.randint(1, 40)}{rng.choice('ABCDEF')}",
        maybe(
            rng, 0.6, f"Booking reference {''.join(rng.choices('ABCDEFGHJKLMNPQRSTUVWXYZ', k=6))}"
        ),
    ]
    rng.shuffle(facts)
    return Doc(
        page("BOARDING PASS", *facts, "Gate closes 20 minutes before departure."),
        pools.filename(rng, _EN, "boarding pass"),
    )


def _cover_letter(rng: random.Random) -> Doc:
    region = pools.region(rng, _EN)
    job, name = (
        rng.choice(("Contracts Administrator", "Receptionist", "Data Analyst", "Head Chef")),
        pools.person(rng, region),
    )
    body = [
        f"In my current role at {pools.company(rng, region)} I look after billing questions and supplier agreements.",
        "I enjoy careful work and I am told that I explain things clearly.",
        "I would welcome the chance to talk about how I could help your team.",
        f"I have {rng.randint(2, 20)} years of experience and hold a full driving licence.",
    ]
    text = page(
        f"{name}\n{pools.address(rng, region)}\n{pools.date_text(pools.date(rng), region, 'long')}",
        rng.choice(
            ("Dear Hiring Manager,", "Dear Sir or Madam,", f"Dear {pools.person(rng, region)},")
        ),
        f"I am writing to apply for the position of {job} at {pools.company(rng, region)}.",
        *rng.sample(body, rng.randint(2, 4)),
        f"{rng.choice(('Yours sincerely', 'Kind regards', 'Sincerely'))},\n{name}",
    )
    return Doc(text, pools.filename(rng, _EN, "cover letter", rng.choice(("docx", "pdf"))))


def _shipping_label(rng: random.Random) -> Doc:
    region = pools.region(rng, _EN)
    text = page(
        f"{pools.brand(rng, region).upper()} {rng.choice(('EXPRESS', 'PARCELS', 'GROUND'))}   {rng.choice(('2 DAY', 'STANDARD', 'NEXT DAY'))}",
        "FROM\n" + "\n".join((pools.company(rng, region), *pools.address(rng, region).lines)),
        "SHIP TO\n" + "\n".join((pools.person(rng, region), *pools.address(rng, region).lines)),
        f"WEIGHT {rng.randint(1, 40)}.{rng.randrange(10)} {'KG' if region == 'uk' else 'LB'}   {rng.randint(1, 2)} OF 2",
        f"TRACKING # {pools.digits(rng, 4)} {pools.digits(rng, 4)} {pools.digits(rng, 4)} {pools.digits(rng, 4)}",
        maybe(rng, 0.4, "FRAGILE - THIS WAY UP"),
    )
    return Doc(text, pools.filename(rng, _EN, "label"))


def _event_ticket(rng: random.Random) -> Doc:
    region = pools.region(rng, _EN)
    text = page(
        f"{rng.choice(('ADMIT ONE', 'E-TICKET', 'Your ticket'))}\n{pools.brand(rng, region)} {rng.choice(('Jazz Festival', 'Theatre Company', 'Comedy Night', 'Film Week'))}",
        f"{pools.date_text(pools.date(rng), region, 'long')}, doors {rng.randint(17, 20)}:{rng.choice(('00', '30'))}\n{pools.address(rng, region)}",
        f"Row {rng.choice('ABCDEFGH')}   Seat {rng.randint(1, 60)}   {rng.choice(('Stalls', 'Balcony', 'General admission'))}   Price {pools.money(rng.randint(8, 90) * 100, region)}",
        f"Ticket holder {pools.person(rng, region)}   No. {pools.digits(rng, 9)}",
        maybe(rng, 0.6, "Show this code at the door. No refunds or exchanges."),
    )
    return Doc(text, pools.filename(rng, _EN, "ticket"))


def _notes(rng: random.Random) -> Doc:
    entries = [
        "call the dentist", "cancel gym contract", "pay water bill before Friday", "birthday present for {name}", "ask {name} about the ladder", "renew passport?",
        "book train tickets", "milk, eggs, batteries", "print the lease for {name}", "fix kitchen tap",
    ]  # fmt: skip
    chosen = rng.sample(entries, rng.randint(6, 9))
    mark = rng.choice(("- [ ] ", "* ", "- "))
    text = (
        f"{rng.choice(('To do', 'Notes', 'This week'))} {pools.date_text(pools.date(rng), 'uk', 'abbr')}\n\n"
        + "\n".join(
            mark + entry.format(name=pools.person(rng, "uk").split()[0]) for entry in chosen
        )
    )
    return Doc(text, pools.filename(rng, _EN, "notes", rng.choice(("md", "txt"))))


def _itinerary(rng: random.Random) -> Doc:
    day = pools.date(rng)
    plans = (
        "Arrive and check in at the {name} Hotel",
        "Walking tour of the old town, 10:00",
        "Free day",
        "Train to the coast, 09:15",
        "Boat trip, weather permitting",
        "Museum in the morning, market after lunch",
        "Fly home",
    )
    count = rng.randint(3, 6)
    text = page(
        f"{rng.choice(('Trip itinerary', 'Travel plan', 'Your itinerary'))}: {pools.address(rng, 'uk').city}\nTravellers: {pools.person(rng, 'uk')}, {pools.person(rng, 'uk')}",
        *(
            f"Day {n + 1}, {pools.date_text(day + dt.timedelta(days=n), 'uk', 'long')}\n{plan.format(name=pools.brand(rng, 'uk'))}"
            for n, plan in enumerate((plans[0], *rng.sample(plans[1:-1], count - 2), plans[-1]))
        ),
        maybe(rng, 0.5, "Remember: passports, chargers, travel insurance details."),
    )
    return Doc(text, pools.filename(rng, _EN, "itinerary", rng.choice(("pdf", "docx"))))


TEMPLATES = [
    Template(id="en/receipts/paid-invoice", lang="en", category="receipts", imitates="invoice stamped paid, zero balance", hard=True, held_out=True, render=_paid_invoice),
    Template(id="en/receipts/donation", lang="en", category="receipts", imitates="charity's donation receipt letter", hard=False, held_out=True, render=_donation),
    Template(id="en/bills/credit-card", lang="en", category="bills", imitates="credit card statement asking for a payment", hard=True, held_out=True, render=_credit_card),
    Template(id="en/bills/property-tax", lang="en", category="bills", imitates="UK council tax bill or US property tax bill", hard=False, held_out=True, render=_property_tax),
    Template(id="en/statements/pension", lang="en", category="statements", imitates="annual pension or 401(k) statement", hard=False, held_out=True, render=_pension),
    Template(id="en/statements/card-csv", lang="en", category="statements", imitates="card transactions exported as CSV, no payment asked", hard=True, held_out=True, render=_card_csv),
    Template(id="en/contracts/nda", lang="en", category="contracts", imitates="non-disclosure agreement", hard=False, held_out=True, render=_nda),
    Template(id="en/contracts/terms-of-service", lang="en", category="contracts", imitates="accepted terms of service saved from the web", hard=True, held_out=True, render=_terms),
    Template(id="en/identity/drivers-licence", lang="en", category="identity", imitates="driver's licence, scanned", hard=True, held_out=True, render=_drivers_licence),
    Template(id="en/identity/marriage-certificate", lang="en", category="identity", imitates="marriage certificate", hard=False, held_out=True, render=_marriage_certificate),
    Template(id="en/manuals/assembly", lang="en", category="manuals", imitates="flat-pack furniture assembly leaflet", hard=False, held_out=True, render=_assembly),
    Template(id="en/manuals/quick-start", lang="en", category="manuals", imitates="one-page quick start card for a gadget", hard=True, held_out=True, render=_quick_start),
    Template(id="en/reading/whitepaper", lang="en", category="reading", imitates="vendor whitepaper", hard=False, held_out=True, render=_whitepaper),
    Template(id="en/reading/magazine", lang="en", category="reading", imitates="magazine feature about old paperwork", hard=True, held_out=True, render=_magazine),
    Template(id="en/triage/boarding-pass", lang="en", category=TRIAGE, imitates="boarding pass", hard=False, held_out=True, render=_boarding_pass),
    Template(id="en/triage/cover-letter", lang="en", category=TRIAGE, imitates="job application letter", hard=True, held_out=True, render=_cover_letter),
    Template(id="en/triage/shipping-label", lang="en", category=TRIAGE, imitates="parcel shipping label", hard=False, held_out=True, render=_shipping_label),
    Template(id="en/triage/event-ticket", lang="en", category=TRIAGE, imitates="event ticket", hard=True, held_out=True, render=_event_ticket),
    Template(id="en/triage/notes", lang="en", category=TRIAGE, imitates="personal to-do notes", hard=True, held_out=True, render=_notes),
    Template(id="en/triage/itinerary", lang="en", category=TRIAGE, imitates="holiday itinerary", hard=False, held_out=True, render=_itinerary),
]  # fmt: skip
