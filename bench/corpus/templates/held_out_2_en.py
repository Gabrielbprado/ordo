"""English documents held out, second set: for scoring, never for tuning.

If you write a classifier, its keywords or its thresholds, do not read this module.  It was
written after the first held-out set had been used to score one, so that the next score has
documents nobody has been marked on.  `python -m bench.score --held-out held_out_2` scores
this set alone.  See "The criterion" in bench/README.md.
"""

from __future__ import annotations

import datetime as dt
import random

from bench.corpus import noise, pools
from bench.corpus.api import TRIAGE, Doc, Lang, Template
from bench.corpus.pools import maybe, page

_EN: Lang = "en"


def _usd(cents: int) -> str:
    return pools.money(cents, "us")


def _day(day: dt.date) -> str:
    return pools.date_text(day, "us")


def _long(day: dt.date) -> str:
    return pools.date_text(day, "us", "long")


def _days(count: int) -> dt.timedelta:
    return dt.timedelta(days=count)


def _month_end(day: dt.date) -> dt.date:
    return (day.replace(day=1) + _days(32)).replace(day=1) - _days(1)


# --- receipts ------------------------------------------------------------------------------


def _rent_receipt(rng: random.Random) -> Doc:
    region, paid = pools.region(rng, _EN), pools.date(rng)
    start = paid.replace(day=1)
    end = _month_end(start)
    home, landlord, tenant = pools.address(rng, region), pools.person(rng, region), pools.person(rng, region)  # fmt: skip
    rent = rng.randint(55, 320) * 1000
    late = rng.choice((0, 0, 0, rng.randint(2, 10) * 500))
    deposit = "Security deposit" if region == "us" else "Tenancy deposit"
    method = rng.choice(("cash", "bank transfer", f"{'check' if region == 'us' else 'cheque'} no. {pools.digits(rng, 4)}", "money order" if region == "us" else "standing order"))  # fmt: skip
    period = f"{pools.date_text(start, region)} to {pools.date_text(end, region)}"
    head = f"RENT RECEIPT{maybe(rng, 0.6, f'   No. {rng.randint(1, 480):03d}')}"
    signature = f"Received by: {landlord}\n{rng.choice(('Landlord', 'Property manager', 'Agent for the landlord'))}{maybe(rng, 0.5, f'   {pools.phone(rng, region)}')}"  # fmt: skip
    if rng.random() < 0.5:
        body = page(
            f"Date {pools.date_text(paid, region)}",
            f"Received from {tenant} the sum of {pools.money(rent + late, region)} as rent for {home}, for the period {period}.",
            maybe(rng, 0.5, f"Paid by {method}."),
            f"This amount includes a late fee of {pools.money(late, region)}." if late else "",
        )  # fmt: skip
    else:
        rows = [
            ["Date received", pools.date_text(paid, region)],
            ["Received from", tenant],
            ["Property", str(home)],
            ["Rental period", period],
            ["Rent", pools.money(rent, region)],
            ["Late fee", pools.money(late, region)],
            [deposit, pools.money(0, region)],
            ["Total received", pools.money(rent + late, region)],
            ["Balance remaining", pools.money(0, region)],
            ["Payment method", method],
        ]
        body = pools.columns(rows)
    text = page(
        head,
        body,
        maybe(rng, 0.4, "Rent is paid in full for the period shown above."),
        signature,
        maybe(rng, 0.4, "Please keep this receipt for your records."),
    )
    if rng.random() < 0.3:
        return Doc(
            noise.ocr_noise(text, rng, rng.uniform(0.01, 0.05)),
            pools.filename(rng, _EN, "rent receipt"),
        )
    hint = rng.choice(("rent receipt", f"rent {pools.date_text(paid, region, 'month')}"))
    return Doc(text, pools.filename(rng, _EN, hint, rng.choice(("pdf", "docx"))))


# --- bills ---------------------------------------------------------------------------------

_CARE = (
    ("Emergency Department", "Emergency visit, level 3", (90000, 420000)), ("Radiology", "MRI, lower back", (110000, 380000)),
    ("Laboratory", "Blood panel", (8000, 60000)), ("Outpatient Surgery", "Knee arthroscopy", (600000, 2400000)),
    ("Physical Therapy", "Therapy session", (12000, 48000)), ("Cardiology", "Echocardiogram", (70000, 260000)),
)  # fmt: skip


