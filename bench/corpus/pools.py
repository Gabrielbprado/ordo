"""Building blocks every template shares, none of which knows what a category is.

They are shared for a reason that has nothing to do with saving typing.  Eight writers
inventing eight sets of names would make *who is mentioned* a fingerprint of who wrote the
template, and so of the category it belongs to.  Drawn from one pool, the same people,
companies and streets turn up in bills, contracts and recipes alike, which is how a real
downloads folder looks and what keeps a classifier from winning on names.

Three rules hold for everything here.

* **The generator passed in is the only source of variation.**  No global `random`, no
  clock, no locale: the same seed gives the same text on any machine, on any day.
* **Nothing correlates with a category.**  There is no "bank" or "invoice" in this file.
  A writer who needs `Banco Lumiar S.A.` composes it from `brand`, so that the same brand
  can also sell broadband in somebody else's template.
* **Everything is invented, and no number can be somebody's.**  People and companies are
  made up.  The US and UK telephone numbers sit in the ranges those countries reserve for
  fiction, and the Brazilian ones in area codes that do not exist.  A CPF or CNPJ has the
  right shape and a check digit that is always wrong: a random one that passed the checksum
  would often be a real person's.

Money is whole cents, as an `int`, everywhere.  A total is then the sum of its lines to the
cent, which no amount of care buys with floats.
"""

from __future__ import annotations

import datetime as dt
import random
import string
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import zip_longest
from typing import Final, Literal

from bench.corpus.api import Lang

__all__ = [
    "Address",
    "DateStyle",
    "Region",
    "address",
    "bank_account",
    "brand",
    "cnpj",
    "columns",
    "company",
    "cpf",
    "date",
    "date_text",
    "digits",
    "filename",
    "linha_digitavel",
    "maybe",
    "money",
    "page",
    "person",
    "phone",
    "reference",
    "region",
    "side_by_side",
    "unaccent",
]

#: Where a document comes from, which decides how it writes money, dates, addresses and
#: telephone numbers.  Portuguese is Brazil; English is the United States or the United
#: Kingdom, and a template picks one per document with `region`.
Region = Literal["br", "us", "uk"]

DateStyle = Literal["numeric", "long", "abbr", "month"]

# --- people -------------------------------------------------------------------------------

_BR_WOMEN: Final = (
    "Maria", "Ana", "Juliana", "Fernanda", "Patrícia", "Camila", "Aline", "Bruna", "Letícia",
    "Larissa", "Mariana", "Beatriz", "Carla", "Renata", "Adriana", "Luciana", "Vanessa",
    "Débora", "Simone", "Tatiane", "Cristiane", "Sandra", "Márcia", "Eliane", "Rosângela",
    "Helena", "Isabela", "Gabriela", "Rafaela", "Priscila",
)  # fmt: skip
_BR_MEN: Final = (
    "José", "João", "Antônio", "Francisco", "Carlos", "Paulo", "Pedro", "Lucas", "Luiz",
    "Marcos", "Rafael", "Daniel", "Marcelo", "Bruno", "Eduardo", "Felipe", "Rodrigo",
    "Fernando", "Gustavo", "André", "Ricardo", "Thiago", "Leonardo", "Fábio", "Sérgio",
    "Roberto", "Márcio", "Vinícius", "Diego", "Henrique",
)  # fmt: skip
#: Second given names, disjoint from the first names so nobody is called "Carlos Carlos".
_BR_SECOND_WOMEN: Final = (
    "Aparecida", "Cristina", "Paula", "Clara", "Luíza", "Carolina", "Eduarda", "Vitória",
    "Regina", "Lúcia",
)  # fmt: skip
_BR_SECOND_MEN: Final = (
    "Augusto", "Miguel", "Gabriel", "César", "Alberto", "Otávio", "Vítor", "Emanuel",
)  # fmt: skip
#: Each surname once, carrying its particle where it usually has one: the particle agrees
#: with the name ("da Silva", "dos Santos"), so it cannot be drawn separately.
_BR_SURNAMES: Final = (
    "da Silva", "dos Santos", "de Oliveira", "Souza", "Rodrigues", "Ferreira", "Alves",
    "Pereira", "Lima", "Gomes", "da Costa", "Ribeiro", "Martins", "de Carvalho", "de Almeida",
    "Lopes", "Soares", "Fernandes", "Vieira", "Barbosa", "da Rocha", "Dias", "do Nascimento",
    "de Andrade", "Moreira", "Nunes", "Marques", "Machado", "Mendes", "de Freitas", "Cardoso",
    "Ramos", "Gonçalves", "Santana", "Teixeira", "de Araújo", "Correia", "Monteiro",
    "de Moura", "Batista",
)  # fmt: skip

