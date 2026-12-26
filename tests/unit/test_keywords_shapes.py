"""How a page is read before its words are weighed: headings, columns, stamps and shapes.

Which words belong to which category is tested in test_keywords_documents.py.  Every text
here is invented, and the numbers in it belong to nobody.
"""

from __future__ import annotations

import time

import pytest

from ordo.classify.keywords import _Page, _repair, _shapes, read_words
from ordo.classify.vocabulary import CATEGORIES, NEITHER

_BOLETO = "00190.00009 01234.567890 12345.678901 1 23450000012345"
_UTILITY = "82670000001-2 34560000000-7 12345678901-2 23456789012-3"
_PIX = "E12345678202401151030abcDEF12345"


def _category(text: str) -> str | None:
    verdict = read_words(text)
    return verdict.category if verdict else None


def _phrases(text: str) -> tuple[str, ...]:
    verdict = read_words(text)
    assert verdict is not None, "left in triage"
    return verdict.phrases


def _of_a_receipt(text: str) -> set[str]:
    """What speaks for a receipt, which keeps the page out of the other categories."""
    page = _Page.of(text)
    found = {category: page.evidence(words) for category, words in CATEGORIES.items()}
    _shapes(text, found)
    assert _category(text) is None
    return set(found["receipts"])


BILL = "Vencimento 10/05/2024\nBeneficiário: Escola Modelo\nTotal a pagar R$ 90,00\n"


def test_a_heading_may_share_its_line_with_something_else() -> None:
    text = "ACME PLUMBING LTD        Tax invoice\nAmount due 90.00\nDue date 14 April\n"
    assert "Tax invoice" in _phrases(text)


def test_the_head_of_a_table_is_not_a_heading() -> None:
    table = "Date     Contract     Invoice     Receipt     Total\n"
    body = "Vencimento 10/05/2024\nTotal a pagar R$ 90,00\nLinha digitável\nNosso número 1\n"
    assert _category(table + body) == "bills"
    assert not {"Contract", "Invoice", "Receipt"} & set(_phrases(table + body))


def test_a_line_of_a_table_is_not_a_heading() -> None:
    """Its date says that it is about another document."""
    lease = "Rental agreement\nThe Landlord and the Tenant agree\nMonthly rent\nSecurity deposit\n"
    assert _category(f"{lease}Governed by the laws of Ohio\n") == "contracts"
    assert _category(f"05/03/2024 {lease}Governed by the laws of Ohio\n") is None


@pytest.mark.usefixtures("phrases_alone")
def test_the_beginning_of_a_sentence_is_not_a_heading() -> None:
    heading = "Tax invoice\nAmount due 49.00\nDue date 14 April\n"
    sentence = heading.replace("invoice\n", "invoice means the paper a shop gives\n")
    assert _category(heading) == "bills"
    assert _category(sentence) is None


def test_ordinary_words_of_a_second_category_count_for_half() -> None:
    lease = (
        "Contrato de locação\nLocador: Fulano. Locatário: Beltrano.\nFiador: Sicrano.\n"
        "O aluguel tem vencimento no dia 5, com multa e juros, em boleto do banco.\n"
    )
    assert _category(lease) == "contracts"


@pytest.mark.usefixtures("phrases_alone")
@pytest.mark.parametrize("line", [_BOLETO, _UTILITY], ids=["bank", "utility"])
def test_the_digits_of_a_boleto_are_evidence(line: str) -> None:
    assert _category(BILL) is None
    assert "payment line" in _phrases(f"{line}\n{BILL}")


def test_a_payment_made_by_pix_prints_its_number() -> None:
    text = "Comprovante de Pix\nvalor R$ 20,00\nfavorecido Fulano\nCPF\n"
    assert "Pix number" not in _of_a_receipt(text)
    assert "Pix number" in _of_a_receipt(f"{text}ID {_PIX}\n")


def test_a_till_line_is_evidence_of_a_receipt() -> None:
    text = (
        "CORNER SHOP\nTILL 4  TRANS 0123\nITEMS SOLD 1\nCASH 10.00\nCHANGE 2.50\nTOTAL 7.50\nVAT\n"
    )
    text += "Thank you for shopping with us\n"
    assert "till line" in _of_a_receipt(text)


def test_the_numbered_fields_of_a_licence_are_evidence() -> None:
    text = "1. PERSON\n2. ANY\n3. 01.02.1990\n4a. 01.02.2020  4b. 31.01.2030\n5. PERSO902010\n"
    assert _category(text) is None
    assert "licence fields" in _phrases(f"DRIVING LICENCE\n{text}")


@pytest.mark.usefixtures("phrases_alone")
def test_lines_that_give_orders_are_evidence_of_a_manual() -> None:
    steps = "1. Remove the lid.\n2. Turn the handle.\n3. Press the red button.\n"
    text = f"Quick start guide\n{steps}"
    assert "numbered steps" in _phrases(text)
    assert _category(steps) is None


