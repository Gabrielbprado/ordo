"""What was not paid never becomes a receipt, however the page says so and however it scans.

Filed as a receipt, a bill still to be paid is a bill somebody forgets.  Five kinds of page
look like the proof of a payment and are not one: a bill with an empty slip, a payment that
did not happen, a page with something paid and something owed, a bill that tells of the one
before, and a purchase that was not paid for.  Every text here is invented, and the numbers
in it belong to nobody.
"""

from __future__ import annotations

import random
import time
from collections.abc import Iterator
from itertools import product
from typing import Final

import pytest

from bench.corpus.noise import ocr_noise
from ordo.classify.keywords import read_words

LANGUAGES: Final = ("pt", "en")

#: The top of a bill, and what it asks for.
BILLS: Final = {
    "pt": (
        "Condomínio Monte Claro\nBoleto",
        "Companhia de Águas do Vale\nConta de água",
        "Prefeitura de Vila Serena\nCarnê de IPTU 2026",
        "Oficina Rio Claro\nFatura",
    ),
    "en": (
        "Northgate Electric\nElectricity bill",
        "Harbour View Lettings\nRent invoice",
        "Marlow County\nProperty tax bill",
        "Hollis & Reed Joinery\nInvoice 2041",
    ),
}
OWED: Final = {
    "pt": (
        "Vencimento 14/11/2026\nTotal a pagar R$ 350,00",
        "Data de vencimento 14/11/2026\nValor do documento R$ 350,00",
        "Valor a pagar 350,00\nPagar até 14/11/2026",
    ),
    "en": (
        "Due date November 14, 2026\nAmount due $85.00",
        "Total due $85.00\nPlease pay by November 14, 2026",
        "New charges $85.00\nBalance due $85.00",
    ),
}
#: The slip on a bill, with the names of the fields and nothing in them.
SLIPS: Final = {
    "pt": (
        "Comprovante de pagamento\nData do pagamento\nValor pago",
        "Recibo de pagamento\nData do pagamento ____/____/____\nValor pago R$ ________",
        "Comprovante de pagamento\nPago em    /    /\nValor recebido",
        "Recibo\nRecebemos de ................ a quantia de R$ ................",
        "Comprovante de quitação\nValor pago: R$ -\nAutenticação mecânica",
        "Confirmação de pagamento\nData do pagamento   Valor pago   Assinatura",
    ),
    "en": (
        "Payment receipt\nPayment date\nAmount paid",
        "Proof of payment\nDate paid ________\nAmount paid $ ________",
        "Receipt\nPaid on    /    /\nAmount received",
        "Receipt for payment\nReceived from:\nThe sum of:\nSignature:",
        "Payment confirmation\nAmount paid: $ -\nCheck number",
        "Official receipt\nAmount paid   Date paid   Received by",
    ),
}
#: Asked for, waiting, refused, short of money, cancelled, given back, still to be made.
NOT_MADE: Final = {
    "pt": (
        "Pagamento agendado",
        "Débito programado para 14/11/2026",
        "O pagamento será efetuado na data informada",
        "Vai ser pago em 14/11/2026",
        "Situação: Pendente",
        "Aguardando compensação",
        "Aguarda liberação do banco",
        "Em processamento",
        "Pagamento recusado",
        "O banco não aceitou o pagamento",
        "Transação negada",
        "Saldo insuficiente",
        "Sem saldo na conta",
        "Pagamento cancelado",
        "Operação desfeita a pedido do cliente",
        "Pagamento estornado",
        "Valor devolvido à sua conta",
        "Pagamento não realizado",
        "Tente de novo mais tarde",
        "Este documento não comprova o pagamento",
    ),
    "en": (
        "Your payment has been scheduled",
        "Payment set for November 14, 2026",
        "Your payment will be processed on November 14, 2026",
        "To be paid on November 14, 2026",
        "Status: Pending",
        "Awaiting funds",
        "Your payment is on its way",
        "Status: Processing",
        "Your card was declined",
        "Your bank turned down the payment",
        "Payment did not go through",
        "Insufficient funds",
        "Account has no funds",
        "This payment was cancelled at your request",
        "Transaction voided",
        "Payment reversed",
        "The amount was sent back to your account",
        "We could not process your payment",
        "Please try the payment again",
        "This is not proof of payment",
    ),
}
#: A page that would be the proof of a payment without one of the lines above.
PROOFS: Final = {
    "pt": (
        "Comprovante de pagamento\n{}\nValor pago R$ 350,00\nData do pagamento 14/11/2026",
        "Recibo de pagamento\nRecebemos de Rui Alves a quantia de R$ 350,00\n{}",
        "Banco Modelo\nComprovante Pix\nPix enviado\nValor pago R$ 350,00\n{}",
    ),
    "en": (
        "Payment receipt\n{}\nAmount paid $85.00\nDate paid November 14, 2026",
        "Payment confirmation\nPaid with card ending 3307\nTotal paid $85.00\n{}",
        "Rent receipt\nReceived from Dana Reed the sum of $85.00\n{}",
    ),
}
#: What is left to pay after a payment.
LEFT: Final = {
    "pt": (
        "Débitos em aberto R$ 420,00",
        "Saldo devedor R$ 120,00",
        "Restante a pagar R$ 120,00",
        "Resta pagar R$ 120,00",
        "Total a pagar R$ 120,00",
        "Próxima parcela a vencer 14/12/2026 R$ 350,00",
        "Dezembro: não pago",
        "Você ainda deve R$ 120,00",
        "Valor pago parcialmente",
    ),
    "en": (
        "Outstanding balance $40.00",
        "Balance due $40.00",
        "Amount still owed $40.00",
        "Left to pay $40.00",
        "Total due $40.00",
        "Next payment due December 14, 2026 $85.00",
        "December: unpaid",
        "You owe $40.00",
        "Paid in part",
    ),
}
#: What a bill says of the one before it.
EARLIER: Final = {
    "pt": (
        "Fatura anterior R$ 80,00\nValor pago R$ 80,00\nData do pagamento 14/10/2026",
        "Conta de outubro\nPago em 14/10/2026 R$ 80,00\nSaldo 0,00",
        "Último pagamento R$ 80,00 em 14/10/2026\nObrigado",
        "Débitos anteriores quitados\nPagamento efetuado em 14/10/2026",
    ),
    "en": (
        "Previous balance $80.00\nPayment received October 14, 2026 $80.00\nBalance $0.00",
        "October bill $80.00\nPaid in full\nThank you for your payment",
        "Earlier invoice\nAmount paid $80.00\nPayment date October 14, 2026",
        "Last payment $80.00 on October 14, 2026\nThank you",
    ),
}
#: What a shop prints, and what it adds when it does not have the money.
SHOPS: Final = {
    "pt": (
        "Comprovante de venda\nVisa credito\n************3307\nValor R$ 90,00\n{}",
        "DANFE\nDocumento Auxiliar da Nota Fiscal Eletronica\nChave de acesso\n"
        "Natureza da operacao Venda\nValor total da nota R$ 90,00\n{}",
    ),
    "en": ("Purchase receipt\nTotal $90.00\nPaid with Visa\n************3307\n{}",),
}
#: The same with a list of goods, whose names can be any words.
TILLS: Final = {
    "pt": (
        "CUPOM FISCAL ELETRONICO\nMercado Modelo\nArroz 1 UN 8,90\nLeite 1 UN 4,10\n{}\n"
        "Valor total R$ 13,00\nForma de pagamento Cartao\nCAIXA 04 OPERADOR 12",
    ),
    "en": (
        "CORNER MARKET\nTILL 4 TRANS 0123\nMilk 1.20\nSubtotal 1.20\nVAT 0.20\nTotal 1.20\n"
        "Cash 2.00\nChange 0.80\n{}\nPlease keep your receipt\nThank you for shopping with us",
    ),
}
NOT_BOUGHT: Final = {
    "pt": (
        "Compra negada",
        "Transação não autorizada",
        "Pedido cancelado",
        "Aguardando pagamento",
        "Boleto gerado, pague até 14/11/2026",
        "Pague o Pix em 30 minutos",
        "Pagamento na entrega",
        "Total a pagar R$ 40,00",
        "Vencimento 14/11/2026",
        "Compra estornada",
    ),
    "en": (
        "Card declined",
        "Not authorised",
        "Order cancelled",
        "Awaiting payment",
        "Pay by November 14, 2026",
        "Payment on delivery",
        "Deposit received, rest due November 14, 2026",
        "Refunded",
        "VOID",
        "Payment not found",
    ),
}