_EN_WOMEN: Final = (
    "Mary", "Jennifer", "Linda", "Sarah", "Emily", "Jessica", "Laura", "Hannah", "Olivia",
    "Emma", "Charlotte", "Grace", "Megan", "Rachel", "Amanda", "Nicole", "Katherine",
    "Victoria", "Helen", "Alice", "Sophie", "Chloe", "Rebecca", "Claire", "Natalie", "Priya",
    "Aisha", "Mei", "Elena", "Fatima",
)  # fmt: skip
_EN_MEN: Final = (
    "James", "John", "Robert", "Michael", "William", "David", "Thomas", "Daniel", "Matthew",
    "Andrew", "Christopher", "Joseph", "Mark", "Paul", "Steven", "Kevin", "Brian", "George",
    "Edward", "Peter", "Benjamin", "Samuel", "Henry", "Oliver", "Jack", "Rajesh", "Omar",
    "Wei", "Diego", "Kwame",
)  # fmt: skip
_EN_SURNAMES: Final = (
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Miller", "Davis", "Wilson", "Anderson",
    "Taylor", "Moore", "Martin", "Thompson", "White", "Harris", "Clark", "Lewis", "Robinson",
    "Walker", "Young", "Allen", "King", "Wright", "Scott", "Green", "Baker", "Adams", "Nelson",
    "Hill", "Campbell", "Mitchell", "Roberts", "Carter", "Phillips", "Evans", "Turner",
    "Parker", "Collins", "Edwards", "Stewart", "Morris", "Murphy", "Cooper", "Bennett",
    "Hughes", "O'Connor", "Garcia", "Martinez", "Nguyen", "Patel", "Kim", "Singh", "Khan",
    "Chen", "Okafor",
)  # fmt: skip

#: How often a Brazilian carries a second given name, and an English speaker a middle
#: initial.  Guesses, and they only have to be plausible: nothing is measured against them.
_SECOND_GIVEN_NAME = 0.3
_MIDDLE_INITIAL = 0.25

# --- organisations ------------------------------------------------------------------------

#: Trading names with no trade in them.  Saints, places and coined words, because that is
#: what small companies are called, and none of them is a household brand.
_BR_BRANDS: Final = (
    "Vértice", "Solaris", "Ipê Roxo", "Serra Azul", "Campo Verde", "Monte Belo", "Araucária",
    "Jequitibá", "Mantiqueira", "Guará", "Litoral Norte", "Pedra Branca", "Lagoa Dourada",
    "Campo Belo", "Nova Aliança", "Santa Rita", "São Jorge", "Bom Jesus", "Santo Antônio",
    "Três Irmãos", "Altavia", "Lumiar", "Terranova", "Vitalis", "Brasvale", "Norteplan",
    "Sulmax", "Primavera", "Alvorada", "Horizonte", "Planalto", "Ouro Verde", "Rio Bonito",
    "Boa Vista", "Paineiras", "Girassol", "Beira-Rio", "Estrela do Sul", "Progresso",
    "Pioneira",
)  # fmt: skip
_EN_BRANDS: Final = (
    "Northfield", "Harlow & Finch", "Bluepeak", "Ashgrove", "Kestrel", "Marlow", "Stonebridge",
    "Whitlock", "Calder", "Pinecrest", "Larkspur", "Thornbury", "Westbrook", "Brightwater",
    "Hollis", "Tidewater", "Ironbridge", "Elmhurst", "Greyfriars", "Lakeshore", "Copperfield",
    "Wrenfield", "Hawthorn", "Seabrook", "Kingsmead", "Aldergate", "Oakline", "Redcliffe",
    "Summerhill", "Fernhurst", "Milbrook", "Castleton", "Dunmore", "Halvorsen", "Penrose",
    "Quayside",
)  # fmt: skip

_BR_TRADES: Final = (
    "Comércio e Serviços", "Comercial", "Participações", "Soluções", "Empreendimentos",
    "Indústria e Comércio", "Serviços", "Distribuidora", "Tecnologia", "Logística",
    "Representações", "Administração",
)  # fmt: skip
_EN_TRADES: Final = (
    "Holdings", "Group", "Services", "Supply", "Trading", "Partners", "Solutions",
    "Enterprises", "Industries", "Associates",
)  # fmt: skip
_LEGAL_FORMS: Final[dict[Region, tuple[str, ...]]] = {
    "br": ("Ltda", "Ltda.", "LTDA", "S.A.", "S/A", "EIRELI", "ME", "Ltda - ME", "Ltda EPP"),
    "us": ("LLC", "Inc.", "Corp.", "Co.", "L.L.C.", "Incorporated"),
    "uk": ("Ltd", "Limited", "Ltd.", "PLC", "LLP"),
}
#: How often a company name is just brand and legal form, with no trade in between.
_BARE_COMPANY = 0.3

