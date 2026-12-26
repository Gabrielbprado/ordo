"""English documents held out, fifth set: for scoring, never for tuning.

If you write a classifier, its keywords or its thresholds, do not read this module.  It was
written after the earlier held-out sets had been used to score one, so that the next
score has documents nobody has been marked on.  `python -m bench.score --held-out held_out_5`
scores this set alone.  See "The criterion" in bench/README.md.
"""

from __future__ import annotations

import datetime as dt
import random

from bench.corpus import noise, pools
from bench.corpus.api import TRIAGE, Doc, Lang, Template
from bench.corpus.pools import Region, maybe, page

_EN: Lang = "en"
_WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")  # fmt: skip
#: First letters no British number plate starts with.
_UNUSED_PLATES = "IJQTUXZ"
_LETTERS = "ABCDEFGHJKLMNPRSTVWXY"
_STATES = {"IL": "Illinois", "OH": "Ohio", "TX": "Texas", "OR": "Oregon", "CO": "Colorado", "WI": "Wisconsin", "NC": "North Carolina", "AZ": "Arizona", "NY": "New York", "CA": "California", "TN": "Tennessee", "VA": "Virginia", "ID": "Idaho", "FL": "Florida", "NE": "Nebraska", "PA": "Pennsylvania", "MN": "Minnesota", "GA": "Georgia", "WA": "Washington", "MA": "Massachusetts", "MO": "Missouri", "UT": "Utah", "SC": "South Carolina", "IA": "Iowa"}  # fmt: skip


def _usd(cents: int) -> str:
    return pools.money(cents, "us")


def _gbp(cents: int) -> str:
    return pools.money(cents, "uk")


def _bare(cents: int) -> str:
    return pools.money(cents, "us", symbol=False)


def _day(day: dt.date, region: Region = "uk") -> str:
    return pools.date_text(day, region)


def _long(day: dt.date, region: Region = "uk") -> str:
    return pools.date_text(day, region, "long")


def _abbr(day: dt.date, region: Region = "uk") -> str:
    return pools.date_text(day, region, "abbr")


def _days(count: int) -> dt.timedelta:
    return dt.timedelta(days=count)


def _month(day: dt.date, count: int) -> dt.date:
    """The first day of the month `count` months after that of `day`."""
    years, month = divmod(day.month - 1 + count, 12)
    return dt.date(day.year + years, month + 1, 1)


def _weekday(day: dt.date) -> dt.date:
    """`day`, or the Monday after it when it falls on a weekend."""
    return day + _days(7 - day.weekday()) if day.weekday() > 4 else day


def _minutes(count: int) -> str:
    return f"{count // 60 % 24:02d}:{count % 60:02d}"


def _uk_plate(rng: random.Random) -> str:
    return f"{rng.choice(_UNUSED_PLATES)}{rng.choice(_LETTERS)}{rng.randint(10, 74)} {''.join(rng.choices(_LETTERS, k=3))}"  # fmt: skip


def _us_plate(rng: random.Random) -> str:
    return f"{''.join(rng.choices(_LETTERS, k=3))} {pools.digits(rng, 4)}"


def _south(rng: random.Random) -> pools.Address:
    """An address in England or Wales, whose law on renting is not that of Scotland."""
    while (place := pools.address(rng, "uk")).city in ("Edinburgh", "Glasgow"):
        pass
    return place


def _door(place: pools.Address) -> str:
    """The street and number of `place`, without the flat or unit: where a business is."""
    return next(part for part in place.street.split(", ") if part[0].isdigit())


def _code(rng: random.Random, count: int) -> str:
    return "".join(rng.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=count))


def _people(rng: random.Random, region: Region, count: int) -> list[str]:
    """`count` different names."""
    names: list[str] = []
    while len(names) < count:
        name = pools.person(rng, region)
        if name not in names:
            names.append(name)
    return names


def _ordinal(number: int) -> str:
    ending = "th" if number % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")  # fmt: skip
    return f"{number}{ending}"


# --- receipts ------------------------------------------------------------------------------


def _parking_session(rng: random.Random) -> Doc:
    day, place = pools.date(rng), pools.address(rng, "uk")
    start, hours = rng.randint(7 * 60, 19 * 60), rng.choice((1, 1, 2, 2, 3, 4))
    fee = hours * rng.randrange(90, 380, 10)
    service, reminder = rng.choice((0, 10, 20, 30)), rng.choice((0, 0, 10))
    rows = [[f"Parking, {hours} hour{'s' if hours > 1 else ''}", _gbp(fee)]]
    rows += [["Service charge", _gbp(service)]] if service else []
    rows += [["Text reminder", _gbp(reminder)]] if reminder else []
    app, where = pools.brand(rng, "uk"), rng.choice(("Station Car Park", "Market Square", "Riverside", "Leisure Centre", "High Street", "Castle Street Multi-Storey"))  # fmt: skip
    text = page(
        f"{app} Parking",
        rng.choice(("Your parking session has ended", "Parking receipt", "Thanks for parking with us")),
        pools.columns([["Location", f"{where}, {place.city}"], ["Location code", pools.digits(rng, 5)], ["Vehicle", _uk_plate(rng)], ["Date", _long(day)], ["Start", _minutes(start)], ["End", _minutes(start + hours * 60)]]),
        pools.columns([*rows, ["Total paid", _gbp(fee + service + reminder)]], align="lr"),
        rng.choice((f"Paid by card ending {pools.digits(rng, 4)}", "Paid with a digital wallet", "Taken from your account credit")),
        maybe(rng, 0.6, f"Session reference {pools.digits(rng, 9)}"),
        rng.choice(
            (
                "You do not need to display this in the windscreen. Wardens check the number plate.",
                "Entered the wrong number plate? Tell us within 24 hours of the session.",
                "Car park operated by the local council. We collect the fee on its behalf.",
            )
        ),
        maybe(rng, 0.5, f"VAT registration GB {pools.digits(rng, 3)} {pools.digits(rng, 4)} 00. VAT is charged on the service charge only."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("parking receipt", "parking session", f"parking {place.city}"))))  # fmt: skip


def _auto_repair(rng: random.Random) -> Doc:
    day, place = _weekday(pools.date(rng)), pools.address(rng, "us")
    jobs = rng.sample(
        (
            ("Grinding noise when braking", "Front pads worn to the metal", "Replaced front pads and rotors", 1.8, (("Brake pad set, front", 6_450), ("Rotor, front, x2", 13_980))),
            ("Oil change due", "Scheduled service", "Changed oil and filter, set tire pressure", 0.5, (("Engine oil 5W-30, 5 qt", 3_495), ("Oil filter", 995))),
            ("Battery light on", "Alternator output low", "Replaced alternator and drive belt", 2.2, (("Alternator, remanufactured", 24_900), ("Serpentine belt", 3_875))),
            ("A/C blows warm", "Leak at the service port", "Replaced valve cores and recharged system", 1.4, (("Refrigerant, 24 oz", 5_800), ("Valve core, x2", 640))),
            ("Clunk over bumps", "Sway bar links loose", "Replaced both front links", 1.0, (("Sway bar link, x2", 5_260),)),
        ),
        rng.randint(1, 3),
    )  # fmt: skip
    rate = rng.randrange(9_500, 17_000, 500)
    blocks, parts, labor = [], 0, 0
    for index, (concern, cause, work, hours, used) in enumerate(jobs, 1):
        cost = round(rate * hours)
        parts, labor = parts + sum(cents for _, cents in used), labor + cost
        blocks.append(
            f"Job {index}\nConcern: {concern}\nCause: {cause}\nCorrection: {work}\n"
            + pools.columns([*([name, _usd(cents)] for name, cents in used), [f"Labor, {hours} hr at {_usd(rate)}", _usd(cost)]], align="lr")
        )  # fmt: skip
    supplies, tax = rng.choice((0, 850, 1200)), round(parts * rng.choice((0.0625, 0.07, 0.0825)))
    total = parts + labor + supplies + tax
    miles = rng.randint(21_000, 168_000)
    totals = [["Parts", _usd(parts)], ["Labor", _usd(labor)]]
    totals += [["Shop supplies", _usd(supplies)]] if supplies else []
    totals += [["Sales tax on parts", _usd(tax)], ["Total", _usd(total)], [f"Paid {_day(day, 'us')}, {rng.choice(('debit card', 'cash', 'credit card', 'check'))}", _usd(-total)], ["Balance", _usd(0)]]  # fmt: skip
    text = page(
        f"{pools.brand(rng, 'us')} {rng.choice(('Auto Care', 'Garage', 'Tire & Auto', 'Automotive'))}\n{_door(place)}, {place.city}, {place.state} {place.postcode}\n{pools.phone(rng, 'us')}",
        pools.side_by_side(f"Repair order {pools.digits(rng, 5)}", rng.choice(("PAID IN FULL", "*** PAID ***", "Paid - thank you"))),
        pools.columns([["Customer", pools.person(rng, "us")], ["Vehicle", f"{rng.randint(2008, day.year)} {rng.choice(('sedan', 'pickup', 'minivan', 'hatchback', 'SUV'))}, {rng.choice(('silver', 'blue', 'white', 'black', 'red'))}"], ["Plate", _us_plate(rng)], ["Odometer in / out", f"{miles:,} / {miles + rng.randint(0, 9):,}"]]),
        *blocks,
        pools.columns(totals, align="lr"),
        rng.choice(("Parts and labor are guaranteed for 12 months or 12,000 miles, whichever comes first.", "Warranty: 24 months or 24,000 miles on parts we supplied. Keep this copy with the car.")),
        maybe(rng, 0.4, "Replaced parts were offered back to the customer."),
        maybe(rng, 0.4, f"Next service suggested at {round(miles + 5_000, -3):,} miles."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("car repair paid", "repair order", "auto shop receipt"))))  # fmt: skip


def _pharmacy_receipt(rng: random.Random) -> Doc:
    day, place = pools.date(rng), pools.address(rng, "us")
    drug, form, count, supply, price = rng.choice(
        (
            ("Amoxicillin 500 mg", "capsules", 21, 7, 1_899),
            ("Lisinopril 10 mg", "tablets", 90, 90, 3_240),
            ("Metformin ER 500 mg", "tablets", 180, 90, 5_410),
            ("Levothyroxine 50 mcg", "tablets", 30, 30, 2_275),
            ("Fluticasone 50 mcg nasal spray", "bottle", 1, 30, 4_699),
            ("Atorvastatin 20 mg", "tablets", 90, 90, 6_120),
        )
    )
    copay = rng.choice((0, 400, 500, 1000, 1500))
    refills = 0 if supply == 7 else rng.choice((0, 1, 2, 3, 5))
    insured = rng.random() < 0.75
    paid = copay if insured else price
    costs = [["Retail price", _usd(price)]]
    costs += [["Plan paid", _usd(max(0, price - copay))]] if insured else [["Discount", _usd(0)]]
    how = "No payment needed" if paid == 0 else rng.choice(("Card, contactless", "Cash", f"Card ending {pools.digits(rng, 4)}", "Health spending card"))  # fmt: skip
    text = page(
        f"{pools.brand(rng, 'us')} {rng.choice(('Pharmacy', 'Drug Store', 'Apothecary'))}\n{_door(place)}\n{place.city}, {place.state} {place.postcode}",
        f"{_day(day, 'us')}  {rng.randint(9, 11)}:{rng.randrange(60):02d} AM   Reg {rng.randint(1, 6)}",
        f"Rx {pools.digits(rng, 7)}\n{pools.person(rng, 'us')}\n{drug}\nQty {count} {form}   {supply}-day supply",
        pools.columns([["Prescriber", f"Dr. {pools.person(rng, 'us').split()[-1]}"], ["NDC", f"00000-{pools.digits(rng, 4)}-{pools.digits(rng, 2)}"], ["Refills left", str(refills)]]),
        pools.columns([*costs, ["YOU PAID", _usd(paid)]], align="lr"),
        how,
        maybe(rng, 0.5, "Your plan saved you money today." if insured and price > copay else "Ask us about our savings card."),
        rng.choice(("Keep this receipt for your taxes or your flexible spending account.", "Medicine cannot be returned once it leaves the store.")),
        maybe(rng, 0.5, f"Picked up by: {rng.choice(('patient', 'spouse', 'parent', 'caregiver'))}"),
        maybe(rng, 0.4, "Questions about how to take it? Our pharmacist is here until 9 PM."),
    )  # fmt: skip
    if rng.random() < 0.45:
        text = noise.ocr_noise(text, rng, 0.02)
    return Doc(text, pools.filename(rng, _EN, rng.choice(("pharmacy receipt", "rx receipt", "pharmacy"))))  # fmt: skip


