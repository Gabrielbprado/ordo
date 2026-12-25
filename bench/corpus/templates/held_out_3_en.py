"""English documents held out, third set: for scoring, never for tuning.

If you write a classifier, its keywords or its thresholds, do not read this module.  It was
written after the first two held-out sets had been used to score one, so that the next score
has documents nobody has been marked on.  `python -m bench.score --held-out held_out_3`
scores this set alone.  See "The criterion" in bench/README.md.
"""

from __future__ import annotations

import datetime as dt
import random
import re

from bench.corpus import noise, pools
from bench.corpus.api import TRIAGE, Doc, Lang, Template
from bench.corpus.pools import Region, maybe, page

_EN: Lang = "en"
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

#: The states of the cities in `pools`, spelled out as letterheads and courts write them.
_STATES = {
    "AZ": "Arizona", "CA": "California", "CO": "Colorado", "FL": "Florida", "GA": "Georgia",
    "IA": "Iowa", "ID": "Idaho", "IL": "Illinois", "MA": "Massachusetts", "MN": "Minnesota",
    "MO": "Missouri", "NC": "North Carolina", "NE": "Nebraska", "NY": "New York", "OH": "Ohio",
    "OR": "Oregon", "PA": "Pennsylvania", "SC": "South Carolina", "TN": "Tennessee",
    "TX": "Texas", "UT": "Utah", "VA": "Virginia", "WA": "Washington", "WI": "Wisconsin",
}  # fmt: skip


def _usd(cents: int) -> str:
    return pools.money(cents, "us")


def _gbp(cents: int) -> str:
    return pools.money(cents, "uk")


def _bare(cents: int) -> str:
    return pools.money(cents, "us", symbol=False)


def _day(day: dt.date, region: Region = "us") -> str:
    return pools.date_text(day, region)


def _long(day: dt.date, region: Region = "us") -> str:
    return pools.date_text(day, region, "long")


def _days(count: int) -> dt.timedelta:
    return dt.timedelta(days=count)


def _month_end(day: dt.date) -> dt.date:
    return (day.replace(day=1) + _days(32)).replace(day=1) - _days(1)


def _clock(rng: random.Random, first: int = 7, last: int = 21) -> str:
    return f"{rng.randint(first, last):02d}:{rng.randrange(60):02d}"


def _ordinal(number: int) -> str:
    ending = "th" if number in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{ending}"


def _next(day: dt.date, weekday: int) -> dt.date:
    """`day`, or the first `weekday` after it; Monday is 0."""
    return day + _days((weekday - day.weekday()) % 7)


def _address_outside(rng: random.Random, region: Region, shunned: tuple[str, ...]) -> pools.Address:
    """An address in none of the `shunned` cities or states."""
    place = pools.address(rng, region)
    while place.city in shunned or place.state in shunned:
        place = pools.address(rng, region)
    return place


def _has_card_number(text: str) -> bool:
    """Whether 13 to 19 digits in `text`, in groups or not, pass the checksum of a card."""
    for found in re.findall(r"\d(?:[ -]?\d){12,18}", text):
        numbers = [int(char) for char in reversed(found) if char.isdigit()]
        doubled = [sum(divmod(number * 2, 10)) for number in numbers[1::2]]
        if (sum(numbers[::2]) + sum(doubled)) % 10 == 0:
            return True
    return False


def _plate(rng: random.Random) -> str:
    letters = "ABCDEFGHJKLMNOPRSTUVWXY"
    return f"{''.join(rng.choices(letters, k=2))}{rng.randint(10, 73)} {''.join(rng.choices(letters, k=3))}"


# --- receipts ------------------------------------------------------------------------------


def _subscription_receipt(rng: random.Random) -> Doc:
    region = pools.region(rng, _EN)
    day = pools.date(rng)
    app, plan, cents = rng.choice(
        (
            ("Notes", "Premium, 1 month", 499),
            ("Photo Editor", "Pro, 1 year", 3999),
            ("Meditation", "Unlimited, 1 year", 4999),
            ("Language Lessons", "Plus, 3 months", 2399),
            ("Cloud Backup", "200 GB, 1 month", 299),
            ("Running Coach", "Gold, 1 month", 999),
        )
    )
    name = f"{pools.brand(rng, region)} {app}"
    renew = day + _days(365 if "year" in plan else 91 if "3" in plan else 30)
    tax = cents * rng.choice((0, 6, 8)) // 100 if region == "us" else 0
    person = pools.person(rng, region)

    def cash(value: int) -> str:
        return pools.money(value, region)

    text = page(
        f"{pools.brand(rng, region)} App Market\n{rng.choice(('Receipt', 'Your receipt', 'Thanks for your purchase'))}",
        maybe(rng, 0.6, f"Hi {person.split()[0]}, your payment went through. Here are the details for your records."),
        pools.columns(
            [
                ["Order ID", f"{''.join(rng.choices('ABCDEFGHJKLMNPQRSTUVWXYZ', k=3))}{pools.digits(rng, 7)}"],
                ["Date", _long(day, region)],
                ["Account", person],
                ["Paid with", rng.choice((f"Card ending in {pools.digits(rng, 4)}", "Store credit", "Gift balance"))],
            ]
        ),
        pools.columns(
            [
                [f"{name} ({plan})", cash(cents)],
                *([["Sales tax", cash(tax)]] if tax else []),
                ["Total charged", cash(cents + tax)],
            ],
            align="lr",
        ),
        rng.choice(
            (
                f"Auto-renewing subscription. The next charge will be on {_long(renew, region)} unless you turn off renewal at least 24 hours before.",
                f"Your subscription stays active until {_long(renew, region)} and then renews by itself. You can stop it at any time in Settings.",
            )
        ),
        maybe(rng, 0.5, "Didn't buy this? Report a problem within 60 days of the purchase date."),
        maybe(rng, 0.4, "VAT is included in the price where it applies." if region == "uk" else "Prices are in US dollars."),
        maybe(rng, 0.4, "You are getting this email because you made a purchase with your account. Please do not reply."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("app receipt", "subscription receipt", f"{app} receipt")), rng.choice(("pdf", "pdf", "html"))))  # fmt: skip


_CORRIDORS = (
    ("Mexico", "MXN", 17.2, ("Itzel Barragán", "Ramiro Zavaleta", "Xóchitl Arriaga")),
    ("Philippines", "PHP", 56.4, ("Marites Dimaculangan", "Rodel Pangilinan", "Lourdes Macaraeg")),
    ("India", "INR", 83.1, ("Sunita Joshi", "Harish Vaidyanathan", "Meenal Kulkarni")),
    ("Guatemala", "GTQ", 7.8, ("Wendy Ajanel", "Selvin Tzoc", "Marleny Xicará")),
    ("Ghana", "GHS", 12.6, ("Akosua Frimpong", "Kwabena Asiedu", "Efua Quansah")),
)


def _remittance_receipt(rng: random.Random) -> Doc:
    day = pools.date(rng)
    country, code, base, people = rng.choice(_CORRIDORS)
    rate = round(base * rng.uniform(0.95, 1.05), 4)
    amount = rng.randrange(5_000, 90_000, 500)
    fee = rng.choice((0, 199, 399, 499, 899))
    sender, home = pools.person(rng, "us"), pools.address(rng, "us")
    way = rng.choice(("Bank deposit", "Cash pickup", "Mobile wallet"))
    text = page(
        f"{pools.brand(rng, 'us')} Money Transfer\n{rng.choice(('TRANSFER RECEIPT', 'Receipt', 'Transfer confirmation'))}",
        f"Date: {_day(day)}   Time: {_clock(rng)}\nConfirmation code: {pools.digits(rng, 4)}-{pools.digits(rng, 3)}-{pools.digits(rng, 3)}",
        pools.side_by_side(f"SENDER\n{sender}\n{home.street}\n{home.city}, {home.state} {home.postcode}", f"RECIPIENT\n{rng.choice(people)}\n{country}\n{way}"),
        pools.columns(
            [
                ["Transfer amount", f"{_usd(amount)} USD"],
                ["Transfer fee", f"+{_usd(fee)} USD"],
                ["Total paid", f"{_usd(amount + fee)} USD"],
                ["Exchange rate", f"1 USD = {rate:.4f} {code}"],
                ["Total to recipient", f"{round(amount * rate) / 100:,.2f} {code}"],
            ],
            align="lr",
        ),
        f"Money will be ready by {_long(day + _days(rng.randint(0, 3)))}",
        maybe(rng, 0.6, f"The recipient's bank may take its own fee, so the amount received in {country} can be a little lower."),
        maybe(rng, 0.7, "Changed your mind? You can cancel for a full refund within 30 minutes of paying, as long as the money has not been picked up."),
        maybe(rng, 0.5, f"Something went wrong? Call {pools.phone(rng, 'us')} within 180 days and we will look into it."),
        maybe(rng, 0.4, f"Funded by {rng.choice(('debit card', 'checking account', 'cash at the counter'))}. Agent {pools.digits(rng, 5)}."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("transfer receipt", "money transfer", f"receipt {country}"))))  # fmt: skip


#: Prefixes that begin no Employer Identification Number.
_NO_EIN = ("07", "08", "09", "17", "89", "97")