def _hospital_bill(rng: random.Random) -> Doc:
    day = pools.date(rng)
    due = day + _days(rng.choice((21, 25, 30)))
    hospital = (
        f"{pools.brand(rng, 'us')} {rng.choice(('Medical Center', 'Regional Hospital', 'Health'))}"
    )
    guarantor = pools.person(rng, "us")
    patient = guarantor if rng.random() < 0.6 else pools.person(rng, "us")
    insurer = f"{pools.brand(rng, 'us')} {rng.choice(('Health Plan', 'PPO', 'Mutual Health'))}"
    account, home = pools.digits(rng, 9), pools.address(rng, "us")
    owed, visits = 0, []
    for department, service, (low, high) in rng.sample(_CARE, rng.randint(1, 3)):
        charge = rng.randint(low, high)
        discount = charge * rng.randint(20, 55) // 100
        covered = (charge - discount) * rng.randint(40, 90) // 100
        share = charge - discount - covered
        owed += share
        visits.append(
            f"Visit {pools.digits(rng, 8)}   {department}   Date of service {_day(day - _days(rng.randint(25, 120)))}\n"
            + pools.columns(
                [
                    [service, _usd(charge)],
                    [f"Adjustment, {insurer}", _usd(-discount)],
                    [f"Insurance payment, {insurer}", _usd(-covered)],
                    ["Patient responsibility", _usd(share)],
                ],
                align="lr",
            )
        )
    before = rng.choice((0, 0, rng.randint(2000, 40000)))
    settled = before * rng.choice((0, 5, 10)) // 10
    balance = before - settled + owed
    summary = [
        ["Previous balance", _usd(before)],
        ["Payments since last statement", _usd(-settled)],
        ["New patient charges", _usd(owed)],
        ["Current balance", _usd(balance)],
        ["AMOUNT DUE NOW", _usd(balance)],
    ]
    help_lines = [
        f"Pay online with your guarantor number, or by phone at {pools.phone(rng, 'us')}.",
        "If you cannot pay the full amount, ask us about an interest-free payment plan.",
        "You may qualify for financial assistance. An application is available from Patient Financial Services.",
        "Physicians may bill you separately for their professional services.",
        "If your insurance has changed, call us before the due date.",
    ]
    coupon = page(
        rng.choice(("Please detach and return this portion with your payment", "RETURN THIS COUPON WITH YOUR PAYMENT")),
        pools.side_by_side(
            f"{guarantor}\n" + "\n".join(home.lines),
            f"Guarantor number {account}\nPayment due date {_day(due)}\nAmount due {_usd(balance)}\nAmount enclosed $ ________",
        ),
        f"Make checks payable to {hospital}",
    )  # fmt: skip
    blocks = [
        "Account summary\n" + pools.columns(summary, align="lr"),
        "Details of your visits\n\n" + "\n\n".join(visits),
    ]
    if rng.random() < 0.3:
        blocks.reverse()
    text = page(
        f"{hospital}\n{rng.choice(('Patient Financial Services', 'Billing Office'))}\n{pools.address(rng, 'us')}",
        rng.choice(("PATIENT STATEMENT", "Your hospital bill", "Statement of hospital services")),
        pools.columns(
            [
                ["Statement date", "Guarantor", "Guarantor number", "Payment due date"],
                [_day(day), guarantor, account, _day(due)],
                ["Patient", "Primary insurance"],
                [patient, insurer],
            ]
        ),
        *blocks,
        "\n".join(rng.sample(help_lines, rng.randint(2, 4))),
        maybe(rng, 0.7, coupon),
    )  # fmt: skip
    return Doc(
        text,
        pools.filename(rng, _EN, rng.choice(("hospital bill", "patient statement", "medical bill"))),
    )  # fmt: skip


# --- statements ----------------------------------------------------------------------------