# --- bills ---------------------------------------------------------------------------------


def _hoa_dues(rng: random.Random) -> Doc:
    first = _month(pools.date(rng), 0)
    first = _month(first, -((first.month - 1) % 3))
    due = first + _days(rng.choice((0, 9, 14)))
    dues = rng.randrange(18_000, 96_000, 500)
    extra, late = rng.choice((0, 0, 7_500, 15_000)), rng.choice((2_500, 3_500, 5_000))
    owed = rng.choice((0, 0, 0, dues + late))
    place = pools.address(rng, "us")
    name = f"{rng.choice(('Willow Bend', 'Heron Pointe', 'Copper Ridge', 'Stonegate Commons', 'Lakeview Terrace', 'Orchard Glen'))} Homeowners Association"  # fmt: skip
    rows = [["Previous balance", _usd(owed)]] if owed else []
    rows += [[f"Assessment, {_MONTHS[first.month - 1]} to {_MONTHS[first.month + 1]} {first.year}", _usd(dues)]]  # fmt: skip
    rows += [[rng.choice(("Special assessment, roof fund", "Special assessment, road repaving")), _usd(extra)]] if extra else []  # fmt: skip
    text = page(
        f"{name}\nc/o {pools.brand(rng, 'us')} Community Management",
        rng.choice(("QUARTERLY ASSESSMENT NOTICE", "Notice of dues", "HOA DUES - QUARTERLY BILLING")),
        f"{pools.person(rng, 'us')}\n{place.street}\n{place.city}, {place.state} {place.postcode}",
        pools.columns([["Lot / unit", str(rng.randint(1, 240))], ["Account", pools.digits(rng, 6)], ["Due date", _day(due, "us")]]),
        pools.columns([*rows, ["AMOUNT DUE", _usd(dues + extra + owed)]], align="lr"),
        f"A late fee of {_usd(late)} is added if payment arrives after {_day(due + _days(15), 'us')}. Unpaid assessments can become a lien on the property.",
        rng.choice(
            (
                "Your dues cover landscaping, the pool, snow removal, trash pickup and insurance for the common areas.",
                "Dues pay for the clubhouse, street lights, gate maintenance and the reserve fund.",
            )
        ),
        "How to pay\n" + rng.choice((f"Mail a check payable to {name} with the coupon below, or pay online with your account number.", "Set up automatic payment in the resident portal, or drop a check at the management office. Please write your lot number on it.")),
        maybe(rng, 0.5, f"The board meets on the {rng.choice(('second', 'third'))} {rng.choice(_WEEKDAYS[:4])} of the month. Owners are welcome."),
        maybe(rng, 0.5, f"- - - - - - - - - - - - - - - -\nLot ______   Amount enclosed $__________   Due {_day(due, 'us')}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("HOA dues", "hoa assessment", f"HOA Q{(first.month + 2) // 3}"))))  # fmt: skip


def _toll_by_mail(rng: random.Random) -> Doc:
    sent = _weekday(pools.date(rng))
    due, place = sent + _days(30), pools.address(rng, "us")
    road = rng.choice(("Turnpike Authority", "Expressway Authority", "Bridge and Tunnel District", "Toll Roads"))  # fmt: skip
    points = ("Plaza 4 northbound", "Plaza 9 southbound", "Harbor Bridge", "Exit 17 gantry", "Exit 22 gantry", "River Tunnel, westbound")  # fmt: skip
    prices = {point: rng.randrange(125, 1_150, 5) for point in points}
    rows, tolls = [["Date", "Time", "Location", "Toll"]], 0
    for back in sorted(rng.sample(range(8, 40), rng.randint(1, 6)), reverse=True):
        point = rng.choice(points)
        tolls += prices[point]
        rows.append([_day(sent - _days(back), "us"), _minutes(rng.randrange(1440)), point, _bare(prices[point])])  # fmt: skip
    fee = rng.choice((0, 150, 200, 300))
    totals = [["Tolls", _usd(tolls)]] + ([["Mailing fee", _usd(fee)]] if fee else [])
    text = page(
        f"{place.state} {road}\n{rng.choice(('TOLL BY MAIL', 'PAY BY PLATE', 'Toll invoice'))}",
        pools.columns([["Notice number", pools.digits(rng, 10)], ["License plate", f"{_us_plate(rng)} ({place.state})"], ["Mailed", _day(sent, "us")], ["Pay by", _day(due, "us")]]),
        f"{pools.person(rng, 'us').upper()}\n{place.street.upper()}\n{place.city.upper()}, {place.state} {place.postcode}",
        rng.choice(("Our cameras recorded the vehicle above on a toll road without a transponder. You are receiving this because you are the registered owner.", "The trips below were made without a toll tag, so the toll was charged to your license plate.")),
        pools.columns(rows, align="lllr"),
        pools.columns([*totals, ["Total due", _usd(tolls + fee)]], align="lr"),
        rng.choice(
            (
                f"If we do not receive payment by {_day(due, 'us')}, a $5.00 late fee is added. After a second notice, each unpaid toll becomes a violation with a $50.00 penalty.",
                "Unpaid tolls may lead to added fees, collection and a hold on your vehicle registration.",
            )
        ),
        "Pay online with the notice number and your plate, by phone, or by check. Do not send cash.",
        maybe(rng, 0.6, "Sold the vehicle? Send us a copy of the transfer of title before the pay-by date."),
        maybe(rng, 0.5, f"Drivers with a tag paid {_usd(round(tolls * 0.6))} for the same trips. Open an account and keep the difference."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("toll notice", "toll by mail", "toll"))))  # fmt: skip


def _ground_rent(rng: random.Random) -> Doc:
    sent, flat = _weekday(pools.date(rng)), _south(rng)
    pay = sent + _days(rng.randint(32, 50))
    half = rng.random() < 0.5
    yearly = rng.choice((5_000, 10_000, 15_000, 20_000, 25_000, 30_000))
    rent = yearly // 2 if half else yearly
    start = dt.date(pay.year, 1 if not half or pay.month < 7 else 7, 1)
    until = _month(start, 6 if half else 12) - _days(1)
    landlord = f"{pools.brand(rng, 'uk')} {rng.choice(('Freeholds Limited', 'Ground Rents Limited', 'Estates Limited'))}"  # fmt: skip
    office, agent = pools.address(rng, "uk"), f"{pools.brand(rng, 'uk')} Property Management"
    account = pools.bank_account(rng, "uk")
    text = page(
        rng.choice(("GROUND RENT DEMAND", "NOTICE TO LONG LEASEHOLDERS OF RENT DUE", "Demand for ground rent")),
        maybe(rng, 0.7, "Commonhold and Leasehold Reform Act 2002, section 166"),
        f"To: {pools.person(rng, 'uk')}\n{flat.street}, {flat.city} {flat.postcode}",
        f"Date of this notice: {_long(sent)}",
        rng.choice(
            (
                f"This notice requires you to pay ground rent of {_gbp(rent)} on {_long(pay)}.",
                f"Ground rent of {_gbp(rent)} is due under your lease. Please pay it on or before {_long(pay)}.",
            )
        ),
        pools.columns([["Property", f"{flat.street}, {flat.city}"], ["Period", f"{_long(start)} to {_long(until)}"], ["Yearly ground rent", _gbp(yearly)], ["Arrears brought forward", _gbp(0)], ["Amount to pay", _gbp(rent)]]),
        f"Landlord: {landlord}\n{_door(office)}, {office.city} {office.postcode}\nPayments are collected by {agent}.",
        "Pay by bank transfer\n" + pools.columns([["Sort code", account[0]], ["Account number", account[1]], ["Reference", f"GR{pools.digits(rng, 6)}"]]),
        "Notes for leaseholders\n" + rng.choice(
            (
                "You are not liable to make this payment until the landlord sends you this notice. If you miss the date, interest and costs may be added where your lease allows it. Your landlord cannot forfeit the lease for less than £350 unless part of it has been unpaid for more than three years.",
                "Read this notice with your lease. If you are unsure of your rights, seek advice from a solicitor, a citizens advice bureau or the Leasehold Advisory Service.",
            )
        ),
        maybe(rng, 0.5, "Service charges and building insurance are billed separately."),
        maybe(rng, 0.4, "If you have sold the flat, please tell us the name of the new owner."),
    )  # fmt: skip
    if rng.random() < 0.3:
        text = noise.ocr_noise(text, rng, 0.012)
    return Doc(text, pools.filename(rng, _EN, rng.choice(("ground rent", "ground rent demand", "leasehold rent"))))  # fmt: skip


# --- statements ----------------------------------------------------------------------------


def _reinvestment_plan(rng: random.Random) -> Doc:
    year = rng.randint(2019, 2025)
    issuer = pools.brand(rng, "us")
    held = opening = rng.randint(30_000, 900_000) / 1000
    price = rng.uniform(18, 140)
    rows = [["Date", "Transaction", "Amount", "Price", "Shares", "Total shares"]]
    rows.append([f"01/01/{year}", "Opening balance", "", "", "", f"{held:,.3f}"])
    paid = 0
    rate = rng.uniform(0.15, 0.9)
    for month in (3, 6, 9, 12):
        price *= rng.uniform(0.93, 1.1)
        when = _weekday(dt.date(year, month, rng.randint(10, 16)))
        if rng.random() < 0.3:
            extra, quote = rng.choice((5_000, 10_000, 25_000)), price * rng.uniform(0.97, 1.02)
            bought = round(extra / 100 / quote, 3)
            held += bought
            rows.append([_day(_weekday(when - _days(12)), "us"), "Optional cash purchase", _usd(extra), f"${quote:.4f}", f"{bought:.3f}", f"{held:,.3f}"])  # fmt: skip
        cents = round(held * rate * 100)
        bought = round(cents / 100 / price, 3)
        held, paid = held + bought, paid + cents
        rows.append([_day(when, "us"), "Dividend reinvested", _usd(cents), f"${price:.4f}", f"{bought:.3f}", f"{held:,.3f}"])  # fmt: skip
    text = page(
        f"{pools.brand(rng, 'us')} Shareholder Services\nTransfer agent for {issuer} Inc.",
        rng.choice(("DIVIDEND REINVESTMENT PLAN STATEMENT", "Direct stock purchase and dividend reinvestment plan\nAccount statement", "Plan account statement")),
        pools.columns([["Registered holder", pools.person(rng, "us")], ["Holder account", f"C{pools.digits(rng, 10)}"], ["Period", f"01/01/{year} to 12/31/{year}"], ["Class", "Common stock"]]),
        pools.columns(rows, align="llrrrr"),
        pools.columns([["Shares at start of year", f"{opening:,.3f}"], ["Shares at end of year", f"{held:,.3f}"], ["Closing price", f"${price:.2f}"], ["Market value", _usd(round(held * round(price, 2) * 100))]], align="lr"),
        f"Dividends for the year: {_usd(paid)}. They are taxable even though they were reinvested.",
        maybe(rng, 0.6, "Keep this statement with your tax records. You will need the price of each purchase when you sell."),
        maybe(rng, 0.5, "Shares are held in book-entry form. No certificate has been issued."),
        maybe(rng, 0.4, "To sell shares or stop reinvesting, sign in to your holder account or return the form on the back."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("DRIP statement", f"plan statement {year}", "shareholder account"))))  # fmt: skip


def _landlord_statement(rng: random.Random) -> Doc:
    first = _month(pools.date(rng), 0)
    end = _month(first, 1) - _days(1)
    rate = rng.choice((8, 10, 12))
    account = pools.bank_account(rng, "uk")
    rows, income, costs = [["Date", "Details", "In", "Out"]], 0, 0
    homes = [_south(rng) for _ in range(rng.choice((1, 1, 2, 3)))]
    lines: list[tuple[dt.date, str, int]] = []
    works = 0
    for home in homes:
        rent, short = rng.randrange(62_500, 185_000, 2_500), home.street.split(",")[0]
        fee = round(rent * rate / 100)
        got = first + _days(rng.randint(0, 5))
        lines += [(got, f"Rent received, {short}", rent), (got, f"Management fee {rate}%, {short}", -fee), (got, f"VAT on fee, {short}", -round(fee * 0.2))]  # fmt: skip
        if rng.random() < 0.55:
            work, cents = rng.choice((("Gas safety check", 8_500), ("Repair to kitchen tap", 9_600), ("Boiler service", 11_000), ("Replace extractor fan", 14_400), ("Clear blocked drain", 12_000)))  # fmt: skip
            lines.append((first + _days(rng.randint(6, 20)), f"{work}, {short}", -cents))
            works += 1
    for when, what, cents in sorted(lines, key=lambda line: line[0]):
        income, costs = income + max(0, cents), costs + max(0, -cents)
        rows.append([_day(when), what, _bare(cents) if cents > 0 else "", _bare(-cents) if cents < 0 else ""])  # fmt: skip
    visit = end + _days(rng.randint(8, 40))
    owner, sent = pools.person(rng, "uk"), first + _days(rng.randint(21, 26))
    text = page(
        f"{pools.brand(rng, 'uk')} Lettings",
        f"{rng.choice(('LANDLORD STATEMENT', 'Statement of account to landlord', 'Monthly landlord statement'))}\n{_MONTHS[first.month - 1]} {first.year}",
        pools.columns([["Landlord", owner], ["Statement no.", pools.digits(rng, 5)], ["Period", f"{_day(first)} to {_day(end)}"], ["Properties managed", str(len(homes))]]),
        pools.columns(rows, align="llrr"),
        pools.columns([["Total received", _gbp(income)], ["Total fees and expenses", _gbp(costs)], ["Paid to you", _gbp(income - costs)]], align="lr"),
        f"{_gbp(income - costs)} was sent to your account ending {account[1][-4:]} on {_day(sent)}. You do not need to do anything.",
        maybe(rng, 0.5, f"Deposits held in the protection scheme: {_gbp(rng.randrange(80_000, 220_000, 5_000))}"),
        maybe(rng, 0.5 if works else 0.0, "Invoices for the work listed above are in your online folder. Keep them for your tax return."),
        maybe(rng, 0.4, f"Next inspection: week of {_long(visit - _days(visit.weekday()))}."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("landlord statement", f"rental statement {_MONTHS[first.month - 1]}", "letting agent"))))  # fmt: skip