def _childcare_receipt(rng: random.Random) -> Doc:
    year = pools.date(rng).year
    issued = dt.date(year + 1, 1, rng.randint(5, 30))
    parent, home = pools.person(rng, "us"), pools.address(rng, "us")
    surname = parent.split()[-1]
    child = f"{pools.person(rng, 'us').split()[0]} {surname}"
    center = f"{pools.brand(rng, 'us')} {rng.choice(('Early Learning Center', 'Child Care', 'Preschool & After Care'))}"
    weekly = rng.randrange(14_000, 39_000, 500)
    quarters = [weekly * rng.randint(9, 13) for _ in range(4)]
    names = ("January - March", "April - June", "July - September", "October - December")
    text = page(
        f"{center}\n{home.street}, {home.city}, {home.state} {home.postcode}\n{pools.phone(rng, 'us')}",
        _long(issued),
        rng.choice(("YEAR-END STATEMENT OF CHILD CARE PAYMENTS", "Child care payments received", f"{year} Child Care Payment Summary")),
        f"To {parent}:",
        f"This letter confirms the payments we received from you in {year} for the care of {child}, date of birth {_day(dt.date(year - rng.randint(1, 5), rng.randint(1, 12), rng.randint(1, 28)))}.",
        pools.columns([*([name, _usd(cents)] for name, cents in zip(names, quarters, strict=True)), [f"Total received in {year}", _usd(sum(quarters))]], align="lr"),
        f"Your account is paid in full through December 31, {year}.",
        rng.choice(("You may need this total when you claim the child and dependent care credit.", "Please give a copy to whoever prepares your taxes.")),
        f"Provider tax ID (EIN): {rng.choice(_NO_EIN)}-{pools.digits(rng, 7)}",
        maybe(rng, 0.5, "Registration and late pick-up fees are not part of this total."),
        f"{rng.choice(('Sincerely', 'Thank you', 'With thanks'))},\n{pools.person(rng, 'us')}\n{rng.choice(('Director', 'Office Manager', 'Owner'))}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("childcare receipt", f"daycare {year}", "daycare payments letter"))))  # fmt: skip


# --- bills ---------------------------------------------------------------------------------


def _parking_penalty(rng: random.Random) -> Doc:
    seen = pools.date(rng)
    served = seen + _days(rng.choice((0, 0, 9, 12)))
    # The act and the amounts are those of England and Wales, outside London.
    place = _address_outside(rng, "uk", ("Edinburgh", "Glasgow", "London"))
    full, reason = rng.choice(
        (
            (7000, "01 - Waiting on a yellow line at a time when it is not allowed"),
            (7000, "12 - Parked in a residents' bay with no permit on show"),
            (5000, "05 - Still parked after the paid time ran out"),
            (5000, "83 - No pay and display ticket in a council car park"),
            (7000, "40 - Using a disabled bay without a valid badge"),
        )
    )
    came = rng.randint(8 * 60, 18 * 60)
    colour, make = rng.choice(("Blue", "Silver", "Black", "White", "Red")), rng.choice(("hatchback", "estate", "van", "saloon"))  # fmt: skip
    text = page(
        f"{place.city} {rng.choice(('City Council', 'Borough Council', 'Council'))}\nParking Services",
        f"PENALTY CHARGE NOTICE\n{rng.choice(('Traffic Management Act 2004', 'Civil parking enforcement'))}",
        pools.columns(
            [
                ["PCN number", f"{''.join(rng.choices('ABCDEFGHJKLM', k=2))}{pools.digits(rng, 8)}"],
                ["Date of notice", _day(served, "uk")],
                ["Vehicle", f"{_plate(rng)} - {colour} {make}"],
                ["Where", place.street],
                ["When", f"{_day(seen, 'uk')}, {came // 60:02d}:{came % 60:02d} to {(came + 6) // 60:02d}:{(came + 6) % 60:02d}"],
                ["Contravention", reason],
                ["Officer", pools.digits(rng, 4)],
            ]
        ),
        f"AMOUNT TO PAY: {_gbp(full)}\nPay by {_day(served + _days(27), 'uk')}. If we get your payment by {_day(served + _days(13), 'uk')} we will accept half, {_gbp(full // 2)}.",
        maybe(rng, 0.7, "If you do nothing, the registered keeper will be sent a Notice to Owner and the charge can go up by 50%."),
        rng.choice(("HOW TO PAY\nOnline, by phone on the automated line, or by post with a cheque. Write the PCN number on the back. Do not send cash.", f"HOW TO PAY\nPhone {pools.phone(rng, 'uk')} at any hour, with your card and the PCN number, or use the council website.")),
        maybe(rng, 0.7, "THINK WE GOT IT WRONG?\nWrite to us before you pay. Tell us why and send copies of any evidence, such as a ticket or a permit. If you do so within 14 days and we turn you down, you can still pay the lower amount."),
    )  # fmt: skip
    if rng.random() < 0.35:
        text = noise.ocr_noise(text, rng, rng.choice((0.01, 0.03)))
    return Doc(text, pools.filename(rng, _EN, rng.choice(("parking ticket", "PCN", "penalty charge notice"))))  # fmt: skip


def _insurance_premium_bill(rng: random.Random) -> Doc:
    issued = pools.date(rng)
    due = issued + _days(rng.randint(18, 28))
    start = due if rng.random() < 0.5 else due - _days(rng.choice((90, 180)))
    person, home = pools.person(rng, "us"), pools.address(rng, "us")
    insurer = f"{pools.brand(rng, 'us')} Mutual Insurance"
    kind, rows = rng.choice(
        (
            ("Auto", [("Liability", 21_400), ("Collision", 18_900), ("Comprehensive", 7_300), ("Uninsured motorist", 4_600)]),
            ("Homeowners", [("Dwelling", 78_500), ("Personal property", 21_200), ("Personal liability", 5_400)]),
            ("Renters", [("Personal property", 11_800), ("Personal liability", 4_100)]),
        )
    )  # fmt: skip
    factor = rng.randint(80, 160)
    items = [(name, cents * factor // 100) for name, cents in rows]
    premium = sum(cents for _, cents in items)
    parts = rng.choice((1, 2, 4, 6))
    fee = 0 if parts == 1 else rng.choice((300, 500))
    owed = premium // parts + fee
    renewal = start == due
    text = page(
        f"{insurer}\n{rng.choice(('PREMIUM NOTICE', 'Insurance Bill', 'RENEWAL BILL' if renewal else 'INSTALLMENT BILL'))}",
        pools.side_by_side(f"{person}\n{home.street}\n{home.city}, {home.state} {home.postcode}", f"Bill date: {_day(issued)}\nPolicy number: {pools.reference(rng)}\nPolicy type: {kind}\nPolicy period: {_day(start)} to {_day(start.replace(year=start.year + 1) if (start.month, start.day) != (2, 29) else start + _days(366))}"),
        pools.columns([["AMOUNT DUE", _usd(owed)], ["DUE DATE", _day(due)]]),
        "Your 12-month premium\n" + pools.columns([*([name, _usd(cents)] for name, cents in items), ["Total premium", _usd(premium)]], align="lr"),
        f"This bill: installment 1 of {parts}, {_usd(premium // parts)} plus a {_usd(fee)} billing fee." if parts > 1 and renewal else f"This bill: one of {parts} installments, {_usd(premium // parts)} plus a {_usd(fee)} billing fee." if parts > 1 else "This bill covers the whole year.",
        maybe(rng, 0.6, f"If we do not have your payment by {_day(due)}, your coverage may end. We will write to you first."),
        maybe(rng, 0.5, "Save the billing fee: choose automatic payments or pay the full balance now." if parts > 1 else "Would you rather spread the cost? Ask about monthly payments."),
        maybe(rng, 0.5, f"Questions about your coverage? Your agent is {pools.person(rng, 'us')}, {pools.phone(rng, 'us')}."),
        f"- - - - - Detach and mail with your check - - - - -\nMake checks payable to {insurer}\nAmount enclosed $ ____________",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice((f"{kind} insurance bill", "premium notice", "insurance renewal"))))  # fmt: skip


def _state_tax_notice(rng: random.Random) -> Doc:
    issued = pools.date(rng)
    # These four states do not tax wages.
    home = _address_outside(rng, "us", ("FL", "TN", "TX", "WA"))
    person = pools.person(rng, "us")
    year = issued.year - rng.randint(1, 2)
    due = issued + _days(30)
    tax = rng.randrange(18_000, 420_000, 100)
    paid = tax * rng.choice((0, 0, 40, 65)) // 100
    missing = tax - paid
    penalty, interest = missing * 5 // 100, missing * rng.randint(2, 9) // 100
    owed = missing + penalty + interest
    letter = f"L{pools.digits(rng, 9)}"
    why = rng.choice(
        (
            "Your return shows more tax than you paid with it.",
            "We changed your return because the wages you listed do not match what your employer sent us.",
            "We did not find one of the estimated payments you claimed.",
        )
    )
    text = page(
        f"State of {_STATES[home.state]}\nDepartment of Revenue\nIncome Tax Division",
        pools.side_by_side(f"{person}\n{home.street}\n{home.city}, {home.state} {home.postcode}", f"Notice date: {_day(issued)}\nLetter ID: {letter}\nAccount: ***-**-{pools.digits(rng, 4)}\nTax year: {year}"),
        rng.choice(("NOTICE OF BALANCE DUE", "Notice of Tax Due", "BILL FOR TAX DUE")),
        f"You owe {_usd(owed)} on your {year} state income tax. Please pay by {_long(due)}.",
        f"Why you are getting this letter\n{why}",
        pools.columns(
            [
                ["Tax", _usd(tax)],
                ["Payments and credits", f"-{_usd(paid)}" if paid else _usd(0)],
                ["Late payment penalty", _usd(penalty)],
                [f"Interest to {_day(due)}", _usd(interest)],
                ["Balance due", _usd(owed)],
            ],
            align="lr",
        ),
        rng.choice(("What to do\nPay online or mail a check with the slip below. Put the letter ID on the check.", "Ways to pay\nBank transfer from our website has no fee. Cards are accepted for a small charge.")),
        maybe(rng, 0.6, "Can't pay it all now? Ask for a monthly plan before the due date. Interest keeps adding up until the balance is zero."),
        maybe(rng, 0.6, f"If you do not agree, send us an appeal in writing by {_long(issued + _days(60))} and include your proof."),
        maybe(rng, 0.4, "We can hold a future refund or file a lien if this debt is left unpaid."),
        f"PAYMENT SLIP\nLetter ID {letter}   Amount due {_usd(owed)}   Amount paid $________",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("state tax notice", "tax letter", f"notice {year}"))))  # fmt: skip


# --- statements ----------------------------------------------------------------------------


def _wallet_statement(rng: random.Random) -> Doc:
    region = pools.region(rng, _EN)
    first = pools.date(rng).replace(day=1)
    last = _month_end(first)
    balance = opening = rng.randint(1_000, 60_000)
    rows, came, went = [["Date", "Details", "Amount", "Balance"]], 0, 0
    for number in sorted(rng.sample(range(1, last.day + 1), rng.randint(6, 13))):
        friend = pools.person(rng, region)
        if balance < 4_000 or rng.random() < 0.35:
            what, cents = rng.choice(
                (
                    (f"From {friend} - {rng.choice(('pizza', 'my half', 'thank you!', 'gas money' if region == 'us' else 'petrol'))}", rng.randint(500, 9_000)),
                    ("Added from bank account", rng.randrange(2_000, 20_000, 1_000)),
                    (f"Refund from {pools.brand(rng, region)}", rng.randint(700, 6_000)),
                )
            )  # fmt: skip
            came += cents
        else:
            cents = -rng.randint(300, min(balance, 9_000))
            what = rng.choice((f"To {friend} - {rng.choice(('tickets', 'dinner', 'happy birthday', 'groceries'))}", f"Purchase at {pools.brand(rng, region)}", "Moved to bank account"))  # fmt: skip
            went -= cents
        balance += cents
        rows.append([_day(first.replace(day=number), region), what, f"{'+' if cents > 0 else '-'}{pools.money(abs(cents), region, symbol=False)}", pools.money(balance, region, symbol=False)])  # fmt: skip
    text = page(
        f"{pools.brand(rng, region)} Wallet\n{rng.choice(('Monthly statement', 'Account activity', 'Statement of activity'))}",
        f"{pools.person(rng, region)}\n{_day(first, region)} to {_day(last, region)}",
        pools.columns(
            [
                ["Starting balance", pools.money(opening, region)],
                ["Money in", pools.money(came, region)],
                ["Money out", f"-{pools.money(went, region)}"],
                ["Ending balance", pools.money(balance, region)],
            ],
            align="lr",
        ),
        pools.columns(rows, align="llrr"),
        maybe(rng, 0.5, "Payments still pending on the last day of the month will show up in your next statement."),
        maybe(rng, 0.4, "See something you don't recognise? Open the payment in the app and choose Get help." if region == "uk" else "See something you don't recognize? Open the payment in the app and choose Get help."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("wallet statement", "account activity", f"statement {first:%B %Y}"))))  # fmt: skip