# --- places -------------------------------------------------------------------------------

#: `(city, state, first three digits of its CEP)`.  Real places, so that the three agree.
_BR_CITIES: Final = (
    ("São Paulo", "SP", "010"), ("Campinas", "SP", "130"), ("Santos", "SP", "110"),
    ("São José dos Campos", "SP", "122"), ("Ribeirão Preto", "SP", "140"),
    ("Sorocaba", "SP", "180"), ("Rio de Janeiro", "RJ", "220"),
    ("Niterói", "RJ", "240"), ("Belo Horizonte", "MG", "301"),
    ("Uberlândia", "MG", "384"), ("Juiz de Fora", "MG", "360"),
    ("Vitória", "ES", "290"), ("Curitiba", "PR", "800"), ("Londrina", "PR", "860"),
    ("Maringá", "PR", "870"), ("Florianópolis", "SC", "880"),
    ("Joinville", "SC", "892"), ("Porto Alegre", "RS", "900"),
    ("Caxias do Sul", "RS", "950"), ("Salvador", "BA", "400"),
    ("Recife", "PE", "500"), ("Fortaleza", "CE", "600"), ("Natal", "RN", "590"),
    ("João Pessoa", "PB", "580"), ("Maceió", "AL", "570"), ("Aracaju", "SE", "490"),
    ("Teresina", "PI", "640"), ("São Luís", "MA", "650"), ("Belém", "PA", "660"),
    ("Manaus", "AM", "690"), ("Brasília", "DF", "700"), ("Goiânia", "GO", "740"),
    ("Cuiabá", "MT", "780"), ("Campo Grande", "MS", "790"),
)  # fmt: skip
_BR_STREET_KINDS: Final = ("Rua", "Rua", "Rua", "Rua", "Avenida", "Av.", "Alameda", "Travessa")
_BR_STREETS: Final = (
    "das Acácias", "XV de Novembro", "Sete de Setembro", "Tiradentes", "Marechal Deodoro",
    "Santos Dumont", "Dom Pedro II", "Getúlio Vargas", "Rui Barbosa", "Castro Alves",
    "das Palmeiras", "dos Ipês", "São João", "Santa Luzia", "Bento Gonçalves",
    "Duque de Caxias", "Barão do Rio Branco", "Presidente Vargas", "José Bonifácio",
    "das Flores", "Amazonas", "Paraná", "Goiás", "Bahia", "da Paz", "da Liberdade",
    "da República", "da Independência", "Brasil", "das Laranjeiras", "Floriano Peixoto",
    "Padre Anchieta", "Voluntários da Pátria", "Coronel Fabriciano", "Princesa Isabel",
)  # fmt: skip
_BR_DISTRICTS: Final = (
    "Centro", "Jardim América", "Vila Mariana", "Boa Vista", "Santa Cecília",
    "Jardim das Flores", "Vila Nova", "São José", "Santo Antônio", "Bela Vista",
    "Jardim Europa", "Parque Industrial", "Cidade Nova", "Vila Rica", "Alto da Glória",
    "Jardim Primavera", "Boa Esperança", "Vila Operária", "Jardim Paulista", "São Cristóvão",
    "Santa Luzia", "Nova Esperança", "Planalto", "Jardim Botânico", "Vila Industrial",
)  # fmt: skip
_BR_UNITS: Final = ("Apto {n}", "Sala {n}", "Bloco B", "Casa 2", "Loja {n}", "Conj. {n}", "Fundos")