def _whole_life(rng: random.Random) -> Doc:
    end = _weekday(pools.date(rng))
    face = rng.choice((5_000_000, 10_000_000, 15_000_000, 25_000_000))
    years = rng.randint(6, 34)
    cash = round(face * years * rng.uniform(0.008, 0.013))
    growth, dividend = (
        round(cash * rng.uniform(1.1, 1.5) / years),
        round(cash * rng.uniform(0.01, 0.03)),
    )
    premium = round(face * rng.uniform(0.009, 0.018))
    added = round(face * rng.uniform(0.01, 0.12))
    paid_up = round(added * 0.45)
    loan = rng.choice((0, 0, round(cash * rng.uniform(0.1, 0.3))))
    before = cash - growth
    begun = dt.date(end.year - years, end.month, min(end.day, 28))
    text = page(
        f"{pools.brand(rng, 'us')} Mutual Life",
        rng.choice(("ANNUAL POLICY STATEMENT", "Your whole life policy: yearly summary", "Policy anniversary statement")),
        pools.columns([["Policy number", f"{pools.digits(rng, 7)}{rng.choice('WLP')}"], ["Insured", pools.person(rng, "us")], ["Plan", rng.choice(("Whole life, paid to age 100", "Whole life, 20-pay" if years < 20 else "Whole life", "Participating whole life"))], ["Policy date", _long(begun, "us")], ["Statement year ending", _long(end, "us")]]),
        "Activity this year\n" + pools.columns([["Guaranteed cash value a year ago", _usd(before)], ["Premiums received", _usd(premium)], ["Increase over the year", _usd(growth)], ["Dividend, used to buy paid-up additions", _usd(dividend)], ["Guaranteed cash value now", _usd(cash)]], align="lr"),
        "What the policy is worth\n" + pools.columns([["Guaranteed cash value", _usd(cash)], ["Cash value of paid-up additions", _usd(paid_up)], ["Policy loan and interest", _usd(-loan)], ["Net surrender value", _usd(cash + paid_up - loan)]], align="lr"),
        "What your beneficiary would receive\n" + pools.columns([["Base amount", _usd(face)], ["Paid-up additions", _usd(added)], ["Policy loan and interest", _usd(-loan)], ["Net death benefit", _usd(face + added - loan)]], align="lr"),
        rng.choice(("This statement is for your records. It is not a request for payment.", "No action is needed. Please check that the details above are right and store this with your policy.")),
        maybe(rng, 0.6, f"Primary beneficiary on file: {pools.person(rng, 'us')}"),
        maybe(rng, 0.5, "Dividends are not guaranteed. The scale is reviewed each year by the board."),
        maybe(rng, 0.5 if loan else 0.0, "Unpaid loan interest is added to the loan on each anniversary."),
        maybe(rng, 0.4, f"Has your family changed? Your agent, {pools.person(rng, 'us')}, can review the policy with you."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("life insurance statement", "policy statement", f"whole life {end.year}"))))  # fmt: skip


# --- contracts -----------------------------------------------------------------------------