def _bills_with_an_empty_slip(language: str) -> Iterator[str]:
    for bill, owed, slip in product(BILLS[language], OWED[language], SLIPS[language]):
        yield f"{bill}\n{owed}\n{slip}"
        yield f"{slip}\n{bill}\n{owed}"


def _payments_that_did_not_happen(language: str) -> Iterator[str]:
    for proof, line in product(PROOFS[language], NOT_MADE[language]):
        yield proof.format(line)


def _paid_and_owed(language: str) -> Iterator[str]:
    for proof, line in product(PROOFS[language], LEFT[language]):
        yield proof.format(line)


def _bills_that_tell_of_the_one_before(language: str) -> Iterator[str]:
    for bill, owed, earlier in product(BILLS[language], OWED[language], EARLIER[language]):
        yield f"{bill}\n{earlier}\n{owed}"
        yield f"{bill}\n{owed}\n{earlier}"


def _purchases_that_were_not_paid_for(language: str) -> Iterator[str]:
    for shop, line in product(SHOPS[language], NOT_BOUGHT[language]):
        yield shop.format(line)


def _goods_that_were_not_paid_for(language: str) -> Iterator[str]:
    for till, line in product(TILLS[language], NOT_BOUGHT[language]):
        yield till.format(line)


KINDS: Final = {
    "an empty slip": _bills_with_an_empty_slip,
    "a payment that did not happen": _payments_that_did_not_happen,
    "paid and owed": _paid_and_owed,
    "the bill before": _bills_that_tell_of_the_one_before,
    "a purchase not paid for": _purchases_that_were_not_paid_for,
}