#: `(city, state, first three digits of its ZIP code, area code)`.
_US_CITIES: Final = (
    ("Springfield", "IL", "627", 217), ("Columbus", "OH", "432", 614),
    ("Austin", "TX", "787", 512), ("Portland", "OR", "972", 503), ("Denver", "CO", "802", 303),
    ("Madison", "WI", "537", 608), ("Raleigh", "NC", "276", 919), ("Tucson", "AZ", "857", 520),
    ("Albany", "NY", "122", 518), ("Sacramento", "CA", "958", 916),
    ("Nashville", "TN", "372", 615), ("Richmond", "VA", "232", 804), ("Boise", "ID", "837", 208),
    ("Tampa", "FL", "336", 813), ("Omaha", "NE", "681", 402), ("Pittsburgh", "PA", "152", 412),
    ("Minneapolis", "MN", "554", 612), ("Atlanta", "GA", "303", 404),
    ("Seattle", "WA", "981", 206), ("Boston", "MA", "021", 617),
    ("Kansas City", "MO", "641", 816), ("Salt Lake City", "UT", "841", 801),
    ("Charleston", "SC", "294", 843), ("Des Moines", "IA", "503", 515),
)  # fmt: skip
_US_STREETS: Final = (
    "Maple", "Oak", "Cedar", "Pine", "Elm", "Washington", "Lincoln", "Jefferson", "Main",
    "Park", "Lake", "Hill", "River", "Sunset", "Highland", "Walnut", "Chestnut", "Franklin",
    "Madison", "Willow", "Spruce", "Church", "Mill", "Spring", "Ridge", "Meadow", "Forest",
    "Birch", "Hickory", "Dogwood",
)  # fmt: skip
_US_STREET_KINDS: Final = (
    "Street", "Avenue", "Road", "Drive", "Lane", "Boulevard", "Court", "Way", "St", "Ave",
    "Rd", "Dr", "Blvd",
)  # fmt: skip
_US_UNITS: Final = ("Apt {n}", "Suite {n}", "Unit {n}", "#{n}")

#: `(city, postcode area, telephone prefix)`.  Only cities for which Ofcom reserves a block
#: of numbers for drama, so that no number printed in the corpus can ring anybody.
_UK_CITIES: Final = (
    ("Leeds", "LS", "0113 496 0"), ("Sheffield", "S", "0114 496 0"),
    ("Nottingham", "NG", "0115 496 0"), ("Leicester", "LE", "0116 496 0"),
    ("Bristol", "BS", "0117 496 0"), ("Reading", "RG", "0118 496 0"),
    ("Birmingham", "B", "0121 496 0"), ("Edinburgh", "EH", "0131 496 0"),
    ("Glasgow", "G", "0141 496 0"), ("Liverpool", "L", "0151 496 0"),
    ("Manchester", "M", "0161 496 0"), ("London", "SW", "020 7946 0"),
    ("Newcastle upon Tyne", "NE", "0191 498 0"), ("Cardiff", "CF", "029 2018 0"),
)  # fmt: skip
_UK_STREETS: Final = (
    "High Street", "Church Lane", "Station Road", "Victoria Road", "Mill Lane", "Park Road",
    "Queens Road", "King Street", "The Crescent", "Green Lane", "Manor Road", "Albert Road",
    "London Road", "Springfield Road", "West Street", "North Road", "Kingsway",
    "Chapel Street", "School Lane", "The Avenue", "Grange Road", "Windsor Road", "York Road",
    "Richmond Road", "Highfield Road",
)  # fmt: skip
#: The letters a UK postcode's last two positions may hold: C, I, K, M, O and V never appear.
_UK_POSTCODE_LETTERS: Final = "ABDEFGHJLNPQRSTUWXYZ"

#: How often an address names a unit inside the building, and a Brazilian number is a mobile.
_HAS_UNIT = 0.3
#: Two-digit area codes Brazil has never assigned, so that no number here can ring anybody.
#: The tests check them against ordo's own table of the ones that exist.
_BR_AREA_CODES: Final = (20, 23, 25, 26, 29, 30, 36, 39, 40, 50, 52, 56, 57, 58, 59, 60, 70, 72)
_BR_MOBILE = 0.6

# --- money and dates ----------------------------------------------------------------------

_CURRENCY: Final[dict[Region, str]] = {"br": "R$ ", "us": "$", "uk": "£"}

#: Written out instead of asked of `strftime`, whose month names follow the process locale:
#: the same seed would then print "March" on one machine and "março" on another.
_MONTHS: Final[dict[Lang, tuple[str, ...]]] = {
    "pt": (
        "janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
        "setembro", "outubro", "novembro", "dezembro",
    ),
    "en": (
        "January", "February", "March", "April", "May", "June", "July", "August",
        "September", "October", "November", "December",
    ),
}  # fmt: skip

#: Every date in the corpus falls in this window.  Fixed, never relative to today, so a
#: corpus built next year is the corpus built now.
_FIRST_DAY: Final = dt.date(2019, 1, 1)
_LAST_DAY: Final = dt.date(2026, 6, 30)

# --- file names ---------------------------------------------------------------------------

#: What a file is called when nobody named it.
_BLANK_NAMES: Final[dict[Lang, tuple[str, ...]]] = {
    "pt": (
        "documento", "arquivo", "download", "anexo", "sem título", "Documento1",
        "novo documento", "visualizar", "imprimir", "arquivo_final",
    ),
    "en": (
        "document", "file", "download", "attachment", "Untitled", "Document1", "new document",
        "view", "print", "output",
    ),
}  # fmt: skip
_SCAN_WORDS: Final[dict[Lang, tuple[str, ...]]] = {
    "pt": ("scan", "Scan", "SCAN", "digitalizar", "Digitalizado", "digitalizacao"),
    "en": ("scan", "Scan", "SCAN", "scanned", "Scanned", "scanner"),
}