def test_dated_amounts_are_evidence_of_a_statement() -> None:
    rows = "".join(f"0{day}/03/2024  SHOP {day}  {day}.50\n" for day in range(1, 6))
    text = f"Saldo anterior 10.00\nDepósito\n{rows}Saldo final 90.00\n"
    assert "dated amounts" in _phrases(text)
    assert _category(rows) is None


LEASE = "Lease agreement\nThe lessor and the lessee agree.\nRent and deposit\n"
INVOICE = (
    "Invoice 2041\nBill to: A. Person\nInvoice date 1 March\nDue date 14 April\n"
    "Subtotal 80.00\nVAT 16.00\nAmount due 96.00\n"
)


FATURA = (
    "Fatura de serviços\nFatura nº 7731\nCliente: Oficina Modelo\nData de emissão 10/04/2024\n"
    "Data de vencimento 10/05/2024\nTotal da fatura R$ 350,00\nTotal a pagar R$ 350,00\n"
)
#: What somebody writes on a bill once it is paid.
MARKED_AS_PAID = {
    INVOICE: (
        "PAID",
        "P A I D",
        "Paid in full",
        "|  PAID  |",
        "Balance 0.00",
        "PAID 22 MAY 2024",
        "PAID 12 MARCH 2024",
        "PAID MARCH 12, 2024",
        "Paid on March 12, 2024",
        "Paid Mar 12, 2024",
        "Paid 2024-03-12",
        "Paid: 12.03.2024",
        "Paid on the 12th of March 2024",
        "Date paid: 12 March 2024",
        "Date paid:        March 12, 2024",
        "Paid $490.00 on 12 March 2024",
        "Paid $1,490.00 on March 12, 2024",
        "Paid US$490.00 on March 12, 2024",
        "Paid 490.00 03/12/2024",
        "Paid by Visa on 12 March 2024",
        "Paid by bank transfer on 2024-03-12",
    ),
    FATURA: (
        "PAGO",
        "PAGO 09/05/2024",
        "PAGO 09 MAI 2024",
        "Pago em 09/05/2024",
        "Pago dia 09/05/2024",
        "Pago no dia 9 de maio de 2024",
        "Paga em 09/05/2024",
        "Quitado em 09/05/2024",
        "Pago via Pix em 09/05/2024",
        "Pago R$ 350,00 em 09/05/2024",
        "Débito automático efetuado em 09/05/2024",
    ),
}
#: What a bill still to be paid may say.
STILL_TO_PAY = {
    INVOICE: (
        "This invoice is not paid in full.",
        "If paid in full by May, less 5%.",
        "Paid 0.00",
        "Paid 0.00.",
        "Paid 0.00 on 12 March 2024",
        "To be paid on March 12, 2024",
        "To be paid on 12 March 2024",
        "Not paid on March 12, 2024",
        "Please make sure it is paid by 12 March 2024",
        "Please make sure it is paid by March 12, 2024",
        "Please make sure it is paid by Friday 12 March 2024",
        "This bill will be paid by Direct Debit on 12 March 2024",
        "You paid on 2 Dec, thank you -£118.02",
        "You paid $80.00 on March 12, 2024",
        "Previous balance paid on March 12, 2024",
    ),
    FATURA: (
        "Pago 0,00",
        "Não pago em 09/05/2024",
        "Pode ser pago em 10/05/2024",
        "Se pago dia 10/05/2024, desconto de 5%",
        "Será pago via Pix em 10/05/2024",
        "Débito automático a ser efetuado em 10/05/2024",
        "Conta anterior paga em 09/04/2024",
    ),
}


def _lines(said: dict[str, tuple[str, ...]]) -> list[tuple[str, str]]:
    return [(bill, line) for bill, lines in said.items() for line in lines]


@pytest.mark.parametrize(("bill", "line"), _lines(MARKED_AS_PAID))
def test_a_bill_marked_as_paid_is_not_a_bill(bill: str, line: str) -> None:
    """However it writes the day, above the bill or below it."""
    assert _category(bill) == "bills"
    assert _category(f"{line}\n{bill}") is None
    assert _category(f"{bill}{line}\n") is None


@pytest.mark.parametrize(("bill", "line"), _lines(STILL_TO_PAY))
def test_a_mention_of_payment_is_not_a_stamp(bill: str, line: str) -> None:
    assert _category(f"{line}\n{bill}") == "bills"
    assert _category(f"{bill}{line}\n") == "bills"


def test_the_card_that_paid_is_evidence_of_a_receipt() -> None:
    text = "CORNER SHOP\nVISA ************3307\nITEMS SOLD 1\nTOTAL 7.50\nVAT\n"
    assert "hidden card number" in _of_a_receipt(f"{text}Thank you for shopping with us\n")


