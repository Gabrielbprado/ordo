"""English documents held out, fourth set: for scoring, never for tuning.

If you write a classifier, its keywords or its thresholds, do not read this module.  It was
written after the first three held-out sets had been used to score one, so that the next
score has documents nobody has been marked on.  `python -m bench.score --held-out held_out_4`
scores this set alone.  See "The criterion" in bench/README.md.

These documents come from seven countries.  `pools` knows two of them, so the places, the
telephone numbers and the currencies of the other five are here.
"""

from __future__ import annotations

import datetime as dt
import random
from typing import Literal

from bench.corpus import noise, pools
from bench.corpus.api import TRIAGE, Doc, Lang, Template
from bench.corpus.pools import Region, maybe, page

_EN: Lang = "en"
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")  # fmt: skip

_Country = Literal["au", "ca", "ie", "in", "nz"]

#: `(town, state or county, start of its postcode)`.
_PLACES: dict[_Country, tuple[tuple[str, str, str], ...]] = {
    "au": (
        ("Geelong", "VIC", "3220"), ("Ballarat", "VIC", "3350"), ("Wollongong", "NSW", "2500"),
        ("Toowoomba", "QLD", "4350"), ("Launceston", "TAS", "7250"), ("Bunbury", "WA", "6230"),
        ("Mount Gambier", "SA", "5290"),
    ),
    "ca": (
        ("Halifax", "NS", "B3"), ("Winnipeg", "MB", "R3"), ("Regina", "SK", "S4"),
        ("Guelph", "ON", "N1"), ("Kelowna", "BC", "V1"), ("Moncton", "NB", "E1"),
        ("Red Deer", "AB", "T4"),
    ),
    "ie": (
        ("Ennis", "Co. Clare", "V95"), ("Naas", "Co. Kildare", "W91"), ("Sligo", "", "F91"),
        ("Tralee", "Co. Kerry", "V92"), ("Athlone", "Co. Westmeath", "N37"),
        ("Dundalk", "Co. Louth", "A91"), ("Clonmel", "Co. Tipperary", "E91"),
    ),
    "in": (
        ("Nashik", "Maharashtra", "422"), ("Mysuru", "Karnataka", "570"),
        ("Indore", "Madhya Pradesh", "452"), ("Kolhapur", "Maharashtra", "416"),
        ("Hubballi", "Karnataka", "580"), ("Vadodara", "Gujarat", "390"),
    ),
    "nz": (
        ("Nelson", "", "7010"), ("Napier", "", "4110"), ("Whangarei", "", "0110"),
        ("Timaru", "", "7910"), ("Invercargill", "", "9810"), ("Rotorua", "", "3010"),
    ),
}  # fmt: skip
_STREETS = (
    "Station Road", "Church Street", "Mill Road", "Hill Road", "River Road", "Garden Road",
    "Orchard Road", "School Road", "Bridge Street", "Park Avenue", "Quarry Road", "Lake View Road",
)  # fmt: skip
#: Australian mobile numbers set aside for books and films.
_AU_MOBILES = ("0491 570 006", "0491 570 110", "0491 570 156", "0491 570 157", "0491 570 158", "0491 570 159", "0491 570 313", "0491 570 737")  # fmt: skip
#: A first name, a middle name and a surname, so that no draw is somebody well known.
_INDIAN_WOMEN = ("Kavita", "Sunita", "Meena", "Anjali", "Deepa", "Lata", "Rekha", "Vandana")
_INDIAN_MEN = ("Suresh", "Ramesh", "Manoj", "Harish", "Dilip", "Ashok", "Vinod", "Prakash")
_INDIAN_SURNAMES = ("Kulkarni", "Gokhale", "Bhosale", "Wagh", "Rane", "Sathe", "Tambe", "Shinde")
_IRISH_NAMES = ("Aoife", "Niamh", "Eoin", "Orla", "Declan", "Gráinne", "Donal", "Sinéad", "Ciarán", "Maeve")  # fmt: skip
_IRISH_SURNAMES = ("Moloney", "Tuohy", "Hanley", "Costigan", "Hession", "Cullinane", "Rafter", "Mannion", "Devaney", "Halpin")  # fmt: skip


def _usd(cents: int) -> str:
    return pools.money(cents, "us")


def _gbp(cents: int) -> str:
    return pools.money(cents, "uk")


def _bare(cents: int) -> str:
    return pools.money(cents, "us", symbol=False)


def _eur(cents: int) -> str:
    return f"€{_bare(cents)}"


def _day(day: dt.date, region: Region = "uk") -> str:
    return pools.date_text(day, region)


def _long(day: dt.date, region: Region = "uk") -> str:
    return pools.date_text(day, region, "long")


def _abbr(day: dt.date, region: Region = "uk") -> str:
    return pools.date_text(day, region, "abbr")


def _days(count: int) -> dt.timedelta:
    return dt.timedelta(days=count)


def _month_end(day: dt.date) -> dt.date:
    return (day.replace(day=1) + _days(32)).replace(day=1) - _days(1)


def _months_on(day: dt.date, count: int) -> dt.date:
    """The first day of the month `count` months after that of `day`."""
    years, month = divmod(day.month - 1 + count, 12)
    return dt.date(day.year + years, month + 1, 1)


def _weekday(day: dt.date) -> dt.date:
    """`day`, or the Monday after it when it falls on a weekend."""
    return day + _days(7 - day.weekday()) if day.weekday() > 4 else day


def _minutes(count: int) -> str:
    return f"{count // 60 % 24:02d}:{count % 60:02d}"


def _ordinal(number: int) -> str:
    ending = "th" if number in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{ending}"


def _place(rng: random.Random, country: _Country) -> pools.Address:
    """An address in one of the countries that `pools` does not know."""
    town, county, code = rng.choice(_PLACES[country])
    street = f"{rng.randint(1, 240)} {rng.choice(_STREETS)}"
    if country == "ca":
        letters = "ABCEGHJKLMNPRSTVWXYZ"
        code += f"{rng.choice(letters)} {rng.randint(0, 9)}{rng.choice(letters)}{rng.randint(0, 9)}"
    elif country == "ie":
        code += f" {''.join(rng.choices('ACDEFHKNPRTVWXY0123456789', k=4))}"
    elif country == "in":
        code += pools.digits(rng, 3)
    return pools.Address(street, "", town, county, code)


def _lines(place: pools.Address) -> str:
    """The address as an envelope has it, in the countries of `_PLACES`."""
    town = f"{place.city} {place.state}" if place.state.isupper() else place.city
    county = "" if place.state.isupper() else place.state
    if place.state.isupper() or place.postcode.isdigit():
        return "\n".join(
            line for line in (place.street, f"{town} {place.postcode}", county) if line
        )
    return "\n".join(line for line in (place.street, town, county, place.postcode) if line)


def _phone(rng: random.Random, country: Literal["au", "ca", "ie"], state: str = "") -> str:
    """A number that the country keeps for fiction."""
    if country == "au":
        area = {"NSW": 2, "VIC": 3, "TAS": 3, "QLD": 7}.get(state, 8)
        return f"(0{area}) 5550 {pools.digits(rng, 4)}"
    if country == "ca":
        return f"{rng.choice((204, 250, 306, 403, 506, 519, 902))}-555-01{pools.digits(rng, 2)}"
    return f"020 91{rng.randint(0, 9)} {pools.digits(rng, 4)}"


def _indian_family(rng: random.Random, female: bool) -> tuple[str, str]:
    """Somebody and their father, whose first name is the middle name of the child."""
    first = rng.choice(_INDIAN_WOMEN if female else _INDIAN_MEN[:4])
    father, surname = rng.choice(_INDIAN_MEN[4:]), rng.choice(_INDIAN_SURNAMES)
    return f"{first} {father} {surname}", f"{father} {rng.choice(_INDIAN_MEN[:4])} {surname}"


def _rupees(amount: int) -> str:
    """Whole rupees with the commas of India: 12,34,567."""
    head, tail = divmod(amount, 1000)
    if not head:
        return str(tail)
    groups = [f"{tail:03d}"]
    while head >= 100:
        head, group = divmod(head, 100)
        groups.append(f"{group:02d}")
    return ",".join([str(head), *reversed(groups)])


def _irish(rng: random.Random) -> str:
    return f"{rng.choice(_IRISH_NAMES)} {rng.choice(_IRISH_SURNAMES)}"


def _irish_man(rng: random.Random) -> str:
    return f"{rng.choice(('Eoin', 'Declan', 'Donal', 'Ciarán'))} {rng.choice(_IRISH_SURNAMES)}"