#: The share of files whose name says what they are, when the writer offers a hint.  An
#: assumption, not a measurement: bench/README.md lists it among the limits.
_INFORMATIVE = 0.5
#: How often an informative name still drags a counter, a number or a date behind it.
_HAS_TAIL = 0.4


def unaccent(text: str) -> str:
    """`text` without its diacritics: what a filename, an e-mail address or bad OCR keeps."""
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def region(rng: random.Random, lang: Lang) -> Region:
    """Where a document in `lang` comes from: Brazil, or the US or the UK for English."""
    return "br" if lang == "pt" else rng.choice(("us", "uk"))


def person(rng: random.Random, region: Region, female: bool | None = None) -> str:
    """A full name.  Pass `female` when the text around it has to agree with the name."""
    if female is None:
        female = rng.choice((True, False))
    if region == "br":
        names = [rng.choice(_BR_WOMEN if female else _BR_MEN)]
        if rng.random() < _SECOND_GIVEN_NAME:
            names.append(rng.choice(_BR_SECOND_WOMEN if female else _BR_SECOND_MEN))
        names.extend(rng.sample(_BR_SURNAMES, rng.choice((1, 2, 2))))
        return " ".join(names)
    names = [rng.choice(_EN_WOMEN if female else _EN_MEN)]
    if rng.random() < _MIDDLE_INITIAL:
        names.append(f"{rng.choice(string.ascii_uppercase)}.")
    names.append(rng.choice(_EN_SURNAMES))
    return " ".join(names)


def brand(rng: random.Random, region: Region) -> str:
    """A trading name with no trade in it, to build "Banco {brand} S.A." or "{brand} Energy".

    This is how a template names a bank, a utility or a publisher without the pool holding
    a list of banks: the sector word is the writer's, the name is everybody's.
    """
    return rng.choice(_BR_BRANDS if region == "br" else _EN_BRANDS)


def company(rng: random.Random, region: Region) -> str:
    """A company of no particular trade: "Lumiar Tecnologia Ltda", "Kestrel Supply LLC"."""
    parts = [brand(rng, region)]
    if rng.random() >= _BARE_COMPANY:
        parts.append(rng.choice(_BR_TRADES if region == "br" else _EN_TRADES))
    parts.append(rng.choice(_LEGAL_FORMS[region]))
    return " ".join(parts)


@dataclass(frozen=True, slots=True)
class Address:
    """A postal address in pieces, for a document that prints them its own way.

    `lines` and `str()` are the two layouts most documents use.  A template that wants
    another ("CEP 13010-000 - Campinas SP") reads the fields.
    """

    #: Street, number and any unit: "Rua das Acácias, 123, Apto 45", "14 Church Lane".
    street: str
    #: The bairro.  Empty outside Brazil.
    district: str
    city: str
    #: UF or US state.  Empty in the UK, where a postal address names no county.
    state: str
    #: CEP, ZIP code or postcode.
    postcode: str

    @property
    def lines(self) -> tuple[str, ...]:
        """The address as an envelope or a letterhead prints it, one element per line."""
        if self.district:
            place = f"{self.district} - {self.city}/{self.state}"
            return (self.street, place, f"CEP {self.postcode}")
        if self.state:
            return (self.street, f"{self.city}, {self.state} {self.postcode}")
        return (self.street, self.city, self.postcode)

    def __str__(self) -> str:
        """The address on one line."""
        if self.district:
            return " - ".join(self.lines)
        if self.state:
            return ", ".join(self.lines)
        return f"{self.street}, {self.city} {self.postcode}"


def address(rng: random.Random, region: Region) -> Address:
    """A street address whose city, state and postcode belong together."""
    if region == "br":
        city, state, cep = rng.choice(_BR_CITIES)
        street = f"{rng.choice(_BR_STREET_KINDS)} {rng.choice(_BR_STREETS)}, {rng.randint(1, 2999)}"
        if rng.random() < _HAS_UNIT:
            street += ", " + rng.choice(_BR_UNITS).format(n=rng.randint(1, 1204))
        postcode = f"{cep}{digits(rng, 2)}-{digits(rng, 3)}"
        return Address(street, rng.choice(_BR_DISTRICTS), city, state, postcode)
    if region == "us":
        city, state, zip3, _ = rng.choice(_US_CITIES)
        street = f"{rng.randint(1, 9999)} {rng.choice(_US_STREETS)} {rng.choice(_US_STREET_KINDS)}"
        if rng.random() < _HAS_UNIT:
            street += ", " + rng.choice(_US_UNITS).format(n=rng.randint(1, 420))
        return Address(street, "", city, state, zip3 + digits(rng, 2))
    city, area, _ = rng.choice(_UK_CITIES)
    street = f"{rng.randint(1, 250)} {rng.choice(_UK_STREETS)}"
    if rng.random() < _HAS_UNIT:
        street = f"Flat {rng.randint(1, 40)}, {street}"
    inward = f"{rng.randint(1, 9)}{''.join(rng.choices(_UK_POSTCODE_LETTERS, k=2))}"
    return Address(street, "", city, "", f"{area}{rng.randint(1, 20)} {inward}")


