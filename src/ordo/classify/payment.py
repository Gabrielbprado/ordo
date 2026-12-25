"""Whether a page proves that a payment was made, and whether anything on it says otherwise.

A bill still to be paid that is filed as a receipt is a bill somebody forgets.  So a receipt
needs both answers: the page states a payment that happened, and nothing on it says that a
payment is missing, is still to come, or did not go through.  Everything in between waits in
triage.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from functools import cache
from typing import Final

from ordo.classify.vocabulary import OF_A_SHOP, PLAIN, UNPAID

__all__ = [
    "fold",
    "is_denied",
    "is_doubtful",
    "is_one_letter_apart",
    "is_proven",
    "is_still_to_pay",
]

#: Money to the cent on a folded line, after its currency.
_MONEY: Final = r"[^\w\n]{0,12}(?:(?:r|us|brl|usd|gbp|eur)\b[^\w\n]{0,3})?(\d[\d.,]*[.,]\d\d)(?!\d)"
_DATE: Final = (
    r"[^\w\n]{0,12}(?:\d{1,4}[/. -]{1,3}(?:de )?(?:\d{1,2}|[a-z]{3,9})[/., -]{1,3}(?:de )?\d{2,4}"
    r"|[a-z]{3,9}\.? \d{1,2},? \d{4})\b"
)
#: An amount that was paid, next to the words that say so and on their line.  The same words
#: with nothing after them are a slip that nobody has filled in.
_PAID_AMOUNT: Final = re.compile(
    r"\b(?:(?:valor|total) (?:pago|quitado|arrecadado|recebido|recolhido|cobrado)"
    r"|(?:pag[oa]|quitad[oa]) em [\d/. -]{6,10}"
    r"|(?:quantia|importancia) de"
    r"|(?:amount|total|sum) (?:paid|received)|you (?:paid|sent)|sum of"
    rf"|payment (?:received|of)|received){_MONEY}"
)
#: The same in the screen of an application, where a label and its value are a block of two lines.
_PAID_BLOCK: Final = re.compile(
    r"(?:\A|\n\n)(?:valor|total|amount) (?:pago|paid):?\n"
    r"(?:r\$|[$£€]) ?(\d[\d.,]*[.,]\d\d) ?(?=\n\n|\Z)"
)
#: A payment told as something that is over.
_PAID_FACT: Final = re.compile(
    r"\b(?:pag[oa]|quitad[oa]|liquidad[oa]|compensad[oa]|recebid[oa]|efetuad[oa]|realizad[oa]) em"
    rf"{_DATE}"
    rf"|\bdata d[ae] (?:arrecadacao|quitacao|recebimento){_DATE}"
    rf"|\b(?:date (?:paid|received)|(?:paid|received|posted|cleared|sent)(?: on)?){_DATE}"
    r"|\b(?:pagamento|operacao|transacao|transferencia|pix)(?: foi)? "
    r"(?:efetuad|realizad|confirmad|aprovad|concluid|recebid)[oa]\b"
    r"|\b(?:confirmamos|recebemos) o (?:seu )?(?:pagamento|recebimento)"
    r"|\b(?:damos|dou|dando) (?:\w+ ){0,3}quitacao"
    r"|\b(?:payment|transaction|transfer)(?: has been| was| is)? "
    r"(?:received|posted|processed|completed?|confirmed|approved|successful)\b"
    r"|\b(?:card|account|visa|mastercard|amex) (?:has been |was )?charged\b"
    r"|\bpaid (?:with|by|via)(?: your| credit| debit){0,2}"
    r" (?:card|visa|mastercard|amex|cash|check)\b"
    r"|\bwe(?: have)? received your payment|\breceived with thanks|\bpaid in full"
    # A number the bank gives once it has the money, and not the box where it is stamped.
    r"|\bautenticacao(?: bancaria| mecanica)?[^\w\n]{1,12}(?=[a-z.-]*\d)[\w.-]{6,}"
    # The number the Brazilian central bank gives a Pix that was made.
    r"|\bpix enviado\b|\be\d{8}[a-z0-9]{18,23}\b"
)
#: A page or a line of it marked as paid.
_PAID_MARK: Final = re.compile(
    r"^[^\w\n]*(?:[\w ]{0,24}(?:status|situacao)(?: d[aeo] \w+)?[^\w\n]{1,12})?"
    r"(?:(?:already |fully )?paid(?: in full)?|pag[oa]|quitad[oa]|liquidad[oa])[^\w\n]*$",
    re.MULTILINE,
)
#: A payment or a bill for a day, which may be another one, and "is not" with a letter wrong.
_ANOTHER: Final = re.compile(
    rf"\b(?:pagamento para|payment for)[^\w\n]{{1,3}}(?:\d|{_DATE})"
    rf"|\b(?:bill|invoice|fatura|conta){_DATE}{_MONEY}"
    r"|\b(?:is|was|has) n[a-z]{1,2}\b"
)
#: What a page says the payment has come to.
_STATUS: Final = re.compile(r"\b(?:status|situacao|estado)\b(?: d[aeo] \w+)?[^\w\n]*\n?([a-z]\w*)")
_PAID_STATUS: Final = re.compile(
    r"(?:pag|quitad|efetuad|realizad|confirmad|aprovad|concluid)[oa]"
    r"|paid|sent|received|posted|processed|completed?|confirmed|approved|successful|cleared"
)
#: The amount of a payment, made or not: what it settles is not owed any more.
_PAYMENT_AMOUNT: Final = re.compile(rf"\b(?:payment amount|valor do pagamento){_MONEY}")
#: Words for what is owed.  Each has to be followed by nothing, by the very amount that was
#: paid, or by the day it had to be paid by.
_OWED: Final = re.compile(
    r"\b(?:pagar|a paga|saldo|devid[oa]|balance(?! due)|due|owed|owing|payable)\b"
    r"(?! (?:date|by|before)\b| (?:este documento )?ate\b|" + _DATE[: -len(r"\b")] + ")"
    rf"(?:{_MONEY})?"
)
#: Words for what is owed on the receipt of a shop, which prints them over the total as well.
_SHOP_OWED: Final = re.compile(rf"\b(?:a pagar|to pay|due|balance|saldo){_MONEY}")
#: Any amount: more than one of them on such a receipt is a list of goods.
_AMOUNT: Final = re.compile(r"(?<![\d.,])\d[\d.,]*[.,]\d\d(?!\d)")
#: The other places where such a receipt speaks of a payment that was made.
_SHOP_PAID: Final = re.compile(
    r"\b(?:(?:forma|meio|tipo)s? de pagamento|(?:valor|total)[^\w\n]{1,3}(?:pago|paga)"
    r"|pagamento(?: com| em| via| no| por)?[^\w\n]{1,3}(?:cartao|credito|debito|dinheiro|pix)"
    r"|payment(?: by| with)?[^\w\n]{1,3}(?:visa|mastercard|amex|card|credit|debit|cash|contactless)"
    r"|(?:pagamento|payment)(?: foi| was)? (?:aprovado|confirmado|efetuado|recebido|realizado"
    r"|approved|confirmed|received|complete)"
    r"|payment (?:method|type|details|date|reference)|change due"
    r"|(?:points|loyalty|rewards?|card) balance)\b"
)
#: Any other word about paying is about what is still to be paid, or given back.
_SHOP_TO_PAY: Final = re.compile(
    r"\b(?:pag(?:ar|ue|uem|amento|amentos|avel)|pay|payment|payments|payable|due|owed?|owing"
    r"|venc\w*|balance|saldo|fiado|parcela|installment|instalment|invoiced|tente|try"
    r"|on account|on delivery|under review)\b"
    r"|^\W*(?:refund|reembolso|troca)\b",
    re.MULTILINE,
)
#: Money handed back over the counter, which there is only once the whole price was paid.
_CHANGE: Final = re.compile(rf"\b(?:change(?: due| given)?|troco){_MONEY}")
#: The commonest of them, for a bad scan: inside a run of letters, and as words of their own.
_TO_PAY_LONG: Final = ("vencimento", "duedate", "pagament", "parcela", "payment", "balance")
_TO_PAY_SHORT: Final = ("pagar", "fiado", "negada", "negado")
#: How a payment is said to be done, for "not" and "will be" to turn round.
_DONE: Final = (
    r"(?:pag[ao]\b|pagamento|paid|pay\b|payment|process|debit(?!os?\b)|credit[aeo]d|efetu|realiz"
    r"|[a-z]{0,2}(?:prov|toriz|thori)|conclu|complet|confirm|compens|clear|settle|receb|receiv|accept"
    r"|aceit|post|made|make|execut|charge|cobra|transfer|deduct|taken|take\b|collect|success|sent\b"
    r"|send\b|enviad|liquidad|quit|through|honou?red|saldo|funds)"
)
#: Stamped across a page on a line of its own.
_VOID: Final = re.compile(r"^\W*v[o0][i1l]d\W*$", re.MULTILINE)
#: "Not paid", "could not be processed", "will be debited", "será efetuado".
_TURNED_ROUND: Final = re.compile(
    r"\b(?:nao|nunca|nem|sem|not|never|cannot|unable|without|(?:could|was|has|did|is)n t"
    r"|sera|serao|vai|vamos|will|ll|going to|be|being|yet to|if|once|until|unless|(?<!em )caso"
    rf"|quando|apos|depois)(?: [a-z]+){{0,3}}? {_DONE}"
    # "Não" and "not" with a letter lost or changed into another word.
    rf"|\b(?:no|nos|na|nas|now|nor) (?!pagamento|payment){_DONE}"
    rf"|\b(?:a|ao) (?!pagamento|transfer|quitac|receb){_DONE}"
)

#: A shorter entry has to be read letter by letter; a longer one may have one or two wrong.
_ONE_WRONG: Final = 7
_TWO_WRONG: Final = 9
_LETTERS: Final = "abcdefghijklmnopqrstuvwxyz"
#: Digits and pairs of letters that a scan leaves in the place of the letters they resemble.
_DIGITS: Final = str.maketrans("01568", "oisgb")
_PAIRS: Final = (("rn", "m"), ("vv", "w"), ("cl", "d"))
_WORD: Final = re.compile(r"[^\W_]+")
#: What makes a word a number or a code.
_CODE: Final = re.compile(r"\d\D*\d\D*\d")
_LINE_WORD: Final = re.compile(r"(?<![^\W_])(?![A-Z]*\d[A-Z\d]*\b)[^\W\d_][^\W_]*")
#: A sign, a digit or a capital letter that a scan left inside a word or a date.
_DAMAGED: Final = re.compile(
    r"[^\W\d_][|!][^\W\d_]|(?<![^\W_])\d[^\W\d_]{3}|(?<![^\W_])[^\W\d_]*[a-z][A-Z]"
    r"|(?<![^\W_])[A-Za-z]\d?/\d|/\d?[A-Za-z]\d?/|/\d+[A-Za-z]"
    r"|\d[.,](?:\d[A-Za-z]|[A-Za-z][\dA-Za-z])(?![^\W_])|[^\W\d_]['’^~;:][a-z]{3}"  # noqa: RUF001
)
#: A sign that a scan put inside a word; the "'t" of "couldn't" is not one.
_SPLIT: Final = re.compile(r"(?<=[a-z])(?:\||'(?!t\b))(?=[a-z])")
#: A page or a mailbox on the internet.
_ADDRESS: Final = re.compile(r"\b(?:https?://|www\.)\S+|\S+@\S+\.\w+")
#: What stands between the words of a name.
_IN_A_NAME: Final = frozenset(["a", "e", "de", "da", "do", "das", "dos", "of", "the", "and"])
#: The little words that turn a payment round, for when a scan has one of their letters wrong.
_LITTLE: Final = ("nao", "not", "sem", "sera", "will")
_LITTLE_LETTERS: Final = range(2, 6)
#: One of them, and not in "não fiscal" or "dia não útil", which speak of something else.
_AFTER_LITTLE: Final = re.compile(r"\b(?:nao|not|sem|sera|will) (?!fiscal\b|util\b)[a-z]")


def fold(text: str) -> str:
    """`text` without case or accents."""
    return _unaccented(text).casefold()


def _unaccented(text: str) -> str:
    split = unicodedata.normalize("NFKD", text)
    return "".join(char for char in split if not unicodedata.combining(char))


def is_proven(text: str) -> bool:
    """Whether `text` states a payment that happened, and not only the fields of one."""
    page = _flat(text)
    return (
        any(map(_is_money, _paid_amounts(page)))
        or _PAID_FACT.search(page) is not None
        or _PAID_MARK.search(page) is not None
    )


def is_denied(text: str) -> bool:
    """Whether anything in `text` says that a payment is missing or did not happen."""
    page = _flat(text)
    words = _with_little_words(page)
    return (
        _VOID.search(page) is not None
        or _TURNED_ROUND.search(" ".join(words)) is not None
        or _says_unpaid(words)
    )


def is_still_to_pay(text: str) -> bool:
    """Whether the receipt of a shop speaks of a payment other than the one it was given for.

    It is read word by word like the proof of a payment, except where it lists goods, which can
    have any name: those are the lines with an amount on a page that has more than one of them.
    """
    page = _flat(text)
    lists_goods = len(set(_AMOUNT.findall(page))) > 1
    first, *lines = _unaccented(text).strip().splitlines()
    if not (first.isalpha() or _is_plain(first, OF_A_SHOP)) or not all(
        (lists_goods and _AMOUNT.search(line)) or _is_plain(line, OF_A_SHOP) for line in lines
    ):
        return True
    owed = {amount for amount in _SHOP_OWED.findall(page) if _is_money(amount)}
    # What was owed and then paid is there twice, the second time as the total or the payment.
    if any(page.count(amount) == 1 for amount in owed) and not _CHANGE.search(page):
        return True
    left = _SHOP_PAID.sub(" ", _SHOP_OWED.sub(" ", page))
    words = _WORD.findall(left)
    return (
        _SHOP_TO_PAY.search(left) is not None
        or _is_any_near(_TO_PAY_LONG, words)
        or any(is_one_letter_apart(word, short) for word in words for short in _TO_PAY_SHORT)
    )


def is_doubtful(text: str) -> bool:
    """Whether a proof of payment owes anything, or has words that are not of such a proof."""
    if not all(map(_is_plain, _unaccented(text).splitlines())):
        return True
    page = _flat(text)
    if (
        _turns_round_another_word(page)
        or _ANOTHER.search(page)
        or not all(map(_PAID_STATUS.fullmatch, _STATUS.findall(page)))
    ):
        return True
    paid = _paid_amounts(page)
    allowed = paid | set(_PAYMENT_AMOUNT.findall(page))
    owed = {amount for amount in _OWED.findall(page) if _is_money(amount) or not amount}
    return not all(map(_is_money, paid)) or not owed <= allowed


def _turns_round_another_word(page: str) -> bool:
    """Whether "not", "will" or the like is anywhere on a page that has no use for them."""
    return _AFTER_LITTLE.search(" ".join(_with_little_words(page))) is not None


def _with_little_words(page: str) -> list[str]:
    """The words of `page`, where a scan has a letter of "not" or "will" wrong or not."""
    words = (word if word.isdigit() else word.translate(_DIGITS) for word in _WORD.findall(page))
    return list(map(_little, words))


def _is_plain(line: str, others: frozenset[str] = frozenset()) -> bool:
    """Whether every word of `line` is of a proof of payment, one of `others`, or of a name.

    A name has capital letters.  It follows a word such as "Cliente", or has the line for
    itself and is more than one word, with no amount.
    """
    if _DAMAGED.search(line):
        return False
    words = _LINE_WORD.findall(_ADDRESS.sub(" ", line))
    small = [word for word in words if word[0].islower()]
    if any(word not in PLAIN and word not in others for word in small):
        return False
    if not words or words[0].casefold() in PLAIN | others:
        return True
    told = line.casefold()
    return (
        len(words) > 1
        and ":" not in line
        and _IN_A_NAME.issuperset(small)
        and re.search(rf"\b{_DONE}", told) is None
        and re.search(_MONEY, told) is None
    )


def _flat(text: str) -> str:
    whole = _SPLIT.sub("", fold(text))
    return re.sub(r"[ \t_]+", " ", whole)


def _paid_amounts(page: str) -> set[str]:
    return {*_PAID_AMOUNT.findall(page), *_PAID_BLOCK.findall(page)}


def _is_money(amount: str) -> bool:
    return amount.strip("0.,") != ""


def _little(word: str) -> str:
    """`word`, or the little word it is one letter away from."""
    if len(word) not in _LITTLE_LETTERS or word in PLAIN:
        return word
    read = _as_letters(word)
    return next((little for little in _LITTLE if is_one_letter_apart(read, little)), word)


def is_one_letter_apart(misread: str, word: str) -> bool:
    """Whether at most one letter was changed, lost or added."""
    short, long = sorted((misread, word), key=len)
    if len(long) - len(short) > 1:
        return False
    at = next((i for i, (a, b) in enumerate(zip(short, long, strict=False)) if a != b), len(short))
    return short[at + (len(short) == len(long)) :] == long[at + 1 :]


def _as_letters(text: str) -> str:
    text = text.translate(_DIGITS)
    for pair, letter in _PAIRS:
        text = text.replace(pair, letter)
    return text


def _says_unpaid(words: Sequence[str]) -> bool:
    letters = _as_letters("".join(words))
    if any(phrase in letters for phrase in map(_as_letters, UNPAID)):
        return True
    # A word that is right is not another one misread.
    return _is_any_near(UNPAID, [word for word in words if word not in PLAIN])


def _is_any_near(phrases: Iterable[str], words: Iterable[str]) -> bool:
    """Whether one of `phrases` is in `words`, with a few of its letters misread."""
    letters = "".join(word for word in words if not _CODE.search(word)).translate(_DIGITS)
    masks = {letter: int(letters.translate(_only(letter)) or "0", 2) for letter in _LETTERS}
    return any(_is_near(phrase, masks, len(letters)) for phrase in phrases)


class _Only(dict[int, str]):
    """Translates one letter to 1 and every other character to 0."""

    def __init__(self, letter: str) -> None:
        super().__init__({ord(letter): "1"})

    def __missing__(self, _char: int) -> str:
        return "0"


@cache
def _only(letter: str) -> _Only:
    return _Only(letter)


def _is_near(phrase: str, masks: dict[str, int], size: int) -> bool:
    """Whether `phrase` is on the page with at most a few letters changed, lost or added.

    `masks` has, for each letter, one bit per place of the page where it stands.  Each step
    reads one more letter of `phrase` at every place at once, and `ends[n]` keeps the places
    where what was read so far may end with `n` letters wrong.
    """
    wrong = (len(phrase) >= _ONE_WRONG) + (len(phrase) >= _TWO_WRONG)
    everywhere = (1 << (size + 1)) - 1
    ends = [everywhere] * (wrong + 1)
    for letter in phrase:
        # The first character is the highest bit, so the next place is one to the right.
        before, mask = ends, masks[letter]
        ends = [(before[0] >> 1) & mask]
        for errors in range(1, wrong + 1):
            changed_or_lost = (before[errors - 1] >> 1) | before[errors - 1]
            added = ends[errors - 1] >> 1
            ends.append(((before[errors] >> 1) & mask) | changed_or_lost | added)
    return ends[wrong] != 0