_UNITS = ("", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen")  # fmt: skip
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")


def _in_words(number: int) -> str:
    """`number`, from 1 to 99,999, spelled out."""
    if number >= 1000:
        rest = _in_words(number % 1000) if number % 1000 else ""
        joint = " and " if 0 < number % 1000 < 100 else " "
        return f"{_in_words(number // 1000)} thousand{joint}{rest}".strip()
    if number >= 100:
        rest = f" and {_in_words(number % 100)}" if number % 100 else ""
        return f"{_UNITS[number // 100]} hundred{rest}"
    if number >= 20:
        return _TENS[number // 10] + (f"-{_UNITS[number % 10]}" if number % 10 else "")
    return _UNITS[number]


def _luhn(numbers: str) -> bool:
    """Whether the digits of `numbers` pass the checksum of cards and Canadian SINs."""
    found = [int(char) for char in reversed(numbers) if char.isdigit()]
    doubled = [sum(divmod(number * 2, 10)) for number in found[1::2]]
    return (sum(found[::2]) + sum(doubled)) % 10 == 0


def _insurance_number(rng: random.Random) -> str:
    """A Canadian social insurance number that begins as none does and fails its checksum."""
    while _luhn(number := "0" + pools.digits(rng, 8)):
        pass
    return f"{number[:3]} {number[3:6]} {number[6:]}"


def _business_number(rng: random.Random) -> str:
    """An Australian business number that fails its checksum."""
    weights = (10, 1, 3, 5, 7, 9, 11, 13, 15, 17, 19)
    while True:
        number = f"{rng.randint(10, 99)}{pools.digits(rng, 9)}"
        total = sum(int(digit) * weight for digit, weight in zip(number, weights, strict=True))
        if (total - weights[0]) % 89:
            return f"{number[:2]} {number[2:5]} {number[5:8]} {number[8:]}"


def _public_service_number(rng: random.Random) -> str:
    """An Irish PPS number whose letter is not the one its digits ask for."""
    number = pools.digits(rng, 7)
    rest = sum(int(digit) * weight for digit, weight in zip(number, range(8, 1, -1), strict=True))
    right = "WABCDEFGHIJKLMNOPQRSTUV"[rest % 23]
    return number + rng.choice([letter for letter in "ABCDEFGHIJKLMNOPQRSTUVW" if letter != right])


_VERHOEFF_TURNS = ("0123456789", "1576283094", "5803796142", "8916043527", "9453126870", "4286573901", "2793806415", "7046913258")  # fmt: skip


def _verhoeff(numbers: str) -> bool:
    """Whether `numbers` pass the checksum of India's resident numbers."""
    check = 0
    for index, digit in enumerate(reversed(numbers)):
        other = int(_VERHOEFF_TURNS[index % 8][int(digit)])
        turn = (check + other) % 5 if check < 5 else (check - other) % 5
        check = turn if (check < 5) == (other < 5) else turn + 5
    return check == 0


def _resident_number(rng: random.Random, count: int) -> str:
    """`count` digits in fours that begin as no resident number does and fail its checksum."""
    while True:
        number = rng.choice("01") + pools.digits(rng, count - 1)
        if not _verhoeff(number) and not _luhn(number):
            return " ".join(number[index : index + 4] for index in range(0, count, 4))


# --- receipts ------------------------------------------------------------------------------


def _retirement_receipt(rng: random.Random) -> Doc:
    year = rng.randint(2019, 2025)
    holder, home = pools.person(rng, "uk"), _place(rng, "ca")
    early = rng.random() < 0.6
    first = rng.randrange(20_000, 400_000, 2_500) if early else 0
    later = rng.randrange(60_000, 900_000, 5_000) if not early or rng.random() < 0.6 else 0
    paid = (
        dt.date(year + 1, rng.randint(1, 2), rng.randint(3, 26))
        if first
        else dt.date(year, rng.randint(3, 12), rng.randint(3, 26))
    )
    issued = _weekday(max(paid, dt.date(year + 1, 1, 8)) + _days(rng.randint(3, 12)))
    spouse = pools.person(rng, "uk") if rng.random() < 0.3 else ""
    left = pools.columns(
        [
            [rng.choice(("Contributor", "Received from")), holder],
            ["Address", _lines(home).splitlines()[0]],
            ["", _lines(home).splitlines()[1]],
            ["Social insurance no.", _insurance_number(rng)],
        ]
    )
    right = pools.columns(
        [
            ["Receipt no.", pools.digits(rng, 8)],
            ["Date issued", _abbr(issued, "us")],
            ["Contract no.", pools.digits(rng, 7)],
            ["Tax year", str(year)],
        ]
    )
    text = page(
        f"{pools.brand(rng, 'uk')} {rng.choice(('Trust Company', 'Life Assurance Company of Canada', 'Credit Union'))}\nRegistered Retirement Savings Plan (RRSP)",
        rng.choice(("OFFICIAL RECEIPT FOR INCOME TAX PURPOSES", "Contribution receipt for income tax", "RRSP CONTRIBUTION RECEIPT")),
        pools.side_by_side(left, right),
        f"Annuitant: {spouse} (spouse or common-law partner of the contributor)" if spouse else "Annuitant: the contributor",
        pools.columns(
            [
                ["Period in which we received the money", "Amount"],
                *([[f"March to December {year}", _usd(later)]] if later else []),
                *([[f"First 60 days of {year + 1}", _usd(first)]] if first else []),
                ["Total contributions received", _usd(first + later)],
            ],
            align="lr",
        ),
        maybe(rng, 0.6, f"Last contribution received on {_long(paid, 'us')} by {rng.choice(('transfer from a chequing account', 'payroll deduction', 'online banking'))}."),
        "Attach this slip to your return if you file on paper. If you file online, keep it in case the Canada Revenue Agency asks to see it.",
        maybe(rng, 0.5, f"{rng.choice(('Authorized signature', 'For the issuer'))}: {pools.person(rng, 'uk')}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice((f"RRSP receipt {year}", f"rrsp {year}", "tax slip rrsp"))))  # fmt: skip


def _school_fee_receipt(rng: random.Random) -> Doc:
    day = _weekday(pools.date(rng))
    start = day.year if day.month > 3 else day.year - 1
    town = _place(rng, "in")
    pupil, father = _indian_family(rng, rng.random() < 0.5)
    heads = [
        ("Tuition fee", rng.randrange(1_800, 6_500, 50)),
        *rng.sample(
            [
                ("Annual maintenance", rng.randrange(300, 2_500, 50)),
                ("Computer lab", rng.randrange(150, 600, 10)),
                ("Library", rng.randrange(100, 400, 10)),
                ("Transport", rng.randrange(700, 2_200, 50)),
                ("Sports and games", rng.randrange(100, 700, 10)),
                ("Examination fee", rng.randrange(200, 900, 50)),
                ("Smart class", rng.randrange(150, 500, 10)),
            ],
            rng.randint(2, 5),
        ),
    ]
    late = rng.choice((0, 0, 0, 50, 100))
    if late:
        heads.append(("Late fine", late))
    total = sum(amount for _, amount in heads)
    quarters = ("January to March", "April to June", "July to September", "October to December")
    quarter = quarters[(day.month - 1) // 3]
    how = rng.choice(
        ("UPI", "cash", f"cheque no. {pools.digits(rng, 6)}", "demand draft", "net banking")
    )
    text = page(
        f"{rng.choice(('New ', ''))}{rng.choice(_INDIAN_SURNAMES)} {rng.choice(('Vidyalaya', 'Public School', 'English Medium School', 'High School'))}\n{town.street}, {town.city} - {town.postcode}, {town.state}",
        f"{rng.choice(('FEE RECEIPT', 'Fee Receipt - Student Copy', 'FEE RECEIPT (PARENT COPY)'))}\nAcademic session {start}-{(start + 1) % 100:02d}",
        pools.side_by_side(
            pools.columns([["Receipt no.", f"{start % 100}/{pools.digits(rng, 5)}"], ["Student", pupil], ["Father's name", father]]),
            pools.columns([["Date", f"{day:%d/%m/%Y}"], ["Class / Sec.", f"{rng.choice(('I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX'))} - {rng.choice('ABCD')}"], ["Admission no.", pools.digits(rng, 5)]]),
        ),
        f"Fees for the quarter {quarter}",
        pools.columns([["S.No.", "Particulars", "Amount (Rs.)"], *([str(index), name, f"{amount:,}.00"] for index, (name, amount) in enumerate(heads, 1)), ["", "Total received", f"{total:,}.00"]], align="llr"),
        f"Rupees {_in_words(total)} only.",
        f"Received by {how}." + maybe(rng, 0.5, " Cheques are subject to realisation." if "cheque" in how else " Balance due: nil."),
        maybe(rng, 0.7, "Fees once paid are not refunded. Please keep this receipt until the end of the session."),
        rng.choice(("Cashier", "Accounts office", "Authorised signatory")),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("fee receipt", f"school fees {start}", "fees receipt student copy"))))  # fmt: skip


def _dental_receipt(rng: random.Random) -> Doc:
    patient, dentist = _irish(rng), _irish(rng)
    home, surgery = _place(rng, "ie"), _place(rng, "ie")
    day = _weekday(pools.date(rng))
    rows, total = [["Treatment", "Date of treatment", "Date of payment", "Amount paid"]], 0
    for name, least in rng.sample((("Crown", 65_000), ("Root canal treatment", 45_000), ("Orthodontic brace, instalment", 20_000), ("Bridge work", 90_000), ("Surgical extraction", 18_000), ("Inlay", 30_000), ("Gum treatment", 12_000), ("Post and core", 15_000)), rng.randint(1, 3)):  # fmt: skip
        paid = _weekday(day + _days(rng.choice((0, 0, 7, 14))))
        amount = least + rng.randrange(0, least // 2, 500)
        rows.append([name, _day(day), _day(paid), _eur(amount)])
        total += amount
        day = _weekday(day + _days(rng.randint(10, 40)))
    euros, cents = divmod(total, 100)
    text = page(
        f"{rng.choice(('Dental expenses: receipt for the patient', 'RECEIPT FOR DENTAL TREATMENT', 'Receipt for dental expenses paid'))}\n{rng.choice(('To support a claim for tax relief on health expenses', 'Keep this receipt with your tax papers for six years'))}",
        f"Patient: {patient}\n{_lines(home)}\nPPS number: {_public_service_number(rng)}",
        pools.columns(rows, align="lllr"),
        f"Total paid by the patient: {_eur(total)}\nIn words: {_in_words(euros)} euro{f' and {cents} cent' if cents else ''}",
        "Cleaning, fillings and other routine work are not listed because no relief is given on them.",
        "I treated this patient on the days shown and have been paid the amounts above in full.",
        f"Signed: {dentist}, {rng.choice(('B.D.S.', 'B.Dent.Sc.', 'B.D.S., M.F.D.'))}\nDental Council register no. {pools.digits(rng, 4)}/{day.year % 100:02d}\n{surgery.street}, {surgery.city}\n{maybe(rng, 0.6, 'Tel. ' + _phone(rng, 'ie'))}\n{_day(day)}",
    )  # fmt: skip
    return Doc(noise.ocr_noise(text, rng, rng.uniform(0.01, 0.03)), pools.filename(rng, _EN, rng.choice(("dentist receipt", "dental expenses", f"dental {day.year}"))))  # fmt: skip


# --- bills ---------------------------------------------------------------------------------


def _mobile_bill(rng: random.Random) -> Doc:
    issued = pools.date(rng)
    due = _weekday(issued + _days(rng.choice((14, 15, 18, 21))))
    customer, home = pools.person(rng, "uk"), _place(rng, "au")
    plans = [
        ("Mobile plan S, 30 GB", 3_900),
        ("Mobile plan M, 80 GB", 5_200),
        ("Mobile plan L, 200 GB", 6_900),
        ("Tablet plan, 15 GB", 2_000),
        ("Watch plan", 500),
    ]
    rows, total = [], 0
    for number, (plan, price) in zip(
        rng.sample(_AU_MOBILES, 3), rng.sample(plans, rng.randint(1, 3)), strict=False
    ):
        rows.append([number, plan, _usd(price)])
        total += price
        if rng.random() < 0.5:
            extra = rng.randrange(120, 3_400, 5)
            rows.append(
                [
                    "",
                    rng.choice(
                        ("Calls and messages to other countries", "Roaming day pass", "Extra data")
                    ),
                    _usd(extra),
                ]
            )
            total += extra
    if rng.random() < 0.4:
        phone = rng.randrange(2_500, 6_000, 25)
        rows.append(["", f"Handset repayment {rng.randint(2, 30)} of 36", _usd(phone)])
        total += phone
    before = rng.randrange(4_000, 12_000, 5)
    text = page(
        f"{pools.brand(rng, 'uk')} Mobile Pty Ltd\nABN {_business_number(rng)}\n{rng.choice(('Your bill', 'TAX INVOICE', 'Tax invoice and bill summary'))}",
        pools.side_by_side(
            f"{customer}\n{_lines(home)}",
            pools.columns([["Account number", pools.digits(rng, 9)], ["Bill number", pools.digits(rng, 10)], ["Issue date", _abbr(issued)], ["Billing period", f"{_abbr(issued - _days(30))} to {_abbr(issued - _days(1))}"]]),
        ),
        pools.columns([["Last bill", _usd(before)], ["Payment received, thank you", _usd(-before)], ["New charges (including GST)", _usd(total)], ["Amount due", _usd(total)], ["Due date", _abbr(due)]], align="lr"),
        "New charges by service\n" + pools.columns(rows, align="llr") + f"\nGST included in this bill: {_usd(round(total / 11))}",
        maybe(rng, 0.6, "Your last bills\n" + "  ".join(f"{_MONTHS[(issued.month - 1 - back) % 12][:3]} {_usd(before if back == 1 else rng.randrange(4_000, 12_000, 5))}" for back in range(3, 0, -1))),
        rng.choice((f"Direct debit is set up. We will take {_usd(total)} from your account on {_abbr(due)}.", f"How to pay\nOnline or at a post office. Biller code {pools.digits(rng, 5)}, reference {pools.digits(rng, 10)}.")),
        maybe(rng, 0.6, f"If you pay after the due date, we add a late fee of {_usd(rng.choice((1_000, 1_500)))} to your next bill. Having trouble paying? Talk to us before then."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("mobile bill", f"phone bill {_MONTHS[issued.month - 1]}", "bill"))))  # fmt: skip


def _registration_renewal(rng: random.Random) -> Doc:
    owner, home = pools.person(rng, "uk"), _place(rng, "au")
    issued = pools.date(rng)
    due = issued + _days(rng.randint(28, 45))
    fee, tax, levy = (
        rng.randrange(6_800, 8_200, 100),
        rng.randrange(21_000, 62_000, 100),
        rng.randrange(1_000, 4_200, 100),
    )
    half = rng.random() < 0.6
    total = fee + tax + levy
    plate = "".join(rng.choices("ABCDEFGHJKLMNPRSTUVWXYZ", k=3))
    make = rng.choice(
        ("KESTREL SEDAN", "CALDER UTE", "MARLOW HATCH", "LARKSPUR WAGON", "HAWTHORN VAN")
    )
    text = page(
        f"{rng.choice(('Department of Transport', 'Roads and Transport Services', 'Motor Registry'))}\n{rng.choice(('REGISTRATION RENEWAL NOTICE', 'Vehicle registration renewal', 'NOTICE TO RENEW YOUR REGISTRATION'))}",
        pools.side_by_side(
            f"{owner}\n{_lines(home)}",
            pools.columns([["Plate number", f"{plate} {rng.randint(100, 999)}"], ["Billing number", pools.digits(rng, 9)], ["Notice issued", _abbr(issued)], ["Registration expires", _abbr(due)]]),
        ),
        "Vehicle details\n" + pools.columns([["Make", make], ["Year", str(issued.year - rng.randint(6, 18))], ["Tare", f"{rng.randrange(980, 2_100, 5):,} kg"], ["Usage", rng.choice(("Private", "Private", "Business"))]]),
        "What you need to pay\n" + pools.columns(
            [
                ["", "12 months", *(["6 months"] if half else [])],
                ["Registration fee", _bare(fee), *([_bare(fee // 2)] if half else [])],
                ["Motor vehicle tax", _bare(tax), *([_bare(tax // 2)] if half else [])],
                [rng.choice(("Road safety levy", "Emergency services levy")), _bare(levy), *([_bare(levy // 2)] if half else [])],
                ["Total amount payable", _usd(total), *([_usd(total // 2)] if half else [])],
            ],
            align="lrr",
        ),
        f"PAY BY {_long(due)}",
        "Before you pay: a safety check done in the last six months" + rng.choice((" is needed because your vehicle is more than five years old." if half else " may be needed.", " may be needed. Compulsory third party insurance is bought from an insurer and is not part of this amount.")),
        maybe(rng, 0.7, "You must not drive or park the vehicle on a road once the registration has run out. Heavy fines apply."),
        maybe(rng, 0.6, f"Moved house? Tell us within 14 days. Questions: {_phone(rng, 'au', home.state)}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("rego renewal", "registration renewal notice", f"rego {plate}"))))  # fmt: skip


def _student_loan_bill(rng: random.Random) -> Doc:
    borrower, home = pools.person(rng, "us"), pools.address(rng, "us")
    issued = pools.date(rng)
    due = issued + _days(rng.randint(18, 25))
    rows, monthly, owed = (
        [["Loan", "Type", "Interest rate", "Principal balance", "Unpaid interest", "Payment"]],
        0,
        0,
    )
    kinds = ("Direct Subsidized", "Direct Unsubsidized", "Direct PLUS", "Direct Consolidation")
    for index in range(1, rng.randint(2, 5)):
        balance, rate = (
            rng.randrange(180_000, 1_400_000),
            rng.choice((275, 373, 453, 499, 505, 550, 653)),
        )
        accrued = balance * rate * 30 // 3_650_000
        share = max(balance // 100, accrued + 500)
        rows.append(
            [
                f"1-{index:02d}",
                rng.choice(kinds[:2] if index < 3 else kinds),
                f"{rate / 100:.2f}%",
                _usd(balance),
                _usd(accrued),
                _usd(share),
            ]
        )
        monthly += share
        owed += balance + accrued
    late = monthly if rng.random() < 0.3 else 0
    servicer = f"{pools.brand(rng, 'us')} Student Loan Servicing"
    text = page(
        f"{servicer}\nP.O. Box {rng.randint(1000, 9999)}, {pools.address(rng, 'us').lines[-1]}",
        rng.choice(("MONTHLY BILLING STATEMENT", "Your student loan statement", "Federal student loan billing statement")),
        pools.side_by_side(
            f"{borrower}\n" + "\n".join(home.lines),
            pools.columns([["Account number", pools.digits(rng, 10)], ["Statement date", _day(issued, "us")], ["Past due amount", _usd(late)], ["Current amount due", _usd(monthly)], ["Due date", _day(due, "us")], ["Total payment due", _usd(monthly + late)]]),
        ),
        "Your loans\n" + pools.columns(rows, align="llrrrr") + f"\nTotal balance: {_usd(owed)}",
        "Money goes first to interest that has built up, then to principal. You may pay extra at any time without a penalty and tell us which loan should get it.",
        maybe(rng, 0.6, "Can't afford this payment? You may qualify for a plan based on your income, or for a temporary pause. Interest can keep growing during a pause."),
        maybe(rng, 0.6, "Your account is past due. We report loans that are 90 days late to the credit bureaus." if late else f"If you are enrolled in auto pay, no action is needed: we will withdraw the payment on {_day(due, 'us')}."),
        "- - - Detach here and mail with your check - - -",
        pools.columns([["Payable to", servicer], ["Total payment due", _usd(monthly + late)], ["Due date", _day(due, "us")], ["Amount enclosed", "$ ____________"]]),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("student loan bill", "student loan statement", f"loan statement {_MONTHS[issued.month - 1]} {issued.year}"))))  # fmt: skip


# --- statements ----------------------------------------------------------------------------


def _provident_fund(rng: random.Random) -> Doc:
    start = rng.randint(2019, 2024)
    rate = {2019: 850, 2020: 850, 2021: 810, 2022: 815}.get(start, 825)
    member, town = _indian_family(rng, rng.random() < 0.5)[0], _place(rng, "in")
    region = {"Gujarat": "GJ", "Karnataka": "KN", "Madhya Pradesh": "MP"}.get(town.state, "MH")
    wages = rng.randrange(15_000, 62_000, 500)
    mine = rng.randrange(20_000, 480_000)
    theirs = mine * rng.randint(30, 60) // 100
    opening = mine + theirs
    rows, weighted = [["Wage month", "Credited on", "Wages", "Employee", "Employer", "Pension"]], 0
    paid_mine = paid_theirs = paid_pension = 0
    months = 12 if rng.random() < 0.6 else rng.randint(5, 11)
    for index in range(months):
        month = _months_on(dt.date(start, 4, 1), index)
        if index == 6 and rng.random() < 0.5:
            wages += rng.randrange(500, 5_000, 500)
        weighted += opening + paid_mine + paid_theirs
        employee = round(wages * 0.12)
        pension = round(min(wages, 15_000) * 0.0833)
        rows.append(
            [
                f"{_MONTHS[month.month - 1][:3]}-{month.year}",
                f"{_months_on(month, 1).replace(day=rng.randint(8, 15)):%d-%m-%Y}",
                _rupees(wages),
                _rupees(employee),
                f"{employee - pension:,}",
                _rupees(pension),
            ]
        )
        paid_mine += employee
        paid_theirs += employee - pension
        paid_pension += pension
    interest = round(weighted * rate / 120_000)
    text = page(
        f"EMPLOYEES' PROVIDENT FUND ORGANISATION\nRegional Office, {town.city}\n{rng.choice(('MEMBER PASSBOOK', 'Member passbook'))} - Financial year {start}-{start + 1}",
        pools.columns(
            [
                ["Establishment", f"{rng.choice(_INDIAN_SURNAMES)} {rng.choice(('Textiles', 'Auto Components', 'Software Services', 'Logistics', 'Foods'))} Private Limited"],
                ["Member ID", f"{region}/{town.city[:3].upper()}/{pools.digits(rng, 7)}/000/{pools.digits(rng, 5)}"],
                ["Name", member.upper()],
                ["Universal account number", "0" + pools.digits(rng, 11)],
            ]
        ),
        f"Opening balance on 01-04-{start}: Rs. {_rupees(opening)}\n" + pools.columns(rows, align="llrrrr"),
        pools.columns(
            [
                ["", "Employee and employer (Rs.)", "Pension (Rs.)"],
                ["Contributions in the year", _rupees(paid_mine + paid_theirs), _rupees(paid_pension)],
                ["Withdrawals in the year", "0", "0"],
                [f"Interest at {rate / 100:.2f}%", _rupees(interest), ""],
                ["Closing balance", _rupees(opening + paid_mine + paid_theirs + interest), ""],
            ],
            align="lrr",
        ),
        maybe(rng, 0.7, "The pension column earns no interest. It counts towards years of service, not towards a balance."),
        maybe(rng, 0.6, "If a month is missing, ask your employer first. They send the return on which this passbook is based."),
        f"Printed on {_months_on(dt.date(start, 4, 1), 12 + rng.randint(1, 5)).replace(day=rng.randint(1, 28)):%d-%m-%Y} at {_minutes(rng.randint(420, 1300))}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("PF passbook", f"passbook {start}-{start + 1}", f"epf {start}"))))  # fmt: skip


def _mortgage_statement(rng: random.Random) -> Doc:
    year = rng.randint(2019, 2025)
    first, second, home = pools.person(rng, "uk"), pools.person(rng, "uk"), pools.address(rng, "uk")
    opening = balance = rng.randrange(6_000_000, 38_000_000, 137)
    rate, months = rng.randrange(119, 595, 5), rng.randint(96, 360)
    monthly_rate = rate / 120_000
    payment = round(balance * monthly_rate / (1 - (1 + monthly_rate) ** -months))
    rows, interest = (
        [
            ["Date", "What happened", "Amount", "Balance"],
            [f"01/01/{year}", "Balance brought forward", "", _gbp(opening)],
        ],
        0,
    )
    extra_month, extra = rng.randint(2, 11), rng.choice((0, 0, 50_000, 100_000, 250_000))
    for month in range(1, 13):
        charge = round(balance * monthly_rate)
        interest += charge
        balance += charge - payment
        rows.append(
            [
                f"{_weekday(dt.date(year, month, 1)):%d/%m/%Y}",
                "Payment by direct debit",
                _gbp(payment),
                _gbp(balance),
            ]
        )
        if extra and month == extra_month:
            balance -= extra
            rows.append(
                [
                    f"{dt.date(year, month, 18):%d/%m/%Y}",
                    "Overpayment, thank you",
                    _gbp(extra),
                    _gbp(balance),
                ]
            )
    charge_rate = rng.randint(1, 5)
    term = months - 12
    text = page(
        f"{pools.brand(rng, 'uk')} Building Society\n{rng.choice(('Your annual mortgage statement', 'ANNUAL MORTGAGE STATEMENT', 'Mortgage statement'))}\n1 January {year} to 31 December {year}",
        pools.side_by_side(f"{first}\n{second}\n" + "\n".join(home.lines), pools.columns([["Account number", pools.digits(rng, 11)], ["Mortgage type", rng.choice(("Repayment", "Capital and interest"))], ["Time left", f"{term // 12} years" + (f" {term % 12} months" if term % 12 > 1 else "")]])),
        "Your year in short\n" + pools.columns(
            [
                [f"You owed us on 1 January {year}", _gbp(opening)],
                ["Interest we added", _gbp(interest)],
                ["Payments we received", _gbp(payment * 12 + extra)],
                [f"You owed us on 31 December {year}", _gbp(balance)],
            ],
            align="lr",
        ),
        f"Your rate\n{rate / 100:.2f}% fixed until {_long(_month_end(dt.date(year + rng.randint(1, 4), rng.randint(1, 12), 1)))}. After that your mortgage moves to our standard variable rate unless you choose a new deal.",
        "Transactions\n" + pools.columns(rows, align="llrr"),
        maybe(rng, 0.7, f"If you paid off the whole mortgage today\nEarly repayment charge of {charge_rate}%: {_gbp(balance * charge_rate // 100)}\nYou may overpay up to 10% of the balance each year without this charge."),
        maybe(rng, 0.6, "Interest is worked out daily. There is nothing you need to do with this statement except check it and keep it somewhere safe."),
        maybe(rng, 0.5, "Worried about money? Call us before you miss a payment. We would rather talk early than late."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice((f"mortgage statement {year}", "annual mortgage statement", f"mortgage {year}"))))  # fmt: skip


def _tax_free_savings(rng: random.Random) -> Doc:
    year, quarter = rng.randint(2019, 2025), rng.randint(1, 4)
    start = dt.date(year, quarter * 3 - 2, 1)
    end = _month_end(dt.date(year, quarter * 3, 1))
    holder, home = pools.person(rng, "uk"), _place(rng, "ca")
    funds = rng.sample(("Canadian Equity Index Fund", "Global Bond Fund", "U.S. Equity Index Fund", "Balanced Growth Portfolio", "Dividend Income Fund", "Money Market Fund"), rng.randint(2, 4))  # fmt: skip
    house = pools.brand(rng, "uk")
    rows, invested = [["Investment", "Units", "Price", "Market value"]], 0
    for fund in funds:
        units, price = (
            rng.randrange(20_000, 900_000),
            rng.randrange(980, 4_800),
        )  # thousandths, cents
        value = units * price // 1_000
        rows.append([f"{house} {fund}", f"{units / 1_000:,.3f}", _usd(price), _usd(value)])
        invested += value
    cash = rng.randrange(1_100, 60_000)
    closing = invested + cash
    monthly = rng.choice((10_000, 20_000, 25_000, 50_000))
    moved = closing * rng.randint(-60, 80) // 1_000
    income = closing * rng.randint(2, 9) // 1_000
    first = rng.randint(2, 9)
    out = rng.choice((0, 0, 50_000, 100_000)) if closing > 600_000 else 0
    opening = closing - 3 * monthly - moved - income + out
    activity = [["Date", "Description", "Amount"]]
    dated = [
        (
            start.replace(month=start.month + step, day=first),
            "Contribution, pre-authorized",
            monthly,
        )
        for step in range(3)
    ]
    dated.append((end - _days(rng.randint(2, 12)), "Distributions, all funds", income))
    if out:
        dated.append(
            (
                start.replace(month=start.month + 1, day=rng.randint(10, 25)),
                "Withdrawal to chequing account",
                -out,
            )
        )
    activity.extend([_abbr(day, "us"), what, _usd(cents)] for day, what, cents in sorted(dated))
    text = page(
        f"{house} {rng.choice(('Investments', 'Direct Investing', 'Wealth'))} Inc.\n{rng.choice(('Quarterly account statement', 'ACCOUNT STATEMENT', 'Your investment statement'))}\n{_long(start, 'us')} to {_long(end, 'us')}",
        pools.side_by_side(f"{holder}\n{_lines(home)}", pools.columns([["Account", f"{pools.digits(rng, 3)}-{pools.digits(rng, 5)}"], ["Account type", "Tax-Free Savings Account (TFSA)"], ["Currency", "Canadian dollars"]])),
        "Account summary\n" + pools.columns([["Opening value", _usd(opening)], ["Contributions", _usd(3 * monthly)], *([["Withdrawals", _usd(-out)]] if out else []), ["Interest and distributions", _usd(income)], ["Change in market value", _usd(moved)], ["Closing value", _usd(closing)]], align="lr"),
        "What you own\n" + pools.columns([*rows, ["Cash", "", "", _usd(cash)], ["Total", "", "", _usd(closing)]], align="lrrr"),
        "Account activity\n" + pools.columns(activity, align="llr"),
        f"Contributed to this TFSA since January 1: {_usd(3 * monthly * quarter)}",
        maybe(rng, 0.6, "We do not know what you paid into a TFSA at another institution, so we cannot tell you how much room you have left. A withdrawal is added back to your room on January 1 of the next year."),
        maybe(rng, 0.5, f"Please report any error within 45 days. {_phone(rng, 'ca')}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice((f"TFSA statement Q{quarter} {year}", "tfsa", f"account statement {_MONTHS[end.month - 1]} {year}"))))  # fmt: skip


# --- contracts -----------------------------------------------------------------------------


def _pet_adoption(rng: random.Random) -> Doc:
    day = pools.date(rng)
    adopter, home = pools.person(rng, "us"), pools.address(rng, "us")
    site = pools.address(rng, "us")
    shelter = (
        f"{pools.brand(rng, 'us')} {rng.choice(('Animal Shelter', 'Humane Society', 'Pet Rescue'))}"
    )
    dog = rng.random() < 0.6
    breed = rng.choice(("Hound mix", "Terrier mix", "Shepherd mix", "Retriever mix") if dog else ("Domestic shorthair", "Domestic longhair", "Tabby"))  # fmt: skip
    animal, fee = ("dog" if dog else "cat"), rng.randrange(4_000, 27_500, 500)
    promises = [
        f"To give the {animal} fresh water, enough good food, shelter from the weather and company every day.",
        f"To take the {animal} to a licensed veterinarian within {rng.choice((10, 14, 30))} days, and whenever it is sick or hurt, and to pay for that care.",
        f"To follow the city and county rules on licenses{', rabies shots and leashes' if dog else ' and rabies shots'}.",
        f"To keep the {animal} as a companion that lives indoors, {'not as a guard animal and not chained in a yard' if dog else 'not as a mouser in a barn'}.",
        f"Never to sell or give away the {animal}. If they cannot keep it, they will bring it back to the shelter, at any time and for any reason.",
        f"To let someone from the shelter visit, with a day's notice, during the first {rng.choice((6, 12))} months.",
    ]
    text = page(
        f"{shelter}\n{site.street.split(',')[0]}, {site.lines[-1]}\n{pools.phone(rng, 'us')}",
        rng.choice(("ADOPTION AGREEMENT", "PET ADOPTION CONTRACT", f"{animal.upper()} ADOPTION CONTRACT")),
        f"This agreement is made on {_long(day, 'us')} between {shelter} (\"the Shelter\") and the person named below (\"the Adopter\").",
        pools.columns([["Adopter", adopter], ["Address", str(home)], ["Phone", pools.phone(rng, "us")]]),
        "The animal\n" + pools.columns([["Name", rng.choice(("Biscuit", "Pepper", "Juniper", "Waffles", "Olive", "Moose", "Clover"))], ["Breed", breed], ["Sex", rng.choice(("Spayed female", "Neutered male"))], ["Age", f"about {rng.randint(2, 9)} years"], ["Shelter number", f"A{pools.digits(rng, 6)}"]]),
        "The Adopter agrees:\n" + "\n".join(f"{index}. {one}" for index, one in enumerate(rng.sample(promises, rng.randint(4, 6)), 1)),
        f"Health. The Shelter has told the Adopter what it knows about the {animal}, which may not be much. It makes no warranty about the animal's health, age or temper.",
        f"Fee. The Adopter pays an adoption fee of {_usd(fee)}, which covers the first shots and the surgery. It is not refunded if the {animal} comes back after {rng.choice((14, 30))} days.",
        "Breach. If the Adopter breaks this agreement, the Shelter may take the animal back, and the Adopter gives up any claim to it.",
        maybe(rng, 0.5, "This contract is governed by the laws of the state where the Shelter is located. If a court strikes out one part, the rest still binds both parties."),
        f"Adopter: ______________________  Date: __________\n{adopter}",
        f"For the Shelter: ______________________  Date: __________\n{pools.person(rng, 'us')}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice((f"{animal} adoption contract", "adoption agreement", "adoption papers"))))  # fmt: skip


def _self_storage(rng: random.Random) -> Doc:
    day = pools.date(rng)
    storer, home = pools.person(rng, "uk"), _place(rng, "au")
    firm = f"{pools.brand(rng, 'uk')} Self Storage Pty Ltd"
    metres, fee = rng.choice(((3, 9_500), (6, 16_900), (9, 23_500), (18, 38_000)))
    fee += rng.randrange(0, 4_000, 100)
    minimum, notice = rng.choice((1, 1, 3)), rng.choice((7, 14))
    clauses = [
        ("Fees", f"The Storer pays the storage fee in advance on the {_ordinal(rng.randint(1, 28))} of every month. If a fee is more than {rng.choice((5, 7))} days late, the Owner may charge a late fee of {_usd(rng.choice((1_500, 2_000, 2_500)))} and refuse entry to the unit."),
        ("Access", "The Storer may enter the unit during opening hours, uses their own lock and is the only one who holds the key. Anyone who gives the Storer's gate code is treated as sent by the Storer."),
        ("What may not be stored", "Food that can spoil, animals, fuel, gas bottles, explosives, weapons, stolen goods and anything that smells or leaks. Nobody may sleep or run a workshop in the unit."),
        ("Risk and insurance", f"Goods are stored at the Storer's risk. The Storer declares that the goods are worth no more than {_usd(rng.randrange(200_000, 3_000_000, 100_000))} and is responsible for insuring them."),
        ("Unpaid fees", f"If fees remain unpaid for {rng.choice((42, 60))} days, the Owner may, after written notice, open the unit and sell or dispose of the goods to recover what is owed. Any money left over belongs to the Storer."),
        ("Ending the agreement", f"After the minimum period, either party may end this agreement with {notice} days' written notice. The Storer leaves the unit empty, clean and unlocked."),
        ("Changes to the fee", "The Owner may change the storage fee with 28 days' written notice. A Storer who does not accept the change may leave before it starts."),
        ("Privacy", "The site is watched by cameras. The Owner keeps the Storer's details to run this agreement and to answer the police when the law requires it."),
    ]  # fmt: skip
    text = page(
        f"SELF STORAGE AGREEMENT\nAgreement no. {pools.reference(rng)}",
        pools.columns([["Owner", firm], ["ABN", _business_number(rng)], ["Storer", storer], ["Address", _lines(home).replace("\n", ", ")], ["Phone", rng.choice(_AU_MOBILES)], ["Alternate contact", pools.person(rng, "uk")]]),
        "Schedule\n" + pools.columns([["Unit", f"{rng.choice('ABCDE')}{rng.randint(10, 340)}"], ["Size", f"{metres} square metres"], ["Start date", _long(day)], ["Minimum period", f"{minimum} month{'s' if minimum > 1 else ''}"], ["Storage fee", f"{_usd(fee)} a month, including GST"], ["Security deposit", _usd(rng.choice((5_000, 10_000, fee)))]]),
        *(f"{index}. {title}\n{body}" for index, (title, body) in enumerate([*clauses[:6], *(one for one in clauses[6:] if rng.random() < 0.5)], 1)),
        "By signing, the Storer confirms that they have read this agreement and had the chance to ask about it.",
        pools.side_by_side(f"______________________\n{storer}\nStorer\nDate: {_day(day)}", f"______________________\n{pools.person(rng, 'uk')}\nfor {firm}\nDate: {_day(day)}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("storage agreement", "self storage contract", "storage unit"))))  # fmt: skip


def _home_insurance(rng: random.Random) -> Doc:
    insurer = f"{pools.brand(rng, 'uk')} Insurance DAC"
    holder, home = _irish(rng), _place(rng, "ie")
    start = pools.date(rng)
    end = start.replace(year=start.year + 1, day=min(start.day, 28)) - _days(1)
    rebuild, contents = (
        rng.randrange(22_000_000, 62_000_000, 500_000),
        rng.randrange(3_000_000, 9_000_000, 250_000),
    )
    excess = rng.choice((25_000, 30_000, 50_000))
    premium = rng.randrange(29_000, 78_000)
    text = page(
        f"{insurer}\n{rng.choice(('HOME INSURANCE POLICY', 'Home insurance: your policy', 'HOUSEHOLD POLICY'))}",
        "This booklet and the schedule below are one contract between you and us. We agree to insure you for the events described here during the period of insurance, because you have paid the premium and told us the truth in your proposal.",
        "Schedule\n" + pools.columns(
            [
                ["Policy number", pools.reference(rng)],
                ["Policyholder", holder],
                ["Insured address", _lines(home).replace("\n", ", ")],
                ["Period of insurance", f"{_long(start)} to {_long(end)}"],
                ["Buildings sum insured", _eur(rebuild)],
                ["Contents sum insured", _eur(contents)],
                ["Excess, each claim", _eur(excess)],
                ["Premium, including levy", f"{_eur(premium)}, paid"],
            ]
        ),
        "Definitions\nBuildings: the house, its fixtures, garages, sheds, walls, gates and drives.\nContents: furniture, clothes and other belongings that you own or are responsible for.\nUnoccupied: not lived in for more than " + f"{rng.choice((30, 35, 40))} days in a row.",
        "Section 1 - Buildings\nWe pay for damage caused by:\n- fire, smoke, lightning and explosion\n- storm and flood, but not damage to fences, gates and hedges\n- water escaping from a tank, pipe or appliance, but not while the house is unoccupied\n- theft or attempted theft, if someone forced their way in\n- subsidence, but not cracks caused by new buildings settling",
        "Section 2 - Contents\nWe cover the same events inside the home. " + rng.choice((f"We pay up to {_eur(rng.choice((250_000, 300_000)))} for one work of art or piece of jewellery unless it is listed in the schedule.", f"Food in a freezer is covered up to {_eur(rng.choice((50_000, 75_000)))} if the power fails.")),
        "Section 3 - Liability to others\nWe pay what you are legally bound to pay if someone is hurt or their property is damaged because of your home, up to €3,000,000.00 for one accident.",
        maybe(rng, 0.7, "What we never cover\nWear and tear, rot, damp, vermin, war, and damage you cause on purpose."),
        "Making a claim\nTell us within " + rng.choice(("seven", "fourteen", "thirty")) + " days. Report a theft to the Gardaí at once. Do not repair or throw anything away until we have seen it, except to stop further damage.",
        maybe(rng, 0.7, "If the sums insured are too low\nIf rebuilding would cost more than the buildings sum insured, we pay only the same share of the loss."),
        "Cancelling\nYou may cancel within 14 working days of receiving this policy and get the premium back, if you made no claim. After that we return the part that covers the days left.",
        maybe(rng, 0.5, "Law\nIrish law applies to this contract."),
        maybe(rng, 0.6, f"Signed for {insurer}\n{_irish(rng)}, Chief Underwriting Officer"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("home insurance policy", "policy document", f"house insurance {start.year}"))))  # fmt: skip


# --- identity ------------------------------------------------------------------------------


def _resident_letter(rng: random.Random) -> Doc:
    female = rng.random() < 0.5
    (name, father), home = _indian_family(rng, female), _place(rng, "in")
    issued = pools.date(rng)
    born = issued - _days(rng.randint(2_500, 26_000))
    number = _resident_number(rng, 12)
    address = f"{'D/O' if female else 'S/O'} {father}, {home.street}, {home.city}, {home.state} - {home.postcode}"
    text = page(
        "Government of India\nUnique Identification Authority of India",
        f"Enrolment No.: {pools.digits(rng, 4)}/{pools.digits(rng, 5)}/{pools.digits(rng, 5)}",
        f"To\n{name}\n{address}" + maybe(rng, 0.4, f"\nMobile: XXXXXX{pools.digits(rng, 4)}"),
        f"{rng.choice(('Your Aadhaar No.', 'Your Aadhaar number'))}\n{number}" + maybe(rng, 0.7, f"\nVID: {_resident_number(rng, 16)}"),
        maybe(rng, 0.6, "Information\n- It proves who you are. It does not prove citizenship.\n- Check it online by scanning the QR code.\n- Keep your address and mobile number up to date."),
        "- - - - - - - - - - - - - - - - - - - -",
        pools.side_by_side(
            f"Government of India\n{name}\n{rng.choice(('DOB', 'Date of Birth'))}: {_day(born)}\n{'FEMALE' if female else 'MALE'}\n{number}",
            f"Unique Identification Authority of India\nAddress:\n{address}\nIssue date: {_day(issued)}\n{number}",
        ),
        maybe(rng, 0.4, "Signature valid\nDigitally signed by the Unique Identification Authority of India"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("aadhaar", "e-aadhaar", f"aadhaar {name.split()[0]}"))))  # fmt: skip


def _insurance_number_letter(rng: random.Random) -> Doc:
    female = rng.random() < 0.5
    person, home = pools.person(rng, "uk", female), pools.address(rng, "uk")
    day = pools.date(rng)
    # No number has ever begun with QQ, so none of these belongs to anybody.
    number = f"QQ {pools.digits(rng, 2)} {pools.digits(rng, 2)} {pools.digits(rng, 2)} {rng.choice('ABCD')}"
    title = rng.choice(("Ms", "Mrs", "Miss") if female else ("Mr", "Mr", "Mx"))
    text = page(
        pools.side_by_side(f"{title} {person}\n" + "\n".join(home.lines), f"HM Revenue & Customs\nNational Insurance Contributions Office\nDate {_long(day)}\nOur ref {pools.digits(rng, 3)}/{pools.digits(rng, 5)}"),
        f"Dear {title} {person.split()[-1]}",
        rng.choice(("Your National Insurance number", "Confirmation of your National Insurance number")),
        rng.choice(("You asked us to confirm your National Insurance number.", "We have registered you for National Insurance.", "Thank you for your application for a National Insurance number.")) + f" It is\n\n{number}",
        "This number is yours for life. It stays the same if you marry, change your name or go to live in another country.",
        "Give it to\n- your employer, when you start a job\n- us, if you work for yourself\n- your local council, if you ask for help with your rent\n- the electoral office, when you register to vote",
        maybe(rng, 0.6, "Do not give it to anyone who does not need it. Someone who knows it could pretend to be you."),
        maybe(rng, 0.5, "We no longer send plastic cards. Keep this letter: it is the record of your number."),
        f"Yours {rng.choice(('sincerely', 'faithfully'))}\n\n{pools.person(rng, 'uk')}\nCustomer Service Manager",
    )  # fmt: skip
    if rng.random() < 0.5:
        text = noise.ocr_noise(text, rng, 0.01)
    return Doc(text, pools.filename(rng, _EN, rng.choice(("NI number letter", "national insurance number", "hmrc letter"))))  # fmt: skip


def _zone_digit(field: str) -> int:
    """The check digit that a machine readable zone asks of `field`."""
    total = 0
    for index, char in enumerate(field):
        value = 0 if char == "<" else int(char, 36)
        total += value * (7, 3, 1)[index % 3]
    return total % 10


def _resident_card(rng: random.Random) -> Doc:
    female = rng.random() < 0.5
    person = pools.person(rng, "uk", female)
    given, family = person.split()[0].upper(), person.split()[-1].upper()
    issued = pools.date(rng)
    expires = issued.replace(year=issued.year + 5, day=min(issued.day, 28))
    born = issued - _days(rng.randint(6_600, 27_000))
    since = max(born, issued - _days(rng.randint(30, 5_000)))
    code, country = rng.choice((("GBR", "UNITED KINGDOM"), ("IRL", "IRELAND"), ("AUS", "AUSTRALIA"), ("NZL", "NEW ZEALAND"), ("ZAF", "SOUTH AFRICA"), ("JAM", "JAMAICA"), ("USA", "UNITED STATES")))  # fmt: skip
    client = pools.digits(rng, 8)
    document = f"{rng.choice(('RA', 'PA'))}{pools.digits(rng, 7)}"

    def wrong(field: str) -> str:
        return str((_zone_digit(field) + rng.randint(1, 9)) % 10)

    birth, expiry, sex = f"{born:%y%m%d}", f"{expires:%y%m%d}", "F" if female else "M"
    top = f"CACAN{document}{wrong(document)}".ljust(30, "<")
    middle = f"{birth}{wrong(birth)}{sex}{expiry}{wrong(expiry)}{code}".ljust(29, "<")
    middle += wrong(top[5:] + middle[:7] + middle[8:15] + middle[18:])
    zone = [top, middle, f"{family.replace(chr(39), '')}<<{given}".ljust(30, "<")]
    text = page(
        "GOVERNMENT OF CANADA\nGOUVERNEMENT DU CANADA\nPERMANENT RESIDENT CARD\nCARTE DE RÉSIDENT PERMANENT",
        "\n".join(
            (
                f"Name / Nom\n{family},\n{given}",
                f"ID No / No ID   {client[:4]}-{client[4:]}",
                f"Date of birth / Date de naissance   {_card_day(born)}",
                f"Sex / Sexe   {sex}   Nationality / Nationalité   {code}",
                f"Expiry / Expiration   {_card_day(expires)}",
            )
        ),
        maybe(rng, 0.6, f"Resident since / Résident depuis   {_card_day(since)}\nCountry of birth / Pays de naissance   {country}"),
        maybe(rng, 0.7, "\n".join(zone)),
    )  # fmt: skip
    return Doc(noise.ocr_noise(text, rng, rng.uniform(0.01, 0.03)), pools.filename(rng, _EN, rng.choice(("PR card", "permanent resident card", "pr card front and back"))))  # fmt: skip


def _card_day(day: dt.date) -> str:
    return f"{day.day:02d} {_MONTHS[day.month - 1][:3].upper()} {day.year}"


# --- manuals -------------------------------------------------------------------------------


def _bicycle_manual(rng: random.Random) -> Doc:
    brand = pools.brand(rng, "us")
    model = rng.choice(("Commuter 7", "Trail 21", "City Step-Through", "Gravel One", "Junior 20"))
    front, rear = rng.choice(((40, 50), (45, 55), (60, 70)))
    sections = [
        ("Before every ride", ["Squeeze each tire. If it gives easily, pump it up.", "Pull both brake levers. They must stop short of the handlebar.", "Lift the front wheel and give it a firm tap from above. It must not move in the fork.", "Look for loose bolts, frayed cables and anything hanging near the spokes."]),
        ("Setting the seat height", ["Sit on the bike next to a wall and put one heel on the pedal at its lowest point.", "Your leg should be almost straight. Raise or lower the post until it is.", "Do not raise the post past the line stamped on it.", "Tighten the clamp and try to twist the seat. If it turns, tighten it more."]),
        ("Removing the front wheel", ["Open the brake so that the tire can pass between the pads.", "Flip the quick-release lever to OPEN and unscrew the nut a few turns.", "Lift the bike and let the wheel drop out.", "When you put it back, close the lever firmly. It should leave a mark on your palm.", "Close the brake again. People forget this one."]),
        ("Adjusting the gears", ["Shift to the smallest cog and turn the pedals by hand.", "If the chain is slow to climb, turn the barrel adjuster a quarter turn counterclockwise.", "If it jumps two cogs, turn it back a quarter turn.", "Repeat for every gear."]),
        ("Cleaning and oiling the chain", ["Wipe the chain with a dry rag while you turn the pedals backward.", "Put one drop of oil on each roller.", "Wait five minutes and wipe off what is left. Dirt sticks to extra oil."]),
        ("Fixing a flat", ["Take the wheel off and pry one side of the tire over the rim with two levers.", "Pull out the tube and find the hole. Run a finger inside the tire to find what made it.", "Patch or replace the tube, put a little air in it and tuck it back.", "Push the tire over the rim with your thumbs, not with the levers."]),
    ]  # fmt: skip
    chosen = [sections[0], *sorted(rng.sample(sections[1:], rng.randint(3, 5)), key=sections.index)]
    text = page(
        f"{brand} Bicycles\n{model}\n{rng.choice(('OWNER’S MANUAL', 'Owner’s Manual', 'Bicycle Owner’s Manual'))}",
        rng.choice(("Read this manual before the first ride, and read it to your child if the bike is for a child.", "Keep this manual for as long as you own the bike, and pass it on with the bike.")),
        maybe(rng, 0.7, "WARNING: Riding a bicycle can hurt or kill you even if you do everything right. Wear a helmet, use lights after dark and never ride with a part you know is broken."),
        *(f"{title}\n" + "\n".join(f"{index}. {step}" for index, step in enumerate(steps, 1)) for title, steps in chosen),
        "Tire pressure\n" + pools.columns([["Rider's weight", "Front", "Rear"], ["Under 150 lb", f"{front} psi", f"{rear} psi"], ["150 lb or more", f"{front + 10} psi", f"{rear + 10} psi"]], align="lrr"),
        maybe(rng, 0.8, "Maintenance schedule\n" + pools.columns([["Every week", "Tire pressure, brakes"], ["Every month", "Chain, bolts, spokes"], ["Every year", "Full tune-up at a bicycle shop"]])),
        maybe(rng, 0.6, f"Limited warranty\nThe frame is covered for {rng.choice((5, 10))} years and the parts for one. Crashes, jumps and rust are not covered. The serial number is under the pedals: write it here ________________."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice((f"{brand} owners manual", "bike manual", f"{model} manual"))))  # fmt: skip


def _barbecue_manual(rng: random.Random) -> Doc:
    brand, burners = pools.brand(rng, "uk"), rng.randint(2, 6)
    gap, wait = rng.choice((250, 450, 600)), rng.choice((5, 10))
    problems = rng.sample((("Burner will not light", "Check that the bottle is not empty and that the valve is open. Light it with a match through the side hole."), ("Yellow flame", "The burner is blocked. Clean the holes with a wire brush."), ("Low flame on all burners", "Turn everything off, disconnect the hose, wait one minute and connect it again."), ("Flare-ups", "Too much fat. Turn the burner down and empty the drip tray."), ("Smell of gas", "Close the bottle at once. Do not light anything until you find the leak.")), rng.randint(3, 5))  # fmt: skip
    text = page(
        f"{brand}\n{burners}-burner gas barbecue, model BG{burners}{pools.digits(rng, 2)}\n{rng.choice(('Assembly, use and care', 'INSTRUCTIONS FOR USE', 'Operating instructions'))}",
        "FOR OUTDOOR USE ONLY",
        "Safety\n" + "\n".join(rng.sample(("- Never use the barbecue in a garage, a tent, a caravan or on an enclosed balcony.", f"- Keep it at least {gap} mm from walls, fences and anything that burns.", "- Stand the gas bottle upright, beside the barbecue and never under it.", "- Do not leave it alone while it is alight. Keep children and pets away.", "- Do not move it while it is hot."), rng.randint(3, 5))),
        "Connecting the gas bottle\n1. Turn all control knobs to OFF.\n2. Check that the rubber ring on the hose is there and is not cracked.\n3. Screw the regulator to the bottle by hand. Do not use a spanner.\n4. Open the valve one turn and brush soapy water over each joint. Bubbles mean a leak: close the valve and do not light the barbecue.",
        f"Lighting\n1. Open the lid. Lighting it with the lid closed can cause an explosion.\n2. Push the left knob in and turn it to HIGH until you hear a click.\n3. Look through the plate to see that the burner is alight.\n4. If it does not light in five seconds, turn it off, wait {wait} minutes and try again.\n5. Light the other burners from left to right.",
        f"First use\nWash the plates in warm soapy water, dry them and wipe them with cooking oil. Run all burners on high for {rng.choice((15, 20, 30))} minutes to burn off the coating.",
        "After cooking\n1. Close the valve on the bottle and let the gas in the hose burn away.\n2. Turn all knobs to OFF.\n3. Scrape the plates while they are warm and wipe on a thin film of oil.\n4. Empty the drip tray. When the barbecue is cold, put the cover on.",
        "Problems\n" + pools.columns([[name, fix] for name, fix in problems]),
        maybe(rng, 0.6, "Specifications\n" + pools.columns([["Gas", "LPG, 2.75 kPa"], ["Consumption", f"{burners * rng.choice((12, 14, 16))} MJ/h"], ["Cooking area", f"{burners * 21 + 14} x 48 cm"], ["Weight", f"{burners * 9 + 17} kg"]])),
        maybe(rng, 0.6, "Replace the hose every five years, or sooner if it looks cracked. A licensed gas fitter must do any change from bottled to natural gas."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice((f"{brand} bbq manual", "barbecue instructions", f"BG{burners} manual"))))  # fmt: skip


def _campus_vpn(rng: random.Random) -> Doc:
    uni = f"University of {pools.brand(rng, 'uk')}"
    system = rng.choice(("Windows", "Mac", "Windows and Mac"))
    client = rng.choice(("SecureLink", "CampusConnect", "TunnelBox"))
    day = pools.date(rng)
    text = "\n".join(
        line
        for line in (
            f"{uni} - {rng.choice(('IT Services', 'Information Services', 'Digital Services'))}",
            f"{rng.choice(('How to connect to the VPN from home', 'Using the university VPN', 'VPN set-up guide'))} ({system})",
            maybe(rng, 0.7, f"Last updated {_long(day)}"),
            "Who needs this",
            "You need the VPN to open library databases, shared drives and the student records system when you are not on campus. You do not need it for email or for the course pages.",
            "Before you start",
            f"You need your university username and password, and your phone with the sign-in app already set up. If you have a new phone, visit the {rng.choice(('help desk in the library', 'service desk'))} first.",
            "Step 1. Install the program",
            f"Go to the software page and download {client} for your computer. Open the file and accept what it suggests. Restart the computer if it asks you to.",
            "Step 2. Add the connection",
            f"Open {client}, choose Add and type the address you find on the software page. In Group, choose {rng.choice(('Students or Staff', 'Main campus', 'All university'))}. Click Save.",
            "Step 3. Sign in",
            "Click Connect. Type your username without the part after the @ sign, then your password. Your phone will show a number: enter it on the computer within a minute.",
            "Step 4. Check that it works",
            f"The {client} icon turns green. Open a library database from the usual link. If it asks you to pay for an article, you are not connected.",
            "Step 5. Disconnect",
            "Click the icon and choose Disconnect when you finish. The VPN closes by itself after " + rng.choice(("eight", "ten", "twelve")) + " hours.",
            "If something goes wrong",
            maybe(rng, 0.8, "Wrong password: sign in to your email first. If that fails too, reset the password and wait fifteen minutes."),
            "No message on the phone: open the sign-in app yourself and pull down to refresh.",
            maybe(rng, 0.7, "It connects and then drops: turn off any other VPN, and try your phone's hotspot to find out whether your home router is blocking it."),
            maybe(rng, 0.6, "Printing at home stops while you are connected. Disconnect, print, and connect again."),
            rng.choice((f"Still stuck? Call {pools.phone(rng, 'uk')}, Monday to Friday, 08:30 to 17:30.", "Still stuck? Open a ticket with the exact words of the error, or a screenshot.")),
        )
        if line
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("vpn guide", "how to connect to vpn", f"vpn {system}")), "docx"))  # fmt: skip


# --- reading -------------------------------------------------------------------------------

_MEMOIR_CHAPTERS = (
    (
        "The House at the Turn",
        "I was born in the room over the forge, in the year of the big wind, or so I was told, and it was years before I learned that there had been no wind worth mentioning. My mother liked an event to have weather. If a cousin emigrated it was raining, and if he came home the sun had split the stones.",
        "The house stood where the road turned for {town}, so that nobody could pass without slowing, and nobody who slowed was let go without tea. I have met people in three countries who remember that kitchen. None of them remembers me in it, which is fair, as I was generally under the table with the dog.",
    ),
    (
        "My Father's Ledger",
        'My father shod horses for forty years and was paid for perhaps thirty of them. He kept the accounts in a long green book, in pencil, and when a man died he rubbed out what was owed. "You can\'t send a bill to a widow," he said. My mother said that you could if you had seven children, but she never took the pencil from him.',
        "After he was gone we found the book behind the bellows. Half the pages were grey from the rubbing. My brother wanted to burn it. I have it here beside me as I write, and I can still make out a few of the names if I tilt it to the window.",
    ),
    (
        "The Master",
        "Master {master} had one eye that looked at you and another that looked at the clock, and we never knew which to be afraid of. He taught us long division, the rivers of Europe and how to sit still. I have forgotten the rivers.",
        "Yet it was he who lent me the first book I was ever let take home. He wrapped it in a page of the newspaper and told me to bring it back clean, and to bring back the newspaper too. I read both of them twice. I date everything that came after from that walk home, with the parcel inside my coat and the rain coming sideways off the bog.",
    ),
    (
        "The Boat Train",
        "They all came to see me off, and it would have been easier if they had not. My mother gave me a cake that weighed as much as the suitcase. My father shook my hand, which he had never done before, and then did not seem to know how to give it back.",
        "On the boat a man from {town} played the melodeon until he was sick, and a girl I did not know slept on my shoulder as far as Holyhead. In the morning she thanked me and asked me my name. I told her. It was the first time I had said it to anybody who did not already know whose son I was.",
    ),
    (
        "Coming Back",
        "I had the speech ready since Crewe. I would say that I was only passing. But there was nobody at the turn to say it to, only a new road, very straight, that went by the gable without slowing at all.",
        'A child came out and asked me was I lost. I said I was looking for the forge. "There\'s no forge," the child said, with great patience, the way you would speak to a foreigner. Then, because the manners of a place outlast its walls, I was asked in for tea.',
    ),
)


def _memoir(rng: random.Random) -> Doc:
    title = rng.choice(
        ("The Turn of the Road", "Under the Table with the Dog", "A Page from the Green Book")
    )
    author = _irish(rng)
    town = rng.choice(("Kilcorran", "Ballinreagh", "Drumsallagh", "Knockavilla Cross"))
    master = rng.choice(("Tuohy", "Hession", "Halpin", "Costigan"))
    begin = rng.randint(0, 2)
    chapters = _MEMOIR_CHAPTERS[begin : begin + rng.randint(2, 3)]
    year = pools.date(rng).year
    text = page(
        f"{title.upper()}\n\n{rng.choice(('A memoir', 'Recollections', 'Memories of a childhood'))}\n\nby {author}",
        maybe(rng, 0.6, f"{pools.brand(rng, 'uk')} Press\nFirst published {year}"),
        maybe(rng, 0.5, rng.choice(("To the memory of my parents, who would have denied most of this", "For my grandchildren, who asked"))),
        maybe(rng, 0.7, "CONTENTS\n" + pools.columns([[f"{index}. {name}", str(index * 17 - rng.randint(8, 16))] for index, (name, _, _) in enumerate(_MEMOIR_CHAPTERS, 1)], align="lr")),
        *(f"CHAPTER {begin + index}\n{name}\n\n{first.format(town=town, master=master)}\n\n{second.format(town=town, master=master)}" for index, (name, first, second) in enumerate(chapters, 1)),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice((title, f"{title} {author}", "memoir")), rng.choice(("pdf", "txt"))))  # fmt: skip


def _patient_booklet(rng: random.Random) -> Doc:
    trust = f"{pools.brand(rng, 'uk')} Hospitals NHS Foundation Trust"
    joint = rng.choice(("knee", "hip"))
    day = pools.date(rng)
    where = (
        "The ends of the thigh bone and the shin bone"
        if joint == "knee"
        else "The ball at the top of the thigh bone and the socket it turns in"
    )
    sections = [
        ("Why joints wear out", f"{where} are capped with a layer of cartilage, as smooth as wet ice. With age, injury or plain bad luck this layer thins and breaks. Bone then rubs on bone. Some people feel a dull ache on the stairs; others are woken by it at three in the morning. An X-ray shows how worn the joint is, but it cannot show how much it hurts, and it is the pain that matters when you decide."),
        ("What the operation can and cannot do", f"The surgeon removes the damaged surfaces and fits new ones made of metal and hard plastic. About nine people in ten say that they have much less pain a year later. Fewer say that the {joint} feels like the one they were born with. Most people walk, swim and cycle again. Running and heavy digging are another matter, and it is better to know that now."),
        ("The risks, in plain numbers", f"Out of a hundred people who have this operation, about one gets a deep infection, and two or three get a blood clot in the leg. Around one in twenty needs a second operation within {rng.choice(('ten', 'fifteen'))} years. The risk is higher if you smoke, if your diabetes is badly controlled or if you are very overweight, and all three can be improved before the day comes."),
        ("The days in hospital", f"Nobody stays in bed for a week any more. You will probably stand on the new {joint} on the afternoon of the operation, held on both sides and surprised at yourself. The first two nights are the worst. After that most people measure progress in small things: reaching the bathroom, putting on a sock, managing the stairs with one hand."),
        ("The long middle", "Friends expect you to be better after a month. You will not be. Swelling comes and goes for half a year, sleep is poor, and many people feel low around the sixth week, when the visitors have stopped and the ache has not. This is common and it passes. Those who did well told us that they walked a little every day and stopped comparing themselves with the neighbour."),
        ("Is it the right time?", "Some patients wait too long and lose strength that never quite returns. Others hurry and then wonder whether a year of exercise would have done. There is no perfect moment. A useful question is what the joint has taken away from you, and whether you still go out as often as you did last spring."),
    ]  # fmt: skip
    chosen = [sections[0], *sorted(rng.sample(sections[1:], rng.randint(3, 5)), key=sections.index)]
    text = page(
        f"{trust}\nPatient information",
        f"{rng.choice((f'Your new {joint}', f'Living with a worn {joint}', f'A new {joint}: what to expect'))}\nA booklet for patients and their families",
        maybe(rng, 0.8, "In this booklet\n" + pools.columns([[title, str(index * 3 + rng.randint(0, 2))] for index, (title, _) in enumerate(chosen, 1)], align="lr")),
        rng.choice((f"People who come to our clinic often tell us that they read a great deal about {joint} replacement and understood very little of it. This booklet is an attempt to do better. It was written by two nurses and a surgeon, and rewritten by eleven patients.", f"This booklet describes what it is like to have a {joint} replaced. It does not take the place of a talk with your surgeon, but it may help you to arrive with better questions.")),
        *(f"{title}\n{body}" for title, body in chosen),
        maybe(rng, 0.7, f"In their own words\n\"{rng.choice(('I was back on my allotment in June. Slowly, and with a stool, but I was there.', 'I wish someone had told me about the sixth week. So I am telling you.'))}\"\n{pools.person(rng, 'uk').split()[0]}, {rng.randint(58, 84)}"),
        maybe(rng, 0.7, f"Published {pools.date_text(day, 'uk', 'month')}. To be reviewed in {day.year + 3}. Also available in large print."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice((f"{joint} replacement booklet", "patient information", f"your new {joint}"))))  # fmt: skip


def _policy_brief(rng: random.Random) -> Doc:
    author, year = pools.person(rng, "uk"), pools.date(rng).year
    centre = f"{pools.brand(rng, 'uk')} {rng.choice(('Institute', 'Centre for Public Policy', 'Policy Forum'))}"
    towns, hours = rng.randint(14, 42), rng.choice(("two", "three", "four"))
    share, cost = rng.randint(28, 46), rng.randint(18, 41)
    text = page(
        f"{centre}\nPOLICY BRIEF {rng.randint(3, 60)} | {rng.choice(('Rural Canada', 'Transport and Communities'))}",
        f"{rng.choice(('After the Last Bus', 'No Way to Town', 'The Missing Ride'))}\n{rng.choice(('How small places can get around again', 'Public transport where there is no public transport'))}",
        f"{author}\n{rng.choice(_MONTHS)} {year}",
        "Summary\n" + "\n".join(
            (
                "- When long-distance bus companies left the Prairies and the Maritimes, nothing took their place in most towns with fewer than 5,000 people.",
                f"- In the {towns} communities we studied, {share}% of adults over 65 had missed a medical appointment in the past year for want of a ride.",
                "- Shared rides booked by telephone cost less per trip than a scheduled bus once a route carries fewer than eight passengers a day.",
                "- Provinces should fund rides by region, not by town, and pay for the first five years rather than the first one.",
            )
        ),
        "The problem\n" + f"A town can lose its bus in an afternoon. A notice goes up in the gas station, the last coach leaves half empty, and from then on every errand is a question of who is driving. For people with a car this is a nuisance. For the others the map shrinks. Interviewees spoke of travelling {hours} hours, on a neighbour's schedule, for a ten-minute appointment.",
        "The gap is not only a matter of comfort. Clinics told us that missed appointments cost them staff time that they cannot get back, and two employers had moved a night shift because workers could not get home from it.",
        "What has been tried\n" + rng.choice(("Vans driven by volunteers are cheap and well loved, and they depend on three or four people. When one of them retires, the service often goes too.", "Several regions pay taxis to run a fixed route at a bus fare. Riders like it. The bill, however, rises with every passenger, so success is punished.")) + f" The most promising model we found pools the vehicles that already exist: the school van, the seniors' home minibus and the hospital shuttle, which between them sit still for more than half of the day. Sharing them brought the cost of a trip down to about ${cost}.",
        maybe(rng, 0.7, f"Figure 1. Average cost of a one-way trip\nScheduled bus: ${cost * 3}    Taxi at bus fare: ${cost * 2}    Pooled vans: ${cost}"),
        "What governments should do\n1. Pay by the region. One dispatcher can serve thirty towns; thirty dispatchers cannot serve anyone.\n2. Commit for five years. No one buys a van on a one-year grant.\n3. Fix the insurance rules that keep a school van in its garage every evening and all summer.\n4. Count the trips that people do not make, not only those they do.",
        maybe(rng, 0.7, "Conclusion\nNone of this requires new technology. A telephone, a shared calendar and a driver who knows the roads will do. What is missing is somebody whose job it is to put them together."),
        maybe(rng, 0.6, f"About the author\n{author} is a research associate at the {centre}. The interviews were held between {rng.choice(('May and October', 'March and August'))} {year - 1}. The views are the author's own."),
        maybe(rng, 0.5, f"Notes\n1. Interview, clinic manager, {rng.randint(2, 28)} {rng.choice(_MONTHS[4:8])} {year - 1}.\n2. Cost figures include wages, fuel and insurance, and leave out the price of the vehicles."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("policy brief rural transit", f"policy brief {year}", "rural transportation"))))  # fmt: skip


# --- triage --------------------------------------------------------------------------------


def _vehicle_inspection(rng: random.Random) -> Doc:
    day = _weekday(pools.date(rng))
    passed = rng.random() < 0.75
    letters = "ABCDEFGHJKLMNOPRSTUVWXY"
    # The two digits tell the half-year of registration: 27 to 50 have not come yet.
    plate = f"{''.join(rng.choices(letters, k=2))}{rng.randint(28, 49)}{''.join(rng.choices(letters, k=3))}"
    # Vehicle identification numbers leave out I, O and Q, so one with a Q belongs to no car.
    vin = (
        "Q" + "".join(rng.choices("ABCDEFGHJKLMNPRSTUVWXYZ0123456789", k=10)) + pools.digits(rng, 6)
    )
    miles = rng.randint(24_000, 128_000)
    history, before = [], miles
    for back in range(1, rng.randint(2, 4)):
        before -= rng.randint(3_000, 9_500)
        history.append(
            f"{max(before, 900):,} miles   {_day(_weekday(day - _days(365 * back + rng.randint(1, 20))))}"
        )
    advice = rng.sample(("Nearside front tyre has little tread left", "Brake pads wearing thin, front", "Oil leak, not excessive", "Slight play in a steering joint, offside", "Windscreen chipped outside the driver's view", "Exhaust corroded but sound"), rng.randint(1, 3))  # fmt: skip
    faults = rng.sample(("Headlamp aim too high, offside", "Brake disc insecure, nearside rear", "Seat belt does not lock, driver", "Tyre below 1.6 mm, offside rear", "Suspension spring broken, nearside front"), rng.randint(1, 2))  # fmt: skip
    site = pools.address(rng, "uk")
    garage = f"{pools.brand(rng, 'uk')} {rng.choice(('Garage', 'Motors', 'Autocentre'))}"
    text = page(
        rng.choice(("MOT certificate", "MOT CERTIFICATE")) if passed else rng.choice(("Refusal of an MOT certificate", "MOT: FAIL")),
        pools.columns([["Vehicle identification number", vin], ["Registration number", plate], ["Country of registration", "GB"], ["Make and model", rng.choice(("KESTREL 1.4 HATCH", "CALDER ESTATE", "MARLOW CITY", "HOLLIS 2.0 DIESEL"))], ["Vehicle category", "M1"], ["Mileage", f"{miles:,} miles"]]),
        "Mileage history\n" + "\n".join(history),
        f"Result: {'Pass' if passed else 'Fail'}",
        "" if passed else "Repair immediately (major defects)\n" + "\n".join(f"- {one}" for one in faults),
        "Monitor and repair if necessary (advisories)\n" + "\n".join(f"- {one}" for one in advice),
        pools.columns([["Date of inspection", _day(day)], ["Expiry date", _day(day.replace(year=day.year + 1, day=min(day.day, 28)) - _days(1))]]) if passed else f"Date of inspection    {_day(day)}\nThe vehicle must be repaired and checked again before it is used on the road.",
        f"Inspected at\n{garage}, {site.street.split(', ')[-1]}, {site.city} {site.postcode}\nStation V{pools.digits(rng, 6)}\nInspector {pools.person(rng, 'uk').upper()}",
        f"MOT number {pools.digits(rng, 4)} {pools.digits(rng, 4)} {pools.digits(rng, 4)}",
        maybe(rng, 0.6, "This certificate does not guarantee that the vehicle is roadworthy for the next year. It describes what the inspector saw on the day."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("mot", f"MOT {plate}", "mot certificate"))))  # fmt: skip


def _admission_offer(rng: random.Random) -> Doc:
    uni, home = f"{pools.brand(rng, 'uk')} University", _place(rng, "au")
    applicant = pools.person(rng, "uk")
    year = rng.randint(2020, 2026)
    sent = _weekday(dt.date(year - 1, rng.randint(8, 11), rng.randint(1, 28)))
    course, length = rng.choice((("Bachelor of Nursing", 3), ("Bachelor of Commerce", 3), ("Master of Data Science", 2), ("Bachelor of Civil Engineering (Honours)", 4), ("Master of Social Work", 2), ("Graduate Diploma in Education", 1)))  # fmt: skip
    begins = dt.date(year, 2, 19) + _days((0 - dt.date(year, 2, 19).weekday()) % 7)
    conditions = rng.sample(("Send us a certified copy of your final results.", "Show an overall score of 6.5 or better in an English exam taken in the last two years.", "Send a copy of the photo page of your passport.", "Complete a police check before your first placement."), rng.randint(1, 3))  # fmt: skip
    text = page(
        f"{uni}\nAdmissions Office\n{_lines(home)}",
        f"{_long(sent)}\n\nStudent ID: {pools.digits(rng, 8)}\n{applicant}",
        rng.choice(("OFFER OF ADMISSION", "Letter of offer", "Your offer of a place")),
        f"Dear {applicant.split()[0]}",
        f"Congratulations! I am pleased to offer you a place at {uni}. {'This offer is conditional: please read what we still need from you.' if rng.random() < 0.6 else 'Your marks were well above what the course asks for, and we hope that you will join us.'}",
        "Your course\n" + pools.columns([["Course", course], ["Campus", home.city], ["Teaching begins", _long(begins)], ["Length", f"{length} year{'s' if length > 1 else ''}, full time"], ["Credit for earlier study", rng.choice(("None", f"{rng.choice((12, 24))} units"))], ["Fee in the first year, estimate", _usd(rng.randrange(1_450_000, 4_600_000, 10_000))]]),
        "What we still need\n" + "\n".join(f"- {one}" for one in conditions),
        f"How to reply\nLog in to the applicant portal and choose Accept or Decline by {_long(_weekday(sent + _days(rng.randint(21, 40))))}. If we do not hear from you, the place goes to the next person on the list. The student agreement, with the fees and the refund rules, will be sent to you only after you accept.",
        maybe(rng, 0.7, f"Orientation week starts on {_long(begins - _days(7))}. Try to arrive a few days earlier: rooms near campus go quickly."),
        maybe(rng, 0.5, "If your plans have changed, you may ask to start a semester later. Do that before you accept."),
        f"Yours sincerely\n\n{pools.person(rng, 'uk')}\n{rng.choice(('Director of Admissions', 'Academic Registrar'))}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("offer letter", "letter of offer", f"{uni} offer"))))  # fmt: skip


def _exam_timetable(rng: random.Random) -> Doc:
    year = rng.randint(2019, 2026)
    school = f"{pools.brand(rng, 'uk')} {rng.choice(('Community School', 'Secondary School', 'College'))}"
    day = dt.date(year, 2, 1) + _days((0 - dt.date(year, 2, 1).weekday()) % 7)
    papers = [
        "English Paper 1",
        "English Paper 2",
        "Maths Paper 1",
        "Maths Paper 2",
        "Irish Paper 1",
        "Irish Paper 2",
    ]
    others = rng.sample(("Biology", "Chemistry", "Physics", "Geography", "History", "French", "Business", "Accounting", "Home Economics", "Agricultural Science", "Construction Studies", "Art", "Music"), rng.randint(6, 9))  # fmt: skip
    subjects = papers + others
    rng.shuffle(subjects)
    for one, two in zip(papers[::2], papers[1::2], strict=True):  # paper 1 is sat before paper 2
        early, late = subjects.index(one), subjects.index(two)
        if early < late:  # the list is emptied from its end
            subjects[early], subjects[late] = two, one
    rows = [["Day", "Morning 9:30", "Afternoon 1:50"]]
    while subjects:
        first = subjects.pop()
        second = subjects.pop() if subjects else "Free"
        rows.append(
            [
                f"{_WEEKDAYS[day.weekday()][:3]} {day.day} {_MONTHS[day.month - 1][:3]}",
                f"{first} (until {rng.choice(('11:30', '12:00', '12:20', '12:50'))})",
                f"{second}{'' if second == 'Free' else ' (until ' + rng.choice(('3:50', '4:20', '4:50')) + ')'}",
            ]
        )
        day = _weekday(day + _days(1))
    text = page(
        f"{school}\n{rng.choice(('Leaving Certificate Mock Examinations', 'LEAVING CERT MOCKS', 'Sixth Year Pre-Leaving Examinations'))} {year}\nTIMETABLE",
        pools.columns(rows),
        "\n".join(
            (
                f"All papers are in the {rng.choice(('sports hall', 'gym', 'concert hall'))} unless your teacher tells you otherwise.",
                "Be in your seat ten minutes before the start. Nobody may leave in the first thirty minutes.",
                "Phones and smart watches stay in your locker.",
            )
        ),
        maybe(rng, 0.6, f"Ordinary Level papers finish {rng.choice((20, 30))} minutes earlier. Students with extra time sit in Room {rng.randint(4, 32)}."),
        maybe(rng, 0.5, "There are no normal classes for sixth years on these days. Supervised study is open until 6:00."),
        maybe(rng, 0.5, f"Two exams at the same time? See {_irish(rng)} before Friday."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice((f"mock timetable {year}", "exam timetable", "LC mocks"))))  # fmt: skip


def _tide_table(rng: random.Random) -> Doc:
    year, month = rng.randint(2019, 2026), rng.randint(1, 12)
    start = dt.date(year, month, 1)
    port = f"{rng.choice(('Port', 'Port', 'Bay of'))} {pools.brand(rng, 'uk')}"
    now, high, middle = rng.randint(20, 360), rng.random() < 0.5, rng.uniform(1.6, 2.2)
    spring, reach = rng.uniform(0, 14.7), rng.uniform(1.0, 1.5)
    rows = [["Date", "", *("Time", "m") * 4]]
    day = start
    while day.month == month:
        cells = [f"{day.day:2d}", _WEEKDAYS[day.weekday()][:2]]
        away = abs((day.day - spring) % 14.7 - 7.35) / 7.35  # one at springs, nought at neaps
        while now < 1440:
            swing = reach * (0.65 + 0.35 * away) + rng.uniform(-0.05, 0.05)
            cells += [_minutes(now), f"{middle + swing if high else middle - swing:.1f}"]
            now, high = now + rng.randint(362, 384), not high
        now -= 1440
        rows.append(cells)
        day += _days(1)
    text = page(
        f"{rng.choice(('TIDE TABLES', 'Tide predictions', 'Tide timetable'))}\n{port}, New Zealand\n{_MONTHS[month - 1]} {year}",
        maybe(rng, 0.7, f"Lat. {rng.randint(35, 46)}°{rng.randint(0, 59):02d}'S  Long. {rng.randint(168, 177)}°{rng.randint(0, 59):02d}'E"),
        "Times and heights of high and low water, in metres above chart datum",
        pools.columns(rows, align="llrrrrrrrr", gap=2),
        rng.choice(("Times are New Zealand standard time. Add one hour when daylight saving is in force.", "Daylight saving has already been added where it applies.")),
        maybe(rng, 0.7, "Strong wind and low pressure can raise the sea well above these heights. The bar is most dangerous on an outgoing tide."),
        maybe(rng, 0.5, rng.choice(("Printed for the Boating Club. Not for navigation.", "Pin this up in the shed, not on the bridge: use the official chart for navigation."))),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice((f"tides {_MONTHS[month - 1]} {year}", "tide table", f"tide tables {year}"))))  # fmt: skip


def _product_recall(rng: random.Random) -> Doc:
    day = _weekday(pools.date(rng))
    firm = pools.brand(rng, "us")
    product, hazard, fix, about = rng.choice(
        (
            ("Ceramic Space Heaters", "The cord can overheat where it enters the heater, posing fire and burn hazards.", "Refund", "The heaters are white, about ten inches tall and have two dials on the front."),
            ("Children's Bunk Beds", "The ladder can come away from the upper bed, posing a fall hazard.", "Repair", "The beds are made of pine, were sold in natural and gray, and have a ladder with four steps."),
            ("Glass Baking Dishes", "The dish can shatter as it cools, posing a laceration hazard.", "Replace", "The dishes are clear, measure nine by thirteen inches and came with a blue plastic lid."),
            ("Electric Scooters", "The front wheel can lock while riding, posing fall and injury hazards.", "Repair", "The scooters are black and fold at the base. The model name is printed on the deck."),
            ("Infant Sleep Sacks", "The zipper pull can detach, posing a choking hazard to babies.", "Refund", "The sacks are cotton, were sold in three sizes and have stars or whales printed on them."),
        )
    )  # fmt: skip
    units, reports = rng.randrange(2_000, 240_000, 500), rng.randint(12, 160)
    since = rng.randint(1, 3)
    text = page(
        maybe(rng, 0.7, "United States\nConsumer Product Safety Commission"),
        f"{firm} Recalls {product} Due to {rng.choice(('Safety', 'Injury'))} Hazard",
        pools.columns([["Recall date", _long(day, "us")], ["Recall number", f"{day.year % 100}-{pools.digits(rng, 3)}"], ["Name of product", f"{firm} {product}"], ["Units", f"About {units:,}"], ["Remedy", fix]]),
        f"Hazard:\n{hazard}",
        f"What to do:\nStop using the recalled {product.lower()} right away and contact {firm} for a free {fix.lower() if fix != 'Replace' else 'replacement'}. Do not give, donate or resell them.",
        f"Consumer contact:\n{firm} at {pools.phone(rng, 'us')} on weekdays, 9 a.m. to 5 p.m. Eastern time.",
        f"Description:\n{about} The model number, {firm[:2].upper()}-{pools.digits(rng, 4)}, is on a label on the {rng.choice(('back', 'underside'))}.",
        f"Incidents and injuries:\nThe company has received {reports} reports of the problem, including {_UNITS[rng.randint(2, 9)]} minor injuries.",
        f"Sold at:\nHome goods stores nationwide and online from {pools.date_text(day - _days(365 * since + 60), 'us', 'month')} through {pools.date_text(day - _days(45), 'us', 'month')} for between ${rng.randint(20, 60)} and ${rng.randint(70, 180)}.",
        maybe(rng, 0.6, "It is against the law to sell a product that is under a recall."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("recall notice", f"{firm} recall", f"recall {product}")), rng.choice(("pdf", "html"))))  # fmt: skip


def _rent_increase(rng: random.Random) -> Doc:
    # The twelve-month rule dates from August 2020.
    day = _weekday(dt.date(rng.randint(2021, 2025), rng.randint(1, 12), rng.randint(1, 28)))
    tenant, landlord = pools.person(rng, "uk"), pools.person(rng, "uk")
    home = _place(rng, "nz")
    rent = rng.randrange(38_000, 82_000, 500)
    start = day + _days(rng.randint(66, 85))
    raised = rent + rng.randrange(1_000, 6_000, 500)
    text = page(
        f"{_long(day)}\n\n{tenant}\n{_lines(home)}",
        rng.choice(("NOTICE OF RENT INCREASE", "Re: rent increase", "Rent review")),
        f"Dear {tenant.split()[0]}",
        f"I am writing to let you know that the rent for {home.street} will go up from {_usd(rent)} to {_usd(raised)} a week. The new rent starts on {_long(start)}. Until then nothing changes.",
        "The Residential Tenancies Act 1986 asks me to tell you at least 60 days ahead, and not to raise the rent more than once in twelve months." + maybe(rng, 0.7, f" The last change was in {pools.date_text(day - _days(rng.randint(400, 900)), 'uk', 'month')}."),
        maybe(rng, 0.7, rng.choice(("Rates and insurance have both risen sharply this year, and I have held the rent as long as I could.", "The new figure is close to the middle of what similar houses in the street are let for."))),
        maybe(rng, 0.6, "Please change your automatic payment so that the new amount goes through from that week. You do not need to sign anything."),
        maybe(rng, 0.6, "If you think the rent is well above the market, you can ask the Tenancy Tribunal to look at it. I would rather we talked first."),
        maybe(rng, 0.4, "Thank you for looking after the garden so well."),
        f"Yours sincerely\n\n{landlord}\n{rng.choice(('Landlord', 'Property manager'))}",
        maybe(rng, 0.6, f"Delivered by: {rng.choice(('email', 'post', 'hand', 'letterbox'))}, {_day(day)}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("rent increase", "notice of rent increase", "letter from landlord")), rng.choice(("pdf", "docx"))))  # fmt: skip


def _discharge_summary(rng: random.Random) -> Doc:
    patient, home = pools.person(rng, "uk"), _place(rng, "au")
    left = pools.date(rng)
    stay = rng.randint(2, 6)
    born = left - _days(rng.randint(9_000, 31_000))
    why, story, drugs, plan = rng.choice(
        (
            ("Community-acquired pneumonia, right lower lobe", "Three days of cough, fever and breathlessness. Chest X-ray showed consolidation at the right base. Treated with intravenous antibiotics for two days, then tablets. Oxygen stopped on day two. Walking on the ward without help at discharge.", [("Amoxicillin 1 g", "three times a day for 5 days", "NEW"), ("Paracetamol 1 g", "when needed, up to four times a day", "NEW")], "Repeat chest X-ray in six weeks."),
            ("Acute appendicitis", "One day of pain that moved to the right side. Ultrasound confirmed appendicitis. Keyhole removal of the appendix, no complications. Eating and drinking normally the next day.", [("Paracetamol 1 g", "four times a day for 3 days", "NEW"), ("Ibuprofen 400 mg", "with food, when needed", "NEW")], "Wound check with the GP in one week. No heavy lifting for four weeks."),
            ("Atrial fibrillation, new", "Palpitations and light-headedness since the morning. Heart rate 140 on arrival, controlled with medicine. Echocardiogram normal. Blood thinner started after discussion of the risks.", [("Metoprolol 25 mg", "twice a day", "NEW"), ("Apixaban 5 mg", "twice a day", "NEW")], "Cardiology clinic in four weeks. GP to repeat kidney function in two weeks."),
        )
    )  # fmt: skip
    old = rng.sample((("Perindopril 5 mg", "in the morning", "unchanged"), ("Atorvastatin 20 mg", "at night", "unchanged"), ("Metformin 500 mg", "twice a day with food", "unchanged"), ("Vitamin D 1000 units", "daily", "unchanged")), rng.randint(0, 2))  # fmt: skip
    text = page(
        f"{pools.brand(rng, 'uk')} {rng.choice(('Base Hospital', 'District Hospital', 'Regional Hospital'))}\n{rng.choice(('DISCHARGE SUMMARY', 'Hospital discharge summary', 'Discharge summary for the general practitioner'))}",
        pools.side_by_side(
            pools.columns([["Patient", patient], ["Date of birth", _day(born)], ["Record number", pools.digits(rng, 7)], ["Address", f"{home.street}, {home.city} {home.state}"]]),
            pools.columns([["Admitted", _day(left - _days(stay))], ["Discharged", _day(left)], ["Ward", rng.choice(("3 East", "Medical", "5B", "Surgical"))], ["GP", f"Dr {pools.person(rng, 'uk')}"]]),
        ),
        f"Main diagnosis\n{why}",
        maybe(rng, 0.7, "Other conditions\n" + "\n".join(rng.sample(("High blood pressure", "Type 2 diabetes", "Asthma", "Osteoarthritis", "High cholesterol"), rng.randint(1, 3)))),
        f"What happened in hospital\n{story}",
        "Medicines on discharge\n" + pools.columns([["Medicine", "How to take it", "Status"], *([*one] for one in [*drugs, *old])]),
        f"Allergies: {rng.choice(('none known', 'none known', 'sulfa drugs (rash)', 'codeine (vomiting)'))}",
        f"Plan\n{plan}",
        maybe(rng, 0.6, f"Results still to come: {rng.choice(('blood culture', 'histology', 'vitamin B12'))}. We will send them to the GP."),
        maybe(rng, 0.7, "Go back to the emergency department if you have chest pain, trouble breathing, a high fever or bleeding that does not stop."),
        f"Dr {pools.person(rng, 'uk')}\n{rng.choice(('Medical registrar', 'Resident medical officer', 'Surgical registrar'))}\nPhone {_phone(rng, 'au', home.state)}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("discharge summary", "hospital summary", f"discharge {patient.split()[-1]}"))))  # fmt: skip


def _order_of_service(rng: random.Random) -> Doc:
    irish = rng.random() < 0.5
    name = _irish(rng) if irish else pools.person(rng, "uk")
    died = pools.date(rng)
    born = died - _days(rng.randint(21_000, 34_500))
    funeral = _weekday(died + _days(rng.randint(4, 14)))
    first = name.split()[0]
    church = rng.choice(
        (
            "St Mary's Church",
            "St Peter's Church",
            "All Saints Church",
            "the Church of the Assumption" if irish else "St John's Church",
        )
    )
    half = rng.choice(("10.30 am", "11 am", "12 noon", "1.30 pm", "2 pm"))
    songs = rng.sample(("Abide with Me", "The Lord's My Shepherd", "How Great Thou Art", "Amazing Grace", "Be Thou My Vision", "Morning Has Broken"), 3)  # fmt: skip
    parts = [
        ("Entrance music", rng.choice(("Nimrod, from the Enigma Variations", "Air on the G String", "The Lark Ascending"))),
        ("Welcome and opening prayer", f"Fr {_irish_man(rng)}" if irish else f"The Reverend {pools.person(rng, 'uk')}"),
        ("Hymn", songs[0]),
        ("Reading", f"{rng.choice(('Ecclesiastes 3, 1-8', 'John 14, 1-6', '1 Corinthians 13'))}\nread by {pools.person(rng, 'uk').split()[0]}, {rng.choice(('daughter', 'son', 'grandchild', 'niece'))}"),
        ("Tribute", f"{first}'s life, remembered by {rng.choice(('the family', 'an old friend', 'the grandchildren'))}"),
        ("Hymn", songs[1]),
        ("Prayers and the Lord's Prayer", ""),
        ("Commendation and farewell", ""),
        ("Hymn", songs[2]),
        ("Music on leaving", rng.choice(("What a day that was: a dance tune chosen by the family", "A slow air on the fiddle", "Brass band, a march"))),
    ]  # fmt: skip
    text = page(
        rng.choice(("Order of Service", "In Loving Memory of", "A Service to Celebrate the Life of")),
        f"{name}\n{_long(born)} - {_long(died)}",
        f"{church[0].upper() + church[1:]}, {_place(rng, 'ie').city if irish else pools.address(rng, 'uk').city}\n{_WEEKDAYS[funeral.weekday()]} {_long(funeral)} at {half}",
        *("\n".join(line for line in (title, body) if line) for title, body in parts),
        maybe(rng, 0.6, "The Chair Pulled Out\nI'd leave a chair pulled out, a kettle on,\na coat still warm that anyone may wear;\nand if you miss me, say it, then go on,\nand water what is growing by the stair."),
        f"{rng.choice(('The family thank you for your kindness and for being here today.', f'Thank you all for coming. {first} would have counted you.'))}\nPlease join us afterwards at {rng.choice(('the parish hall', 'the bowls club', 'the Station Hotel', 'the family home'))}.",
        maybe(rng, 0.5, f"No flowers, please. Gifts in {first}'s name to {rng.choice(('the lifeboat', 'the local hospice', 'the village library'))}."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("order of service", f"{name} funeral", "funeral service"))))  # fmt: skip


def _performance_review(rng: random.Random) -> Doc:
    year = rng.randint(2019, 2025)
    worker, boss = pools.person(rng, "us"), pools.person(rng, "us")
    goals = rng.sample(("Close open tickets within two days", "Train two new colleagues", "Finish the move to the new inventory system", "Reduce returns from the top ten customers", "Write down the month-end steps", "Pass the forklift safety course"), 3)  # fmt: skip
    remarks = {
        1: "Well below what the job needs.",
        2: "Needs a clear plan and closer follow-up.",
        3: "Does what is asked, on time.",
        4: "Often goes past what is asked.",
        5: "Sets the standard for the team.",
    }  # fmt: skip
    areas = ["Knowledge of the job", "Quality of work", "Amount of work", "Reliability", "Working with others", "Communication", *rng.sample(("Initiative", "Judgment", "Attendance", "Safety"), 2)]  # fmt: skip
    marks = [rng.choice((2, 3, 3, 4, 4, 5)) for _ in areas]
    best, worst = areas[marks.index(max(marks))].lower(), areas[marks.index(min(marks))].lower()
    text = page(
        f"{pools.company(rng, 'us')}\nHuman Resources",
        f"{rng.choice(('ANNUAL PERFORMANCE REVIEW', 'Employee Performance Appraisal', 'Performance evaluation'))} {year}",
        pools.side_by_side(
            pools.columns([["Employee", worker], ["Position", rng.choice(("Warehouse Associate", "Customer Support Specialist", "Office Coordinator", "Lab Technician", "Sales Associate"))]]),
            pools.columns([["Reviewer", boss], ["Review period", f"01/01/{year} - 12/31/{year}"]]),
        ),
        "Rating scale: 5 excellent, 4 above expectations, 3 meets expectations, 2 needs improvement, 1 not acceptable",
        pools.columns([["Area", "Rating", "Comment"], *([area, str(mark), remarks[mark]] for area, mark in zip(areas, marks, strict=True))], align="lrl"),
        f"Overall rating: {sum(marks) / len(marks):.1f}",
        "Goals for last year\n" + "\n".join(f"- {goal}: {rng.choice(('met', 'met', 'partly met', 'carried over'))}" for goal in goals),
        f"Reviewer's comments\n{worker.split()[0]} is strongest in {best}, and the team notices. The next step is {worst}." + maybe(rng, 0.6, f" We talked about this in {rng.choice(_MONTHS[5:10])} and I have seen a change since then."),
        maybe(rng, 0.7, f"Employee's comments\n{rng.choice(('I agree with most of this. I would like more time to train people and fewer meetings.', 'I would like to move to the day shift when a place opens.', 'Fair. The new system took longer than any of us planned.'))}"),
        maybe(rng, 0.6, f"Goals for {year + 1}\n1. {rng.choice(('Lead one small project from start to finish.', 'Take the supervisor course.'))}\n2. Meet with the reviewer every quarter."),
        "The employee's signature means that the review was discussed, not that the employee agrees with it.",
        "Employee: ____________________  Date: __________\nReviewer: ____________________  Date: __________",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice((f"performance review {year}", "annual review", f"{worker.split()[-1]} appraisal")), rng.choice(("pdf", "docx"))))  # fmt: skip


TEMPLATES = [
    Template(id="en/receipts/rrsp-contribution", lang="en", category="receipts", imitates="Canadian official receipt for a contribution to a registered retirement plan", hard=True, held_out=True, render=_retirement_receipt),
    Template(id="en/receipts/school-fees", lang="en", category="receipts", imitates="Indian school fee receipt, one quarter", hard=False, held_out=True, render=_school_fee_receipt),
    Template(id="en/receipts/dental-visit", lang="en", category="receipts", imitates="scanned Irish receipt for dental treatment, kept for tax relief", hard=False, held_out=True, render=_dental_receipt),
    Template(id="en/bills/mobile-phone", lang="en", category="bills", imitates="Australian mobile phone bill", hard=False, held_out=True, render=_mobile_bill),
    Template(id="en/bills/vehicle-registration", lang="en", category="bills", imitates="Australian vehicle registration renewal notice", hard=True, held_out=True, render=_registration_renewal),
    Template(id="en/bills/student-loan", lang="en", category="bills", imitates="US student loan billing statement with a payment slip", hard=True, held_out=True, render=_student_loan_bill),
    Template(id="en/statements/provident-fund", lang="en", category="statements", imitates="passbook of an Indian employees' provident fund", hard=True, held_out=True, render=_provident_fund),
    Template(id="en/statements/mortgage-annual", lang="en", category="statements", imitates="UK annual mortgage statement", hard=True, held_out=True, render=_mortgage_statement),
    Template(id="en/statements/tax-free-savings", lang="en", category="statements", imitates="quarterly statement of a Canadian tax-free savings account", hard=False, held_out=True, render=_tax_free_savings),
    Template(id="en/contracts/pet-adoption", lang="en", category="contracts", imitates="US adoption contract of an animal shelter", hard=False, held_out=True, render=_pet_adoption),
    Template(id="en/contracts/self-storage", lang="en", category="contracts", imitates="Australian agreement for a self-storage unit", hard=False, held_out=True, render=_self_storage),
    Template(id="en/contracts/home-insurance", lang="en", category="contracts", imitates="Irish home insurance policy, schedule and wording", hard=True, held_out=True, render=_home_insurance),
    Template(id="en/identity/resident-number-letter", lang="en", category="identity", imitates="letter and cut-out card with an Indian resident's number", hard=True, held_out=True, render=_resident_letter),
    Template(id="en/identity/national-insurance-letter", lang="en", category="identity", imitates="UK letter confirming a National Insurance number", hard=True, held_out=True, render=_insurance_number_letter),
    Template(id="en/identity/permanent-resident-card", lang="en", category="identity", imitates="scan of a Canadian permanent resident card, in two languages", hard=True, held_out=True, render=_resident_card),
    Template(id="en/manuals/bicycle", lang="en", category="manuals", imitates="US owner's manual of a bicycle", hard=False, held_out=True, render=_bicycle_manual),
    Template(id="en/manuals/gas-barbecue", lang="en", category="manuals", imitates="Australian instructions for a gas barbecue", hard=False, held_out=True, render=_barbecue_manual),
    Template(id="en/manuals/campus-vpn", lang="en", category="manuals", imitates="a university's instructions for connecting to its VPN, in Word", hard=True, held_out=True, render=_campus_vpn),
    Template(id="en/reading/memoir", lang="en", category="reading", imitates="opening of an Irish memoir", hard=False, held_out=True, render=_memoir),
    Template(id="en/reading/patient-booklet", lang="en", category="reading", imitates="UK hospital booklet about a joint replacement", hard=True, held_out=True, render=_patient_booklet),
    Template(id="en/reading/policy-brief", lang="en", category="reading", imitates="Canadian policy brief on rural transport", hard=False, held_out=True, render=_policy_brief),
    Template(id="en/triage/vehicle-inspection", lang="en", category=TRIAGE, imitates="UK MOT certificate, or its refusal", hard=True, held_out=True, render=_vehicle_inspection),
    Template(id="en/triage/admission-offer", lang="en", category=TRIAGE, imitates="Australian university's offer of a place", hard=True, held_out=True, render=_admission_offer),
    Template(id="en/triage/exam-timetable", lang="en", category=TRIAGE, imitates="Irish school timetable of mock exams", hard=False, held_out=True, render=_exam_timetable),
    Template(id="en/triage/tide-table", lang="en", category=TRIAGE, imitates="New Zealand tide table for one month", hard=False, held_out=True, render=_tide_table),
    Template(id="en/triage/product-recall", lang="en", category=TRIAGE, imitates="US recall notice of a consumer product", hard=True, held_out=True, render=_product_recall),
    Template(id="en/triage/rent-increase", lang="en", category=TRIAGE, imitates="New Zealand landlord's notice of a rent increase", hard=True, held_out=True, render=_rent_increase),
    Template(id="en/triage/discharge-summary", lang="en", category=TRIAGE, imitates="Australian hospital discharge summary", hard=False, held_out=True, render=_discharge_summary),
    Template(id="en/triage/order-of-service", lang="en", category=TRIAGE, imitates="order of service for a funeral, Ireland or UK", hard=False, held_out=True, render=_order_of_service),
    Template(id="en/triage/performance-review", lang="en", category=TRIAGE, imitates="US employee performance review with ratings", hard=False, held_out=True, render=_performance_review),
]  # fmt: skip