def phone(rng: random.Random, region: Region) -> str:
    """A telephone number: "(20) 99876-5432", "(217) 555-0142", "0113 496 0123"."""
    if region == "br":
        ddd = rng.choice(_BR_AREA_CODES)
        if rng.random() < _BR_MOBILE:
            return f"({ddd}) 9{digits(rng, 4)}-{digits(rng, 4)}"
        return f"({ddd}) {rng.choice('234')}{digits(rng, 3)}-{digits(rng, 4)}"
    if region == "us":
        # 555-0100 to 555-0199 is the block North America reserves for fiction.
        return f"({rng.choice(_US_CITIES)[3]}) 555-01{digits(rng, 2)}"
    return rng.choice(_UK_CITIES)[2] + digits(rng, 3)


def digits(rng: random.Random, count: int) -> str:
    """`count` random digits, leading zeros included: the raw material of every number."""
    return "".join(rng.choices(string.digits, k=count))


def cpf(rng: random.Random, *, formatted: bool = True) -> str:
    """Eleven digits in the shape of a CPF, with a check digit that is always wrong."""
    numbers = [rng.randrange(10) for _ in range(9)]
    for start in (10, 11):
        total = sum(number * (start - index) for index, number in enumerate(numbers))
        numbers.append(total * 10 % 11 % 10)
    plain = _spoiled(numbers)
    return f"{plain[:3]}.{plain[3:6]}.{plain[6:9]}-{plain[9:]}" if formatted else plain


def cnpj(rng: random.Random, *, formatted: bool = True) -> str:
    """Fourteen digits in the shape of a CNPJ, with a check digit that is always wrong."""
    # Eight digits of company, four of branch.  Almost every document names the head office.
    numbers = [rng.randrange(10) for _ in range(8)] + [0, 0, 0, rng.choice((1, 1, 1, 1, 2, 3))]
    for weights in ((5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2), (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)):
        remainder = sum(n * weight for n, weight in zip(numbers, weights, strict=True)) % 11
        numbers.append(0 if remainder < 2 else 11 - remainder)  # noqa: PLR2004 — the mod-11 rule
    plain = _spoiled(numbers)
    if not formatted:
        return plain
    return f"{plain[:2]}.{plain[2:5]}.{plain[5:8]}/{plain[8:12]}-{plain[12:]}"


def _spoiled(numbers: Sequence[int]) -> str:
    """`numbers` as text with the last check digit moved by one, so it belongs to nobody."""
    return "".join(map(str, [*numbers[:-1], (numbers[-1] + 1) % 10]))


def bank_account(rng: random.Random, region: Region) -> tuple[str, str]:
    """`(branch, account)` as the country writes them; the labels are the template's.

    Brazil: agência and conta, `("0421", "12345-6")`.  United States: routing and account
    number, `("071000288", "004417720913")`.  United Kingdom: sort code and account number,
    `("20-45-77", "41234567")`.
    """
    if region == "br":
        return digits(rng, 4), f"{digits(rng, rng.randint(5, 8))}-{rng.choice('0123456789X')}"
    if region == "us":
        return digits(rng, 9), digits(rng, rng.randint(9, 12))
    return "-".join(digits(rng, 2) for _ in range(3)), digits(rng, 8)


def linha_digitavel(rng: random.Random, *, utility: bool = False) -> str:
    """The number typed to pay a Brazilian slip, in the groups it is printed in.

    A bank boleto has 47 digits, `23793.38128 60007.827136 95000.063305 9 84660000012345`.
    A utility or tax slip (`utility=True`) has 48, in four groups of eleven and a check
    digit, and begins with 8.  The groups are the right shape; the check digits are not
    computed, because nothing in ordo verifies them.
    """
    if utility:
        groups = [f"{digits(rng, 11)}-{digits(rng, 1)}" for _ in range(4)]
        return "8" + " ".join(groups)[1:]
    fields = " ".join(f"{digits(rng, 5)}.{digits(rng, size)}" for size in (5, 6, 6))
    return f"{fields} {digits(rng, 1)} {digits(rng, 14)}"