def _solar_agreement(rng: random.Random) -> Doc:
    day, place = _weekday(pools.date(rng)), pools.address(rng, "us")
    owner, provider = pools.person(rng, "us"), f"{pools.brand(rng, 'us')} Solar {rng.choice(('LLC', 'Inc.'))}"  # fmt: skip
    size, term, rate = rng.randrange(40, 125) / 10, rng.choice((15, 20, 25)), rng.randrange(98, 215) / 10  # fmt: skip
    rise, output = rng.choice((0, 1.9, 2.5, 2.9)), int(round(size * rng.randint(1_150, 1_600), -1))
    clauses = [
        f"System. Provider will design, install, own and maintain a solar electric system of about {size:.1f} kW on the roof of the Property. The panels, inverter and wiring stay the personal property of Provider and do not become part of the home.",
        f"Sale of power. Customer will buy all the electricity the System makes for {rate:.1f} cents per kWh. " + (f"The price rises by {rise}% on each anniversary." if rise else "The price stays the same for the whole term."),
        f"Term. This Agreement runs for {term} years from the day the utility gives permission to operate.",
        f"Expected output. Provider estimates {output:,} kWh in the first year. If the System makes less than 90% of the estimate over two years, Provider will pay Customer for the shortfall.",
        "Access. Customer lets Provider onto the Property, with notice, to install, inspect, repair and remove the System.",
        "Customer's duties. Customer will keep trees from shading the panels, will not move or alter the System, and will tell Provider promptly of any damage.",
        "Incentives. Tax credits, rebates and renewable energy certificates belong to Provider as owner of the System.",
        "Sale of the home. Customer may transfer this Agreement to a buyer who meets the credit terms, or may buy the System at its fair market value.",
        f"Roof work. If the roof needs repair, Provider will remove and reinstall the System once for {_usd(rng.choice((49_900, 75_000, 125_000)))}.",
        "Default. A party that breaks this Agreement has 30 days after written notice to put it right.",
        "End of term. Customer may renew for five years, buy the System, or have it removed at Provider's cost.",
        f"Governing law. The laws of the State of {_STATES[place.state]} apply. Disputes go first to mediation.",
    ]  # fmt: skip
    kept = clauses[:4] + sorted(rng.sample(clauses[4:], rng.randint(4, 7)), key=clauses.index)
    cancel = _weekday(day + _days(3))
    text = page(
        rng.choice(("SOLAR POWER PURCHASE AGREEMENT", "RESIDENTIAL SOLAR POWER PURCHASE AGREEMENT")),
        f"This Agreement is made on {_long(day, 'us')} between {provider} (\"Provider\") and {owner} (\"Customer\"), owner of the home at {place.street}, {place.city}, {place.state} {place.postcode} (\"Property\").",
        *(f"{index}. {clause}" for index, clause in enumerate(kept, 1)),
        f"NOTICE OF RIGHT TO CANCEL. Customer may cancel this Agreement without penalty until midnight on {_long(cancel, 'us')} by written notice to Provider.",
        "Signed by the parties:",
        f"______________________  Customer\n______________________  For {provider}",
        maybe(rng, 0.4, f"Sales representative: {pools.person(rng, 'us')}, registration {pools.digits(rng, 6)}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("solar agreement", "solar PPA", "PPA signed"))))  # fmt: skip


def _publishing_agreement(rng: random.Random) -> Doc:
    region: Region = rng.choice(("us", "uk"))
    day = _weekday(pools.date(rng))
    author, press = pools.person(rng, region), f"{pools.brand(rng, region)} {rng.choice(('Press', 'Books', 'Publishing'))}"  # fmt: skip
    title = rng.choice(("The Salt Ledger", "Nine Winters in Orley", "A Field Guide to Leaving", "The Clockmaker's Tenant", "What the Ferry Carried"))  # fmt: skip
    kind, words = rng.choice((("a novel", 90), ("a work of narrative non-fiction", 75), ("a collection of short stories", 60)))  # fmt: skip
    advance = rng.randrange(200_000, 2_400_000, 50_000)
    delivery = _month(day, rng.randint(5, 16)).replace(day=rng.choice((1, 15)))
    hard, paper, ebook, copies = rng.choice((10, 12.5)), rng.choice((7.5, 8)), 25, rng.choice((6, 10, 12, 20))  # fmt: skip
    law = pools.address(rng, region)
    clauses = [
        f"Grant of rights. The Author grants the Publisher the exclusive right to publish the Work in English in {rng.choice(('volume form throughout the world', 'print, electronic and audio form in North America' if region == 'us' else 'all book formats in the United Kingdom and Commonwealth'))}, for as long as this agreement is in force. Copyright stays with the Author.",
        f"Delivery. The Author will deliver a complete manuscript of about {words},000 words by {_long(delivery, region)}. If it is not acceptable, the Publisher will give written reasons and 60 days to revise it.",
        f"Advance. The Publisher will pay {pools.money(advance, region)} against royalties: one third on signature, one third on acceptance and one third on publication.",
        f"Royalties. On hardback {hard:g}% of the published price; on paperback {paper:g}% of the published price; on ebooks and audio {ebook}% of net receipts.",
        "Accounts. The Publisher will send royalty accounts twice a year and pay what is owed within 90 days of each closing date. It may hold back a reasonable reserve against returned copies.",
        "Subsidiary rights. Income from translation, serial and large print licences is shared, 75% to the Author and 25% to the Publisher. Film and stage rights are reserved to the Author.",
        "Editing. The Publisher will not change the text, apart from house style, without the Author's approval. The Author will read and return proofs within 14 days.",
        "Warranty. The Author promises that the Work is original, has not been published before and does not defame anyone or infringe any right.",
        f"Copies. The Author will receive {copies} free copies and may buy more at half price, not for resale.",
        "Reversion. If the Work is out of print, or sells fewer than 150 copies in twelve months, the Author may ask in writing for the rights back. They return six months later unless the Publisher reissues the Work.",
        "Next work. The Publisher has the first chance to consider the Author's next book and will reply within 45 days of receiving a proposal.",
    ]  # fmt: skip
    kept = clauses[:4] + sorted(rng.sample(clauses[4:], rng.randint(4, 6)), key=clauses.index)
    text = page(
        rng.choice(("PUBLISHING AGREEMENT", "AUTHOR AGREEMENT", "MEMORANDUM OF AGREEMENT")),
        f"Dated {_long(day, region)}",
        f"Between {author} (the \"Author\") and {press} (the \"Publisher\"), about {kind} with the working title\n{title} (the \"Work\").",
        *(f"{index}. {clause}" for index, clause in enumerate(kept, 1)),
        f"{len(kept) + 1}. Law. This agreement is governed by the law of {'England and Wales' if region == 'uk' else _STATES[law.state]}.",
        "Agreed and signed\n\nAuthor ______________________\n\nFor the Publisher ______________________",
        maybe(rng, 0.4, f"Payments to the Author go through the agent, {pools.person(rng, region)}, who keeps 15%."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("publishing agreement", "book contract", f"{title} agreement")), rng.choice(("pdf", "docx"))))  # fmt: skip


def _guarantor_deed(rng: random.Random) -> Doc:
    day, home = _weekday(pools.date(rng)), _south(rng)
    guarantor, tenant, landlord, witness = _people(rng, "uk", 4)
    own, rent = pools.address(rng, "uk"), rng.randrange(55_000, 190_000, 2_500)
    begins = day + _days(rng.randint(2, 30))
    cap = rng.choice((0, rent * 6, rent * 12))
    clauses = [
        "The Guarantor promises the Landlord that the Tenant will pay the rent and keep to the terms of the Tenancy.",
        "If the Tenant does not pay on time, the Guarantor will pay the amount owed within 14 days of a written request from the Landlord.",
        "The Guarantor will also make good any loss caused by damage or by another breach of the Tenancy, less any sum recovered from the deposit.",
        rng.choice(("This guarantee covers the first six months and any extension or periodic tenancy that follows it.", "This guarantee covers the Tenancy and continues until the Tenant has moved out and returned the keys.")),
        f"The most the Guarantor can be asked to pay in total is {_gbp(cap)}." if cap else "The Guarantor's liability is not limited to a fixed sum.",
        "If the Landlord gives the Tenant more time to pay, the Guarantor is not released.",
        "A rent increase made under the terms of the Tenancy does not end this guarantee, as long as the Guarantor is told of it in writing.",
        "The Guarantor confirms that they have had a copy of the Tenancy, have had the chance to take legal advice, and are over 18.",
        "The death of the Tenant ends any liability for rent that falls due afterwards.",
        "This deed is governed by the law of England and Wales.",
    ]  # fmt: skip
    kept = clauses[:5] + sorted(rng.sample(clauses[5:9], rng.randint(2, 4)), key=clauses.index) + clauses[9:]  # fmt: skip
    text = page(
        rng.choice(("DEED OF GUARANTEE", "GUARANTOR AGREEMENT", "TENANCY GUARANTEE (made as a deed)")),
        f"Date: {_long(day)}",
        pools.columns([["Guarantor", f"{guarantor}, {own.street}, {own.city} {own.postcode}"], ["Landlord", landlord], ["Tenant", tenant], ["Property", f"{home.street}, {home.city} {home.postcode}"], ["Tenancy", f"starting {_long(begins)}"], ["Rent", f"{_gbp(rent)} a month"]]),
        rng.choice(("In return for the Landlord letting the Property to the Tenant, the Guarantor agrees as follows.", "The Landlord has agreed to grant the Tenancy because the Guarantor gives this guarantee.")),
        *(f"{index}. {clause}" for index, clause in enumerate(kept, 1)),
        f"Signed as a deed by the Guarantor: ______________________\nin the presence of\nWitness name: {witness}\nWitness signature: ______________________\nOccupation: {rng.choice(('teacher', 'nurse', 'accountant', 'electrician', 'librarian'))}",
        maybe(rng, 0.5, "The witness must not be the Tenant, the Landlord or a relative of the Guarantor."),
    )  # fmt: skip
    if rng.random() < 0.3:
        text = noise.ocr_noise(text, rng, 0.012)
    return Doc(text, pools.filename(rng, _EN, rng.choice(("guarantor agreement", "guarantor deed", "guarantor form signed"))))  # fmt: skip


# --- identity ------------------------------------------------------------------------------


def _death_certificate(rng: random.Random) -> Doc:
    died = pools.date(rng)
    age = rng.randint(48, 97)
    born = dt.date(died.year - age, rng.randint(1, max(1, died.month - 1)), 1) + _days(rng.randint(0, 27))  # fmt: skip
    age -= (born.month, born.day) > (died.month, died.day)
    female, place = rng.random() < 0.5, pools.address(rng, "us")
    name, kin = (
        pools.person(rng, "us", female),
        rng.choice(("daughter", "niece", "nephew", "cousin")),
    )
    filed = _weekday(died + _days(rng.randint(2, 8)))
    issued = _weekday(filed + _days(rng.randint(1, 60)))
    status = rng.choice(("Married", "Widowed", "Divorced", "Never married"))
    cause = rng.choice(("Acute myocardial infarction", "Pneumonia", "Metastatic carcinoma of the colon", "Cerebrovascular accident", "Chronic obstructive pulmonary disease"))  # fmt: skip
    county = f"{pools.person(rng, 'us').split()[-1]} County"
    fields = [
        ["1. Decedent's legal name", name.upper()],
        ["2. Sex", "Female" if female else "Male"],
        ["3. Social security number", f"9{pools.digits(rng, 2)}-00-{pools.digits(rng, 4)}"],
        ["4. Age at last birthday", str(age)],
        ["5. Date of birth", _long(born, "us")],
        ["6. Birthplace", pools.address(rng, "us").city],
        ["7. Residence", f"{place.street}, {place.city}, {place.state}"],
        ["8. Marital status", status],
        ["9. Father's name", f"{pools.person(rng, 'us', False).split()[0]} {name.split()[-1]}"],
        ["10. Mother's name before first marriage", pools.person(rng, "us", True)],
        ["11. Informant", f"{pools.person(rng, 'us', kin in ('daughter', 'niece'))} ({kin})"],
        ["12. Place of death", rng.choice(("Hospital, inpatient", "Decedent's home", "Hospice facility", "Nursing home"))],
        ["13. Date of death", _long(died, "us")],
        ["14. Time of death", f"{rng.randint(1, 12)}:{rng.randrange(60):02d} {rng.choice(('AM', 'PM'))}"],
        ["15. Cause of death", cause],
        ["16. Manner of death", "Natural"],
        ["17. Disposition", rng.choice(("Burial", "Cremation"))],
        ["18. Date filed", _long(filed, "us")],
    ]  # fmt: skip
    text = page(
        f"STATE OF {_STATES[place.state].upper()}\n{rng.choice(('DEPARTMENT OF HEALTH', 'OFFICE OF VITAL RECORDS'))}",
        "CERTIFICATE OF DEATH",
        pools.side_by_side(f"State file number {died.year}-{pools.digits(rng, 6)}", county),
        pools.columns(fields),
        f"Certifier: {pools.person(rng, 'us')}, {rng.choice(('MD', 'DO', 'Medical examiner'))}",
        rng.choice(
            (
                f"This is a true copy of the record on file in this office. Issued {_long(issued, 'us')}.",
                f"I certify that this is an exact reproduction of the document registered with this office.\nDate issued: {_long(issued, 'us')}",
            )
        ),
        maybe(rng, 0.7, "Not valid without the raised seal of the registrar."),
        f"{pools.person(rng, 'us')}\n{rng.choice(('State Registrar', 'Local Registrar', 'Deputy Registrar'))}",
    )  # fmt: skip
    if rng.random() < 0.6:
        text = noise.ocr_noise(text, rng, 0.015)
    return Doc(text, pools.filename(rng, _EN, rng.choice(("death certificate", "certified copy", "death cert"))))  # fmt: skip


def _evisa_status(rng: random.Random) -> Doc:
    checked = pools.date(rng)
    checked += _days(730) if checked.year < 2021 else _days(0)
    route, work, letter = rng.choice(
        (
            ("Skilled Worker", "You can work in the job listed on your certificate of sponsorship, and do some extra work in an eligible job.", "W"),
            ("Student", "You can work up to 20 hours a week in term time and full time in holidays.", "W"),
            ("Settled status under the EU Settlement Scheme", "You can work in any job.", "W"),
            ("Family, partner of a British citizen", "You can work in any job.", "R"),
            ("Graduate", "You can work in most jobs. You cannot work as a professional sportsperson.", "R"),
        )
    )  # fmt: skip
    settled = route.startswith("Settled")
    begins = checked - _days(rng.randint(30, 700))
    expires = "No time limit" if settled else _long(checked + _days(rng.randint(200, 1_100)))
    name = pools.person(rng, "uk")
    code = f"{letter}{_code(rng, 2)} {_code(rng, 3)} {_code(rng, 3)}"
    funds = "You cannot claim public funds, such as Universal Credit or Housing Benefit." if not settled else "You can claim public funds if you are eligible."  # fmt: skip
    text = page(
        rng.choice(("View and prove your immigration status", "Your eVisa", "UK Visas and Immigration\nOnline immigration status")),
        f"{name.upper()}",
        pools.columns([["Date of birth", _long(checked - _days(rng.randint(7_000, 19_000)))], ["Nationality", rng.choice(("Brazilian", "Indian", "Portuguese", "Nigerian", "Filipino", "Canadian", "Turkish"))], ["Status", route], ["Valid from", _long(begins)], ["Valid until", expires], ["UKVI account number", pools.digits(rng, 12)]]),
        rng.choice(("What you can do in the UK", "Your rights")) + f"\nWork: {work}\nRent: You can rent a home in England.\nTravel: Carry the passport that is linked to this account.\nBenefits: {funds}",
        f"{rng.choice(('Prove your status to someone else', 'Share code'))}\n{code}\nThe code can be used until {_long(checked + _days(90))}. The person checking also needs your date of birth.",
        maybe(rng, 0.6, "This status replaces the biometric residence permit. You do not need a card."),
        maybe(rng, 0.5, "Update your details if you get a new passport, move house or change your name."),
        maybe(rng, 0.5, f"Page printed on {_day(checked)}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("evisa", "immigration status", "share code"))))  # fmt: skip


def _medicare_card(rng: random.Random) -> Doc:
    start = _month(pools.date(rng), 0)
    letters = "ACDEFGHJKMNPQRTUVWXY"
    # The first place of a real number is never a zero.
    number = f"0{rng.choice(letters)}{rng.choice(letters)}{rng.randrange(10)}-{rng.choice(letters)}{rng.choice(letters)}{rng.randrange(10)}-{rng.choice(letters)}{rng.choice(letters)}{pools.digits(rng, 2)}"  # fmt: skip
    medical = start if rng.random() < 0.7 else _month(start, rng.randint(3, 30))
    form = [["HOSPITAL (PART A)", f"{start:%m-%d-%Y}"], ["MEDICAL (PART B)", f"{medical:%m-%d-%Y}"]]
    back = rng.sample(
        (
            "Carry this card with you when you are away from home.",
            "Let your hospital or doctor see your card when you need care.",
            "Your number is private. Give it only to people who care for you or to your plan.",
            "If you find this card, drop it in any mailbox.",
            "You can ask for a new card if yours is lost or damaged.",
        ),
        rng.randint(2, 4),
    )
    text = page(
        rng.choice(("MEDICARE HEALTH INSURANCE", "UNITED STATES\nMEDICARE HEALTH INSURANCE")),
        f"Name/Nombre\n{pools.person(rng, 'us').upper()}",
        f"Medicare Number/Número de Medicare\n{number}",
        pools.columns([["Entitled to/Con derecho a", "Coverage starts/Cobertura empieza"], *form]),
        maybe(rng, 0.4, "SIGNATURE ____________________"),
        "\n".join(back),
        maybe(rng, 0.5, "Questions about your coverage? Call the number on the back of your handbook."),
    )  # fmt: skip
    if rng.random() < 0.8:
        text = noise.ocr_noise(text, rng, 0.02)
    return Doc(text, pools.filename(rng, _EN, rng.choice(("medicare card", "medicare card front and back", "insurance card mom"))))  # fmt: skip


# --- manuals -------------------------------------------------------------------------------


def _telescope(rng: random.Random) -> Doc:
    brand, aperture, focal = pools.brand(rng, rng.choice(("us", "uk"))), *rng.choice(((70, 700), (114, 900), (130, 650), (150, 750)))  # fmt: skip
    kind = "refractor" if aperture == 70 else "reflector"
    eyepieces = rng.choice(((25, 10), (20, 9), (26, 10)))
    targets = (
        ("The Moon", "best a few days before or after half, when shadows are long"),
        ("Jupiter", "look for four small points in a line, its brightest moons"),
        ("Saturn", "the rings show at 60x and above"),
        ("The Pleiades", "use the lowest power so that the whole cluster fits"),
        ("The Orion Nebula", "find the sword below the belt on a dark winter night"),
        ("Albireo", "a double star, one gold and one blue"),
    )
    faults = (
        ("I see nothing but black", "Remove both dust caps. Start with the low-power eyepiece and aim at the Moon."),
        ("The image is blurred", "Turn the focus knob slowly through its full travel. Let the tube cool outdoors for 30 minutes."),
        ("The object drifts away", "The Earth is turning. Follow it with the slow-motion cable."),
        ("The image is upside down", "This is normal in an astronomical telescope."),
    )  # fmt: skip
    text = page(
        f"{brand} {aperture} mm {kind}\n{rng.choice(('Instruction manual', 'Assembly and user guide', 'Getting to know your telescope'))}",
        "WARNING: Never look at the Sun through the telescope or the finder. It causes instant and permanent eye damage. Do not leave children alone with the telescope in daylight.",
        f"In the box\nOptical tube, tripod, mount, {eyepieces[0]} mm and {eyepieces[1]} mm eyepieces, red dot finder, " + ("star diagonal." if kind == "refractor" else "counterweight and shaft."),
        "Assembly\n1. Spread the tripod legs and push the tray down until it locks.\n2. Set the mount on the tripod and tighten the bolt from below.\n"
        + ("3. Slide the counterweight onto the shaft and put the safety cap back on the end.\n4. Lay the tube in the rings and close the clamps.\n5. Balance the tube: with the locks loose, it should stay where you leave it." if kind == "reflector" else "3. Fix the tube to the mount with the two hand screws.\n4. Push the star diagonal into the focuser, then the eyepiece into the diagonal."),
        "Aligning the finder\nDo this by day. Point the telescope at something at least 500 yards away, such as a chimney. Center it in the eyepiece. Then turn the two small screws on the finder until the red dot sits on the same spot.",
        f"Magnification\nDivide the focal length of the telescope by that of the eyepiece: {focal} / {eyepieces[0]} = {focal // eyepieces[0]}x, {focal} / {eyepieces[1]} = {focal // eyepieces[1]}x. More than {aperture * 2}x gives a larger but dimmer and softer image.",
        maybe(rng, 0.8, "First things to look at\n" + "\n".join(f"{name}: {tip}" for name, tip in rng.sample(targets, rng.randint(3, 5)))),
        maybe(rng, 0.7, "If something goes wrong\n" + "\n".join(f"{name}. {cure}" for name, cure in rng.sample(faults, rng.randint(2, 4)))),
        "Care\nCover the tube when you finish. Blow dust off with a hand blower; do not wipe the " + ("lens" if kind == "refractor" else "mirror") + " with a cloth. Store it somewhere dry.",
        maybe(rng, 0.4, f"{rng.choice((2, 5))}-year limited warranty. Keep the box in case you need to send it back."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("telescope manual", f"{brand} {aperture}mm", "telescope guide"))))  # fmt: skip


def _generator(rng: random.Random) -> Doc:
    brand = pools.brand(rng, "us")
    watts, tank, oil = rng.choice(
        ((2_200, 1.2, 10), (3_500, 4, 20), (4_500, 4, 20), (5_700, 5.8, 34), (7_500, 7.2, 34))
    )
    title = rng.choice(("OWNER'S MANUAL", "OPERATOR'S MANUAL", "Setup and operation"))
    hours = rng.choice((8, 10, 11))
    loads = (("Refrigerator", 700, 2_200), ("Sump pump, 1/2 HP", 1_050, 2_150), ("Furnace fan", 800, 1_300), ("Window air conditioner", 1_200, 1_800), ("Microwave oven", 1_000, 1_000), ("Television", 200, 200), ("Eight LED lights", 80, 80))  # fmt: skip
    upkeep = (("Oil level", "every use"), ("Oil change", "first 25 hours, then every 100"), ("Air filter", "every 50 hours"), ("Spark plug", "every 200 hours or once a year"), ("Fuel in storage", "drain, or add stabilizer after 30 days"))  # fmt: skip
    text = page(
        f"{brand} {watts}\nPortable generator\n{title}",
        "DANGER: CARBON MONOXIDE\nUsing a generator indoors CAN KILL YOU IN MINUTES. Exhaust contains a poison gas you cannot see or smell. Run it only outdoors, at least 20 feet from doors, windows and vents, with the exhaust pointing away. Never use it in a garage, even with the door open.",
        "Specifications\n" + pools.columns([["Running watts", f"{watts:,}"], ["Starting watts", f"{watts * 5 // 400 * 100:,}"], ["Fuel tank", f"{tank} gal"], ["Run time at half load", f"{hours} hours"], ["Oil", f"SAE 10W-30, {oil} fl oz"]]),
        f"Before the first start\nThe engine is shipped without oil. Stand the unit on level ground, add {oil} fl oz of oil and check the dipstick. Fill the tank with fresh unleaded gasoline. Do not use fuel with more than 10% ethanol.",
        "Starting\n1. Unplug everything from the panel.\n2. Turn the fuel valve to ON and the choke to START.\n3. Set the switch to RUN and pull the cord firmly.\n4. When the engine warms up, move the choke to RUN.\n5. Let it settle for a minute, then plug in one appliance at a time, largest first.",
        "Stopping\nTurn off and unplug the loads. Let the engine run for two minutes to cool, set the switch to STOP and close the fuel valve.",
        maybe(rng, 0.8, "How much can it run?\nAdd up the running watts, then add the highest starting figure on your list.\n" + pools.columns([["Appliance", "Running", "Starting"], *[[name, f"{low:,}", f"{high:,}"] for name, low, high in rng.sample(loads, rng.randint(3, 6))]], align="lrr")),
        "Powering the house\nNever plug the generator into a wall outlet. The current can go back into the utility lines and kill a worker. A licensed electrician must install a transfer switch.",
        maybe(rng, 0.8, "Maintenance\n" + pools.columns([list(row) for row in rng.sample(upkeep, rng.randint(3, 5))])),
        maybe(rng, 0.6, "Refueling\nTurn the engine off and wait 15 minutes. Fuel spilled on a hot engine can catch fire."),
        maybe(rng, 0.5, "Will not start: check the oil level first. The low-oil sensor stops the engine before it is damaged."),
        maybe(rng, 0.4, f"Service and parts: {pools.phone(rng, 'us')}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("generator manual", f"{brand} {watts}", "generator owners manual"))))  # fmt: skip


def _injector_pen(rng: random.Random) -> Doc:
    name = rng.choice(("Velmora", "Ostrenza", "Lunexa", "Tarvique"))
    warm, hold, window = rng.choice((15, 30, 45)), rng.choice((5, 10, 15)), rng.choice((7, 14, 30))
    asks = (
        ("What if I pull the pen away too early?", "Do not use a second pen. Call your doctor or pharmacist and tell them how much liquid was left on the skin."),
        ("Is an air bubble a problem?", "No. Small bubbles are normal and do not harm you."),
        ("There is a drop of blood. What now?", "Press a cotton ball on the spot. Do not rub."),
        ("Can I travel with it?", f"Yes. Use a cool bag. Once out of the refrigerator, the pen lasts {window} days."),
    )  # fmt: skip
    text = page(
        f"INSTRUCTIONS FOR USE\n{name} injection, for use under the skin\nSingle-dose prefilled pen",
        rng.choice(("Read these steps before your first dose and each time you get a refill. There may be new information.", "Your nurse should show you how to use the pen before you do it alone.")),
        "Parts of the pen\nBefore use: base cap, clear window, needle shield (needle inside), purple button.\nAfter use: the window turns solid yellow and the shield locks.",
        f"Storage\nKeep pens in the refrigerator, in the carton. Do not freeze. A pen can stay at room temperature for up to {window} days.",
        f"STEP 1  Get ready\nTake one pen from the refrigerator and wait {warm} minutes. Do not warm it in water or a microwave. Wash your hands. Check the date and look through the window: the liquid should be clear and colorless.",
        "STEP 2  Choose where to inject\nUse the front of the thigh or the belly, at least 2 inches from the navel. Someone else may use the back of your upper arm. Change the place each time. Avoid skin that is bruised, red or hard. Wipe with alcohol and let it dry.",
        f"STEP 3  Inject\nPull the base cap straight off. Do not put it back on. Place the pen flat on the skin and press down until it clicks. Hold for {hold} seconds, until you hear a second click and the window is yellow. Lift straight up.",
        "STEP 4  Throw it away\nPut the used pen in a sharps container right away. Do not put it in the household trash or recycling.",
        maybe(rng, 0.8, "Common questions\n" + "\n".join(f"{ask}\n{reply}" for ask, reply in rng.sample(asks, rng.randint(2, 4)))),
        maybe(rng, 0.5, "Do not use the pen if it was dropped on a hard surface, even if you cannot see a crack."),
        maybe(rng, 0.6, f"Keep the pen and all medicines out of the reach of children.\nHelp line: {pools.phone(rng, 'us')}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("instructions for use", f"{name} pen", "injection steps"))))  # fmt: skip


# --- reading -------------------------------------------------------------------------------


def _book_review(rng: random.Random) -> Doc:
    writer, critic = _people(rng, "uk", 2)
    while critic.split()[-1] == writer.split()[-1]:
        critic = pools.person(rng, "uk")
    short, hero = writer.split()[-1], rng.choice(("Edith", "Marcus", "Ines", "Tobias"))
    title, scene, story = rng.choice(
        (
            ("The Weight of Small Rooms", "a boarding house on a wind-beaten coast", f"{hero}, who has come to value the furniture and stays for eleven years"),
            ("Low Water", "a town that a reservoir is about to cover", f"{hero}, the last surveyor, paid to list what will be lost"),
            ("An Inventory of Thunder", "a weather station above the tree line", f"{hero}, who keeps two logbooks and shows the office only one"),
            ("The Understudy's House", "a theatre that has been closing for thirty years", f"{hero}, who knows every part and has never gone on"),
        )
    )  # fmt: skip
    praise = [
        f"{short} writes sentences that look plain until you try to remove a word. A page about a kettle turns out to be about a marriage, and you notice only when the kettle is gone.",
        "The middle section, forty pages in which almost nothing happens, is the best thing in the book. Time passes in it as it does in a waiting room, by objects rather than by hours.",
        "The minor characters are drawn in two strokes and stay in the mind for days. A postman who appears three times has more life than most heroes.",
        "The dialogue is very funny, in the way of people who do not know that they are being funny and would be hurt to hear it.",
    ]  # fmt: skip
    doubts = [
        "Not everything works. The letters that interrupt the story explain what we had already guessed, and the last of them ties a knot that was better loose.",
        f"There is a cousin who exists only to carry news. When a novelist is this good at silence, it is a pity to see {short} send in a messenger.",
        "The historical detail is sometimes worn like a borrowed coat. We are told the price of coal more often than any of these people would have mentioned it.",
    ]  # fmt: skip
    ends = (
        "I finished it on a train and missed my stop. I cannot think of a better recommendation, or a more honest one.",
        "It is a book to lend to one person only, and to ask for back.",
        "The final image, which I will not describe, does what endings seldom do: it makes the first page better.",
    )
    text = page(
        f"{pools.brand(rng, 'uk')} Review of Books",
        rng.choice(("Fiction", "Books", "New novels")) + f"\n{rng.choice(('What the walls remember', 'A quiet kind of trouble', 'The art of staying put', 'Nothing happens, beautifully'))}",
        f"{title}\nby {writer}\n{pools.brand(rng, 'uk')} Books, {rng.randint(212, 418)} pages, {_gbp(rng.choice((1_499, 1_699, 1_899, 2_000)))}",
        f"Reviewed by {critic}",
        f"There is a moment early in {title} when a door is left open and nobody gets up to close it. Another writer would make a scene of it. {short} lets the draught run through the next two hundred pages.",
        f"The novel is set in {scene}. At its centre is {story}. That is nearly all the plot, and a summary makes it sound thinner than it is.",
        *rng.sample(praise, rng.randint(2, 3)),
        *rng.sample(doubts, rng.randint(1, 2)),
        maybe(rng, 0.5, f"This is {short}'s {rng.choice(('third', 'fourth', 'fifth'))} novel. The earlier ones were praised for their restraint, a word reviewers use when they are not sure whether they were bored. Here the restraint has a purpose."),
        rng.choice(ends),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("book review", f"review {title}", "review of books"))))  # fmt: skip


def _museum_essay(rng: random.Random) -> Doc:
    maker = pools.person(rng, "uk")
    last, born = maker.split()[-1], rng.randint(1838, 1889)
    town = rng.choice(("Harrowby Sound", "Little Averley", "Port Ennick", "Saltmarsh Cross"))
    craft, stuff, objects = rng.choice(
        (
            ("quilts", "cloth", ("Night Harbour, cotton and wool", "Quilt with mourning border, silk and cotton", "Child's coverlet, flour sacks")),
            ("ceramics", "clay", ("Tall jar with tide marks, stoneware", "Six cups, slip-glazed earthenware", "Harvest dish, tin glaze")),
            ("woodcuts", "wood", ("Gulls over the Slipway, ink on paper", "The Net Loft, two blocks", "Winter Market, ink and wash")),
        )
    )  # fmt: skip
    shown = rng.sample(objects, rng.randint(2, 3))
    entries = []
    for number, name in enumerate(shown, rng.randint(4, 40)):
        size = f"{rng.randint(18, 190)} x {rng.randint(15, 160)} cm"
        entries.append(f"{number}\n{name}, {born + rng.randint(24, 52)}\n{size}\n{rng.choice(('Private collection', 'Gift of the family of the maker', 'Purchased with the help of the Friends of the Museum'))}")  # fmt: skip
    body = [
        f"For most of the last century {last} was a footnote. The {craft} were known, and even loved, in the houses where they had always been, but the name was attached to them only by habit, as one speaks of a neighbour's apple tree.",
        f"{last} was born in {town} in {born}, the {rng.choice(('third', 'fourth', 'fifth'))} child of a ropemaker, and left the town, as far as we know, twice. What reached {town} from outside came by sea and in small pieces: a printed calendar, a foreign tile, a sailor's handkerchief. All three can be found again in the work, changed by memory and by {stuff}.",
        "It is tempting to call such work naive. The word tells us more about the visitor than about the maker. The account books in the museum's archive, shown here for the first time, record eleven trials of a single blue, each with its cost and a remark, most often \"no\".",
        f"Critics have looked for a teacher and found none. A likelier school was the {rng.choice(('chapel', 'harbour office', 'sail loft'))}, where patterns were copied, repeated and corrected in public. The habit of repeating with one deliberate change runs through everything in this room.",
        "The late pieces are darker, and shortages explain only part of it. In them the border, which had always held the picture in, begins to break. A line leaves the frame and does not return.",
        f"An exhibition cannot restore what was lost. Of about {rng.randint(140, 320)} works mentioned in the letters, we have traced {rng.randint(41, 88)}. The empty places in the last gallery are meant to be noticed.",
    ]  # fmt: skip
    kept = body[:3] + sorted(rng.sample(body[3:], rng.randint(1, 3)), key=body.index)
    text = page(
        f"{maker}: {rng.choice(('The Border and the Sea', 'A Life in Eleven Blues', 'Things Made at Home'))}\n{pools.brand(rng, 'uk')} Museum of {rng.choice(('Art', 'Decorative Arts', 'Craft and Design'))}",
        rng.choice(("Catalogue of the exhibition", "Exhibition catalogue")) + maybe(rng, 0.6, f"\nEdited by {pools.person(rng, 'uk')}"),
        f"{rng.choice(('No Pupil, No Master', 'What the Tide Brought In', 'Eleven Trials of a Single Blue'))}\n{pools.person(rng, 'uk')}",
        *kept,
        "CATALOGUE\n" + "\n\n".join(entries),
        maybe(rng, 0.5, "Notes\n1. Letter to a sister, undated, museum archive, box 3.\n2. The calendar is reproduced on the facing page."),
        str(rng.randint(11, 96)),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("exhibition catalogue", "museum catalogue", f"{last} catalogue"))))  # fmt: skip


def _accident_report(rng: random.Random) -> Doc:
    # A report takes about a year, so the event is a year before the newest document.
    happened = pools.date(rng) - _days(330)
    crossing = rng.choice(("Marl Lane", "Thornfield", "Hatherby", "Old Mill"))
    minute, speed = rng.randint(6 * 60, 21 * 60), rng.randrange(35, 75, 5)
    report = f"{rng.randint(1, 19):02d}/{(happened + _days(330)).year}"
    kind, summary, cause, factors, advice = rng.choice(
        (
            (
                "Collision at a level crossing",
                f"a passenger train travelling at {speed} mph struck a farm trailer on {crossing} level crossing. The driver of the tractor was not hurt. Two passengers were treated for minor injuries and the leading coach was damaged below the windows.",
                "The tractor driver began to cross without telephoning the signaller, having formed the view, from years of use, that no train was due at that hour.",
                ("the sign asking users of long vehicles to telephone was partly hidden by a hedge", "the telephone had been out of order twice in the previous month, and regular users had stopped relying on it", "a change to the timetable had not been passed to the landowner"),
                ("review how changes to train times are given to people who use private crossings every day", "check that signs at crossings of this type can be read from the driving seat of a tractor"),
            ),
            (
                "Train passed a signal at danger",
                f"an empty train passed a red signal near {crossing} junction and stopped 140 metres beyond it. A freight train had cleared the junction 50 seconds earlier. Nobody was hurt and there was no damage.",
                "The driver braked too late because they had misread the signal for the line alongside.",
                ("low sun behind the signal made it hard to see for about nine minutes that day", "the two signals stand close together on a curve", "the driver was on a fifth early shift in a row and probably tired"),
                ("move or shade the signal so that it can be told apart from the one beside it", "look again at how rosters limit consecutive early starts"),
            ),
            (
                "Derailment of a freight train",
                f"four wagons of a freight train came off the track at {crossing} sidings at about {speed // 5} mph. Some 90 metres of track were damaged and the line stayed closed for three days. There were no injuries.",
                "The gap between the rails widened under the train because several sleepers in a row could no longer hold the fastenings.",
                ("the weekly inspection was done on foot in poor light and recorded the sleepers as fair", "water had collected in the ballast since a drain was blocked", "a repair planned for the spring had been put off twice"),
                ("change how the condition of timber sleepers is recorded, so that a run of weak ones stands out", "make sure that a repair put off more than once is seen by a senior engineer"),
            ),
        )
    )  # fmt: skip
    found = "\n".join(f"{chr(97 + i)}. {item}." for i, item in enumerate(rng.sample(factors, rng.randint(2, 3))))  # fmt: skip
    text = page(
        f"{rng.choice(('Rail Safety Investigation Office', 'Office for Rail Accident Investigation'))}\nReport {report}",
        f"{kind}\n{crossing}, {_long(happened)}",
        rng.choice(
            (
                "This investigation was carried out to improve railway safety by finding out what happened and why. It does not establish blame or liability.",
                "The sole purpose of this report is to prevent accidents. It should not be used to assign fault.",
            )
        ),
        f"Summary\n1. At {_minutes(minute)} hrs on {_WEEKDAYS[happened.weekday()]} {_long(happened)}, {summary}",
        f"The sequence of events\n2. The day was {rng.choice(('dry and clear', 'overcast, with light rain', 'bright, after a frost'))}. Records from the train show that the brakes were applied at {_minutes(minute)} hrs and that they worked as designed. The signaller learned of the event by radio and stopped all trains within {rng.randint(2, 5)} minutes.",
        maybe(rng, 0.7, "3. Investigators examined the site, the train's data recorder, maintenance records and the signaller's voice recordings, and spoke to eleven witnesses. Memories differed on small points, and where they did the recorded evidence has been preferred."),
        f"Immediate cause\n{cause}",
        f"Factors that contributed\n{found}",
        maybe(rng, 0.6, "What did not contribute\nThe train was in good order. The crew were qualified, had passed their medical checks and were not using a telephone."),
        maybe(rng, 0.5, "Previous occurrences\nThe office has looked into three similar events in ten years. One earlier recommendation was accepted but had not been carried out when this event took place."),
        "Recommendations\n" + "\n".join(f"{i}. The infrastructure manager should {item}." for i, item in enumerate(advice, 1)),
        maybe(rng, 0.5, "Glossary\nBallast: the crushed stone under the track.\nSignaller: the person who controls the movement of trains in an area."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("investigation report", f"report {report.replace('/', '-')}", f"{crossing} accident report"))))  # fmt: skip


# --- triage --------------------------------------------------------------------------------


def _breach_notice(rng: random.Random) -> Doc:
    sent = _weekday(pools.date(rng))
    found = sent - _days(rng.randint(35, 120))
    begun = found - _days(rng.randint(2, 40))
    firm, place = pools.company(rng, "us"), pools.address(rng, "us")
    taken = ("name", "mailing address", "date of birth", "Social Security number", "driver's license number", "health insurance number", "account number, without the password")  # fmt: skip
    listed = sorted(rng.sample(taken[1:], rng.randint(2, 4)), key=taken.index)
    months = rng.choice((12, 24))
    name = pools.person(rng, "us")
    steps = [
        "Look over your bank and card statements for charges you do not know.",
        "Ask each of the three credit bureaus for a free copy of your credit report.",
        "Consider a security freeze. It is free and stops new accounts from being opened in your name.",
        "Be careful with calls or emails that mention this incident. We will never ask for your password.",
        "Report suspected identity theft to the police and to your state attorney general.",
    ]
    text = page(
        f"{firm}\n{place.city}, {place.state}",
        f"{_long(sent, 'us')}",
        f"{name}\n{pools.address(rng, 'us').street}",
        rng.choice(("NOTICE OF DATA BREACH", "Re: Notice of data security incident")),
        f"Dear {name}:",
        "We are writing about an incident that may have involved some of your personal information.",
        f"What happened\nOn {_long(found, 'us')} we noticed unusual activity on our network. We shut down the affected systems and hired outside specialists. They found that someone without permission copied files between {_long(begun, 'us')} and {_long(found, 'us')}.",
        f"What information was involved\nThe files included your name, {', '.join(listed[:-1])} and {listed[-1]}. We have no evidence that this information has been misused.",
        maybe(rng, 0.7, "What we are doing\nWe have changed all passwords, added monitoring and told law enforcement. This letter was not delayed at their request."),
        f"Free monitoring\nWe are offering {months} months of credit monitoring at no cost. Enroll by {_long(sent + _days(90), 'us')} with the code {_code(rng, 4)}-{_code(rng, 4)}-{_code(rng, 4)}. You do not need a credit card.",
        "What you can do\n" + "\n".join(f"- {step}" for step in rng.sample(steps, rng.randint(2, 4))),
        f"For more information\nCall {pools.phone(rng, 'us')}, Monday to Friday, 9 a.m. to 9 p.m. Eastern.",
        rng.choice(("We are sorry for the worry this may cause you.", "We regret that this happened and take the trust you place in us seriously.")),
        f"Sincerely,\n{pools.person(rng, 'us')}\n{rng.choice(('Chief Privacy Officer', 'President', 'General Counsel'))}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("data breach letter", "notice letter", "security incident"))))  # fmt: skip


def _visa_refusal(rng: random.Random) -> Doc:
    decided = _weekday(pools.date(rng))
    applied = _weekday(decided - _days(rng.randint(14, 45)))
    nights, money = rng.choice((7, 10, 14, 21)), rng.randrange(180_000, 520_000, 10_000)
    reasons = (
        f"You say that you will spend {_gbp(money)} on this visit. Your bank records show a balance of less than half that sum until nine days before you applied. You have not explained where the later deposits came from, so I cannot be satisfied that the money is available to you.",
        "You state that you are employed, but the letter from your employer gives no salary, no start date and no approval for leave. I have given it little weight.",
        "You have given few details of family, property or other ties in your home country. I am not satisfied that you intend to leave the UK at the end of your visit.",
        f"You plan to stay for {nights} nights, yet you have not provided a plan for the visit or an address where you will stay.",
        "Your sponsor's letter says that they will pay for the trip. No evidence of their income or of your relationship has been provided.",
    )
    text = page(
        rng.choice(("UK Visas and Immigration", "Home Office\nUK Visas and Immigration")),
        rng.choice(("REFUSAL OF ENTRY CLEARANCE", "Notice of decision: refusal of visit visa")),
        pools.columns([["Applicant", pools.person(rng, "uk")], ["Reference", f"GWF{pools.digits(rng, 9)}"], ["Date of application", _long(applied)], ["Date of decision", _long(decided)], ["Visa type", rng.choice(("Standard visitor", "Visitor, tourism", "Visitor, family"))]]),
        "Dear applicant,",
        "You applied for a visa to visit the UK. I have considered your application against the Immigration Rules for visitors and have refused it.",
        "Reasons for refusal\n" + "\n".join(f"- {reason}" for reason in rng.sample(reasons, rng.randint(2, 3))),
        f"I am therefore not satisfied that you meet the requirements of paragraph V 4.2{rng.choice(('(a) and (c)', '(a), (c) and (e)', '(e)'))} of the Rules.",
        rng.choice(
            (
                "There is no right of appeal against this decision and no right to an administrative review.",
                "This decision cannot be appealed. You may be able to apply for a judicial review.",
            )
        ),
        "You may apply again at any time. A new application should address the points above and will need a new fee." if rng.random() < 0.8 else "You are welcome to reapply if your circumstances change.",
        maybe(rng, 0.6, "Your passport and documents are being returned to the visa application centre. You will get a message when they are ready to collect."),
        maybe(rng, 0.5, "You must declare this refusal in future applications to the UK and to some other countries."),
        f"Entry Clearance Officer\n{rng.choice(('Decision making centre, Croydon', 'Decision making centre, Sheffield'))}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("visa refusal", "decision letter", "refusal notice"))))  # fmt: skip


def _claim_denied(rng: random.Random) -> Doc:
    sent = _weekday(pools.date(rng))
    loss = sent - _days(rng.randint(25, 90))
    place, name = pools.address(rng, "us"), pools.person(rng, "us")
    what, seen, rule = rng.choice(
        (
            ("water damage to the kitchen ceiling", "a slow leak at a pipe joint, with staining and rot that take many months to form", "We do not insure loss caused by continuous or repeated leakage over a period of weeks, months or years."),
            ("damage to the roof", "brittle, curled shingles across all slopes and no mark of hail or wind", "We do not insure loss caused by wear and tear, deterioration or lack of maintenance."),
            ("cracks in the foundation wall", "movement of the soil on the downhill side of the house", "We do not insure loss caused by settling, shrinking or earth movement."),
            ("flooding of the basement", "surface water that came in under the back door during the storm", "We do not insure loss caused by flood or surface water."),
        )
    )  # fmt: skip
    text = page(
        f"{pools.brand(rng, 'us')} {rng.choice(('Insurance Company', 'Mutual Insurance', 'Property & Casualty'))}\nClaims Department",
        _long(sent, "us"),
        f"{name}\n{place.street}\n{place.city}, {place.state} {place.postcode}",
        pools.columns([["Claim number", f"{rng.choice('HPC')}{pools.digits(rng, 8)}"], ["Policy number", f"HO-{pools.digits(rng, 7)}"], ["Date of loss", _long(loss, "us")], ["Reported loss", what]]),
        f"Dear {name}:",
        rng.choice(("We have finished our review of your claim. We are unable to pay it, for the reasons explained below.", "Thank you for your patience while we looked into your claim. Unfortunately, your policy does not cover this loss.")),
        f"What we found\nOur adjuster, {pools.person(rng, 'us')}, visited your home on {_long(_weekday(loss + _days(rng.randint(4, 12))), 'us')}. The inspection found {seen}.",
        f"What your policy says\nHomeowners form, Section I, Exclusions:\n\"{rule}\"",
        "Because the cause of this loss is excluded, no payment will be made.",
        maybe(rng, 0.6, "This decision is based on what we know today. We keep all our rights under the policy, including any we have not mentioned."),
        "If you disagree\n" + rng.choice(("Send us any report, photo or repair estimate you would like us to consider. We will look at the claim again.", "You may ask for a second review in writing within 60 days. Include anything that was not available to our adjuster.")),
        maybe(rng, 0.8, f"You may also contact the {_STATES[place.state]} Department of Insurance."),
        maybe(rng, 0.4, "Please take steps to protect your home from more damage and keep the bills."),
        f"Sincerely,\n{pools.person(rng, 'us')}\nClaims {rng.choice(('Specialist', 'Examiner', 'Representative'))}\n{pools.phone(rng, 'us')}",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("claim decision", "claim letter", "home insurance claim"))))  # fmt: skip


def _energy_quote(rng: random.Random) -> Doc:
    day, place = pools.date(rng), pools.address(rng, "uk")
    electric, gas = rng.randrange(1_800, 4_300, 100), rng.randrange(7_500, 17_000, 500)
    rows = [["Supplier and tariff", "Electricity p/kWh", "Gas p/kWh", "Yearly cost", "Exit fee"]]
    deals = []
    standing = rng.randrange(8_000, 9_800) / 100
    for tariff in rng.sample(("Fixed 12 months", "Fixed 18 months", "Tracker", "Green fixed 12 months", "Fixed 24 months"), rng.randint(3, 4)):  # fmt: skip
        power, heat = rng.randrange(2_050, 2_890) / 100, rng.randrange(520, 760) / 100
        cost = round(electric * power + gas * heat + standing * 365)
        leave = rng.choice((0, 5_000, 7_500))
        deals.append((cost, f"{pools.brand(rng, 'uk')} {tariff}", power, heat, leave))
    deals.sort(key=lambda deal: deal[0])
    rows += [[name, f"{power:.2f}", f"{heat:.2f}", _gbp(cost), _gbp(leave) if leave else "None"] for cost, name, power, heat, leave in deals]  # fmt: skip
    now = round(deals[0][0] * rng.uniform(1.04, 1.25))
    text = page(
        f"{pools.brand(rng, 'uk')} {rng.choice(('Compare', 'Switching', 'Energy Finder'))}",
        rng.choice(("Your energy comparison", "Your personal energy quote", "Results: gas and electricity")),
        pools.columns([["Prepared for", pools.person(rng, "uk")], ["Postcode", place.postcode], ["Date", _long(day)], ["Electricity use", f"{electric:,} kWh a year"], ["Gas use", f"{gas:,} kWh a year"], ["Your tariff now", f"Standard variable, about {_gbp(now)} a year"]]),
        pools.columns(rows, align="lrrrr"),
        f"Switching to the cheapest deal could save you about {_gbp(now - deals[0][0])} a year.",
        f"All costs include standing charges of {standing:.2f}p a day for both fuels and VAT at 5%. Figures are estimates based on the use you gave us. What you pay depends on how much you use.",
        rng.choice(("This quote is not an order. Nothing changes until you choose a deal and confirm.", f"Prices were correct on {_day(day)} and suppliers can withdraw a tariff without notice.")),
        maybe(rng, 0.6, "If you switch, you have 14 days to change your mind. Your supply is not interrupted and nobody needs to visit."),
        maybe(rng, 0.5, "We earn a commission from some suppliers. It does not change the order of the results."),
        maybe(rng, 0.4, f"Saved as quote {_code(rng, 7)}"),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("energy quote", "energy comparison", "tariff comparison"))))  # fmt: skip