def _college_savings_statement(rng: random.Random) -> Doc:
    year, quarter = rng.randint(2019, 2025), rng.randint(1, 4)
    first = dt.date(year, quarter * 3 - 2, 1)
    last = _month_end(dt.date(year, quarter * 3, 1))
    owner = pools.person(rng, "us")
    child = f"{pools.person(rng, 'us').split()[0]} {owner.split()[-1]}"
    funds = rng.sample(("Age-Based 2036 Portfolio", "U.S. Stock Index Portfolio", "International Index Portfolio", "Bond Index Portfolio", "Steady Harbor Portfolio"), rng.randint(1, 3))  # fmt: skip
    rows, total = [["Portfolio", "Units", "Unit value", "Market value"]], 0
    for fund in funds:
        units, price = rng.randint(40_000, 900_000), rng.randint(1_050, 3_900)  # thousandths; cents
        value = units * price // 1000
        total += value
        rows.append([fund, f"{units / 1000:,.3f}", _usd(price), _usd(value)])
    rows.append(["Total", "", "", _usd(total)])
    # Never more than a fifth of the total, so that the quarter opens above zero.
    monthly = rng.randrange(5_000, min(40_000, total // 5), 2_500)
    out = rng.choice((0, 0, 0, total // 12))
    change = total * rng.randint(-60, 80) // 1000
    opening = total - 3 * monthly + out - change
    moves = [[_day(dt.date(year, first.month + n, 15)), "Contribution - automatic from bank", _usd(monthly)] for n in range(3)]  # fmt: skip
    if out:
        moves.append(
            [_day(last - _days(8)), "Withdrawal - qualified education expense", f"-{_usd(out)}"]
        )
    text = page(
        f"{pools.brand(rng, 'us')} 529 College Savings Plan\nQuarterly Statement",
        f"{_long(first)} - {_long(last)}",
        pools.columns([["Account owner", owner], ["Beneficiary", child], ["Account number", f"{pools.digits(rng, 7)}-{pools.digits(rng, 2)}"]]),
        "Account summary\n" + pools.columns(
            [
                [f"Value on {_day(first)}", _usd(opening)],
                ["Contributions", _usd(3 * monthly)],
                ["Withdrawals", f"-{_usd(out)}" if out else _usd(0)],
                ["Change in market value", f"{'-' if change < 0 else ''}{_usd(abs(change))}"],
                [f"Value on {_day(last)}", _usd(total)],
            ],
            align="lr",
        ),
        "Your investments\n" + pools.columns(rows, align="lrrr"),
        maybe(rng, 0.8, "Transactions\n" + pools.columns(moves, align="llr")),
        maybe(rng, 0.5, f"Contributed since the account was opened: {_usd(opening * 7 // 10 + 3 * monthly)}"),
        maybe(rng, 0.6, "Units are not insured or guaranteed and can lose value. Read the plan disclosure booklet before you change your investments."),
        maybe(rng, 0.4, "Grandparents can add to this account too. Share your gifting code from the website."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("529 statement", "college savings", f"529 Q{quarter} {year}"))))  # fmt: skip


def _transit_history(rng: random.Random) -> Doc:
    first = _next(pools.date(rng), 0)
    stations = rng.sample(("Quarry Lane", "Castle Gate", "Millfield Parkway", "Priory Road", "Harbour Street", "University North", "St Alban's Cross", "Eastwick", "Town Hall", "Fenside"), 5)  # fmt: skip
    home, work = stations[0], stations[1]
    balance = opening = rng.randrange(600, 3_000, 5)
    rows, spent, added = [["Date", "Time", "Journey or action", "Charge", "Balance"]], 0, 0
    for offset in range(rng.randint(5, 12)):
        day = first + _days(offset)
        weekend = day.weekday() > 4
        if weekend and rng.random() < 0.5:
            continue
        there = rng.choice(stations[2:]) if weekend else work
        fare = 190 if weekend else 280
        out = rng.randint(7 * 60, 9 * 60) + (180 if weekend else 0)
        back = out + rng.randint(300, 560)
        for start, one, two in ((out, home, there), (back, there, home)):
            if balance < 700:
                balance += 2_000
                added += 2_000
                rows.append([_day(day, "uk"), f"{start // 60:02d}:{start % 60:02d}", "Auto top-up", "+20.00", _bare(balance)])  # fmt: skip
            end = start + rng.randint(11, 48)
            balance -= fare
            spent += fare
            rows.append([_day(day, "uk"), f"{start // 60:02d}:{start % 60:02d} - {end // 60:02d}:{end % 60:02d}", f"{one} to {two}", _bare(fare), _bare(balance)])  # fmt: skip
    text = page(
        f"{pools.brand(rng, 'uk')} {rng.choice(('Travelcard', 'Smartcard', 'Transit'))}\n{rng.choice(('Journey history', 'Pay as you go journey history', 'Journey and payment history'))}",
        f"Card number: **** **** {pools.digits(rng, 4)}\nRegistered to: {pools.person(rng, 'uk')}\nFrom {_day(first, 'uk')} to {_day(first + _days(13), 'uk')}",
        f"Opening balance: {_gbp(opening)}",
        pools.columns(rows, align="lllrr"),
        pools.columns([["Total travel", _gbp(spent)], ["Total added", _gbp(added)], ["Closing balance", _gbp(balance)]], align="lr"),
        maybe(rng, 0.6, "Forgot to touch out? You may have been charged the maximum fare. Ask for it back within eight weeks."),
        maybe(rng, 0.4, "Bus journeys can take a day to appear here."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("journey history", "travel history", "card journeys")), rng.choice(("pdf", "pdf", "html"))))  # fmt: skip


# --- contracts -----------------------------------------------------------------------------


def _severance_agreement(rng: random.Random) -> Doc:
    day, seat = pools.date(rng), pools.address(rng, "us")
    firm, person = pools.company(rng, "us"), pools.person(rng, "us")
    last = day - _days(rng.randint(0, 10))
    weeks = rng.choice((4, 8, 12, 16, 26))
    pay = rng.randrange(90_000, 320_000, 5_000)
    clauses = [
        f"Last day. {person} (\"you\") stops working for {firm} (the \"Company\") on {_long(last)}. You will be paid your wages and unused vacation up to that day whether or not you sign.",
        f"Severance pay. If you sign and do not revoke, the Company will pay you {weeks} weeks of salary, {_usd(weeks * pay)} before taxes, {rng.choice(('in one payment', 'on the usual paydays'))}, starting within ten days after this Agreement takes effect.",
        f"Health plan. Your coverage runs to the end of the month. The Company will then pay your share of COBRA for {rng.choice((2, 3, 6))} months.",
        "Release. In return, you give up every claim you have or may have against the Company up to the day you sign, including claims about pay, dismissal and discrimination under federal, state or local law. You keep your right to unemployment benefits and to vested retirement money.",
        f"Time to decide. You have {rng.choice((21, 45))} days to think about this Agreement and should show it to a lawyer. After signing you have seven days to take your signature back in writing.",
        "Company property. You have returned, or will return this week, your laptop, badge, keys and files.",
        "Confidential information. You will not share the Company's trade secrets, customer lists or prices with anyone.",
        "No disparagement. Neither side will make false or insulting remarks about the other. You may still speak to a government agency.",
        f"References. If a new employer calls, the Company will confirm only your job title and dates. Calls should go to {pools.person(rng, 'us')} in Human Resources.",
        f"Whole agreement. This document replaces any earlier promise, spoken or written, and is governed by the laws of {_STATES[seat.state]}.",
    ]  # fmt: skip
    optional = clauses[5:9]
    chosen = [*clauses[:5], *sorted(rng.sample(optional, rng.randint(1, 4)), key=optional.index), clauses[9]]  # fmt: skip
    text = page(
        rng.choice(("SEVERANCE AGREEMENT AND RELEASE", "SEPARATION AGREEMENT", "Separation and Release Agreement")),
        f"{firm}\n{seat.street}, {seat.city}, {seat.state} {seat.postcode}",
        *(f"{index}. {clause}" for index, clause in enumerate(chosen, 1)),
        "By signing below, both sides accept these terms.",
        pools.side_by_side(f"{person}\n______________________\nDate: ________________", f"{firm}\nBy: ______________________\nDate: ____________________"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("severance agreement", "separation agreement", "exit package")), rng.choice(("pdf", "docx"))))  # fmt: skip


def _venue_hire(rng: random.Random) -> Doc:
    signed = pools.date(rng)
    event = _next(signed + _days(rng.randint(40, 260)), rng.choice((4, 5, 5, 6)))
    place = pools.address(rng, "uk")
    venue = f"{pools.brand(rng, 'uk')} {rng.choice(('Village Hall', 'Barn', 'Community Centre', 'Assembly Rooms'))}"
    fee = rng.randrange(18_000, 260_000, 1_000)
    bond = rng.choice((10_000, 15_000, 25_000))
    guests = rng.randrange(40, 200, 10)
    terms = [
        "The Hirer must be on the premises for the whole of the hire and is answerable for the behaviour of everyone who attends.",
        "Music stops at 11.30 pm and the building must be empty by midnight.",
        f"No more than {guests} people may be inside at any time, staff and performers included.",
        "Fire exits are to be kept clear. Candles, smoke machines and fireworks are not allowed.",
        "If alcohol is to be sold, the Hirer will arrange a licence and show it to the Venue a week before the event.",
        "Tables are to be wiped and stacked, floors swept and rubbish taken away. Anything left undone will be paid for out of the bond.",
        "The Hirer will pay for any breakage or damage, fair wear excepted.",
        "Bouncy castles and caterers may be brought in only if they carry their own public liability insurance.",
    ]
    chosen = sorted(rng.sample(terms, rng.randint(5, 8)), key=terms.index)
    hirer = pools.person(rng, "uk")
    text = page(
        f"{venue}\n{rng.choice(('HIRE AGREEMENT', 'VENUE HIRE CONTRACT', 'Agreement for the Hire of the Hall'))}",
        f"Made on {_long(signed, 'uk')} between {venue}, {place.street.split(', ')[-1]}, {place.city} {place.postcode} (the Venue) and {hirer}, {pools.address(rng, 'uk')} (the Hirer).",
        pools.columns(
            [
                ["Event", rng.choice(("Wedding reception", "60th birthday party", "Christening tea", "Charity quiz night", "Anniversary dinner"))],
                ["Date", f"{_WEEKDAYS[event.weekday()]} {_long(event, 'uk')}"],
                ["Access from / until", f"{rng.choice(('9.00 am', '12 noon', '2.00 pm'))} / 12 midnight"],
                ["Hire fee", _gbp(fee)],
                ["Damage bond", f"{_gbp(bond)}, returned within 14 days"],
            ]
        ),
        f"A quarter of the fee, {_gbp(fee // 4)}, secures the date. The rest is payable four weeks before the event.",
        "Conditions\n" + "\n".join(f"{index}. {term}" for index, term in enumerate(chosen, 1)),
        f"Cancellation\nThe Hirer may cancel in writing. More than {rng.choice((8, 12))} weeks ahead, the Venue keeps only the first quarter; after that, half the fee is payable; in the last fortnight, all of it. If the Venue has to cancel, it will return everything paid and nothing more.",
        "The Hirer has read these conditions and agrees to keep to them.",
        f"Signed for the Venue ____________________   {pools.person(rng, 'uk')}, Bookings Secretary\nSigned by the Hirer  ____________________   {hirer}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("hall hire agreement", "venue contract", "booking agreement")), rng.choice(("pdf", "docx"))))  # fmt: skip


def _car_rental(rng: random.Random) -> Doc:
    out = pools.date(rng)
    length = rng.randint(2, 14)
    back = out + _days(length)
    office = pools.address(rng, "us")
    driver = pools.person(rng, "us")
    rate = rng.randrange(3_400, 11_900, 50)
    waiver = rng.choice((0, 1_499, 2_199))
    fees = length * rng.randint(250, 900)
    total = length * (rate + waiver) + fees
    miles = rng.randint(2_100, 48_000)
    terms = [
        "Who may drive. Only the renter and the drivers named on this page, all with a valid license.",
        "Where. The car must stay on paved roads and may not leave the country without our written consent.",
        "Not allowed: racing, towing, carrying passengers for hire, or driving after drinking. Doing any of these cancels all waivers.",
        f"Fuel. Return the car with the tank as full as it was at pickup, or pay {_usd(rng.choice((799, 899, 999)))} a gallon for what is missing.",
        "Damage. Unless you accepted the damage waiver, you are responsible for loss of or damage to the car, whoever is at fault, up to its full value.",
        "Tickets and tolls. You pay all fines and tolls run up during the rental, plus our handling charge.",
        f"Late return. After a grace period of {rng.choice((29, 59))} minutes we charge by the hour, then a full extra day.",
        "Accidents. Call the police and then us, and do not admit fault at the scene.",
        "Smoking. A cleaning charge applies if anyone has smoked in the car.",
    ]
    chosen = sorted(rng.sample(terms, rng.randint(5, 8)), key=terms.index)
    text = page(
        f"{pools.brand(rng, 'us')} Rent-A-Car\nRENTAL AGREEMENT No. {pools.digits(rng, 9)}",
        pools.side_by_side(
            f"Renter: {driver}\nLicense: {_licence_state(rng)} {pools.digits(rng, 8)}\nExtra driver: {rng.choice(('none', pools.person(rng, 'us')))}",
            f"Pickup: {_day(out)} {_clock(rng, 7, 18)}\nReturn: {_day(back)} {_clock(rng, 7, 18)}\nOffice: {office.city}, {office.state}",
        ),
        pools.columns([["Car", f"{rng.choice(('Compact', 'Midsize sedan', 'Small SUV', 'Minivan'))}, {rng.choice(('white', 'gray', 'blue', 'black'))}"], ["Miles out", f"{miles:,}"], ["Fuel out", rng.choice(("Full", "7/8"))]]),
        "Estimated charges\n" + pools.columns(
            [
                [f"{length} days at {_usd(rate)}", _usd(length * rate)],
                [f"Damage waiver: {'accepted' if waiver else 'declined'}", _usd(length * waiver)],
                ["Taxes and airport fees", _usd(fees)],
                ["Estimated total", _usd(total)],
            ],
            align="lr",
        ),
        "Terms\n" + "\n".join(f"{index}. {term}" for index, term in enumerate(chosen, 1)),
        rng.choice(("I have read both sides of this agreement and accept its terms. You may charge my card for amounts I owe under it.", "By signing I agree to everything above and to the terms in the folder I was given.")),
        f"Renter's signature: X ______________________   {_day(out)}\nAgent: {pools.person(rng, 'us')}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("rental agreement", "car rental", "rental contract"))))  # fmt: skip


def _licence_state(rng: random.Random) -> str:
    return pools.address(rng, "us").state


# --- identity ------------------------------------------------------------------------------


def _social_security_card(rng: random.Random) -> Doc:
    # The middle group 00 is never issued, so the number can be nobody's.
    number = f"{rng.randint(100, 665)}-00-{pools.digits(rng, 4)}"
    person = pools.person(rng, "us").upper()
    note = rng.choice(("", "", "VALID FOR WORK ONLY WITH DHS AUTHORIZATION", "NOT VALID FOR EMPLOYMENT"))  # fmt: skip
    text = page(
        maybe(rng, 0.5, note),
        "SOCIAL SECURITY",
        number,
        f"THIS NUMBER HAS BEEN ESTABLISHED FOR\n{person}",
        "SIGNATURE ______________________",
        maybe(rng, 0.5, _day(pools.date(rng))),
        maybe(rng, 0.6, "SOCIAL SECURITY ADMINISTRATION\nUNITED STATES OF AMERICA"),
        maybe(rng, 0.4, "Keep this card somewhere safe and do not carry it with you."),
    )
    text = noise.ocr_noise(text, rng, rng.choice((0.01, 0.02, 0.05)))
    return Doc(text, pools.filename(rng, _EN, rng.choice(("social security card", "SS card", "ssn scan"))))  # fmt: skip


def _name_change_order(rng: random.Random) -> Doc:
    filed = pools.date(rng)
    heard = filed + _days(rng.randint(28, 90))
    while heard.weekday() > 4:
        heard += _days(1)
    court = pools.address(rng, "us")
    old = pools.person(rng, "us")
    new = f"{pools.person(rng, 'us').split()[0]} {old.split()[-1]}" if rng.random() < 0.5 else f"{old.rsplit(' ', 1)[0]} {pools.person(rng, 'us').split()[-1]}"  # fmt: skip
    if new == old:
        new = f"{old}-{pools.person(rng, 'us').split()[-1]}"
    born = filed - _days(rng.randint(18 * 365, 70 * 365))
    text = page(
        f"{rng.choice(('DISTRICT COURT', 'SUPERIOR COURT', 'CIRCUIT COURT'))}, COUNTY OF {court.city.upper()}\nSTATE OF {_STATES[court.state].upper()}",
        f"In the matter of the name of\n{old},\nPetitioner                         Case No. {filed.year % 100}-CV-{pools.digits(rng, 5)}",
        rng.choice(("ORDER CHANGING NAME", "DECREE OF CHANGE OF NAME", "ORDER FOR CHANGE OF NAME (ADULT)")),
        f"The petition filed on {_long(filed)} was heard on {_long(heard)}. The Court finds that:",
        "\n".join(
            [
                f"1. The petitioner was born on {_long(born)} in {pools.address(rng, 'us').city} and lives in this county.",
                f"2. The change is not sought to avoid debts or to mislead anyone{rng.choice(('', ', and a background check has been filed'))}.",
                f"3. {rng.choice(('Notice was published as the law requires and nobody objected.', 'There is good reason to do without published notice.'))}",
            ]
        ),
        f"IT IS ORDERED that the name of the petitioner is changed\nfrom  {old.upper()}\nto    {new.upper()}",
        maybe(rng, 0.6, "The petitioner may use a certified copy of this order to have other records corrected, including the birth record, driver license and passport."),
        f"Dated {_long(heard)}\n\n______________________________\n{pools.person(rng, 'us')}, Judge",
        f"CERTIFIED COPY\nI certify that this is a true copy of the order kept in this office.\n{pools.person(rng, 'us')}, Clerk of the Court",
    )  # fmt: skip
    if rng.random() < 0.3:
        text = noise.ocr_noise(text, rng, 0.01)
    return Doc(text, pools.filename(rng, _EN, rng.choice(("name change order", "name change decree", "court order name"))))  # fmt: skip


def _divorce_certificate(rng: random.Random) -> Doc:
    region = pools.region(rng, _EN)
    ended = pools.date(rng)
    while ended.weekday() > 4:
        ended += _days(1)
    married = ended - _days(rng.randint(2 * 365, 32 * 365))
    one, two = pools.person(rng, region, True), pools.person(rng, region, False)
    # Scotland has courts of its own; the Family Court sits in England and Wales.
    place = _address_outside(rng, region, ("Edinburgh", "Glasgow"))
    away = pools.address(rng, "us")
    if region == "uk":
        case = "-".join(pools.digits(rng, 4) for _ in range(4))
        while _has_card_number(case):
            case = "-".join(pools.digits(rng, 4) for _ in range(4))
        text = page(
            f"In the Family Court at {place.city}\nCase number: {case}",
            rng.choice(("CERTIFICATE OF MAKING DECREE NISI ABSOLUTE (DIVORCE)", "FINAL ORDER OF DIVORCE")),
            pools.columns([["Applicant", one], ["Respondent", two]]),
            f"The marriage that took place on {_long(married, 'uk')} at {rng.choice(('the Register Office', 'St Mark`s Church', 'the Parish Church')).replace('`', chr(39))}, {pools.address(rng, 'uk').city}, was brought to an end by this court on {_long(ended, 'uk')}.",
            "From that date neither person is married to the other.",
            maybe(rng, 0.6, "Please note\nA will may be affected by the end of a marriage. Either person is free to marry again. Keep this document: you will be asked for it if you do."),
            maybe(rng, 0.6, "Sealed by the court. A copy without the seal is not valid."),
        )  # fmt: skip
    else:
        text = page(
            f"STATE OF {_STATES[place.state].upper()}\nDEPARTMENT OF HEALTH - VITAL RECORDS",
            rng.choice(("CERTIFICATE OF DIVORCE", "CERTIFICATE OF DISSOLUTION OF MARRIAGE", "CERTIFICATE OF DIVORCE OR ANNULMENT")),
            f"State file number {ended.year}-{pools.digits(rng, 6)}",
            pools.columns(
                [
                    ["", "Spouse A", "Spouse B"],
                    ["Name", one, two],
                    ["Name before marriage", f"{one.rsplit(' ', 1)[0]} {pools.person(rng, 'us').split()[-1]}", two],
                    ["Date of birth", _day(married - _days(rng.randint(20 * 365, 38 * 365))), _day(married - _days(rng.randint(20 * 365, 38 * 365)))],
                    ["Birthplace", *(_STATES[pools.address(rng, "us").state] for _ in range(2))],
                    ["Residence", f"{place.city}, {place.state}", f"{away.city}, {away.state}"],
                ]
            ),
            pools.columns(
                [
                    ["Date of marriage", _day(married)],
                    ["Date decree granted", _day(ended)],
                    ["County of decree", place.city],
                    ["Children under 18", str(rng.randint(0, 3))],
                ]
            ),
            maybe(rng, 0.7, f"This is a certified abstract of the record on file in this office.\nIssued {_day(ended + _days(rng.randint(20, 900)))}\n{pools.person(rng, 'us')}, State Registrar"),
            maybe(rng, 0.4, "Void if altered or without the raised seal."),
        )  # fmt: skip
    if rng.random() < 0.3:
        clean, rate = text, rng.choice((0.01, 0.02))
        text = noise.ocr_noise(clean, rng, rate)
        while _has_card_number(text):  # a misread digit can put the checksum right
            text = noise.ocr_noise(clean, rng, rate)
    return Doc(text, pools.filename(rng, _EN, rng.choice(("divorce certificate", "divorce decree", "divorce papers"))))  # fmt: skip


# --- manuals -------------------------------------------------------------------------------


def _hearing_aid_guide(rng: random.Random) -> Doc:
    region = pools.region(rng, _EN)
    name = f"{pools.brand(rng, region)} {rng.choice(('Clarity', 'Whisper', 'Aria', 'Tone'))} {rng.choice((10, 30, 50))}"
    battery, colour, life = rng.choice((("312", "brown", "5 to 7"), ("13", "orange", "7 to 12"), ("675", "blue", "12 to 18")))  # fmt: skip
    sections = [
        "Left or right?\nLook for the coloured dot: red goes in the right ear, blue in the left.",
        f"Changing the battery\nThis model takes a size {battery} battery, sold with a tab in {colour}. Peel it off, wait a minute, then drop the battery into the drawer with the + side up and close it gently. A battery lasts {life} days. Two low beeps mean it is nearly flat.",
        "Putting it in\n1. Hold the mould between finger and thumb.\n2. Slide the tip into the ear canal.\n3. Turn it back a little until it sits snugly.\n4. Lift the aid over the top of your ear.\nIf it whistles, take it out and try again. The mould is probably not all the way in.",
        "Volume and programmes\nPress the top of the button to go up and the bottom to go down. Hold it for two seconds to change programme: one beep for quiet rooms, two for noisy places, three for the loop system in a theatre or church.",
        "Cleaning\nWipe the aid with a dry cloth every night. Once a week, take the mould and tubing off and wash them in warm soapy water. Never wet the aid itself. Blow the tubing dry before you put it back.",
        "Getting used to it\nWear it for an hour or two a day at first, at home. Your own voice will sound odd and paper will seem to rustle loudly. This settles after a few weeks.",
        "Keep it safe\nTake the aid out before a shower, a swim or using hairspray. Keep it away from children and pets: batteries are dangerous if swallowed. Get medical help at once if this happens.",
        "No sound?\n" + pools.columns(
            [
                ["Battery flat or upside down", "Fit a new one, + side up"],
                ["Blocked by wax", "Clean the mould or change the wax filter"],
                ["Tubing twisted or split", "Ask your clinic for new tubing"],
            ]
        ),
    ]  # fmt: skip
    chosen = sorted(rng.sample(sections, rng.randint(5, 8)), key=sections.index)
    text = page(
        f"{name}\nBehind-the-ear hearing aid\n{rng.choice(('User guide', 'Instructions for use', 'Your guide to your new hearing aid'))}",
        *chosen,
        maybe(rng, 0.6, f"Need a repair? Call the hearing clinic on {pools.phone(rng, region)} and bring your record book."),
    )  # fmt: skip
    if region == "us":
        for british, american in (("coloured", "colored"), ("mould", "mold"), ("programme", "program"), ("theatre", "theater")):  # fmt: skip
            text = text.replace(british, american)
    return Doc(text, pools.filename(rng, _EN, rng.choice(("hearing aid guide", "hearing aid manual", name))))  # fmt: skip


def _lawn_mower_manual(rng: random.Random) -> Doc:
    cut = rng.choice((18, 20, 21, 22))
    model = f"{pools.brand(rng, 'us')} {rng.choice(('LM', 'WB', 'NV'))}{cut}{rng.randint(10, 99)}"
    oil, gap = rng.choice((15, 18, 20)), rng.choice(("0.030", "0.028"))
    safety = [
        "Clear stones, toys and branches from the grass before you start.",
        "Wear closed shoes and eye protection. Never mow barefoot.",
        "Keep children and pets indoors while the mower is running.",
        "Mow across a slope, never up and down it.",
        "Pull the spark plug wire before you put a hand near the blade.",
        "Let the engine cool before you add gasoline, and never fill the tank indoors.",
    ]
    schedule = pools.columns(
        [
            ["When", "What to do"],
            ["Each time", "Check oil level; clean under the deck"],
            ["First 5 hours", "Change the oil"],
            ["Every 25 hours", "Clean the air filter; sharpen the blade"],
            ["Every 50 hours", "Change the oil"],
            ["Every 100 hours", f"Replace the spark plug, gap {gap} in."],
        ]
    )
    faults = [
        ["Engine will not start", "Old fuel, or the bail lever is not held against the handle"],
        ["Engine stops in tall grass", "Raise the cutting height and walk more slowly"],
        ["Uneven cut", "Set all four wheels to the same height; sharpen the blade"],
        ["Strong vibration", "Stop at once. The blade is bent or loose"],
    ]
    text = page(
        f"{rng.choice(('OPERATOR`S MANUAL', 'Owner`s Manual')).replace('`', chr(39))}\n{model}\n{cut} in. walk-behind lawn mower",
        rng.choice(("WARNING: Read this manual before you use the mower. A rotating blade can cut off hands and feet.", "Read and understand every instruction in this book before operating the machine.")),
        "SAFETY\n" + "\n".join(f"- {line}" for line in rng.sample(safety, rng.randint(4, 6))),
        "SETTING UP\nUnfold the handle and tighten both knobs. The engine is shipped dry: pour in " + f"{oil} oz. of SAE 30 oil, wait three minutes and check the dipstick. Fill the tank with fresh unleaded gasoline.",
        "STARTING\n1. Push the primer bulb three times if the engine is cold.\n2. Hold the bail lever against the handle.\n3. Pull the cord with a quick, steady stroke.\nLet go of the lever to stop the blade and the engine.",
        maybe(rng, 0.7, f"CUTTING HEIGHT\nMove the lever at each wheel. There are {rng.choice((5, 6, 7))} settings, from 1 to 4 inches. Take off no more than a third of the grass at a time."),
        maybe(rng, 0.8, "MAINTENANCE\n" + schedule),
        maybe(rng, 0.7, "TROUBLESHOOTING\n" + pools.columns(rng.sample(faults, rng.randint(2, 4)))),
        maybe(rng, 0.6, "WINTER STORAGE\nRun the engine until the tank is empty. Put the mower in a dry place, away from any flame or pilot light."),
        maybe(rng, 0.4, f"Parts and service: {pools.phone(rng, 'us')}. Have the model and serial number ready."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("lawn mower manual", "operators manual", model))))  # fmt: skip


def _help_article(rng: random.Random) -> Doc:
    service = f"{pools.brand(rng, 'us')} {rng.choice(('Mail', 'Drive', 'Workspace', 'Accounts'))}"
    title, intro, parts, others = rng.choice(
        (
            (
                "Turn on two-step sign-in",
                "Two-step sign-in asks for a code from your phone as well as your password, so a stolen password is not enough to get in.",
                [
                    ("Set it up with an authenticator app", ["Sign in on a computer and click your picture, then Security.", "Next to Two-step sign-in, click Turn on.", "Scan the square code with the authenticator app on your phone.", "Type the six digits the app shows and click Confirm."]),
                    ("Save your recovery codes", ["On the same page, click Show recovery codes.", "Print them or write them down. Each one works once.", "Keep them somewhere other than your phone."]),
                    ("If you get a new phone", ["Sign in with a recovery code.", "Click Replace device and scan the new square code."]),
                ],
                ("Change your password", "See where you are signed in", "I lost my phone"),
            ),
            (
                "Share a folder with other people",
                "You can let others see or edit a folder, even if they do not have an account.",
                [
                    ("Invite someone by email", ["Right-click the folder and choose Share.", "Type the address and pick Can view or Can edit.", "Click Send."]),
                    ("Share with a link", ["Open the Share window and click Create link.", "Choose who can open it and, if you like, a date when it stops working.", "Click Copy and paste it into a message."]),
                    ("Stop sharing", ["Open the Share window.", "Click the arrow beside the person's name, then Remove."]),
                ],
                ("Recover a deleted file", "Why is my folder read-only?", "Work offline"),
            ),
            (
                "Set up mail on your phone",
                "Add your account to the mail app that came with your phone.",
                [
                    ("From the phone's settings", ["Open Settings, then Accounts, then Add account.", "Choose Other and type your full address.", "Pick IMAP and enter the server names from your welcome message."]),
                    ("From the mail app", ["Open the app and tap the menu, then Accounts.", "Tap Add account, then Other.", "Fill in your name, address and password and tap Next."]),
                    ("Server settings", ["Incoming: IMAP, port 993, SSL on.", "Outgoing: SMTP, port 465, SSL on.", "The user name is your whole address."]),
                ],
                ("Mail is not arriving", "Add a signature", "Send large attachments"),
            ),
        )
    )  # fmt: skip
    chosen = parts[: rng.randint(2, 3)]
    if service.endswith("Mail") is False and title.startswith("Set up mail"):
        service = f"{service.rsplit(' ', 1)[0]} Mail"
    text = page(
        maybe(rng, 0.7, f"{service} Help\nHome > {rng.choice(('Your account', 'Getting started', 'How-to'))} > {title}"),
        maybe(rng, 0.4, "Search help"),
        f"{title}\n{maybe(rng, 0.5, f'Updated {_long(pools.date(rng))}')}".rstrip(),
        intro,
        *(f"{name}\n" + "\n".join(f"{index}. {step}" for index, step in enumerate(steps, 1)) for name, steps in chosen),
        maybe(rng, 0.5, "Note: if your account belongs to a school or a company, your administrator may have switched this off."),
        maybe(rng, 0.6, "Was this article helpful?   Yes   No"),
        maybe(rng, 0.6, "Related articles\n" + "\n".join(others)),
        maybe(rng, 0.4, "Still stuck? Contact support"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice((title, "help article", f"{service} help")), rng.choice(("html", "html", "pdf"))))  # fmt: skip


# --- reading -------------------------------------------------------------------------------

_LIGHTHOUSE_CHAPTERS = (
    (
        "The Fire on the Headland",
        "Long before there were towers there were fires. Someone climbed the headland at dusk with a load of furze and kept it burning until the boats were in. Nobody paid for this, and nobody wrote it down. We know of it only because, now and then, a fire was lit in the wrong place, and the wreck that followed left a mark in the parish books.",
        "Coal came later, and with it the first quarrels about money. A brazier on a windy night could eat a ton before morning. Shipowners who had been glad of the light when it was free found many reasons to doubt its usefulness once they were asked to pay a penny a ton for passing it.",
    ),
    (
        "A Tower in the Sea",
        "To build on land was one thing. To build on a rock that showed itself for three hours at low water was another. The masons rowed out with the ebb, cut a few inches of granite and rowed back before the tide covered their work. In the whole of the first summer they stood on the rock for fewer than eighty hours.",
        "Each stone was dressed on shore and fitted to its neighbours like a joint in a cabinet, so that the sea, pressing on one, pressed on them all. When the first winter gales had passed, the men went back expecting to find nothing. The lowest four courses had not moved.",
    ),
    (
        "Keepers and Their Wives",
        "The rule book ran to two hundred pages and had something to say about nearly everything: the trimming of wicks, the polishing of brass, the colour of the curtains. It had nothing to say about loneliness. Three men shared a round room for eight weeks at a time, and more than one log records a month in which two of them did not speak.",
        "On the shore stations families were allowed, and the work was quietly shared. Daughters learned to wind the clockwork at ten years old. When a keeper fell ill, the light did not go out, and the letter that reported this to the authorities seldom mentioned who had climbed the stairs.",
    ),
    (
        "The Lens",
        "The flame had grown better by degrees, but most of its light still went up to the clouds or down to the rocks. The answer was glass. Rings of prisms, stacked like a beehive taller than a man, gathered the stray light and sent it to the horizon in a single beam.",
        "Sailors spoke of the new lights as if they were a different kind of thing. A lamp that had been seen at six miles was now seen at twenty, and each tower was given its own rhythm, so that a captain with a watch in his hand could tell one from the next.",
    ),
    (
        "Lights Out",
        "The last keepers left by helicopter, with their radios and their cats. A box the size of a refrigerator took over from three men. It does not drink, or quarrel, or write poetry in the log, and on the whole it keeps better time.",
        "Some of the towers have become hotels. Others stand empty, their lanterns still turning for the few boats that look up from their screens. What is lost is hard to weigh. No ship is less safe. But for two centuries somebody was awake out there, and now nobody is.",
    ),
)


def _history_book(rng: random.Random) -> Doc:
    title, subtitle = rng.choice(
        (
            ("Keepers of the Light", "A Short History of Lighthouses"),
            ("The Lamp and the Rock", "How the Coast Was Lit"),
            ("Awake Out There", "Two Centuries of Lighthouse Life"),
        )
    )
    author, press = pools.person(rng, "uk"), pools.brand(rng, "uk")
    begin = rng.randint(0, 2)
    chosen = _LIGHTHOUSE_CHAPTERS[begin : begin + rng.randint(2, 3)]
    year = pools.date(rng).year
    text = page(
        f"{title.upper()}\n{subtitle}\n\n{author}",
        maybe(rng, 0.6, f"{press} Press\nFirst published {year}\nCopyright © {author}, {year}. All rights reserved."),
        maybe(rng, 0.5, f"For {pools.person(rng, 'uk').split()[0]}, who left the hall light on"),
        maybe(rng, 0.8, "CONTENTS\n" + pools.columns([["Preface", "vii"], *([f"{index}  {name}", str(index * 24 - rng.randint(15, 23))] for index, (name, _, _) in enumerate(_LIGHTHOUSE_CHAPTERS, 1)), ["Notes", "131"], ["Index", "139"]], align="lr")),
        *(f"{begin + index}\n{name}\n\n{first}\n\n{second}" for index, (name, first, second) in enumerate(chosen, 1)),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice((title, f"{title} {author.split()[-1]}", "lighthouses book"))))  # fmt: skip


def _annual_report(rng: random.Random) -> Doc:
    year = rng.randint(2019, 2025)
    firm, trade, story = rng.choice(
        (
            ("Foods", "bakeries and frozen meals", "We opened a second frozen line in the spring, three weeks late and slightly under budget. It now runs two shifts."),
            ("Water", "pumps and filters for towns and farms", "A dry summer brought orders we could not fill at once. We have since added a night shift and a second foundry."),
            ("Paper", "packaging and printing paper", "Printing paper shrank again, as we said it would. Boxes more than made up for it."),
            ("Rail Freight", "short-line railroads", "We replaced forty-one miles of rail and all but two of our oldest locomotives."),
        )
    )  # fmt: skip
    name = f"{pools.brand(rng, 'us')} {firm}, Inc."
    before = rng.randint(180_000, 900_000)  # thousands of dollars
    sales = before * rng.randint(94, 118) // 100
    costs = {before: before * rng.randint(86, 92) // 100, sales: sales * rng.randint(85, 91) // 100}
    shares = rng.randint(20_000, 60_000)
    profit, earlier = sales - costs[sales], before - costs[before]
    if sales == before:
        sales += 1_000
        profit += 1_000
    moved = (sales - before) * 100 / before
    dividend, staff = rng.randint(20, 90), rng.randint(900, 5_200)
    chief = pools.person(rng, "us")
    text = page(
        f"{name}\n{rng.choice(('ANNUAL REPORT', 'Annual Report to Shareholders'))} {year}",
        "FINANCIAL HIGHLIGHTS\n(in thousands, except per share amounts)\n" + pools.columns(
            [
                ["Year ended December 31", str(year), str(year - 1)],
                ["Net sales", f"${sales:,}", f"${before:,}"],
                ["Net income", f"${profit:,}", f"${earlier:,}"],
                ["Earnings per share", f"${profit / shares:.2f}", f"${earlier / shares:.2f}"],
                ["Dividends per share", f"${dividend / 100:.2f}", f"${(dividend - rng.randint(1, 5)) / 100:.2f}"],
                ["Employees", f"{staff:,}", f"{staff * rng.randint(92, 107) // 100:,}"],
            ],
            align="lrr",
        ),
        "To our shareholders:",
        f"Sales {'rose' if moved > 0 else 'fell'} {abs(moved):.1f}% in {year}, to ${sales / 1000:,.1f} million. Net income was ${profit / 1000:,.1f} million, against ${earlier / 1000:,.1f} million the year before. {rng.choice(('It was a year of steady work rather than surprises.', 'I would call it a fair year, and I expect better of us.'))}",
        story,
        f"Our business is {trade}, and we intend to keep it that way. We looked at two acquisitions and walked away from both because the price asked more of the future than we were willing to promise.",
        maybe(rng, 0.7, f"The board raised the dividend to ${dividend / 100:.2f} a share and bought back {rng.randint(1, 4)}% of the stock. We carry little debt and like to sleep at night."),
        maybe(rng, 0.7, "What worries me? Freight costs, mostly, and the age of our best technicians. A quarter of them can retire within five years. We have begun an apprenticeship with two community colleges."),
        f"Thank you for your patience and your trust.\n\n{chief}\n{rng.choice(('President and Chief Executive Officer', 'Chairman and Chief Executive Officer'))}\nMarch {rng.randint(3, 28)}, {year + 1}",
        maybe(rng, 0.6, "IN THIS REPORT\n" + pools.columns([["Our business", "4"], ["Management's discussion and analysis", "12"], ["Consolidated balance sheets", "27"], ["Notes to the financial statements", "33"], ["Report of independent auditors", "52"], ["Directors and officers", "54"]], align="lr")),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice((f"annual report {year}", "shareholder report", f"{name} {year}"))))  # fmt: skip


def _science_news(rng: random.Random) -> Doc:
    day = pools.date(rng)
    lead, second = pools.person(rng, "us"), pools.person(rng, "us")
    school = f"{pools.brand(rng, 'us')} University"
    times = rng.choice(("twice", "three times", "nearly four times"))
    width = rng.choice(("half", "a third", "a quarter"))
    title, deck, body = rng.choice(
        (
            (
                "Play it and they will come: healthy reef sounds draw young coral home",
                "Loudspeakers on a damaged reef helped larvae settle",
                [
                    "A healthy reef is a noisy place. Shrimp crackle, fish grunt, and something that nobody has identified makes a sound like a creaking door. A dying reef falls quiet, and young coral drifting past seem to notice.",
                    f"A team led by {lead} at {school} sank loudspeakers beside a bleached reef and played it the soundtrack of a healthy one, all night, for three nights. When the divers came back, {times} as many larvae had settled near the speakers as on a silent stretch of the same reef.",
                    f"\"We expected a small effect that we would have to argue about,\" {lead.split()[-1]} says. \"This one you could see without a microscope.\"",
                    f"{second}, a marine ecologist who was not part of the work, warns against hanging speakers everywhere. \"Sound can invite them in, but it can't cool the water. If the reef is still too hot, you have called them to a bad neighborhood.\"",
                    "The group will now find out whether the settlers survive their first year, and how far the sound carries.",
                ],
            ),
            (
                "Crows remember who was fair to them",
                "Birds avoided a cheating trainer for more than a year",
                [
                    "If you short-change a crow, expect it to be held against you. In a new study, birds that were handed a poor trade by one person refused to deal with that person again, and went on refusing for thirteen months.",
                    f"{lead}'s group at {school} taught nine crows to swap a scrap of bread for a piece of cheese. One trainer kept the bargain. Another took the bread and ate the cheese in front of the bird.",
                    f"Offered a choice later, eight of the nine walked past the cheat. They picked the fair trainer {times} as often as a stranger.",
                    f"What the birds feel is another matter. \"I would not call it a grudge in print,\" says {second}, who studies animal learning. \"Over coffee, I might.\"",
                    "Crows that had only watched the bad deal did not seem to mind the cheat, which suggests the lesson has to be learned in person.",
                ],
            ),
            (
                "The slowest rain on Earth falls inside caves",
                "Dripping water holds a record of storms from 9,000 years ago",
                [
                    "The drop that lands on your neck in a cave may have fallen as rain before your grandparents were born. It has been working its way through the rock ever since, and it carries a trace of the weather it came from.",
                    f"{lead} and colleagues at {school} cut a stalagmite lengthwise and read it like the rings of a tree. Thick bands mark wet decades. In one stretch, about 4,200 years ago, the bands shrink to {width} of their usual width and then all but stop.",
                    f"\"That is not a dry summer,\" {lead.split()[-1]} says. \"That is several generations who never saw a normal year.\"",
                    f"The dates agree with layers of dust found in lake mud nearby. {second}, a geologist at another institution, calls the match \"almost suspiciously good\" and would like to see a second cave.",
                    "The team has one in mind. The entrance is under a farmer's barn.",
                ],
            ),
        )
    )  # fmt: skip
    site = f"{pools.brand(rng, 'us')} {rng.choice(('Science', 'Naturalist', 'Discovery Weekly'))}"
    text = page(
        maybe(rng, 0.7, f"{site}\nLatest   Animals   Climate   Space   Health   Subscribe"),
        f"{title}\n{deck}",
        f"By {pools.person(rng, 'us')}\n{_long(day)}" + maybe(rng, 0.5, f" | {rng.randint(3, 7)} min read"),
        *body[: rng.randint(4, 5)],
        maybe(rng, 0.4, "Get our best stories in your inbox every Friday. Sign up"),
        maybe(rng, 0.5, f"Journal reference: {lead.split()[-1]} et al., {rng.choice(('Letters in Field Biology', 'Annals of Slow Science', 'Proceedings of the Coastal Society'))}, {day.year}."),
        maybe(rng, 0.4, "Share   Save   Print"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice((title[:36], "science article", site)), rng.choice(("pdf", "html"))))  # fmt: skip


# --- triage --------------------------------------------------------------------------------


def _reference_letter(rng: random.Random) -> Doc:
    region = pools.region(rng, _EN)
    day, place = pools.date(rng), pools.address(rng, region)
    person, writer = pools.person(rng, region), pools.person(rng, region)
    first = person.split()[0]
    years = rng.randint(2, 9)
    role, praise = rng.choice(
        (
            ("shift supervisor at our bakery", f"{first} arrived before everyone else and was the one the new starters went to with questions. In all that time the till was never out by more than a few coins."),
            ("research assistant in my laboratory", f"{first} keeps the clearest notebook I have seen in twenty years, and once found an error of mine that three reviewers had missed."),
            ("nursery assistant", f"{first} has endless patience. Parents asked for {first} by name, and shy children settled within days."),
            ("site electrician", f"{first} works neatly, turns up on time and says so when a job is going to take longer than planned. Clients noticed."),
        )
    )  # fmt: skip
    article = "an" if role[0] in "aeiou" else "a"
    text = page(
        f"{pools.company(rng, region)}\n{place}",
        _long(day, region),
        rng.choice(("To whom it may concern", "Dear Hiring Manager," if region == "us" else "Dear Sir or Madam,", f"Reference for {person}")),
        rng.choice((f"I am glad to recommend {person}, who worked for me as {article} {role} for {years} years.", f"{person} was {article} {role} for {years} years, and I was the line manager for all of them.")),
        praise,
        maybe(rng, 0.7, rng.choice((f"If I had to name a weakness, it is that {first} takes on too much and has to be told to go home.", f"{first} is leaving us only because of a move to another city, and the door stays open."))),
        rng.choice((f"I would hire {first} again without a second thought.", "I have no hesitation in giving this recommendation.")),
        f"Feel free to call me on {pools.phone(rng, region)}." if rng.random() < 0.7 else "",
        f"{'Yours faithfully' if region == 'uk' else 'Sincerely'},\n\n{writer}\n{rng.choice(('Manager', 'Head of Department', 'Owner', 'Team Leader'))}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("reference letter", "recommendation letter", f"reference {person}")), rng.choice(("pdf", "docx"))))  # fmt: skip


def _wedding_invitation(rng: random.Random) -> Doc:
    region = pools.region(rng, _EN)
    day = _next(pools.date(rng), rng.choice((4, 5, 5, 6)))
    one, two = pools.person(rng, region), pools.person(rng, region)
    town = pools.address(rng, region)
    hour, feast = rng.choice((("one o'clock", "lunch and dancing"), ("half past two", "afternoon tea and a barn dance"), ("four o'clock", "dinner and dancing")))  # fmt: skip
    hosts = rng.choice((f"{pools.person(rng, region)} and {pools.person(rng, region)}\nwould love you to join them\nas their children marry", "Together with their families", "With full hearts and very little sleep"))  # fmt: skip
    place = f"{pools.brand(rng, region)} {rng.choice(('House', 'Gardens', 'Chapel', 'Farm', 'Vineyard'))}"
    text = page(
        hosts,
        f"{one}\n&\n{two}",
        rng.choice(("invite you to their wedding", "are getting married, and want you there", "ask for the pleasure of your company at their marriage")),
        f"{_WEEKDAYS[day.weekday()]}, the {_ordinal(day.day)} of {day:%B} {day.year}\nat {hour}" + maybe(rng, 0.6, " in the afternoon"),
        f"{place}\n{town.city}" + (f", {town.state}" if region == "us" else ""),
        f"{feast.capitalize()} to follow",
        f"RSVP by {_long(day - _days(rng.choice((30, 42, 60))), region)}\n{rng.choice((one, two)).split()[0]}: {pools.phone(rng, region)}",
        maybe(rng, 0.5, rng.choice(("Please tell us about any food allergies.", "Dress: garden party. The grass eats high heels.", "We love your little ones, but this is a day for grown-ups."))),
        maybe(rng, 0.4, "Your being there is the only gift we need. If you would still like to give something, there will be a box for our honeymoon by the door."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("wedding invitation", f"{one.split()[0]} and {two.split()[0]} wedding", "invitation"))))  # fmt: skip


def _conference_programme(rng: random.Random) -> Doc:
    region = pools.region(rng, _EN)
    first = _next(pools.date(rng), rng.choice((1, 2, 3)))
    field, talks = rng.choice(
        (
            ("Urban Trees", ("Roots versus pipes: who wins?", "Shade maps from school rooftops", "Pruning after storms", "Paying for street trees", "Bats, bees and boulevards", "What dead trees are for")),
            ("Museum Education", ("Labels children will read", "Handling collections with visitors who cannot see", "Night openings: worth it?", "Volunteers and burnout", "Telling hard stories", "One object, forty minutes")),
            ("Small-Scale Baking", ("Heritage wheat and its moods", "Sourdough at altitude", "Ovens and energy prices", "Bread in prisons", "Selling the last loaf", "Rye without tears")),
        )
    )  # fmt: skip
    place = pools.address(rng, region)
    word = "Programme" if region == "uk" else "Program"

    def session(day: dt.date, chosen: list[str], number: int) -> str:
        rows, at = [["08:45", "Registration and coffee"]] if number == 1 else [], 9 * 60 + 30
        rows.append(
            [
                f"{at // 60:02d}:{at % 60:02d}",
                f"{'Welcome' if number == 1 else 'Keynote'}: {pools.person(rng, region)}",
            ]
        )
        at += 45
        for index, talk in enumerate(chosen):
            rows.append(
                [
                    f"{at // 60:02d}:{at % 60:02d}",
                    f"{talk} - {pools.person(rng, region)}{maybe(rng, 0.4, f', {pools.brand(rng, region)} College')}",
                ]
            )
            at += 40
            if index == 1:
                rows.append([f"{at // 60:02d}:{at % 60:02d}", "Lunch and posters"])
                at += 75
        rows.append(
            [
                f"{at // 60:02d}:{at % 60:02d}",
                rng.choice(
                    (
                        "Panel discussion",
                        "Workshops (sign up at the desk)",
                        "Closing remarks and drinks",
                    )
                ),
            ]
        )
        return f"DAY {number} - {_WEEKDAYS[day.weekday()]} {_long(day, region)}\n{pools.columns(rows)}"  # fmt: skip

    order = rng.sample(talks, 6)
    text = page(
        f"{_ordinal(rng.randint(3, 27))} {rng.choice(('Annual Conference on', 'National Meeting on', 'International Symposium on'))} {field}\n{word}",
        f"{pools.brand(rng, region)} Conference Centre, {place.city}" if region == "uk" else f"{pools.brand(rng, region)} Convention Center, {place.city}, {place.state}",
        session(first, order[:3], 1),
        session(first + _days(1), order[3:], 2),
        maybe(rng, 0.5, f"Room changes will be posted at the desk. Wi-Fi network: {field.split()[0]}{first.year}"),
        maybe(rng, 0.5, "Speakers: please load your slides in the break before your session."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice((f"conference {word.lower()}", f"{field} {word.lower()}", f"final {word.lower()}"))))  # fmt: skip


def _fixture_list(rng: random.Random) -> Doc:
    start = _next(dt.date(pools.date(rng).year, 9, 1), 5)
    club = f"{pools.brand(rng, 'uk')} {rng.choice(('Rovers', 'Juniors', 'Athletic', 'Ladies', 'Hockey Club'))}"
    rivals = [f"{name} {rng.choice(('Town', 'United', 'Wanderers', 'Albion', 'Colts'))}" for name in rng.sample(("Oxley", "Bramford", "Netherby", "Coldwell", "Haxton", "Priorswood", "Eastmoor", "Dunley", "Westhay"), 8)]  # fmt: skip
    rows, day = (
        [["Date", "Opponent", "H/A", "Kick-off" if "Hockey" not in club else "Push-back"]],
        start,
    )
    for rival in rivals[: rng.randint(6, 8)] + rivals[: rng.randint(0, 4)]:
        rows.append([f"Sat {day:%d %b}", f"{rival}{maybe(rng, 0.12, ' (Cup)')}", rng.choice("HA"), rng.choice(("10:30", "11:00", "14:00", "15:00"))])  # fmt: skip
        day += _days(7 * rng.choice((1, 1, 1, 2)))
    text = page(
        f"{club}\n{rng.choice(('Fixtures', 'FIXTURE LIST', 'Match schedule'))} {start.year}/{(start.year + 1) % 100:02d}\n{rng.choice(('Under 12s', 'Under 14s', 'First Team', 'Second XI', 'Veterans'))} - Division {rng.randint(1, 5)}",
        pools.columns(rows),
        f"Home games: {rng.choice(('Station Road', 'Mill Lane', 'the Recreation Ground'))}. Please meet 45 minutes before the start.",
        maybe(rng, 0.5, f"Training: {rng.choice(('Tuesdays', 'Wednesdays', 'Thursdays'))}, 6.30 pm. Bring water and shin pads."),
        maybe(rng, 0.5, f"Can't make a game? Tell {pools.person(rng, 'uk')} by Thursday night: {pools.phone(rng, 'uk')}"),
        maybe(rng, 0.4, "H = home, A = away. Dates may move if the pitch is frozen or waterlogged."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("fixtures", f"fixtures {start.year}", "match schedule")), rng.choice(("pdf", "pdf", "docx"))))  # fmt: skip