def reference(rng: random.Random, year: int | None = None) -> str:
    """A document number: an invoice, an order, a protocol, a contract, a policy.

    Only the number; the template writes "Invoice no." or "Protocolo" before it.  Pass the
    document's `year` to allow the shapes that carry one, such as `2025/004417`.
    """
    shapes: list[Callable[[], str]] = [
        lambda: digits(rng, rng.randint(6, 10)),
        lambda: ".".join(digits(rng, 3) for _ in range(3)),
        lambda: f"{''.join(rng.choices(string.ascii_uppercase, k=2))}-{digits(rng, 6)}",
        lambda: f"{digits(rng, 4)}-{digits(rng, 4)}",
    ]
    if year is not None:
        shapes += [lambda: f"{year}/{digits(rng, 6)}", lambda: f"{digits(rng, 5)}/{year}"]
    return rng.choice(shapes)()


def money(cents: int, region: Region, *, symbol: bool = True) -> str:
    """An amount of whole `cents`: "R$ 1.234,56", "$1,234.56", "£1,234.56".

    `symbol=False` gives the bare figure a table column holds, "1.234,56".
    """
    whole, fraction = divmod(abs(cents), 100)
    figure = f"{whole:,}.{fraction:02d}"
    if region == "br":
        # Brazil swaps the two separators: 1,234.56 is written 1.234,56.
        figure = figure.translate(str.maketrans(",.", ".,"))
    return ("-" if cents < 0 else "") + (_CURRENCY[region] if symbol else "") + figure


def date(rng: random.Random) -> dt.date:
    """A day between 2019 and mid-2026.  Use this, never the clock: see `_FIRST_DAY`."""
    return _FIRST_DAY + dt.timedelta(days=rng.randrange((_LAST_DAY - _FIRST_DAY).days + 1))


def date_text(day: dt.date, region: Region, style: DateStyle = "numeric") -> str:
    """`day` the way a document from `region` writes it.

    =========  ===================  ==============  =============
    style      br                   us              uk
    =========  ===================  ==============  =============
    numeric    14/03/2025           03/14/2025      14/03/2025
    long       14 de março de 2025  March 14, 2025  14 March 2025
    abbr       14/mar/2025          Mar 14, 2025    14 Mar 2025
    month      março/2025           March 2025      March 2025
    =========  ===================  ==============  =============

    Purely numeric variants (`f"{day:%d/%m/%y}"`, `day.isoformat()`) need no helper.  Month
    names do: `%B` follows the process locale.
    """
    month = _MONTHS["pt" if region == "br" else "en"][day.month - 1]
    short = month[:3]
    if style == "numeric":
        return f"{day:%m/%d/%Y}" if region == "us" else f"{day:%d/%m/%Y}"
    if region == "br":
        forms = {
            "long": f"{day.day} de {month} de {day.year}",
            "abbr": f"{day.day:02d}/{short}/{day.year}",
            "month": f"{month}/{day.year}",
        }
    elif region == "us":
        forms = {
            "long": f"{month} {day.day}, {day.year}",
            "abbr": f"{short} {day.day}, {day.year}",
            "month": f"{month} {day.year}",
        }
    else:
        forms = {
            "long": f"{day.day} {month} {day.year}",
            "abbr": f"{day.day} {short} {day.year}",
            "month": f"{month} {day.year}",
        }
    return forms[style]


def maybe(rng: random.Random, chance: float, text: str) -> str:
    """`text` that often, and nothing the rest of the time: a section only some issuers print."""
    return text if rng.random() < chance else ""


def page(*blocks: str) -> str:
    """The blocks that are there, with a blank line between them."""
    return "\n\n".join(block for block in blocks if block)


def columns(rows: Sequence[Sequence[str]], *, align: str = "", gap: int = 4) -> str:
    """Lay `rows` out in padded columns, the way `pdftotext -layout` renders a table.

    `align` holds one letter per column, `l` or `r`; columns it does not reach are left
    aligned, so `align="lrr"` right-aligns the second and third.  Rows may be of different
    lengths.  Lines carry no trailing spaces, as poppler's do not.

    ordo collapses every run of spaces to one before a classifier sees the text, so what
    survives of a layout is which cells share a line.  That is the part worth getting
    right, and it is why a two-column page comes out as its two columns interleaved.
    """
    width = max((len(row) for row in rows), default=0)
    widths = [max(len(row[i]) for row in rows if i < len(row)) for i in range(width)]
    lines = []
    for row in rows:
        cells = [
            cell.rjust(widths[i]) if align[i : i + 1] == "r" else cell.ljust(widths[i])
            for i, cell in enumerate(row)
        ]
        lines.append((" " * gap).join(cells).rstrip())
    return "\n".join(lines)