def _school_transcript(rng: random.Random) -> Doc:
    leaves = rng.randint(2020, 2026)
    points = {"A": 4.0, "A-": 3.7, "B+": 3.3, "B": 3.0, "B-": 2.7, "C+": 2.3, "C": 2.0}
    years = (
        ("Grade 9", ("English 9", "Algebra I", "Biology", "World Geography", "Spanish I", "Physical Education")),
        ("Grade 10", ("English 10", "Geometry", "Chemistry", "World History", "Spanish II", "Studio Art")),
        ("Grade 11", ("American Literature", "Algebra II", "Physics", "U.S. History", "Spanish III", "Band")),
        ("Grade 12", ("Composition", "Statistics", "Environmental Science", "Government", "Economics", "Ceramics")),
    )  # fmt: skip
    place, strength = pools.address(rng, "us"), rng.choice((0, 1, 2))
    blocks, earned, total = [], 0.0, 0.0
    for index, (grade, courses) in enumerate(years[: rng.choice((3, 4, 4))]):
        taken = [course for course in courses if rng.random() < 0.92]
        rows = []
        for course in taken:
            mark = rng.choice(list(points)[strength : strength + 5])
            earned, total = earned + 1.0, total + points[mark]
            rows.append([course, mark, "1.0"])
        blocks.append(f"{grade}, {leaves - 4 + index}-{leaves - 3 + index}\n" + pools.columns([["Course", "Grade", "Credit"], *rows], align="lrr"))  # fmt: skip
    done = len(blocks) == 4
    born = dt.date(leaves - 18, rng.randint(1, 12), rng.randint(1, 28))
    text = page(
        f"{pools.brand(rng, 'us')} High School\n{_door(place)}, {place.city}, {place.state} {place.postcode}",
        rng.choice(("OFFICIAL TRANSCRIPT", "HIGH SCHOOL TRANSCRIPT", "Student academic record")),
        pools.columns([["Student", pools.person(rng, "us")], ["Student ID", pools.digits(rng, 7)], ["Date of birth", _day(born, "us")], ["Graduation", f"June {leaves}" if done else f"Expected June {leaves}"]]),
        *blocks,
        pools.columns([["Credits earned", f"{earned:.1f}"], ["Cumulative GPA, unweighted", f"{total / earned:.2f}"]]),
        maybe(rng, 0.4, f"Class rank: {rng.randint(12, 140)} of {rng.randint(180, 420)}"),
        maybe(rng, 0.6, "Grading scale: A 90-100, B 80-89, C 70-79, D 60-69, F below 60"),
        maybe(rng, 0.6, "Not official unless signed and sealed by the registrar."),
        f"{pools.person(rng, 'us')}, Registrar",
    )  # fmt: skip
    if rng.random() < 0.3:
        text = noise.ocr_noise(text, rng, 0.012)
    return Doc(text, pools.filename(rng, _EN, rng.choice(("transcript", "high school transcript", "school record"))))  # fmt: skip