def _hsa_statement(rng: random.Random) -> Doc:
    end = _month_end(pools.date(rng))
    months = rng.choice((1, 1, 3))
    start = end.replace(day=1)
    for _ in range(months - 1):
        start = (start - _days(1)).replace(day=1)
    length = (end - start).days + 1
    opening = balance = rng.randint(20000, 900000)
    added = taken = contributed = distributed = 0
    rows = [["Date", "Description", "HSA transaction type", "Amount", "Balance"], [_day(start), "Beginning balance", "", "", _usd(opening)]]  # fmt: skip
    for offset in sorted(rng.sample(range(length - 1), rng.randint(3, 9))):
        name, kind, amount = rng.choice(
            (
                ("Payroll deposit", "Employee contribution", rng.randint(5000, 30000)),
                ("Employer deposit", "Employer contribution", rng.randint(2500, 15000)),
                ("Debit card, pharmacy", "Normal distribution", -rng.randint(600, 9000)),
                ("Debit card, dental office", "Normal distribution", -rng.randint(3000, 19000)),
                ("Online transfer to self", "Normal distribution", -rng.randint(2000, 15000)),
            )
        )
        if balance + amount < 0:
            continue
        balance += amount
        added, taken = added + max(amount, 0), taken + max(-amount, 0)
        contributed, distributed = contributed + max(amount, 0), distributed + max(-amount, 0)
        rows.append([_day(start + _days(offset)), name, kind, _usd(amount), _usd(balance)])
    interest = (opening + balance) // 2 * length // 365 // rng.choice((100, 400, 1000))
    balance, added = balance + interest, added + interest
    rows += [[_day(end), "Interest earned", "Interest", _usd(interest), _usd(balance)], [_day(end), "Ending balance", "", "", _usd(balance)]]  # fmt: skip
    prior = rng.randint(0, 200000) if start.month > 1 else 0
    invested = rng.choice((0, rng.randint(100000, 4000000)))
    custodian = f"{pools.brand(rng, 'us')} {rng.choice(('Bank, N.A.', 'Benefit Accounts', 'Trust Company'))}"  # fmt: skip
    owner, home = pools.person(rng, "us"), pools.address(rng, "us")
    blocks = [
        "Account summary\n" + pools.columns(
            [
                [f"Beginning balance on {_day(start)}", _usd(opening)],
                ["Deposits and other additions", _usd(added)],
                ["Withdrawals and other subtractions", _usd(-taken)],
                [f"Ending balance on {_day(end)}", _usd(balance)],
            ],
            align="lr",
        ),
        f"Tax information for {end.year}\n" + pools.columns(
            [
                ["Contributions, year to date", _usd(prior + contributed)],
                ["Distributions, year to date", _usd(distributed + prior // 3)],
            ],
            align="lr",
        ),
        "Account activity\n" + pools.columns(rows, align="lllrr"),
        maybe(rng, 0.5, f"Investment account\nTotal investment balance {_usd(invested)}"),
        maybe(rng, 0.4, pools.columns([["", "This period", "Year to date"], ["Total overdraft fees", "$0.00", "$0.00"], ["Total returned item fees", "$0.00", "$0.00"]], align="lrr")),
    ]  # fmt: skip
    if rng.random() < 0.3:
        blocks[1], blocks[2] = blocks[2], blocks[1]
    text = page(
        f"{custodian}\n{rng.choice(('Health Savings Account Statement', 'HSA STATEMENT', 'Your health savings account'))}",
        pools.side_by_side(
            "\n".join((owner, *home.lines)),
            f"Account number XXXXXX{pools.digits(rng, 4)}\nStatement period {_day(start)} - {_day(end)}\nDays in period {length}",
        ),
        *blocks,
        maybe(rng, 0.6, "Keep your receipts: you may need to show that distributions paid for qualified medical expenses. Your custodian reports them on Form 1099-SA."),
        maybe(rng, 0.5, f"Questions about your account? Call {pools.phone(rng, 'us')}."),
    )  # fmt: skip
    return Doc(
        text,
        pools.filename(rng, _EN, rng.choice(("HSA statement", "health savings statement"))),
    )


# --- contracts -----------------------------------------------------------------------------


def _promissory_note(rng: random.Random) -> Doc:
    day = pools.date(rng)
    place = pools.address(rng, "us")
    business = rng.random() < 0.5
    lender = f"{pools.brand(rng, 'us')} Capital LLC" if business else pools.person(rng, "us")
    borrower = pools.company(rng, "us") if business else pools.person(rng, "us")
    amount, months = rng.randint(20, 1500) * 10000, rng.choice((12, 24, 36, 48, 60, 84))
    rate = rng.randint(300, 1250)
    monthly = rate / 120000
    payment = round(amount * monthly / (1 - (1 + monthly) ** -months))
    first = (day.replace(day=1) + _days(32)).replace(day=1)
    grace = rng.choice((5, 10, 15))
    sections = [
        ("PROMISE TO PAY", f"In return for the Loan, Borrower promises to pay to the order of Lender the amount of {_usd(amount)}, with interest on the unpaid principal balance, and all other amounts required by this Note."),
        ("PAYMENT TERMS", f"Interest accrues at {rate / 100:.2f}% per year. Borrower will pay {months} equal monthly installments of principal and interest of {_usd(payment)}, beginning {_long(first)} and on the first day of each month after that. Lender applies each payment first to accrued interest and then to principal."),
        ("PREPAYMENT", "Borrower may prepay all or part of the principal at any time without penalty." if rng.random() < 0.7 else "Borrower may prepay this Note after giving Lender ten days' written notice."),
        ("LATE CHARGE", f"If a payment is more than {grace} days late, Lender may charge up to {rng.choice((4, 5))}% of the unpaid portion of that payment."),
        ("DEFAULT", "Borrower is in default if Borrower does not make a payment when due, becomes the subject of a bankruptcy proceeding, makes a materially false statement to Lender, or sells the Collateral without Lender's written consent."),
        ("LENDER'S RIGHTS IF THERE IS A DEFAULT", "Without notice or demand, Lender may require immediate payment of all amounts owing under this Note, file suit and obtain judgment, and take possession of any Collateral."),
        ("SUCCESSORS AND ASSIGNS", "Under this Note, Borrower includes its successors, and Lender includes its successors and assigns."),
        ("GENERAL PROVISIONS", f"This Note is governed by the laws of {place.state}, where Lender is located. All individuals who sign this Note are jointly and severally liable. Any change must be in writing. If any part of this Note is unenforceable, all other parts remain in effect."),
    ]  # fmt: skip
    for optional in (3, 2):
        if rng.random() < 0.25:
            del sections[optional]
    definitions = "\n".join(
        (
            '"Collateral" means any property taken as security for payment of this Note.',
            '"Loan" means the loan evidenced by this Note.',
            '"Loan Documents" means the documents related to this Loan signed by Borrower or a guarantor.',
        )
    )  # fmt: skip
    if rng.random() < 0.6:
        sections.insert(1, ("DEFINITIONS", definitions))
    text = page(
        rng.choice(("PROMISSORY NOTE", "NOTE", "LOAN AGREEMENT AND PROMISSORY NOTE")),
        pools.columns(
            [
                ["Loan No.", pools.reference(rng, day.year)],
                ["Date", _long(day)],
                ["Loan Amount", _usd(amount)],
                ["Interest Rate", f"{rate / 100:.2f}% fixed"],
                ["Borrower", f"{borrower}, {pools.address(rng, 'us')}"],
                ["Lender", f"{lender}, {place}"],
            ]
        ),
        *(f"{n}. {title}\n{body}" for n, (title, body) in enumerate(sections, 1)),
        "By signing below, each individual or entity becomes obligated under this Note as Borrower.",
        f"BORROWER\n{maybe(rng, 0.5, '/s/ ')}{borrower}\n" + (f"By: {pools.person(rng, 'us')}, {rng.choice(('President', 'Managing Member', 'Owner'))}\n" if business else "") + f"Date: {_day(day)}",
        maybe(rng, 0.4, f"LENDER\n{lender}\nDate: {_day(day)}"),
    )  # fmt: skip
    hint = rng.choice(("promissory note", "loan note signed", "note"))
    return Doc(text, pools.filename(rng, _EN, hint, rng.choice(("pdf", "pdf", "docx"))))


# --- identity ------------------------------------------------------------------------------

_COUNTRIES = ("BRAZIL", "MEXICO", "INDIA", "PHILIPPINES", "NIGERIA", "POLAND", "VIETNAM", "COLOMBIA", "UNITED KINGDOM", "PORTUGAL")  # fmt: skip


def _naturalization_certificate(rng: random.Random) -> Doc:
    day = pools.date(rng)
    born = day - _days(rng.randint(19 * 365, 78 * 365))
    female = rng.random() < 0.5
    region = rng.choice(("br", "us", "uk"))
    name = pools.person(rng, "br" if region == "br" else "us", female)
    country = {"br": "BRAZIL", "uk": "UNITED KINGDOM"}.get(region) or rng.choice(_COUNTRIES)
    home = pools.address(rng, "us")
    details = [
        f"Date of birth: {_long(born).upper()}",
        f"Sex: {'FEMALE' if female else 'MALE'}",
        f"Height: {rng.choice((5, 5, 5, 6)) if not female else 5} feet {rng.randint(0, 9)} inches",
        f"Marital status: {rng.choice(('SINGLE', 'MARRIED', 'DIVORCED', 'WIDOWED'))}",
        f"Country of former nationality: {country}",
    ]
    if rng.random() < 0.3:
        rng.shuffle(details)
    ceremony = rng.choice(("U.S. Citizenship and Immigration Services", f"the United States District Court at {home.city}"))  # fmt: skip
    text = page(
        "THE UNITED STATES OF AMERICA\nCERTIFICATE OF NATURALIZATION",
        f"No. {pools.digits(rng, 8)}\nUSCIS Registration No. A{pools.digits(rng, 3)} {pools.digits(rng, 3)} {pools.digits(rng, 3)}",
        "Personal description of holder as of date of naturalization:\n" + "\n".join(details),
        maybe(rng, 0.6, "I certify that the description given is true, and that the photograph affixed hereto is a likeness of me."),
        f"(Complete and true signature of holder)\n{name}",
        f"Be it known that {name.upper()}, residing at {home.city}, {home.state}, having applied to be admitted as a citizen of the United States and having complied in all respects with the naturalization laws, was admitted as a citizen at a ceremony conducted by {ceremony} on {_long(day)}.",
        maybe(rng, 0.7, "It is punishable by law to copy, print or photograph this certificate without lawful authority."),
        f"DEPARTMENT OF HOMELAND SECURITY\n{rng.choice(('Director, U.S. Citizenship and Immigration Services', 'Seal of the Department'))}",
    )  # fmt: skip
    return Doc(
        noise.ocr_noise(text, rng, rng.uniform(0.01, 0.06)),
        pools.filename(rng, _EN, rng.choice(("naturalization certificate", "citizenship certificate"))),
    )  # fmt: skip


# --- manuals -------------------------------------------------------------------------------


def _thermostat_guide(rng: random.Random) -> Doc:
    region = pools.region(rng, _EN)
    maker = pools.brand(rng, region)
    model = f"{rng.choice(('T', 'TH', 'RC'))}{pools.digits(rng, 3)}0"
    us = region == "us"
    power = "furnace or breaker panel" if us else "consumer unit"
    steps = [
        f"Turn off the power at the {power} before you touch any wire.",
        "Remove the old thermostat and take a photo of the wiring before you disconnect it.",
        "Label each wire with the letter of the terminal it was connected to, not by its color." if us else "Label each wire with the letter of its terminal. Do not rely on the colour.",
        "Pull the wires through the wall plate, level the plate and fix it with the two screws supplied.",
        "Push each wire into the matching terminal until the tab stays down.",
        f"Insert {rng.choice((2, 3))} fresh AA batteries, or connect the {'C wire' if us else 'neutral'} for constant power.",
        "Align the thermostat with the wall plate and press until it clicks.",
        f"Turn the power back on and set the time, then choose {'Heat, Cool, Off or Auto' if us else 'Heat or Off'}.",
    ]  # fmt: skip
    wiring = [["R", "Power"], ["C", "Common, 24 VAC"], ["W", "Heat"], ["Y", "Compressor (cooling)"], ["G", "Fan"], ["O/B", "Heat pump changeover valve"]] if us else [["L", "Live, 230 V"], ["N", "Neutral"], ["COM", "Common"], ["NO", "Call for heat"], ["NC", "Satisfied"]]  # fmt: skip
    settings = [
        ["1", "Temperature scale", "Fahrenheit / Celsius"],
        ["2", "System type", "Boiler / Furnace / Heat pump" if us else "Boiler / Underfloor"],
        ["3", "Cycles per hour", "1, 3, 5, 9"],
        ["4", "Keypad lock", "Off / Partial / Full"],
        ["5", "Low temperature protection", "On / Off"],
    ]
    problems = [
        "Display is blank: check the batteries and that the power is on.",
        "Heating does not start: raise the set temperature above the room temperature and wait five minutes.",
        "Room is warmer than the setting: move the thermostat away from sunlight, lamps and draughts." if not us else "Room is warmer than the setting: keep lamps and direct sunlight away from the thermostat.",
        "Battery symbol flashes: replace the batteries within two weeks.",
    ]  # fmt: skip
    tail = [
        "Specifications\n" + pools.columns([["Temperature range", "40 °F to 90 °F" if us else "5 °C to 35 °C"], ["Accuracy", "± 1 °F" if us else "± 0.5 °C"], ["Dimensions", "4.1 x 4.1 x 1.1 in" if us else "104 x 104 x 28 mm"]]),
        "Troubleshooting\n" + "\n".join(f"- {line}" for line in rng.sample(problems, rng.randint(2, 4))),
        "Advanced setup\nPress and hold MENU and + for three seconds. Use + and - to change a setting and SELECT to confirm.\n" + pools.columns(rng.sample(settings, rng.randint(3, 5))),
        f"Need help? Visit our website or call {pools.phone(rng, region)} before returning the product to the store.",
    ]  # fmt: skip
    rng.shuffle(tail)
    text = page(
        f"{maker} {model}\n{rng.choice(('Programmable Thermostat', 'Digital Room Thermostat', 'Non-Programmable Thermostat'))}\n{rng.choice(('Installation Instructions', 'Installation Guide', 'Quick Installation Guide'))}",
        f"In the box\n• Thermostat\n• Wall plate\n• Screws and anchors\n• {rng.choice(('AA batteries', 'Wire labels', 'Cover plate'))}",
        maybe(rng, 0.7, f"CAUTION: Electrical hazard. {'Can cause electric shock or equipment damage. ' if us else 'Installation must be carried out by a competent person. '}Disconnect power before installation."),
        "Installing the thermostat\n" + "\n".join(f"{n} {step}" for n, step in enumerate(steps, 1)),
        "Wiring terminals\n" + pools.columns(wiring),
        *tail[: rng.randint(1, 4)],
    )  # fmt: skip
    return Doc(
        text,
        pools.filename(rng, _EN, rng.choice(("thermostat installation guide", f"{model} install"))),
    )


# --- reading -------------------------------------------------------------------------------

_AUDITS = (
    ("Vehicle Fleet", "fuel cards and maintenance records", "reconcile fuel card transactions with vehicle logs each month"),
    ("Public Library Network", "computer equipment and software licenses", "keep one inventory of equipment and update it after each delivery"),
    ("Bridge Inspection Program", "inspection schedules and follow-up repairs", "track every repair recommendation until it is closed"),
    ("Emergency Shelter Supplies", "storage and expiry dates of emergency supplies", "rotate stock before it expires and record each movement"),
    ("Grants to Small Museums", "how grant recipients report their spending", "review a risk-based selection of recipients every year"),
    ("Remote Work Policy", "approval of remote work and return of equipment", "set a single approval form and a deadline to return equipment"),
)  # fmt: skip


def _audit_report(rng: random.Random) -> Doc:
    day = pools.date(rng)
    subject, scope, remedy = rng.choice(_AUDITS)
    city = pools.address(rng, "us").city
    agency = f"{rng.choice(('Department of Transportation', 'Department of Public Services', 'Office of Community Programs'))}"
    office, prefix = rng.choice((("Office of Inspector General", "OIG"), ("Office of the State Auditor", "AUD"), ("Office of Audit Services", "A")))  # fmt: skip
    reviewed = rng.randint(40, 400)
    failed = reviewed * rng.randint(12, 60) // 100
    count = rng.randint(2, 6)
    number = f"{prefix}-{day:%y}-{rng.randint(3, 88):02d}"
    title = f"{subject}: {rng.choice(('Controls Need Improvement', 'Better Oversight Would Reduce Risk', 'Records Were Incomplete'))}"  # fmt: skip
    share = f"{100 * failed / reviewed:.0f} percent"
    highlights = [
        f"Why We Did This Audit\nThe {agency} depends on accurate records to manage its resources. We conducted this audit to determine to what extent it had effective controls over {scope}.",
        f"What We Found\nThe agency did not consistently follow its own procedures. Of {reviewed} records we reviewed, {failed} ({share}) lacked support. This occurred because guidance was out of date and supervisors did not verify the work.",
        f"What We Recommend\nWe made {count} recommendations. The main one is that the agency {remedy}.",
        f"Agency Response\nThe {agency} concurred with {'all' if rng.random() < 0.6 else 'most'} of our recommendations. Its comments are reproduced in Appendix B.",
    ]  # fmt: skip
    if rng.random() < 0.5:
        highlights[0], highlights[1] = highlights[1], highlights[0]
    contents = "Table of Contents\n" + "\n".join(
        f"{name} {'.' * rng.randint(20, 40)} {number_}"
        for name, number_ in (("Background", 1), ("Results of Audit", 3), ("Recommendations", rng.randint(9, 14)), ("Appendix A: Objective, Scope, and Methodology", rng.randint(15, 19)), ("Appendix B: Agency Comments", rng.randint(20, 24)))
    )  # fmt: skip
    background = f"Background\nThe {agency} operates from {rng.randint(4, 60)} locations and has managed this program since {day.year - rng.randint(6, 30)}. Its policy requires each location to keep records for at least {rng.choice((3, 5, 7))} years. In fiscal year {day.year - 1} the program spent about ${rng.randint(2, 90)} million."
    text = page(
        f"{office}\n{city}",
        f"{title}\n{rng.choice(('Final Report', 'Audit Report', 'Performance Audit'))} {number}\n{_long(day)}",
        "HIGHLIGHTS\n" + title if rng.random() < 0.5 else "Report Highlights",
        *highlights,
        maybe(rng, 0.6, contents),
        maybe(rng, 0.7, background),
        maybe(rng, 0.5, "We conducted this performance audit in accordance with generally accepted government auditing standards. Those standards require that we obtain sufficient, appropriate evidence to support our findings."),
    )  # fmt: skip
    return Doc(
        text, pools.filename(rng, _EN, rng.choice(("audit report", f"{number} report", number)))
    )


# --- triage --------------------------------------------------------------------------------


def _jury_summons(rng: random.Random) -> Doc:
    day = pools.date(rng)
    begins = day + _days(rng.randint(28, 60))
    begins -= _days(begins.weekday())
    court, home = pools.address(rng, "us"), pools.address(rng, "us")
    title = rng.choice(("SUMMONS FOR JURY SERVICE", "JURY SUMMONS", "OFFICIAL JURY SUMMONS"))
    term = rng.choice(("one day or one trial", "two weeks, on call", "one month, on call"))
    court_name = rng.choice((f"UNITED STATES DISTRICT COURT\n{court.city}, {court.state}", f"SUPERIOR COURT\nCOUNTY OF {court.city.upper()}, {court.state}"))  # fmt: skip
    facts = [
        f"You will be paid an attendance fee of ${rng.choice((15, 25, 40, 50))} for each day you report, plus mileage. Payment is mailed after your service ends.",
        "Your employer may not dismiss or threaten you because of jury service.",
        "Dress as you would for a business meeting. Shorts and hats are not allowed.",
        "Bring this summons and a photo ID. Everyone who enters the courthouse passes through security.",
        "Free parking is available in the lot behind the courthouse.",
        f"If you need an accommodation for a disability, call {pools.phone(rng, 'us')}.",
    ]
    text = page(
        f"{court_name}\n{title}",
        pools.side_by_side(
            "\n".join((pools.person(rng, "us"), *home.lines)),
            f"Participant number {pools.digits(rng, 9)}\nJuror number {rng.randint(1, 480):04d}\nTerm begins {_day(begins)}\nLength of term {term}",
        ),
        f"By order of the court, you are hereby summoned to serve as a {rng.choice(('trial', 'petit', 'grand'))} juror. Your name was drawn at random from {rng.choice(('voter registration lists', 'voter and driver lists'))}.",
        "STEP 1  Within ten days, complete the juror qualification questionnaire online or by mail.\n"
        f"STEP 2  After 5:00 p.m. on {_day(begins - _days(1))}, check your reporting status online or call {pools.phone(rng, 'us')}.\n"
        f"STEP 3  If you are told to report, come to the jury assembly room, {court.street}, {court.city}, at {rng.choice(('8:00', '8:15', '8:30'))} a.m.",
        maybe(rng, 0.7, "A request to be excused or postponed must be made in writing and state the reason. Do not assume it was granted until you hear from the court."),
        "\n".join(rng.sample(facts, rng.randint(2, 5))),
        maybe(rng, 0.7, "Failure to respond may result in a fine, imprisonment or an order to appear before a judge."),
        f"{pools.person(rng, 'us')}\nClerk of Court",
    )  # fmt: skip
    return Doc(
        text, pools.filename(rng, _EN, rng.choice(("jury summons", "jury duty", "court letter")))
    )


_REASONS = (
    "Income insufficient for amount of credit requested", "Length of employment", "Limited credit experience",
    "Delinquent past or present credit obligations with others", "Excessive obligations in relation to income",
    "Number of recent inquiries on credit bureau report", "Unable to verify residence", "Length of residence",
)  # fmt: skip
_FACTORS = ("Proportion of balances to credit limits is too high", "Too many accounts opened recently", "Time since most recent late payment", "Too few accounts paid as agreed")  # fmt: skip


def _credit_denial(rng: random.Random) -> Doc:
    day = pools.date(rng)
    home, bureau = pools.address(rng, "us"), pools.address(rng, "us")
    lender = f"{pools.brand(rng, 'us')} {rng.choice(('Bank', 'Credit Services', 'Financial'))}"
    applicant = pools.person(rng, "us")
    product = rng.choice(("a credit card account", "an auto loan", f"a personal loan of {_usd(rng.randint(20, 300) * 10000)}", "an increase in your credit limit"))  # fmt: skip
    applied = day - _days(rng.randint(4, 28))
    reasons = rng.sample(_REASONS, rng.randint(2, 4))
    if rng.random() < 0.3:
        listing = "\n".join(f"[{'X' if one in reasons else ' '}] {one}" for one in _REASONS)
    else:
        listing = "\n".join(f"- {one}" for one in reasons)
    score = maybe(
        rng,
        0.6,
        f"Your credit score: {rng.randint(480, 668)}   Date: {_day(applied)}\nScores range from a low of 300 to a high of 850.\nKey factors that adversely affected your credit score:\n"
        + "\n".join(f"- {one}" for one in rng.sample(_FACTORS, rng.randint(2, 4))),
    )  # fmt: skip
    text = page(
        f"{lender}\n{pools.address(rng, 'us')}",
        _long(day),
        "\n".join((applicant, *home.lines)),
        rng.choice(("STATEMENT OF CREDIT DENIAL", "NOTICE OF ACTION TAKEN", f"Re: Application {pools.reference(rng, day.year)}")),
        f"Dear {applicant},",
        f"Thank you for your application of {_long(applied)} for {product}. {rng.choice(('We regret that we are unable to approve your request at this time.', 'After careful review, we cannot offer you credit on the terms you requested.'))}",
        f"Principal reasons for our decision\n{listing}",
        f"Our decision was based in whole or in part on information from the consumer reporting agency below. The agency played no part in the decision and cannot explain it. You have a right to a free copy of your report if you ask within 60 days, and to dispute anything inaccurate in it.\n{pools.brand(rng, 'us')} Credit Reporting, {bureau}, {pools.phone(rng, 'us')}",
        score,
        maybe(rng, 0.7, "Notice: The federal Equal Credit Opportunity Act prohibits creditors from discriminating against credit applicants on the basis of race, color, religion, national origin, sex, marital status or age."),
        f"Sincerely,\n{rng.choice(('Credit Department', 'Lending Operations', pools.person(rng, 'us')))}\n{lender}",
    )  # fmt: skip
    return Doc(
        text,
        pools.filename(rng, _EN, rng.choice(("credit decision letter", "application decision", "letter"))),
    )  # fmt: skip


_ENTREES = (
    "Cheese pizza", "Chicken nuggets with roll", "Bean and cheese burrito", "Turkey and cheese sandwich", "Spaghetti with meat sauce",
    "Grilled cheese with tomato soup", "Orange chicken with rice", "Hamburger on whole wheat bun", "Macaroni and cheese",
    "Beef tacos", "Breakfast for lunch: pancakes and sausage", "Teriyaki bowl", "Veggie burger", "Chicken quesadilla",
)  # fmt: skip
_SIDES = ("Baby carrots", "Steamed broccoli", "Garden salad", "Corn", "Green beans", "Cucumber slices", "Baked potato wedges")  # fmt: skip
_FRUIT = ("Apple slices", "Banana", "Orange wedges", "Pear", "Grapes", "Peach cup", "Applesauce")


def _lunch_menu(rng: random.Random) -> Doc:
    month = pools.date(rng).replace(day=1)
    if month.month in (6, 7, 8):
        month = month.replace(month=month.month + 3)
    monday = month + _days(-month.weekday() % 7)
    school = f"{pools.brand(rng, 'us')} {rng.choice(('Elementary School', 'Unified School District', 'Public Schools'))}"
    off = rng.randrange(20) if rng.random() < 0.6 else -1
    names = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")
    grid = rng.random() < 0.6
    weeks = []
    for week in range(rng.randint(2, 4)):
        cells = []
        for index, name in enumerate(names):
            day = monday + _days(7 * week + index)
            if 5 * week + index == off:
                cells.append([f"{name} {day.month}/{day.day}", rng.choice(("NO SCHOOL", "Teacher work day, no school")), "", ""])  # fmt: skip
                continue
            cells.append([f"{name} {day.month}/{day.day}", rng.choice(_ENTREES), rng.choice(_SIDES), rng.choice(_FRUIT)])  # fmt: skip
        if grid:
            # A calendar page: the days of a week share their lines.
            weeks.append(pools.columns(list(zip(*cells, strict=True))))
        else:
            weeks.append("\n".join(": ".join((cell[0], ", ".join(filter(None, cell[1:])))) for cell in cells))  # fmt: skip
    notes = [
        "Fat-free chocolate milk and 1% white milk are offered daily.",
        "A fruit and vegetable bar is available every day.",
        "Menu is subject to change without notice.",
        "(V) A vegetarian choice is available on request.",
        "Meals are free for all students this school year.",
        "Tell the cafeteria manager about any food allergy.",
        "This institution is an equal opportunity provider.",
    ]
    text = page(
        f"{school}\n{pools.date_text(month, 'us', 'month')} {rng.choice(('Lunch Menu', 'LUNCH MENU', 'Elementary Lunch'))}",
        maybe(rng, 0.4, f"Nutrition tip: {rng.choice(('eat a rainbow of vegetables this month!', 'start the day with breakfast.', 'drink water with every meal.'))}"),
        *weeks,
        "\n".join(rng.sample(notes, rng.randint(3, 6))),
        maybe(rng, 0.4, f"Questions? Food Services {pools.phone(rng, 'us')}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("lunch menu", "school menu", "menu"))))


TEMPLATES = [
    Template(id="en/receipts/rent-receipt", lang="en", category="receipts", imitates="rent receipt from a landlord, short, sometimes scanned", hard=True, held_out=True, render=_rent_receipt),
    Template(id="en/bills/hospital-bill", lang="en", category="bills", imitates="hospital patient statement with an amount due", hard=True, held_out=True, render=_hospital_bill),
    Template(id="en/statements/health-savings", lang="en", category="statements", imitates="health savings account (HSA) statement", hard=False, held_out=True, render=_hsa_statement),
    Template(id="en/contracts/promissory-note", lang="en", category="contracts", imitates="promissory note for a private loan", hard=True, held_out=True, render=_promissory_note),
    Template(id="en/identity/naturalization-certificate", lang="en", category="identity", imitates="US certificate of naturalization, scanned", hard=True, held_out=True, render=_naturalization_certificate),
    Template(id="en/manuals/thermostat", lang="en", category="manuals", imitates="wall thermostat installation guide", hard=False, held_out=True, render=_thermostat_guide),
    Template(id="en/reading/audit-report", lang="en", category="reading", imitates="government audit report, highlights and first pages", hard=False, held_out=True, render=_audit_report),
    Template(id="en/triage/jury-summons", lang="en", category=TRIAGE, imitates="jury summons from a court", hard=True, held_out=True, render=_jury_summons),
    Template(id="en/triage/credit-denial", lang="en", category=TRIAGE, imitates="adverse action letter refusing credit", hard=True, held_out=True, render=_credit_denial),
    Template(id="en/triage/lunch-menu", lang="en", category=TRIAGE, imitates="school lunch menu for a month", hard=False, held_out=True, render=_lunch_menu),
]  # fmt: skip