def _complaint_letter(rng: random.Random) -> Doc:
    region = pools.region(rng, _EN)
    day = pools.date(rng)
    bought = day - _days(rng.randint(12, 70))
    person, home = pools.person(rng, region), pools.address(rng, region)
    thing, low, fault = rng.choice(
        (
            ("a washing machine", 30_000, "It leaked on the first day and again after your engineer had been."),
            ("a sofa", 45_000, "One leg snapped within a week, with nobody sitting on it."),
            ("a pair of walking boots", 6_000, "The sole of the left boot came away on the second walk."),
            ("a tablet computer", 15_000, "The screen goes black after ten minutes and has done so since I opened the box."),
        )
    )  # fmt: skip
    price = pools.money(rng.randrange(low, 3 * low, 100), region)
    wish = rng.choice((f"I want my money back, all {price} of it.", "I would like you to collect it and send a new one at no cost to me.", f"I am asking for a full refund of {price} to the card I used."))  # fmt: skip
    text = page(
        f"{person}\n{home.street}\n{home.city}{f', {home.state}' if region == 'us' else ''} {home.postcode}",
        _long(day, region),
        f"Customer Services\n{pools.company(rng, region)}",
        rng.choice(("Dear Sir or Madam,", "Dear Customer Service Manager,", "To the manager:" if region == "us" else "Dear Manager,")),
        maybe(rng, 0.7, f"Re: {rng.choice(('complaint about', 'faulty goods,'))} order {pools.reference(rng)}"),
        f"On {_long(bought, region)} I bought {thing} from your shop for {price}. {fault}",
        f"I have {rng.choice(('phoned three times', 'written twice through your website', 'been to the shop and spoken to two members of staff'))}. Each time I was told that somebody would ring me back, and nobody has.",
        wish,
        maybe(rng, 0.7, "I enclose copies of the receipt and some photographs. I am keeping the originals."),
        f"Please reply by {_long(day + _days(14), region)}. If I hear nothing, I will take this to {'Trading Standards and the small claims court' if region == 'uk' else 'the state consumer protection office and small claims court'}.",
        f"{'Yours faithfully' if region == 'uk' else 'Sincerely'},\n\n{person}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("complaint letter", "letter to shop", "complaint")), rng.choice(("docx", "docx", "pdf"))))  # fmt: skip


def _benefits_explanation(rng: random.Random) -> Doc:
    sent = pools.date(rng)
    seen = sent - _days(rng.randint(14, 50))
    member, home = pools.person(rng, "us"), pools.address(rng, "us")
    rows, totals = [["Service", "Provider charged", "Plan discount", "Plan paid", "Your share"]], [0, 0, 0, 0]  # fmt: skip
    for service, top in rng.sample((("Office visit", 32_000), ("X-ray", 41_000), ("Blood work", 26_000), ("Physical therapy", 21_000), ("Vaccination", 14_000), ("Ultrasound", 68_000)), rng.randint(1, 4)):  # fmt: skip
        charged = rng.randrange(top // 2, top, 100)
        discount = charged * rng.randint(20, 55) // 100
        share = (charged - discount) * rng.choice((0, 20, 20, 100)) // 100
        values = (charged, discount, charged - discount - share, share)
        totals = [total + value for total, value in zip(totals, values, strict=True)]
        rows.append([service, *(_usd(value) for value in values)])
    rows.append(["Total", *(_usd(total) for total in totals)])
    text = page(
        f"{pools.brand(rng, 'us')} Health Plan\nEXPLANATION OF BENEFITS",
        rng.choice(("THIS IS NOT A BILL", "This is not a bill. Do not send money.")),
        pools.side_by_side(f"{member}\n{home.street}\n{home.city}, {home.state} {home.postcode}", f"Date: {_day(sent)}\nMember ID: {''.join(rng.choices('ABCDEFGHJK', k=3))}{pools.digits(rng, 8)}\nClaim: {pools.reference(rng)}\nGroup: {pools.digits(rng, 5)}"),
        f"Patient: {member}\nProvider: Dr. {pools.person(rng, 'us')}\nDate of service: {_day(seen)}",
        pools.columns(rows, align="lrrrr"),
        f"What you may owe your provider: {_usd(totals[3])}\n" + ("Wait for the provider's own bill and check that it matches." if totals[3] else "Your plan covered this visit in full, so there is nothing for you to pay."),
        maybe(rng, 0.6, f"Deductible so far this year: {_usd(rng.randrange(0, 150_000, 500))} of {_usd(150_000)}"),
        maybe(rng, 0.6, "Not happy with this decision? You have 180 days to ask for a review."),
        maybe(rng, 0.4, "Did not get this care? Tell our fraud line. It costs you nothing to ask."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("EOB", "explanation of benefits", f"eob {seen:%m-%d-%Y}"))))  # fmt: skip


def _loan_preapproval(rng: random.Random) -> Doc:
    day, place = pools.date(rng), pools.address(rng, "us")
    buyers = " and ".join(pools.person(rng, "us") for _ in range(rng.choice((1, 2))))
    price = rng.randrange(18_000_000, 85_000_000, 500_000)
    percent = rng.choice((5, 10, 20))
    loan = price - price * percent // 100
    lender = f"{pools.brand(rng, 'us')} {rng.choice(('Home Loans', 'Mortgage', 'Savings Bank'))}"
    rate = rng.randrange(2_750, 7_625, 125) / 1000
    ends = day + _days(rng.choice((60, 90)))
    text = page(
        f"{lender}\n{place.street}, {place.city}, {place.state} {place.postcode}",
        _long(day),
        rng.choice(("MORTGAGE PRE-APPROVAL", "Pre-Approval Letter", f"Re: Pre-approval for {buyers}")),
        maybe(rng, 0.6, "To the seller or agent:"),
        f"{buyers} {'have' if ' and ' in buyers else 'has'} asked us for a home loan. We have looked at income, savings and credit, and on that basis we expect to be able to lend on the terms below.",
        pools.columns(
            [
                ["Purchase price up to", _usd(price)],
                ["Loan amount up to", _usd(loan)],
                ["Down payment", f"{percent}%"],
                ["Loan type", rng.choice(("30-year fixed", "15-year fixed", "7-year adjustable"))],
                ["Rate used for this estimate", f"{rate:.3f}%"],
                ["Good until", _day(ends)],
            ]
        ),
        "This letter is not a promise to lend. The loan still depends on:\n" + "\n".join(f"- {item}" for item in rng.sample(("an appraisal at or above the price", "a clear title", "proof of homeowners insurance", "no change in job, income or debts", "a signed purchase contract"), rng.randint(3, 5))),
        maybe(rng, 0.5, "The rate is not locked and will move with the market."),
        f"Call me with any questions: {pools.phone(rng, 'us')}.\n\n{pools.person(rng, 'us')}\nLoan Officer, NMLS {pools.digits(rng, 6)}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("preapproval letter", "pre-approval", "mortgage letter"))))  # fmt: skip


def _pet_vaccination(rng: random.Random) -> Doc:
    day, clinic = pools.date(rng), pools.address(rng, "us")
    owner = pools.person(rng, "us")
    kind, breed, shots = rng.choice(
        (
            ("Dog", rng.choice(("Beagle mix", "Border Collie", "Dachshund", "Labrador")), ("Rabies", "Distemper/Parvo", "Bordetella", "Leptospirosis")),
            ("Cat", rng.choice(("Domestic Shorthair", "Maine Coon", "Siamese")), ("Rabies", "Feline Distemper", "Feline Leukemia")),
        )
    )  # fmt: skip
    rows = [["Vaccine", "Given", "Next due", "Serial no."]]
    for shot in shots[: rng.randint(2, len(shots))]:
        lasts = rng.choice((365, 1095)) if shot == "Rabies" else 365
        rows.append([shot, _day(day), _day(day + _days(lasts)), pools.digits(rng, 6)])
    pet = rng.choice(("Biscuit", "Olive", "Moose", "Pepper", "Waffles", "Juno"))
    text = page(
        f"{pools.brand(rng, 'us')} Animal Hospital\n{clinic.street}, {clinic.city}, {clinic.state} {clinic.postcode}\n{pools.phone(rng, 'us')}",
        rng.choice(("VACCINATION RECORD", "Rabies and Vaccination Certificate", "PET VACCINATION HISTORY")),
        pools.columns(
            [
                [f"Pet: {pet}", f"Species: {kind}", f"Breed: {breed}"],
                [f"Sex: {rng.choice(('Male, neutered', 'Female, spayed'))}", f"Age: {rng.randint(1, 13)} yr", f"Weight: {rng.randint(7, 14) if kind == 'Cat' else rng.randint(16, 80)} lb"],
                [f"Color: {rng.choice(('black and white', 'brown', 'gray', 'cream'))}", f"Tag no.: {pools.digits(rng, 5)}", f"Microchip: {maybe(rng, 0.6, '9' + pools.digits(rng, 8)) or 'none'}"],
            ]
        ),
        f"Owner: {owner}\n{pools.address(rng, 'us')}",
        pools.columns(rows),
        maybe(rng, 0.6, "Watch for swelling, vomiting or unusual tiredness over the next day, and call us if you are worried."),
        maybe(rng, 0.4, "Boarding kennels and the county licensing office will ask to see this page."),
        f"{pools.person(rng, 'us')}, DVM\nLicense {pools.digits(rng, 5)}",
    )  # fmt: skip
    if rng.random() < 0.3:
        text = noise.ocr_noise(text, rng, rng.choice((0.01, 0.03)))
    return Doc(text, pools.filename(rng, _EN, rng.choice((f"{pet} vaccines", "vaccination record", f"{pet} rabies"))))  # fmt: skip


def _property_listing(rng: random.Random) -> Doc:
    home = pools.address(rng, "us")
    beds, baths = rng.randint(2, 5), rng.choice(("1", "1.5", "2", "2.5", "3"))
    size = beds * rng.randint(420, 690)
    price = rng.randrange(189_000, 899_000, 1_000)
    opening = rng.choice(
        (
            "Morning sun in the kitchen, evening sun on the porch, and a maple out back that has held a tire swing for forty years.",
            "Two blocks from the farmers market and a world away from the traffic. The current owners raised three kids here and are leaving the height marks on the pantry door.",
            "A solid brick house that needs a new kitchen and a little imagination. The bones are excellent.",
        )
    )
    perks = rng.sample(("New roof in " + str(rng.randint(2012, 2024)), "Hardwood floors", "Finished basement", "Two-car garage", "Fenced yard", "Gas fireplace", "Central air", "Walk-in pantry", "Solar panels, owned"), rng.randint(4, 7))  # fmt: skip
    show = _next(pools.date(rng), rng.choice((5, 6)))
    text = page(
        f"{rng.choice(('FOR SALE', 'NEW LISTING', 'Just Listed', 'PRICE REDUCED'))}\n{home.street}\n{home.city}, {home.state} {home.postcode}",
        f"${price:,}\n{beds} bed | {baths} bath | {size:,} sq ft | {rng.choice(('0.18', '0.25', '0.4', '1.1'))} acre lot",
        opening,
        "Features\n" + "\n".join(f"• {perk}" for perk in perks),
        pools.columns(
            [
                ["Built", str(rng.randint(1908, 2016))],
                ["Style", rng.choice(("Colonial", "Ranch", "Craftsman", "Split-level", "Cape Cod"))],
                ["Heating", rng.choice(("Forced air, gas", "Radiators, oil", "Heat pump"))],
                ["Taxes", f"${rng.randrange(1_900, 11_800, 10):,} a year"],
                ["MLS #", pools.digits(rng, 7)],
                ["Days on market", str(rng.randint(1, 60))],
            ]
        ),
        maybe(rng, 0.7, f"Open house: {_WEEKDAYS[show.weekday()]}, {_long(show)}, {rng.choice(('11 am to 1 pm', '1 to 3 pm', '2 to 4 pm'))}"),
        f"{pools.person(rng, 'us')}, {rng.choice(('Real Estate Agent', 'Listing Agent', 'Broker'))}\n{pools.brand(rng, 'us')} Realty  {pools.phone(rng, 'us')}",
        maybe(rng, 0.4, "Room sizes are approximate. Buyers should check anything that matters to them."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("listing", f"listing {home.street}", "house flyer"))))  # fmt: skip


TEMPLATES = [
    Template(id="en/receipts/app-subscription", lang="en", category="receipts", imitates="e-mail receipt for an app subscription that renews by itself", hard=False, held_out=True, render=_subscription_receipt),
    Template(id="en/receipts/money-transfer", lang="en", category="receipts", imitates="receipt for money sent to a relative abroad", hard=True, held_out=True, render=_remittance_receipt),
    Template(id="en/receipts/childcare-year-end", lang="en", category="receipts", imitates="year-end letter listing the child care payments received", hard=True, held_out=True, render=_childcare_receipt),
    Template(id="en/bills/parking-penalty", lang="en", category="bills", imitates="UK penalty charge notice for parking, sometimes scanned", hard=True, held_out=True, render=_parking_penalty),
    Template(id="en/bills/insurance-premium", lang="en", category="bills", imitates="US insurance premium notice with a payment stub", hard=True, held_out=True, render=_insurance_premium_bill),
    Template(id="en/bills/state-tax-balance", lang="en", category="bills", imitates="US state notice of income tax still owed", hard=True, held_out=True, render=_state_tax_notice),
    Template(id="en/statements/digital-wallet", lang="en", category="statements", imitates="monthly activity of a payment app", hard=False, held_out=True, render=_wallet_statement),
    Template(id="en/statements/college-savings", lang="en", category="statements", imitates="quarterly statement of a US 529 college savings plan", hard=False, held_out=True, render=_college_savings_statement),
    Template(id="en/statements/transit-card", lang="en", category="statements", imitates="journey and balance history of a UK travel smartcard", hard=True, held_out=True, render=_transit_history),
    Template(id="en/contracts/severance", lang="en", category="contracts", imitates="US severance agreement with a release of claims", hard=False, held_out=True, render=_severance_agreement),
    Template(id="en/contracts/venue-hire", lang="en", category="contracts", imitates="UK hire agreement for a hall, for a party or a wedding", hard=False, held_out=True, render=_venue_hire),
    Template(id="en/contracts/car-rental", lang="en", category="contracts", imitates="US car rental agreement with estimated charges and terms", hard=True, held_out=True, render=_car_rental),
    Template(id="en/identity/social-security-card", lang="en", category="identity", imitates="scan of a US Social Security card, a few words and OCR noise", hard=True, held_out=True, render=_social_security_card),
    Template(id="en/identity/name-change-order", lang="en", category="identity", imitates="US court order changing an adult's name", hard=True, held_out=True, render=_name_change_order),
    Template(id="en/identity/divorce-certificate", lang="en", category="identity", imitates="divorce certificate, US vital record or UK final order", hard=False, held_out=True, render=_divorce_certificate),
    Template(id="en/manuals/hearing-aid", lang="en", category="manuals", imitates="user guide for a behind-the-ear hearing aid", hard=False, held_out=True, render=_hearing_aid_guide),
    Template(id="en/manuals/lawn-mower", lang="en", category="manuals", imitates="operator's manual of a walk-behind lawn mower", hard=False, held_out=True, render=_lawn_mower_manual),
    Template(id="en/manuals/help-article", lang="en", category="manuals", imitates="help-centre article of an online service, saved from the web", hard=True, held_out=True, render=_help_article),
    Template(id="en/reading/history-book", lang="en", category="reading", imitates="opening of a popular history book about lighthouses", hard=False, held_out=True, render=_history_book),
    Template(id="en/reading/annual-report", lang="en", category="reading", imitates="annual report to shareholders, highlights and letter", hard=True, held_out=True, render=_annual_report),
    Template(id="en/reading/science-news", lang="en", category="reading", imitates="science news story saved from a website", hard=False, held_out=True, render=_science_news),
    Template(id="en/triage/reference-letter", lang="en", category=TRIAGE, imitates="reference letter from a former manager", hard=False, held_out=True, render=_reference_letter),
    Template(id="en/triage/wedding-invitation", lang="en", category=TRIAGE, imitates="wedding invitation", hard=False, held_out=True, render=_wedding_invitation),
    Template(id="en/triage/conference-programme", lang="en", category=TRIAGE, imitates="two-day conference programme", hard=False, held_out=True, render=_conference_programme),
    Template(id="en/triage/sports-fixtures", lang="en", category=TRIAGE, imitates="season fixture list of an amateur club", hard=False, held_out=True, render=_fixture_list),
    Template(id="en/triage/complaint-letter", lang="en", category=TRIAGE, imitates="letter of complaint asking a shop for a refund", hard=True, held_out=True, render=_complaint_letter),
    Template(id="en/triage/benefits-explanation", lang="en", category=TRIAGE, imitates="US health plan explanation of benefits, which is not a bill", hard=True, held_out=True, render=_benefits_explanation),
    Template(id="en/triage/loan-preapproval", lang="en", category=TRIAGE, imitates="mortgage pre-approval letter, which binds nobody", hard=True, held_out=True, render=_loan_preapproval),
    Template(id="en/triage/pet-vaccination", lang="en", category=TRIAGE, imitates="vaccination record of a dog or a cat", hard=False, held_out=True, render=_pet_vaccination),
    Template(id="en/triage/property-listing", lang="en", category=TRIAGE, imitates="real-estate flyer for a house on sale", hard=False, held_out=True, render=_property_listing),
]  # fmt: skip