def _gp_referral(rng: random.Random) -> Doc:
    day, clinic = _weekday(pools.date(rng)), pools.address(rng, "uk")
    clinic_for, problem, history, ask = rng.choice(
        (
            ("Dermatology", "a mole on the left shoulder that has grown over four months", "It is 8 mm across with an uneven edge and two colours. It has not bled. There is no family history of skin cancer.", "I would be grateful for your opinion and for removal if you think it right."),
            ("Orthopaedics", "pain in the right knee for over a year", "Walking is limited to half a mile. Six sessions of physiotherapy gave short relief. X-ray shows moderate loss of joint space on the inner side.", "Please would you see this patient to discuss the options, including surgery."),
            ("Ear, Nose and Throat", "a blocked nose and loss of smell since the spring", "Two courses of steroid spray have not helped. I can see polyps on both sides.", "I would welcome your assessment and advice on treatment."),
            ("Cardiology", "palpitations that come on at rest, two or three times a week", "They last some ten minutes, with light-headedness but no faint. The ECG in the surgery was normal and thyroid function is in range.", "Please could you assess and arrange a longer recording if needed."),
            ("Neurology", "headaches with loss of part of the visual field", "They began in the winter and come twice a month. Examination today, including the back of the eyes, was normal.", "I would appreciate your advice on the diagnosis and on prevention."),
        )
    )  # fmt: skip
    drugs = ("Amlodipine 5 mg once daily", "Omeprazole 20 mg once daily", "Sertraline 50 mg once daily", "Salbutamol inhaler when needed", "Ramipril 2.5 mg once daily")  # fmt: skip
    patient = pools.person(rng, "uk")
    text = page(
        f"{clinic.city} {rng.choice(('Surgery', 'Medical Centre', 'Health Centre'))}\n{_door(clinic)}, {clinic.city} {clinic.postcode}\nTel {pools.phone(rng, 'uk')}",
        _long(day),
        f"{clinic_for} Outpatients\n{rng.choice(('General Hospital', 'Royal Infirmary', 'District Hospital'))}",
        rng.choice(("Dear colleague,", "Dear Doctor,")),
        f"Re: {patient}, born {_day(day - _days(rng.randint(8_000, 29_000)))}\nNHS number 000 {pools.digits(rng, 3)} {pools.digits(rng, 4)}",
        maybe(rng, 0.6, f"Priority: {'urgent' if clinic_for == 'Dermatology' else 'routine'}"),
        f"Thank you for seeing this patient, who has {problem}. {history}",
        maybe(rng, 0.8, "Past history\n" + "\n".join(rng.sample(("Asthma since childhood", "High blood pressure", "Appendix removed", "Gallstones", "Depression, well controlled"), rng.randint(1, 3)))),
        "Current medicines\n" + "\n".join(rng.sample(drugs, rng.randint(1, 3))),
        "Allergies: " + rng.choice(("none known", "penicillin, rash", "none known", "latex")),
        maybe(rng, 0.6, f"Smoking: {rng.choice(('never', 'stopped ten years ago', 'ten a day'))}. Blood pressure {rng.randint(118, 148)}/{rng.randint(70, 92)}."),
        ask,
        maybe(rng, 0.4, "The patient works shifts and would prefer a morning appointment."),
        f"Yours sincerely,\nDr {pools.person(rng, 'uk')}\nGeneral Practitioner",
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("referral letter", "GP referral", f"{clinic_for} referral"))))  # fmt: skip


