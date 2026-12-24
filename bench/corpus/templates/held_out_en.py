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


def _hotel_folio(rng: random.Random) -> Doc:
    region, arrival = pools.region(rng, _EN), pools.date(rng)
    nights, rate = rng.randint(1, 6), rng.randint(70, 390) * 100
    leaving = arrival + dt.timedelta(days=nights)
    levies = (
        [("State Tax", rng.randint(40, 80)), ("Occupancy Tax", rng.randint(20, 70))]
        if region == "us"
        else []
    )
    extras = (
        ("Self Parking", "Restaurant", "Destination Fee", "Laundry")
        if region == "us"
        else ("Car Park", "Bar", "Breakfast", "Room Service")
    )
    rows, total = [["Date", "Description", "Charges", "Credits"]], 0
    for night in range(nights):
        when = pools.date_text(arrival + dt.timedelta(days=night), region)
        items = [("Room Charge" if region == "us" else "Accommodation", rate)]
        items += [(name, rate * share // 1000) for name, share in levies]
        if rng.random() < 0.5:
            items.append((rng.choice(extras), rng.randint(400, 6500)))
        for name, cents in items:
            total += cents
            rows.append([when, name, pools.money(cents, region, symbol=False), ""])
    paid = pools.money(total, region, symbol=False)
    card = rng.choice(("Card", "Credit Card", "Debit Card", "Corporate Card"))
    rows.append(
        [pools.date_text(leaving, region), f"{card} XXXXXXXXXXXX{pools.digits(rng, 4)}", "", paid]
    )
    rows.append(["", "Total", paid, paid])
    rows.append(
        ["", rng.choice(("Balance", "Balance Due", "Folio Balance")), pools.money(0, region), ""]
    )
    hotel = f"{pools.brand(rng, region)} {rng.choice(('Hotel', 'Inn & Suites', 'Lodge', 'Hotel and Conference Centre' if region == 'uk' else 'Hotel & Conference Center'))}"
    guest = "\n".join((pools.person(rng, region), *pools.address(rng, region).lines))
    stay = pools.columns(
        [
            ["Room", str(rng.randint(101, 1420))],
            [rng.choice(("Folio No.", "Folio", "Guest Folio")), pools.digits(rng, 6)],
            ["Confirmation", pools.digits(rng, 8)],
            ["Arrival", pools.date_text(arrival, region)],
            ["Departure", pools.date_text(leaving, region)],
            ["Guests", str(rng.randint(1, 3))],
            ["Rate", pools.money(rate, region)],
            ["Page", "1 of 1"],
        ]
    )
    text = page(
        f"{hotel}\n{pools.address(rng, region)}\n{maybe(rng, 0.7, f'Tel {pools.phone(rng, region)}')}".strip(),
        pools.side_by_side(guest, stay),
        pools.columns(rows, align="llrr"),
        maybe(
            rng,
            0.5,
            f"VAT included at 20%   VAT No. {pools.digits(rng, 9)}"
            if region == "uk"
            else "Rates are subject to applicable state, city and occupancy taxes.",
        ),
        maybe(
            rng,
            0.4,
            "I agree that my liability for this account is not waived and that I am personally liable if the company or person indicated fails to pay any part of these charges.",
        ),
        maybe(rng, 0.6, f"Thank you for staying at {hotel}. We hope to see you again soon."),
    )
    return Doc(text, pools.filename(rng, _EN, rng.choice(("hotel folio", "folio", "hotel stay"))))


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


def _water_bill(rng: random.Random) -> Doc:
    read, place = pools.date(rng), pools.address(rng, "us")
    issued, due = read + dt.timedelta(days=4), read + dt.timedelta(days=rng.randint(22, 30))
    used, start = rng.randint(1, 14), rng.randint(200, 9000)
    water, sewer = rng.randint(380, 720), rng.randint(600, 1100)
    lines = [
        ("Water", f"{used},000 gallons at {pools.money(water, 'us')} per 1,000", used * water),
        ("Water service charge", '5/8" meter', rng.randint(600, 1500)),
        (rng.choice(("Wastewater", "Sewer")), f"{used},000 gallons at {pools.money(sewer, 'us')} per 1,000", used * sewer),
        ("Stormwater", "Flat rate", rng.randint(270, 900)),
    ]  # fmt: skip
    if rng.random() < 0.6:
        lines.append(
            (rng.choice(("Sanitation", "Solid waste")), "64 gallon cart", rng.randint(900, 2400))
        )
    current, last = sum(cents for _, _, cents in lines), rng.randint(3000, 14000)
    summary = "BILL SUMMARY\n" + pools.columns(
        [
            ["Previous balance", pools.money(last, "us")],
            [f"Payment received {read - dt.timedelta(days=9):%m/%d/%Y}", pools.money(-last, "us")],
            ["Current charges", pools.money(current, "us")],
            ["Total amount due", pools.money(current, "us")],
        ],
        align="lr",
    )
    detail = "BILL DETAIL\n" + pools.columns(
        [[name, how, pools.money(cents, "us")] for name, how, cents in lines], align="llr"
    )
    meter = "METER READINGS\n" + pools.columns(
        [
            ["Meter ID", "Type", "Previous", "Present", "Usage (1,000 gal)"],
            [
                pools.digits(rng, 8),
                "DOM",
                f"{start}  {read - dt.timedelta(days=30):%m/%d/%y}",
                f"{start + used}  {read:%m/%d/%y}",
                str(used),
            ],
        ]
    )
    months = [read.year * 12 + read.month - 1 - back for back in range(12, -1, -1)]
    usage = [max(1, used + rng.randint(-3, 3)) for _ in months[:-1]] + [used]
    history = "WATER USE HISTORY (1,000 gallons)\n" + pools.columns(
        [
            [
                pools.date_text(dt.date(month // 12, month % 12 + 1, 1), "us", "abbr")[:3]
                for month in months
            ],
            [str(volume) for volume in usage],
        ]
    )
    blocks = [
        detail,
        meter,
        maybe(rng, 0.7, history),
        maybe(
            rng,
            0.6,
            rng.choice(
                (
                    "A MESSAGE FOR YOU\nA running toilet can waste 200 gallons a day. Put a few drops of food coloring in the tank and check the bowl after ten minutes.",
                    "A MESSAGE FOR YOU\nYour annual water quality report is now available online or at our office.",
                )
            ),
        ),
    ]
    rng.shuffle(blocks)
    account = f"{pools.digits(rng, 5)}-{pools.digits(rng, 3)}"
    stub = page(
        f"{'Please return this portion with your payment'}\nAccount {account}   Due date {due:%m/%d/%Y}   Amount due {pools.money(current, 'us')}   Amount enclosed $__________",
        f"Make checks payable to City of {place.city} Utilities",
    )
    head = page(
        f"City of {place.city} Utilities\n{rng.choice(('Water and Sewer Service', 'Utility Billing', 'Water, Wastewater and Stormwater'))}   {pools.phone(rng, 'us')}",
        f"{pools.person(rng, 'us').upper()}\nService address {place}",
        pools.columns(
            [
                ["Account number", "Bill date", "Due date"],
                [account, f"{issued:%m/%d/%Y}", f"{due:%m/%d/%Y}"],
            ]
        ),
    )
    late = maybe(
        rng, 0.6, "A 10% late charge is added after the due date. Unpaid accounts may be shut off."
    )
    top = rng.random() < 0.5
    text = page(head, stub if top else "", summary, *blocks, late, "" if top else stub)
    return Doc(
        text, pools.filename(rng, _EN, rng.choice(("water bill", "utility bill", "city utilities")))
    )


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


def _credit_union(rng: random.Random) -> Doc:
    start = pools.date(rng).replace(day=1)
    end = (start + dt.timedelta(days=31)).replace(day=1) - dt.timedelta(days=1)

    def share(name: str, number: str, moves: int) -> tuple[str, int, int]:
        opening = balance = rng.randint(5000, 900000)
        rows = [["Date", "Transaction Description", "Withdrawal", "Deposit", "Balance"]]
        rows.append([f"{start:%m/%d}", "Beginning Balance", "", "", pools.money(balance, "us")])
        put = taken = 0
        for day in sorted(rng.randint(1, 27) for _ in range(moves)):
            when = f"{start.replace(day=day):%m/%d}"
            if rng.random() < 0.55:
                cents = min(rng.randint(300, 30000), balance // 2)
                balance, taken = balance - cents, taken + cents
                what = rng.choice(("Debit Card", "ACH Withdrawal", "Check", "ATM Withdrawal"))
                rows.append(
                    [
                        when,
                        f"{what} {pools.brand(rng, 'us').upper()}",
                        pools.money(cents, "us", symbol=False),
                        "",
                        pools.money(balance, "us", symbol=False),
                    ]
                )
            else:
                cents = rng.randint(2000, 250000)
                balance, put = balance + cents, put + cents
                rows.append(
                    [
                        when,
                        rng.choice(
                            ("ACH Deposit Payroll", "Mobile Deposit", "Deposit by Transfer")
                        ),
                        "",
                        pools.money(cents, "us", symbol=False),
                        pools.money(balance, "us", symbol=False),
                    ]
                )
        dividend = max(1, opening // 5000)
        balance, put = balance + dividend, put + dividend
        rows.append(
            [
                f"{end:%m/%d}",
                "Dividend Paid",
                "",
                pools.money(dividend, "us", symbol=False),
                pools.money(balance, "us", symbol=False),
            ]
        )
        rows.append([f"{end:%m/%d}", "Ending Balance", "", "", pools.money(balance, "us")])
        block = page(
            f"{name}   ID {number}",
            f"Total Deposits {pools.money(put, 'us')}   Total Withdrawals {pools.money(taken, 'us')}\n"
            + f"Annual Percentage Yield Earned 0.{rng.randint(5, 60):02d}% from {start:%m/%d/%Y} through {end:%m/%d/%Y}",
            pools.columns(rows, align="llrrr"),
        )
        return block, balance, dividend

    savings, saved, first = share("MEMBERSHIP SAVINGS", "0000", rng.randint(0, 3))
    checking, ready, second = share(
        rng.choice(("SHARE DRAFT CHECKING", "FREE CHECKING")), "0010", rng.randint(4, 14)
    )
    before = rng.randint(0, 11)
    text = page(
        f"{pools.brand(rng, 'us')} {rng.choice(('Community Credit Union', 'Federal Credit Union', 'Credit Union'))}\n{pools.address(rng, 'us')}\n{maybe(rng, 0.5, 'RETURN SERVICE REQUESTED')}".strip(),
        pools.side_by_side(
            "\n".join((pools.person(rng, "us").upper(), *pools.address(rng, "us").lines)),
            f"Account Statement\nMember Number   ******{pools.digits(rng, 3)}\nStatement For   {start:%m/%d/%Y} to {end:%m/%d/%Y}\nPage 1 of {rng.randint(1, 3)}",
        ),
        f"Your Account Balances as of {end:%m/%d/%Y}\n"
        + pools.columns(
            [
                ["Membership Savings", "0000", pools.money(saved, "us")],
                ["Checking", "0010", pools.money(ready, "us")],
                ["Account Balance Total", "", pools.money(saved + ready, "us")],
                ["Total Dividends Year to Date", "", pools.money(first + second + before, "us")],
            ],
            align="llr",
        ),
        savings,
        checking,
        maybe(rng, 0.5, "Total Overdraft Fees   This Period $0.00   Year to Date $0.00"),
        maybe(
            rng,
            0.5,
            "In case of errors or questions about your electronic transfers, write to us within 60 days of the first statement on which the error appeared.",
        ),
        maybe(rng, 0.6, "Your savings are federally insured to at least $250,000 by the NCUA."),
    )
    return Doc(
        text,
        pools.filename(rng, _EN, rng.choice(("statement", f"statement {end:%Y-%m}", "eStatement"))),
    )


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


def _employment_statement(rng: random.Random) -> Doc:
    start, place = pools.date(rng), pools.address(rng, "uk")
    employer, name = pools.company(rng, "uk"), pools.person(rng, "uk")
    title = rng.choice(("Warehouse Operative", "Dental Nurse", "Accounts Assistant", "Chef", "Teaching Assistant"))  # fmt: skip
    workplace = str(place).split(", ", 1)[1] if str(place).startswith("Flat ") else str(place)
    hours, weeks = rng.choice((16, 24, 30, 37, 40)), rng.randint(1, 3)
    pay = rng.choice(
        (
            f"£{rng.randint(12, 21)}.{rng.randrange(0, 100, 5):02d} per hour, paid weekly in arrears by bank transfer",
            f"{pools.money(rng.randint(22, 48) * 100000, 'uk')} per year, paid monthly on the last working day",
        )
    )
    opening = [
        ("Names", f"This statement is between {employer} (the employer) and {name} (the employee)."),
        ("Start date", f"Your employment began on {pools.date_text(start, 'uk', 'long')}. No employment with a previous employer counts towards your period of continuous employment."),
        ("Job title", f"You are employed as {'an' if title[0] == 'A' else 'a'} {title}. {maybe(rng, 0.5, 'Your duties may be changed from time to time after discussion with you.')}".strip()),
        ("Pay", f"Your pay is {pay}."),
        ("Place of work", f"You will normally work at {workplace}."),
        ("Working hours", f"Your normal hours are {hours} hours a week, {rng.choice(('Monday to Friday', 'over five days out of seven, as shown on the rota'))}. {maybe(rng, 0.5, 'You may be asked to work overtime, which is voluntary.')}".strip()),
        ("Holiday", f"You are entitled to {rng.choice(('5.6 weeks', '28 days', '25 days plus bank holidays'))} of paid holiday each year. The holiday year runs from {rng.choice(('1 January to 31 December', '1 April to 31 March'))}."),
    ]  # fmt: skip
    closing = [
        ("Sickness absence", "If you cannot attend work you must tell your manager by phone before your shift starts. Statutory Sick Pay is paid if you qualify."),
        ("Other paid leave", "You may be entitled to maternity, paternity, adoption, shared parental and parental bereavement leave. Details are in the staff handbook."),
        ("Training", "You must complete health and safety training in your first week. The employer pays for it."),
        ("Probation", f"The first {rng.choice(('three', 'six'))} months are a probationary period, during which either side may end the employment with one week's notice."),
        ("Notice", f"You must give {weeks} week{'s' if weeks > 1 else ''} of notice. The employer will give you at least the statutory minimum."),
        ("Pension", "You will be enrolled in the workplace pension scheme if you are eligible."),
        ("Collective agreements", "No collective agreement directly affects your terms and conditions."),
        ("Grievances", f"If you have a complaint about your work, write to {pools.person(rng, 'uk')}."),
        ("Disciplinary rules", "The disciplinary rules and procedure are in the staff handbook. They do not form part of your contract."),
    ]  # fmt: skip
    drop = set(rng.sample(range(len(closing)), rng.randint(0, 4)))
    terms = opening + [term for index, term in enumerate(closing) if index not in drop]
    text = page(
        rng.choice(
            (
                "Written statement of employment particulars",
                "STATEMENT OF MAIN TERMS OF EMPLOYMENT",
                "Terms and conditions of employment",
            )
        ),
        "This document sets out the main terms of your employment, as required by section 1 of the Employment Rights Act 1996.",
        *(f"{n}. {heading}\n{body}" for n, (heading, body) in enumerate(terms, 1)),
        "Please sign and return a copy of this statement to show that you accept these terms.",
        f"Employee's signature ____________________   Date ____________\nManager's signature ____________________   Date ____________\n{maybe(rng, 0.5, pools.person(rng, 'uk') + ', for and on behalf of ' + employer)}".strip(),
    )
    return Doc(
        text,
        pools.filename(
            rng,
            _EN,
            rng.choice(("employment terms", "written statement", f"{title} terms")),
            rng.choice(("docx", "docx", "pdf")),
        ),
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


def _voter_registration(rng: random.Random) -> Doc:
    place, name = pools.address(rng, "us"), pools.person(rng, "us").upper()
    year = rng.choice((2020, 2022, 2024, 2026))
    spanish = rng.random() < 0.5

    def label(english: str, other: str) -> str:
        return f"{english} ({other})" if spanish else english

    home = "\n".join(line.upper() for line in place.lines)
    lines = [
        f"{label('VOTER REGISTRATION CERTIFICATE', 'Certificado de Registro Electoral')}",
        f"{pools.brand(rng, 'us').upper()} {label('COUNTY', 'Condado')}",
        maybe(rng, 0.6, f"{pools.person(rng, 'us')}, Voter Registrar   {pools.phone(rng, 'us')}"),
        # Real numbers of this kind do not begin with a zero, so this one is nobody's.
        f"VUID 0{pools.digits(rng, 9)}   {label('Prec. No.', 'Núm. Pcto.')} {rng.randint(1, 999):03d}",
        f"{label('Valid from', 'Válido desde')} 01/01/{year}   {label('thru', 'hasta')} 12/31/{year + 1}",
        f"{label('Year of Birth', 'Año de Nacimiento')} {rng.randint(1940, 2003)}   {label('Gender', 'Sexo')} {rng.choice('MF')}",
        f"{label('Name and Permanent Residence Address', 'Nombre y dirección residencial permanente')}\n{name}\n{home}",
        maybe(rng, 0.4, f"{label('Party Affiliation', 'Afiliación del Partido')} ____________"),
        maybe(
            rng,
            0.6,
            f"CONG {rng.randint(1, 38)}   ST SEN {rng.randint(1, 31)}   ST REP {rng.randint(1, 150)}   COMM {rng.randint(1, 4)}   JP {rng.randint(1, 8)}   CITY {place.city.upper()[:4]}",
        ),
        "VOTER MUST PERSONALLY SIGN NAME IMMEDIATELY UPON RECEIPT, IF ABLE"
        + (" (El votante debe firmar esta tarjeta al recibirla, si puede)" if spanish else ""),
        "X ______________________",
        maybe(rng, 0.4, "RETURN SERVICE REQUESTED"),
    ]
    text = noise.ocr_noise("\n".join(line for line in lines if line), rng, rng.uniform(0.01, 0.07))
    return Doc(
        text,
        pools.filename(rng, _EN, rng.choice(("voter registration", "voter card", "voter cert"))),
    )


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


def _smoke_alarm(rng: random.Random) -> Doc:
    volts = rng.choice(("one 9V battery", "two AA batteries", "a sealed 10-year battery"))
    sealed = volts.startswith("a sealed")
    button = rng.choice(("Check/Silence", "Hush"))
    lights = [
        ["What you see or hear", "What it means"],
        ["Green light flashes once a minute", "Normal operation"],
        ["Red light flashes, horn sounds 3 beeps, pause, 3 beeps", "Smoke has been detected"],
        ["One chirp a minute", "Battery is low" if not sealed else "Replace the alarm"],
        ["Three chirps a minute", "The unit is faulty and must be replaced"],
    ]
    install = [
        "Hold the mounting bracket against the ceiling and mark the two holes.",
        'Drill with a 3/16" bit and push in the plastic anchors.',
        "Fasten the bracket with the screws provided.",
        "Slide the battery drawer open and match the terminals."
        if not sealed
        else "Turn the switch on the back to ON. The battery cannot be removed.",
        "Twist the alarm clockwise onto the bracket until it clicks.",
        f"Press and hold the {button} button until the horn sounds.",
    ]
    parts = [
        "Basic safety information\nDangers, warnings and cautions tell you about important operating instructions. Pay close attention to them.\nThis alarm cannot wake every person. Practice your escape plan at least twice a year.",
        "Where to install\nPut one alarm on every level of the home, inside each bedroom and outside each sleeping area. Keep it at least 10 feet from cooking appliances and away from bathrooms, drafts and dead air corners.",
        "Understanding the lights and horn\n" + pools.columns(lights),
        f"If the alarm sounds\nLeave the building at once and call the fire department from outside. If it is only cooking smoke, press {button} to quiet the horn for up to 10 minutes. Never {'switch the unit off' if sealed else 'remove the battery'} to stop an unwanted alarm.",
        "Regular maintenance\nVacuum the cover once a month with the soft brush. Do not paint the unit or spray cleaners on it. Check it weekly.",
        "Troubleshooting\n"
        + pools.columns(
            [
                ["Problem", "What to do"],
                ["Horn sounds with no smoke", "Move the alarm away from steam or drafts"],
                [
                    "No sound when the button is held",
                    "Replace the unit" if sealed else "Reseat the battery, then replace the unit",
                ],
            ]
        ),
        f"Limited warranty\nThe manufacturer warrants this product to the original buyer against defects in material and workmanship for {rng.choice((5, 7, 10))} years from the date of purchase.",
    ]
    title = f"{pools.brand(rng, 'us').upper()}\n{rng.choice(('Battery Operated Smoke Alarm', 'Photoelectric Smoke Alarm', 'Smoke and Fire Alarm'))}\nModel {''.join(rng.choices('ABCMST', k=2))}{rng.randint(10, 990)}\n{rng.choice(('User manual', 'OWNER' + chr(39) + 'S MANUAL', 'Installation and use'))}"
    text = page(
        title,
        maybe(
            rng,
            0.6,
            "IMPORTANT! Read these instructions carefully and save them. If you installed this alarm for others, leave this manual with them.",
        ),
        f"This unit is powered by {volts} and is designed for homes, not for boats or vehicles.",
        *rng.sample(parts[:2], rng.randint(1, 2)),
        "How to install\n" + "\n".join(f"{n}. {step}" for n, step in enumerate(install, 1)),
        *rng.sample(parts[2:], rng.randint(2, 5)),
    )
    return Doc(
        text,
        pools.filename(
            rng, _EN, rng.choice(("smoke alarm manual", "alarm instructions", "manual"))
        ),
    )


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


_CHAPTERS = (
    (
        "Life at Small Scales",
        ("Describe the properties that living things share", "Order the levels of organization, from atom to biosphere", "Explain why a cell is called the basic unit of life"),
        ("Themes of the Living World", "Levels of Organization"),
        (
            "Biology asks what separates a stone from a seed. Both can sit still for a century, yet only one of them is waiting.",
            "All living things respond to their surroundings, take in energy and keep their inner conditions within narrow limits. A plant bends toward a window; a bacterium swims away from a poison.",
            "Atoms form molecules, and large molecules gather into the structures of a cell. In animals, similar cells work together as a tissue, and tissues are combined into organs.",
            "A population is all the individuals of one species living in one area. Populations that share a place make up a community, as Figure {n} shows for a pine forest.",
            "No level can be understood alone. Knowing every molecule in a wolf would not tell us how a pack hunts.",
        ),
        ("cell: the smallest unit that shows all the properties of life", "homeostasis: the ability to keep steady inner conditions", "tissue: a group of similar cells doing one job"),
    ),
    (
        "Choice in a World of Scarcity",
        ("Define scarcity and opportunity cost", "Explain how trade allows people to specialize", "Read a simple budget line"),
        ("What Economics Is About", "The Cost of a Choice"),
        (
            "There is never enough time. That sentence, more than any chart of prices, is where economics begins.",
            "When a town builds a library, the true cost is not the sum on the invoice but the playground that was not built. Economists call this opportunity cost.",
            "Few of us could make a pencil. We buy one for small change because thousands of strangers each did one thing well.",
            "The line in Figure {n} joins every pair of goods that uses up the whole budget. A point inside it is possible but wasteful; a point outside it is a wish.",
            "Economists separate small questions from large ones. How one household spends its wages is a matter for microeconomics; why wages rise across a country is not.",
        ),
        ("opportunity cost: the value of the best alternative given up", "scarcity: when wants exceed the resources available", "specialization: when workers concentrate on the tasks they do best"),
    ),
    (
        "Rocks That Remember",
        ("Name the three main families of rock", "Explain how layers record the passing of time", "Describe the rock cycle"),
        ("The Three Families", "Reading the Layers"),
        (
            "A cliff is a book whose first page is at the bottom. Each layer was once a surface that something walked, swam or fell upon.",
            "Igneous rock begins as a melt. If it cools slowly, deep underground, its crystals grow large enough to see.",
            "Sediment settles in quiet water, grain by grain, and is pressed into stone by the weight of what follows.",
            "Heat and pressure can change a rock without melting it. The bands in Figure {n} were once flat sheets of clay.",
            "Nothing in the cycle is final. Mountains wear down to sand, and sand is carried back beneath the crust.",
        ),
        ("igneous rock: rock formed when molten material cools", "sediment: loose grains moved by water, wind or ice", "strata: layers of rock laid down over time"),
    ),
)  # fmt: skip


def _textbook_chapter(rng: random.Random) -> Doc:
    title, goals, sections, prose, terms = rng.choice(_CHAPTERS)
    number = rng.randint(1, 24)
    passages = [
        passage.format(n=f"{number}.{rng.randint(2, 9)}")
        for passage in rng.sample(prose, rng.randint(3, 5))
    ]
    cut = rng.randint(1, len(passages) - 1)
    first, second = sections
    text = page(
        f"{rng.choice(('CHAPTER', 'Chapter', 'Unit'))} {number}\n{title}",
        maybe(rng, 0.5, f"Figure {number}.1   (credit: {pools.person(rng, 'us')})"),
        f"In this chapter, you will learn about:\n{number}.1 {first}\n{number}.2 {second}",
        maybe(rng, 0.6, "Introduction\n" + passages[0]),
        f"{number}.1 {first}\nBy the end of this section, you will be able to:\n"
        + "\n".join(f"• {goal}" for goal in rng.sample(goals, rng.randint(2, 3))),
        *passages[1 : cut + 1],
        f"{number}.2 {second}",
        *passages[cut + 1 :],
        maybe(rng, 0.5, "KEY TERMS\n" + "\n".join(rng.sample(terms, rng.randint(2, 3)))),
        maybe(
            rng,
            0.4,
            f"REVIEW QUESTIONS\n1. {goals[0]}.\n2. {goals[1]}.\n3. What does Figure {number}.1 leave out?",
        ),
    )
    return Doc(
        text, pools.filename(rng, _EN, rng.choice((f"chapter {number}", title, f"ch{number:02d}")))
    )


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


def _service_interruption(rng: random.Random) -> Doc:
    region, day = pools.region(rng, _EN), pools.date(rng)
    place, start = pools.address(rng, region), rng.randint(7, 10)
    utility = (
        f"City of {place.city} Utilities"
        if region == "us" and rng.random() < 0.5
        else f"{pools.brand(rng, region)} Water"
    )
    ends = start + rng.randint(3, 6)
    finish = (
        f"{ends}:00"
        if region == "uk"
        else f"{(ends - 1) % 12 + 1}:00 {'p.m.' if ends > 11 else 'a.m.'}"
    )
    begin = f"{start:02d}:00" if region == "uk" else f"{start}:00 a.m."
    advice = [
        "Before the work starts, draw enough water for drinking, cooking and flushing.",
        "Keep all taps closed while the supply is off." if region == "uk" else "Keep all faucets closed while the water is off.",
        "When service returns the water may look cloudy or discolored. This is caused by air and sediment in the pipes and is not a health risk." if region == "us" else "When the supply returns the water may look cloudy or discoloured. Run the cold kitchen tap until it clears.",
        "Do not use hot water or the washing machine until the cold water runs clear.",
        "If you are home, please make sure an adult can give our crew access to the meter.",
    ]  # fmt: skip
    text = page(
        f"{utility}\n{rng.choice(('NOTICE OF TEMPORARY SERVICE INTERRUPTION', 'IMPORTANT: YOUR WATER WILL BE OFF', 'Planned interruption to your water supply'))}",
        f"Dear {rng.choice(('customer', 'resident', 'neighbor' if region == 'us' else 'neighbour'))},",
        f"We need to turn off the water at {place.street} on {pools.date_text(day, region, 'long')} from {begin} to approximately {finish} so that we can {rng.choice(('replace a valve', 'renew the water main', 'install a new meter', 'repair a leak in the street'))}.",
        "\n".join(f"• {line}" for line in rng.sample(advice, rng.randint(3, 5))),
        maybe(rng, 0.5, f"In case of bad weather the work will move to {pools.date_text(day + dt.timedelta(days=rng.randint(1, 5)), region, 'long')}."),
        maybe(rng, 0.4, "There is no charge to you for this work, and your next bill will not change because of it."),
        maybe(rng, 0.5, f"The {'sidewalk' if region == 'us' else 'pavement'} and any lawn we disturb will be restored within {rng.randint(2, 6)} weeks."),
        f"Questions? Customer service {pools.phone(rng, region)}, 24 hours a day.\n{maybe(rng, 0.5, f'Work order {pools.digits(rng, 7)}   Account {pools.digits(rng, 9)}')}".strip(),
    )  # fmt: skip
    return Doc(
        text,
        pools.filename(rng, _EN, rng.choice(("water notice", "service notice", "door hanger"))),
    )


_EXPORTS = (
    ("Ceramic floor tiles, 60 x 60 cm, carton", 1850), ("Cotton bath towels, pack of 12", 4200), ("LED panel light, 40 W", 1390),
    ("Stainless steel hinge, box of 50", 6100), ("Roasted coffee, 10 kg bag", 11800), ("Centrifugal pump, 2 hp", 38900),
    ("Folding chair, beech", 2750), ("Industrial glove, pair", 310),
)  # fmt: skip


def _proforma_invoice(rng: random.Random) -> Doc:
    region, day = pools.region(rng, _EN), pools.date(rng)
    origin, target = pools.address(rng, region), pools.address(rng, "br")
    rows, total = [["Item", "Description", "Qty", "Unit price", "Amount"]], 0
    for n, (name, price) in enumerate(rng.sample(_EXPORTS, rng.randint(1, 5)), 1):
        count = rng.randint(1, 40) * 5
        total += count * price
        rows.append(
            [
                str(n),
                name,
                str(count),
                pools.money(price, region),
                pools.money(count * price, region),
            ]
        )
    freight = rng.randint(200, 2800) * 100
    cost = [["Subtotal", pools.money(total, region)], ["Freight and insurance (estimated)", pools.money(freight, region)], ["Total", pools.money(total + freight, region)]]  # fmt: skip
    weight, port = rng.randint(80, 4000), rng.choice(("Santos", "Rio Grande", "Suape"))
    terms = [
        f"Terms of delivery: {rng.choice((f'CIF {port}', f'CFR {port}', f'CIP {target.city}', f'DAP {target.city}'))}, Incoterms 2020",
        f"Terms of payment: {rng.choice(('irrevocable letter of credit at sight', '30% with order, balance before shipment', 'cash against documents'))}",
        f"Estimated shipping date: {rng.randint(3, 8)} weeks after order confirmation",
        f"Country of origin: {'United States' if region == 'us' else 'United Kingdom'}   HS code {pools.digits(rng, 4)}.{pools.digits(rng, 2)}",
        f"Gross weight {weight} kg   Net weight {weight * 9 // 10} kg   {rng.randint(1, 12)} pallets",
    ]
    text = page(
        f"{pools.company(rng, region)}\n{origin}\n{pools.phone(rng, region)}",
        f"{rng.choice(('PRO FORMA INVOICE', 'PROFORMA INVOICE'))}\nNo. {pools.reference(rng, day.year)}   Date {pools.date_text(day, region, 'long')}",
        pools.side_by_side(
            f"Buyer\n{pools.company(rng, 'br')}\n{target.street}\n{target.city}, Brazil",
            f"Your reference\nInquiry of {pools.date_text(day - dt.timedelta(days=rng.randint(2, 20)), region)}\nPort of discharge\n{port}",
        ),
        pools.columns(rows, align="llrrr"),
        pools.columns(cost, align="lr"),
        "\n".join(rng.sample(terms, rng.randint(3, 5))),
        f"This {rng.choice(('offer', 'quotation'))} is valid until {pools.date_text(day + dt.timedelta(days=rng.choice((30, 45, 60, 90))), region, 'long')}.",
        maybe(rng, 0.5, "Issued to let the buyer apply for an import licence and arrange finance. No goods have been shipped and nothing is due."),
        f"{pools.person(rng, region)}\nExport {'Sales' if rng.random() < 0.5 else 'Manager'}",
    )  # fmt: skip
    return Doc(
        text,
        pools.filename(rng, _EN, rng.choice(("proforma invoice", "PI"))),
    )


def _job_posting(rng: random.Random) -> Doc:
    region, opens = pools.region(rng, _EN), pools.date(rng)
    place = pools.address(rng, region)
    employer = (
        f"City of {place.city}" if region == "us" else f"{place.city} City Council"
    )  # fmt: skip
    title, team = rng.choice(
        (
            ("Accounting Assistant", "Finance"),
            ("Library Technician", "Library Services"),
            ("Parks Maintenance Worker", "Parks and Recreation"),
            ("Contracts Officer", "Procurement"),
        )
    )
    low = rng.randint(24, 60) * 100000
    pay = f"{pools.money(low, region)} to {pools.money(low * 122 // 100, region)} per year"
    duties = [
        "Prepares and checks records, reports and correspondence.",
        "Answers questions from the public in person, by phone and by email.",
        "Maintains files and enters data in the department's systems.",
        "Processes invoices, purchase orders and agreements for approval.",
        "Assists with the preparation of the annual budget.",
        "Performs related duties as assigned.",
    ]
    needs = [
        f"{rng.randint(1, 5)} years of experience in similar work.",
        "High school diploma or equivalent." if region == "us" else "Good GCSEs, including English and maths.",
        "A valid driver's license." if region == "us" else "A full driving licence.",
        "Knowledge of office software and modern record keeping.",
        "Ability to work with care, meet deadlines and deal tactfully with others.",
    ]  # fmt: skip
    offer = (
        "Medical, dental and vision insurance, retirement plan, 12 paid holidays and sick leave."
        if region == "us"
        else "Local government pension, 26 days of annual leave plus bank holidays, flexible working."
    )
    text = page(
        f"{employer}\n{rng.choice(('EMPLOYMENT OPPORTUNITY', 'JOB ANNOUNCEMENT', 'We are hiring'))}\n{maybe(rng, 0.6, 'An Equal Opportunity Employer')}".strip(),
        f"{employer} invites applications for the position of\n{title.upper()}",
        pools.columns(
            [
                ["Salary", pay],
                ["Department", team],
                ["Contract type", rng.choice(("Full time, permanent", "Part time", "Fixed term, 12 months"))],
                ["Open date", pools.date_text(opens, region, "long")],
                [rng.choice(("Deadline to apply", "Closing date")), pools.date_text(opens + dt.timedelta(days=rng.randint(12, 40)), region, "long")],
            ]
        ),
        f"SUMMARY\nUnder general supervision, the {title} supports the work of the {team} department.",
        "PRINCIPAL DUTIES\n" + "\n".join(f"• {duty}" for duty in rng.sample(duties, rng.randint(3, 6))),
        "MINIMUM QUALIFICATIONS\n" + "\n".join(f"• {need}" for need in rng.sample(needs, rng.randint(3, 5))),
        maybe(rng, 0.7, f"BENEFITS\n{offer}"),
        f"HOW TO APPLY\nSend an application form and a CV or resume to Human Resources, {place}.\n{maybe(rng, 0.6, 'Those best qualified will be invited to an interview. An offer is subject to a background check.')}".strip(),
    )  # fmt: skip
    return Doc(
        text,
        pools.filename(
            rng, _EN, rng.choice(("job posting", f"vacancy {title}", "job description"))
        ),
    )


TEMPLATES = [
    Template(id="en/receipts/paid-invoice", lang="en", category="receipts", imitates="invoice stamped paid, zero balance", hard=True, held_out=True, render=_paid_invoice),
    Template(id="en/receipts/donation", lang="en", category="receipts", imitates="charity's donation receipt letter", hard=False, held_out=True, render=_donation),
    Template(id="en/receipts/hotel-folio", lang="en", category="receipts", imitates="hotel folio settled at checkout, zero balance", hard=True, held_out=True, render=_hotel_folio),
    Template(id="en/bills/credit-card", lang="en", category="bills", imitates="credit card statement asking for a payment", hard=True, held_out=True, render=_credit_card),
    Template(id="en/bills/property-tax", lang="en", category="bills", imitates="UK council tax bill or US property tax bill", hard=False, held_out=True, render=_property_tax),
    Template(id="en/bills/water-bill", lang="en", category="bills", imitates="US city water and sewer bill with a payment stub", hard=False, held_out=True, render=_water_bill),
    Template(id="en/statements/pension", lang="en", category="statements", imitates="annual pension or 401(k) statement", hard=False, held_out=True, render=_pension),
    Template(id="en/statements/card-csv", lang="en", category="statements", imitates="card transactions exported as CSV, no payment asked", hard=True, held_out=True, render=_card_csv),
    Template(id="en/statements/credit-union", lang="en", category="statements", imitates="US credit union member statement, savings and checking", hard=False, held_out=True, render=_credit_union),
    Template(id="en/contracts/nda", lang="en", category="contracts", imitates="non-disclosure agreement", hard=False, held_out=True, render=_nda),
    Template(id="en/contracts/terms-of-service", lang="en", category="contracts", imitates="accepted terms of service saved from the web", hard=True, held_out=True, render=_terms),
    Template(id="en/contracts/employment-statement", lang="en", category="contracts", imitates="UK written statement of employment particulars", hard=True, held_out=True, render=_employment_statement),
    Template(id="en/identity/drivers-licence", lang="en", category="identity", imitates="driver's licence, scanned", hard=True, held_out=True, render=_drivers_licence),
    Template(id="en/identity/marriage-certificate", lang="en", category="identity", imitates="marriage certificate", hard=False, held_out=True, render=_marriage_certificate),
    Template(id="en/identity/voter-registration", lang="en", category="identity", imitates="US voter registration certificate, scanned, sometimes bilingual", hard=True, held_out=True, render=_voter_registration),
    Template(id="en/manuals/assembly", lang="en", category="manuals", imitates="flat-pack furniture assembly leaflet", hard=False, held_out=True, render=_assembly),
    Template(id="en/manuals/quick-start", lang="en", category="manuals", imitates="one-page quick start card for a gadget", hard=True, held_out=True, render=_quick_start),
    Template(id="en/manuals/smoke-alarm", lang="en", category="manuals", imitates="battery smoke alarm user manual", hard=False, held_out=True, render=_smoke_alarm),
    Template(id="en/reading/whitepaper", lang="en", category="reading", imitates="vendor whitepaper", hard=False, held_out=True, render=_whitepaper),
    Template(id="en/reading/magazine", lang="en", category="reading", imitates="magazine feature about old paperwork", hard=True, held_out=True, render=_magazine),
    Template(id="en/reading/textbook-chapter", lang="en", category="reading", imitates="first pages of an open textbook chapter", hard=False, held_out=True, render=_textbook_chapter),
    Template(id="en/triage/boarding-pass", lang="en", category=TRIAGE, imitates="boarding pass", hard=False, held_out=True, render=_boarding_pass),
    Template(id="en/triage/cover-letter", lang="en", category=TRIAGE, imitates="job application letter", hard=True, held_out=True, render=_cover_letter),
    Template(id="en/triage/shipping-label", lang="en", category=TRIAGE, imitates="parcel shipping label", hard=False, held_out=True, render=_shipping_label),
    Template(id="en/triage/event-ticket", lang="en", category=TRIAGE, imitates="event ticket", hard=True, held_out=True, render=_event_ticket),
    Template(id="en/triage/notes", lang="en", category=TRIAGE, imitates="personal to-do notes", hard=True, held_out=True, render=_notes),
    Template(id="en/triage/itinerary", lang="en", category=TRIAGE, imitates="holiday itinerary", hard=False, held_out=True, render=_itinerary),
    Template(id="en/triage/service-interruption", lang="en", category=TRIAGE, imitates="water utility's notice of a planned interruption", hard=True, held_out=True, render=_service_interruption),
    Template(id="en/triage/proforma-invoice", lang="en", category=TRIAGE, imitates="export pro forma invoice, a quotation in the shape of an invoice", hard=True, held_out=True, render=_proforma_invoice),
    Template(id="en/triage/job-posting", lang="en", category=TRIAGE, imitates="public sector job announcement", hard=True, held_out=True, render=_job_posting),
]  # fmt: skip