def _is_a_receipt(text: str) -> bool:
    verdict = read_words(text)
    return verdict is not None and verdict.category == "receipts"


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("kind", KINDS)
def test_what_was_not_paid_is_not_a_receipt(kind: str, language: str) -> None:
    assert [text for text in KINDS[kind](language) if _is_a_receipt(text)] == []


@pytest.mark.parametrize("language", LANGUAGES)
def test_nor_is_a_list_of_goods_that_were_not_paid_for(language: str) -> None:
    """Clean pages only: among the names of goods, a word with two wrong letters can hide."""
    pages = _goods_that_were_not_paid_for(language)
    assert [text for text in pages if _is_a_receipt(text)] == []


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("percent", [1, 3, 5])
def test_nor_is_a_bad_scan_of_it(kind: str, language: str, percent: int) -> None:
    scans = (
        ocr_noise(text, random.Random(f"{percent}-{number}"), percent / 100)
        for number, text in enumerate(KINDS[kind](language))
    )
    assert [text for text in scans if _is_a_receipt(text)] == []


@pytest.mark.parametrize(
    ("language", "line"),
    [("pt", "Obrigado"), ("en", "Thank you")],
)
def test_the_same_pages_are_receipts_without_that_line(language: str, line: str) -> None:
    """Otherwise the tests above would pass on pages that nothing recognises."""
    pages = (text.format(line) for text in PROOFS[language] + SHOPS[language] + TILLS[language])
    assert [text for text in pages if not _is_a_receipt(text)] == []


@pytest.mark.parametrize(
    "unit",
    [
        "\ufdfa",  # one character that stands for eighteen
        "\ufdfa" + "a" * 17,
        "é",
        "1 de \t",
        "beneficiarjo ",
        "valor total pago ",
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
    # About a tenth of a second at worst.  The rest is for a slow machine.
    assert time.process_time() - start < 1