def _race_results(rng: random.Random) -> Doc:
    region: Region = rng.choice(("us", "uk"))
    day, place = pools.date(rng), pools.address(rng, region)
    day -= _days((day.weekday() - 6) % 7)
    name, base = rng.choice((("10K", 31 * 60), ("Half Marathon", 70 * 60), ("5K", 15 * 60 + 30), ("10 Mile", 52 * 60)))  # fmt: skip
    clubs = (
        "Harriers",
        "Road Runners",
        "Striders",
        "Athletic Club",
        "Unattached",
        "Triathlon Club",
    )
    count = rng.randint(12, 22)
    rows, seconds = [["Pos", "Bib", "Name", "Cat", "Club", "Time"]], base
    counts = {"M": 0, "F": 0}
    winners: dict[str, str] = {}
    for position, bib in enumerate(rng.sample(range(1, 900), count), 1):
        seconds += rng.randint(2, 75)
        female = rng.random() < 0.4
        sex = "F" if female else "M"
        counts[sex] += 1
        clock = f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}" if seconds >= 3600 else f"{seconds // 60}:{seconds % 60:02d}"  # fmt: skip
        runner, club = pools.person(rng, region, female), rng.choice(clubs)
        winners.setdefault(sex, f"{runner}, {clock}")
        rows.append([str(position), str(bib), runner, f"{sex}{rng.choice(('', '', '35', '40', '50', '60'))}", club if club == "Unattached" else f"{place.city} {club}", clock])  # fmt: skip
    text = page(
        f"{place.city} {name} {day.year}\n{rng.choice(('Official results', 'Provisional results', 'Results'))}",
        f"{_WEEKDAYS[day.weekday()]} {_long(day, region)}    Start {rng.choice(('9:00', '9:30', '10:00'))}    {rng.choice(('Cool, light wind', 'Warm and humid', 'Steady rain', 'Dry and calm'))}",
        pools.columns(rows, align="rrlllr"),
        "\n".join(f"First {'woman' if sex == 'F' else 'man'}: {winners[sex]}" for sex in ("F", "M") if sex in winners),
        f"Showing {count} of {rng.randint(140, 1_900):,} finishers.",
        rng.choice(("Times are chip times. Positions are by gun time.", "Queries to the race secretary by Friday, please.", "Certified course. Results are sent to the national rankings.")),
        maybe(rng, 0.5, f"Thank you to our {rng.randint(35, 120)} marshals and to everyone who brought cake."),
        maybe(rng, 0.4, f"Next year's race: {_long(day + _days(364), region)}. Entries open in the new year."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("race results", f"{name} results", f"results {day.year}")), rng.choice(("pdf", "pdf", "html"))))  # fmt: skip