def side_by_side(left: str, right: str, *, gap: int = 6) -> str:
    """Two blocks of lines next to each other, as two columns of one page come out."""
    pairs = zip_longest(left.splitlines(), right.splitlines(), fillvalue="")
    return columns(list(pairs), gap=gap)


def filename(rng: random.Random, lang: Lang, hint: str = "", ext: str = "pdf") -> str:
    """A name a download really has, with its extension.

    `hint` is a few words saying what the file is, "conta de luz março 2025".  About half
    the time the name is built from it, respelled the way people and portals do
    (`conta_de_luz_marco_2025.pdf`, `Conta de Luz Março 2025 (1).pdf`).  The rest of the
    time, and always when `hint` is empty, the name says nothing: a bank export's digits,
    a scanner's counter, a hash, a numbered copy, or a bare `documento.pdf`.

    Every template should go through here with a hint, so that the share of files that
    name themselves is the same in every category.  Pass no hint for a document whose
    name is meant to give nothing away.
    """
    if hint and rng.random() < _INFORMATIVE:
        # A name cannot hold a slash, and a hint built from "S/A" or "03/2025" would.
        stem = _spell(rng, hint.replace("/", "-"))
        if rng.random() < _HAS_TAIL:
            day = date(rng)
            stem += rng.choice(
                (f"_{digits(rng, rng.randint(4, 8))}", f" ({rng.randint(1, 4)})", f"-{day:%Y%m%d}")
            )
        return f"{stem}.{ext}"
    # A scanner makes PDFs, so its names are only offered for one.
    kinds = [_export_name, _hash_name, _copy_name, _blank_name]
    if ext == "pdf":
        kinds.append(_scanner_name)
    return f"{rng.choice(kinds)(rng, lang)}.{ext}"


def _spell(rng: random.Random, hint: str) -> str:
    """`hint` as a file name: as typed, or with the separators and case a system gives it."""
    plain = unaccent(hint).split()
    return rng.choice(
        (
            hint,
            hint.upper(),
            "_".join(plain).lower(),
            "-".join(plain).lower(),
            "_".join(plain),
            "".join(word.capitalize() for word in plain),
        )
    )


def _export_name(rng: random.Random, _lang: Lang) -> str:
    """What a portal calls the file it generates: digits, dates and little else."""
    day = date(rng)
    clock = f"{rng.randrange(24):02d}{rng.randrange(60):02d}{rng.randrange(60):02d}"
    return rng.choice(
        (
            f"{day:%Y%m%d}_{clock}",
            digits(rng, 13),
            f"{day:%Y%m%d}-{digits(rng, 4)}",
            f"{day:%d%m%Y}_{digits(rng, 6)}",
            f"{digits(rng, 4)}_{day:%Y%m%d}_{digits(rng, 6)}",
            f"doc_{digits(rng, 8)}",
            f"export_{day:%Y%m%d}",
            f"{day:%Y-%m-%d}",
        )
    )


def _scanner_name(rng: random.Random, lang: Lang) -> str:
    """What a scanner, a phone's scanning app or a messaging app calls its output."""
    day = date(rng)
    word = rng.choice(_SCAN_WORDS[lang])
    return rng.choice(
        (
            f"{word}_{digits(rng, 4)}",
            f"{word}{digits(rng, 4)}",
            f"{word}_{day:%Y%m%d}_{digits(rng, 6)}",
            f"DOC-{day:%Y%m%d}-WA{digits(rng, 4)}",
            f"IMG_{day:%Y%m%d}_{digits(rng, 4)}",
            word,
        )
    )


def _hash_name(rng: random.Random, _lang: Lang) -> str:
    """What a file is called when a server stored it under its digest or an id."""
    raw = f"{rng.getrandbits(160):040x}"
    uuid = f"{raw[:8]}-{raw[8:12]}-4{raw[13:16]}-a{raw[17:20]}-{raw[20:32]}"
    return rng.choice((raw[:32], raw, uuid, raw[:16]))


def _copy_name(rng: random.Random, lang: Lang) -> str:
    """The second download of a file nobody named: "document(2)", "documento (1)"."""
    name, count = rng.choice(_BLANK_NAMES[lang]), rng.randint(1, 5)
    return rng.choice((f"{name}({count})", f"{name} ({count})", f"{name}-{count}"))


def _blank_name(rng: random.Random, lang: Lang) -> str:
    return rng.choice(_BLANK_NAMES[lang])