def test_two_phrases_that_overlap_are_one_sign() -> None:
    once = {"thank you for shopping", "shopping with us"}
    assert once <= set(CATEGORIES["receipts"].strong)
    evidence = _Page.of("Thank you for shopping with us").evidence(CATEGORIES["receipts"])
    assert len(once & set(evidence)) == 1


def test_a_pension_may_be_told_in_whole_pounds() -> None:
    text = "Annual pension statement\nOpening balance {0}\nContributions\nClosing balance {0}\n"
    assert _category(text.format("£21,300")) == "statements"
    assert _category(text.format("")) is None


def test_ordinary_words_alone_never_decide() -> None:
    """However many there are, and with two phrases of its own as well."""
    lease = "Rent, deposit, penalty, signature, insurance, notices, liability, terms.\n"
    assert _category(lease) is None
    assert _category(f"{lease}Between the lessor and the lessee.\n") is None
    assert _category(f"{lease}Between the lessor and the lessee.\nHereinafter\n") == "contracts"
    assert _category(f"Lease agreement\n{lease}The lessor.\n") == "contracts"


def test_two_signs_are_enough_with_a_heading_or_with_plenty_of_ordinary_words() -> None:
    signs = "Tax point 9 February 2026\nTotal due 294.72\n"
    ordinary = "Invoice number 144\nInvoice date 9 February 2026\nTerms 30 days\nInterest\n"
    assert _category(f"{signs}Invoice number 144\nTerms 30 days\n") is None
    assert _category(f"Invoice\n{signs}Invoice number 144\nTerms 30 days\n") == "bills"
    assert _category(f"{signs}{ordinary}Account number 7\nCharges and VAT\n") == "bills"


def test_what_a_message_is_quoted_as_saying_is_not_a_heading() -> None:
    said = "Your electricity bill\nAmount due 90.00\nPay by 14 April\nMeter reading 118\n"
    assert _Page.of(said).titles
    assert not _Page.of(f'"{said}').titles


def test_a_page_of_blanks_is_a_form() -> None:
    blanks = "".join(
        f"{field}: ____________\n" for field in ("Name", "Date", "City", "Phone", "ID")
    )
    assert _category(LEASE) == "contracts"
    assert _category(f"{LEASE}Signed: ____________\nSigned: ____________\n") == "contracts"
    assert _category(f"{LEASE}{blanks}") is None


def test_a_law_about_contracts_is_not_a_contract() -> None:
    assert _category(f"{LEASE}This section applies.\nBe it enacted.\n") is None


@pytest.mark.parametrize(
    ("misread", "word"),
    [
        ("vencimenlo", "vencimento"),  # a letter changed
        ("beneficario", "beneficiario"),  # one lost
        ("locatariio", "locatario"),  # one added
        ("locadorx", "locadorx"),  # the last letter alone, which could be another word
        ("tota1", "tota1"),  # too short to be sure of
        ("umbrellas", "umbrellas"),  # not a misreading of anything ordo knows
    ],
)
def test_a_misread_letter_in_a_long_word_is_repaired(misread: str, word: str) -> None:
    assert _repair(misread) == word


def test_a_quote_outweighs_the_words_it_shares_with_a_bill() -> None:
    assert _category(f"{INVOICE}This quote is valid for 30 days.\n") is None
    assert _category(f"Quotation\n{INVOICE}") is None


def test_every_phrase_has_one_weight_in_its_category() -> None:
    for words in (*CATEGORIES.values(), NEITHER):
        assert not set(words.strong) & set(words.usual)
        every = (*words.titles, *words.strong, *words.usual, *words.needs, *words.never)
        assert all(any(map(str.isalnum, phrase)) for phrase in every)


@pytest.mark.parametrize("filler", ["\n", "-\n", " ", "_", "1. \n", "balance ", "01/02 "])
def test_a_page_of_almost_nothing_is_read_quickly(filler: str) -> None:
    """A pattern that looks for the start of a line again at every blank line takes seconds."""
    page = f"Manual do usuário\nfirmware\nInvoice\nAmount due 9.00\n{filler * 4000}"[:4000]
    read_words(page)  # the vocabulary is prepared once, on the first page
    started = time.perf_counter()
    read_words(page)
    assert time.perf_counter() - started < 1


@pytest.mark.parametrize(
    "unit",
    [
        "\ufdfa",  # one character that stands for eighteen
        "\ufdfa" + "a" * 17,
        "é",
        "1 de \t",
        "beneficiarjo ",
        "valor total pago ",
        "paid by a a a a ",
        "paid 1,1,1,1,1,1 ",
        "data do pagamento valor total ",
        "will be ",
        "x",
        "\n",
    ],
)
def test_no_page_takes_long_to_read(unit: str) -> None:
    text = f"Comprovante de pagamento\nValor pago R$ 10,00\n{unit * 4000}"[:4000]
    read_words("the first page loads the vocabulary")

    start = time.process_time()
    read_words(text)
    # A few hundredths of a second at worst.  The rest is for a slow machine.
    assert time.process_time() - start < 1