def _quiz_night(rng: random.Random) -> Doc:
    rounds = {
        "Geography": (("Which river runs through Vienna?", "Danube"), ("What is the capital of Mongolia?", "Ulaanbaatar"), ("Which country has the most time zones, counting its territories?", "France"), ("In which ocean is Mauritius?", "Indian Ocean"), ("Which desert covers much of southern Mongolia?", "Gobi")),
        "Food and drink": (("What is the main ingredient of hummus?", "Chickpeas"), ("Which nut is used in marzipan?", "Almond"), ("Which spice comes from a crocus?", "Saffron"), ("From which fruit is cider usually made?", "Apples"), ("What gives beetroot its colour: betalain or chlorophyll?", "Betalain")),
        "Science and nature": (("How many hearts does an octopus have?", "Three"), ("Which planet is closest to the Sun?", "Mercury"), ("What is the chemical symbol for tin?", "Sn"), ("What do bees collect to make honey?", "Nectar"), ("How many bones does an adult human have?", "206")),
        "Music": (("How many strings does a violin have?", "Four"), ("Which composer wrote The Four Seasons?", "Vivaldi"), ("How many keys are on a standard piano?", "88"), ("In which country did the tango begin, along with Uruguay?", "Argentina")),
        "Odd one out": (("Oak, ash, basalt, elm", "Basalt, a rock"), ("Oboe, viola, flute, clarinet", "Viola, a string instrument"), ("Kea, kiwi, kudu, kakapo", "Kudu, not a bird"), ("Seven, eleven, fifteen, nineteen", "Fifteen, not a prime")),
    }  # fmt: skip
    kept = rng.sample(list(rounds), rng.randint(3, 5))
    blocks, answers = [], []
    for number, topic in enumerate(kept, 1):
        asked = rng.sample(rounds[topic], rng.randint(3, 4))
        blocks.append(f"ROUND {number}: {topic.upper()}\n" + "\n".join(f"{i}. {q}" for i, (q, _) in enumerate(asked, 1)))  # fmt: skip
        answers.append(f"Round {number}: " + "; ".join(f"{i}. {a}" for i, (_, a) in enumerate(asked, 1)))  # fmt: skip
    day = pools.date(rng)
    day -= _days(day.weekday() - rng.randrange(4))
    pub = rng.choice(
        ("The Crooked Billet", "The Lamb and Anchor", "The Three Tuns", "The Old Ferry")
    )
    text = page(
        f"{rng.choice(('QUIZ NIGHT', 'Pub quiz', 'Charity quiz'))} at {pub}\n{_WEEKDAYS[day.weekday()]} {_long(day)}, 8 pm",
        rng.choice(("QUIZMASTER'S COPY - do not leave this on the bar", "For the quizmaster only")),
        "Rules\n" + rng.choice(("Teams of up to six. No phones. The quizmaster's decision is final, even when it is wrong.", "One answer per question. Play your joker before the round starts to double your points.")),
        *blocks,
        f"TIE-BREAK\n{rng.choice(('How many steps are there to the top of the Eiffel Tower? Nearest wins. (1,665)', 'In what year was the first FIFA World Cup played? Nearest wins. (1930)'))}",
        "ANSWERS\n" + "\n".join(answers),
        maybe(rng, 0.5, f"First prize: {rng.choice(('a gallon of ale', 'a meat raffle voucher', 'the wooden spoon, polished'))}. Entry £{rng.choice((1, 2, 3))} a head, for the lifeboat."),
    )  # fmt: skip
    return Doc(text, pools.filename(rng, _EN, rng.choice(("quiz questions", "pub quiz", "quiz night")), rng.choice(("docx", "pdf", "odt"))))  # fmt: skip


def _eyeglass_prescription(rng: random.Random) -> Doc:
    region: Region = rng.choice(("us", "us", "uk"))
    day, place = _weekday(pools.date(rng)), pools.address(rng, region)
    age = rng.randint(19, 78)
    sign = rng.choice((-1, -1, 1))
    add = f"+{rng.choice((1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5)):.2f}" if age > 43 else ""
    base = rng.randrange(50, 600, 25) / 100
    rows = [["", "Sphere", "Cylinder", "Axis"] + (["Add"] if add else [])]
    names = ("OD (right)", "OS (left)") if region == "us" else ("Right", "Left")
    for name in names:
        sphere = sign * max(0.25, base + rng.choice((-0.5, -0.25, 0, 0.25, 0.5)))
        cylinder = rng.choice((0, 0, -0.5, -0.75, -1.0, -1.25))
        rows.append([name, f"{sphere:+.2f}", f"{cylinder:.2f}" if cylinder else "DS", f"{rng.randrange(5, 181, 5):03d}" if cylinder else ""] + ([add] if add else []))  # fmt: skip
    optician = "Doctor of Optometry" if region == "us" else "Optometrist"
    kinds = (
        ("Progressive", "Bifocal")
        if add
        else ("Single vision, distance", "Single vision, full-time wear")
    )
    text = page(
        f"{pools.brand(rng, region)} {rng.choice(('Eye Care', 'Vision Center' if region == 'us' else 'Opticians', 'Optical'))}\n{_door(place)}, {place.city}{', ' + place.state if region == 'us' else ''} {place.postcode}",
        rng.choice(("EYEGLASS PRESCRIPTION", "Spectacle prescription" if region == "uk" else "Prescription for eyeglasses")),
        pools.columns([["Patient", pools.person(rng, region)], ["Age", str(age)], ["Exam date", _day(day, region)], ["Expires", _day(day + _days(730), region)]]),
        pools.columns(rows, align="lrrrr"[: len(rows[0])]),
        f"Pupillary distance: {rng.randint(56, 70)} mm",
        f"Lens type: {rng.choice(kinds)}",
        maybe(rng, 0.6, "Suggested: " + rng.choice(("anti-reflective coating", "polycarbonate lenses", "light-reactive lenses", "blue-light filter for screen work"))),
        maybe(rng, 0.6, f"Best corrected vision: {'20/20 both eyes' if region == 'us' else '6/6 both eyes'}. Eye pressure normal."),
        rng.choice(("This prescription is for glasses only. Contact lenses need a separate fitting.", "You may have this prescription filled wherever you like.")),
        maybe(rng, 0.4, "Come back in two years, or sooner if your sight changes."),
        f"{pools.person(rng, region)}, {optician}\n{'License' if region == 'us' else 'Registration'} {pools.digits(rng, 5)}",
    )  # fmt: skip
    if rng.random() < 0.4:
        text = noise.ocr_noise(text, rng, 0.015)
    return Doc(text, pools.filename(rng, _EN, rng.choice(("glasses prescription", "eye exam", "eyeglass rx"))))  # fmt: skip


TEMPLATES = [
    Template(id="en/receipts/parking-session", lang="en", category="receipts", imitates="Receipt from a parking app after the session ends", hard=False, held_out=True, render=_parking_session),
    Template(id="en/receipts/auto-repair", lang="en", category="receipts", imitates="Repair order from a garage, paid in full", hard=False, held_out=True, render=_auto_repair),
    Template(id="en/receipts/pharmacy", lang="en", category="receipts", imitates="Pharmacy receipt for one prescription, scanned", hard=True, held_out=True, render=_pharmacy_receipt),
    Template(id="en/bills/hoa-dues", lang="en", category="bills", imitates="Quarterly dues notice from a homeowners association", hard=False, held_out=True, render=_hoa_dues),
    Template(id="en/bills/toll-by-mail", lang="en", category="bills", imitates="Toll bill mailed to the owner of a number plate", hard=True, held_out=True, render=_toll_by_mail),
    Template(id="en/bills/ground-rent", lang="en", category="bills", imitates="Ground rent demand to a leaseholder", hard=True, held_out=True, render=_ground_rent),
    Template(id="en/statements/reinvestment-plan", lang="en", category="statements", imitates="Yearly statement of a dividend reinvestment plan", hard=False, held_out=True, render=_reinvestment_plan),
    Template(id="en/statements/landlord", lang="en", category="statements", imitates="Monthly statement from a letting agent to a landlord", hard=True, held_out=True, render=_landlord_statement),
    Template(id="en/statements/whole-life", lang="en", category="statements", imitates="Annual statement of a whole life policy", hard=True, held_out=True, render=_whole_life),
    Template(id="en/contracts/solar-power", lang="en", category="contracts", imitates="Home solar power purchase agreement", hard=False, held_out=True, render=_solar_agreement),
    Template(id="en/contracts/publishing", lang="en", category="contracts", imitates="Agreement between an author and a publisher", hard=False, held_out=True, render=_publishing_agreement),
    Template(id="en/contracts/guarantor", lang="en", category="contracts", imitates="Deed of guarantee for a tenancy", hard=True, held_out=True, render=_guarantor_deed),
    Template(id="en/identity/death-certificate", lang="en", category="identity", imitates="Certified copy of a state death certificate", hard=False, held_out=True, render=_death_certificate),
    Template(id="en/identity/evisa", lang="en", category="identity", imitates="Printed page of an online immigration status", hard=True, held_out=True, render=_evisa_status),
    Template(id="en/identity/medicare-card", lang="en", category="identity", imitates="Medicare card, both sides, scanned", hard=True, held_out=True, render=_medicare_card),
    Template(id="en/manuals/telescope", lang="en", category="manuals", imitates="Manual of a beginner's telescope", hard=False, held_out=True, render=_telescope),
    Template(id="en/manuals/generator", lang="en", category="manuals", imitates="Owner's manual of a portable generator", hard=False, held_out=True, render=_generator),
    Template(id="en/manuals/injector-pen", lang="en", category="manuals", imitates="Instructions for use of a prefilled injection pen", hard=True, held_out=True, render=_injector_pen),
    Template(id="en/reading/book-review", lang="en", category="reading", imitates="Review of a novel in a literary paper", hard=False, held_out=True, render=_book_review),
    Template(id="en/reading/museum-essay", lang="en", category="reading", imitates="Essay and entries from an exhibition catalogue", hard=False, held_out=True, render=_museum_essay),
    Template(id="en/reading/accident-report", lang="en", category="reading", imitates="Report of a rail accident investigation", hard=True, held_out=True, render=_accident_report),
    Template(id="en/triage/data-breach", lang="en", category=TRIAGE, imitates="Letter that tells a customer about a data breach", hard=True, held_out=True, render=_breach_notice),
    Template(id="en/triage/visa-refusal", lang="en", category=TRIAGE, imitates="Refusal of a visit visa, with the reasons", hard=True, held_out=True, render=_visa_refusal),
    Template(id="en/triage/claim-denied", lang="en", category=TRIAGE, imitates="Letter that denies a home insurance claim", hard=True, held_out=True, render=_claim_denied),
    Template(id="en/triage/energy-quote", lang="en", category=TRIAGE, imitates="Comparison of gas and electricity tariffs", hard=True, held_out=True, render=_energy_quote),
    Template(id="en/triage/school-transcript", lang="en", category=TRIAGE, imitates="High school transcript with grades and credits", hard=True, held_out=True, render=_school_transcript),
    Template(id="en/triage/gp-referral", lang="en", category=TRIAGE, imitates="Referral letter from a family doctor to a hospital", hard=False, held_out=True, render=_gp_referral),
    Template(id="en/triage/race-results", lang="en", category=TRIAGE, imitates="Results sheet of a road race", hard=False, held_out=True, render=_race_results),
    Template(id="en/triage/quiz-night", lang="en", category=TRIAGE, imitates="Questions and answers of a pub quiz", hard=False, held_out=True, render=_quiz_night),
    Template(id="en/triage/eyeglass-prescription", lang="en", category=TRIAGE, imitates="Prescription for a pair of glasses", hard=False, held_out=True, render=_eyeglass_prescription),
]  # fmt: skip
