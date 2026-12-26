"""Filing a common document by the words printed on it, with no model.

An electricity bill says "Vencimento" and "Total a pagar".  A lease says "Contrato de
locação" and "Locatário".  For documents like these the words settle the question, in
milliseconds, on this machine, with nothing to install.

A wrong folder costs a person more than a file waiting in triage, so everything here leans
towards saying nothing.  The phrases ordo knows are asked first, and what they say stands:

* **One word never decides.**  A category needs signs that hardly appear anywhere else: its
  title and one phrase of its own, or three such phrases.  Two are enough under a heading of
  one word, or on a page full of that kind's ordinary words, and a full title with a page of
  them under it needs no more, except on a bill.  A manual with no title needs three: a recipe
  has steps too.  Ordinary words back the signs up, and any number of them alone proves
  nothing.
* **A title of one word is an ordinary word.**  "Bill" and "Contrato" head invoices and
  leases, and also laws, news and people.  "Contrato de locação" heads a lease.
* **A title only counts as a title.**  "Contrato de locação" heading a page names the
  document.  The same words in the middle of a sentence are a mention, and "How to read your
  electricity bill" heads an article.  No list has every contract there is, so "Piano Hire
  Agreement" is a title for how it ends, and "Contrato de ..." for how it begins.
* **Close calls are not calls.**  When a second category has half the evidence of the first,
  neither gets the file.  A second category that has ordinary words and nothing else counts
  for half: a long lease says "valor", "data" and "multa" without being a bill.
* **Some documents belong nowhere.**  A quote looks like a bill and a payslip looks like a
  receipt.  The phrases for those are weighed like a category of their own, one that has no
  folder.  So is the shape of a page: fields left blank make a form, articles a law, and a
  list of questions a leaflet, whatever contract or account they are about.
* **Money needs an amount.**  A bill or a statement with no amount on it is a letter about
  one.
* **A receipt stays in triage.**  An unpaid bill filed as a receipt is a forgotten bill, and
  the words of the two are nearly the same.  The signs of a receipt are read all the same,
  because they keep the proof of a payment out of the bills and the contracts.

Some documents are known by their shape as much as by their words, and the shape survives a
bad scan better: the code line of a passport, the digits of a boleto, a page of dated
amounts, a list of steps that each begin with an order.  `_shapes` looks for those.

What the phrases do not settle is weighed as a whole, by `learned.py`.  Its answer counts
only when it is sure and the page does not say otherwise: no blank form, no law, no bill
that says it was paid, no identity document that tells nothing of a person or speaks of an
animal, no manual that gives no order, no letter among the books, and never a receipt.
Prose with no sign of having been published needs a surer answer.  The weights can also
take back a bill, an identity document or a manual that the phrases saw: a land register
speaks like a birth certificate.

The phrases are in `vocabulary.py`.  The categories are the seven in bench/TAXONOMY.md.  A
category that wins but that the configuration does not have still wins: its document goes to
triage, not to the runner-up.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from functools import cache
from itertools import islice
from typing import Final

from ordo.classify.learned import NOTHING, Opinion, fold, read_likeness
from ordo.classify.vocabulary import CATEGORIES, NEITHER, NOT_YET, ORDERS, PROOFS, SCHEDULED, Words
from ordo.config.models import Config

__all__ = ["SLUGS", "Verdict", "declared_slugs", "read_words"]

#: Each category as its canonical slug, with the slug `ordo init` gives it.  Either one in a
#: configuration is recognised.
SLUGS: Final[dict[str, str]] = {
    "receipts": "nf",
    "bills": "boletos",
    "statements": "extratos",
    "contracts": "contratos",
    "identity": "documentos",
    "manuals": "manuais",
    "reading": "leitura",
}

#: What each kind of evidence is worth.  A title of one word is worth a usual word.
_TITLE: Final = 3
_STRONG: Final = 2
_USUAL: Final = 1
#: The least a category needs: a title and three more words, or the like.
_ENOUGH: Final = 6
#: How many of those must be a title, a phrase of its own or a shape, and not a usual word.
#: Two will do when the page says its name in a heading, if only in one word, has a shape as
#: telling as a name, or has this much evidence in all.  A contract always needs its name or
#: a third sign, because a law is full of the same words.
_SIGNS: Final = 3
_SIGNS_WITH_NAME: Final = 2
_PLENTY: Final = 10
#: Under a full title, this many times the runner-up and what has no folder is as good as a
#: phrase more.
_CLEAR_OF_RIVALS: Final = 4
_CLEAR_OF_NOWHERE: Final = 10
#: How many times the runner-up the first must be.
_MARGIN: Final = 2
#: The fewest words a page needs to be weighed as a whole.  "Vanilla extract $12.00" is a
#: shopping list, and with nothing else on the page it resembles a statement.
_FEWEST_WEIGHED: Final = 20
#: Titles are looked for in this many characters, about the top half of a page.
_HEAD_CHARS: Final = 1500
#: A line longer than this is a sentence, not a heading.
_TITLE_WORDS: Final = 14
#: A line with this many columns is the head of a table: "Date  Description  Invoice  Balance".
_TABLE_CELLS: Final = 4
#: A misread letter is repaired only in words at least this long, which have no neighbours.
_REPAIR_LETTERS: Final = 8
#: One character may stand for a whole phrase.  A page of letters unfolds to twice its length
#: at the most, when every one of them has an accent.
_UNFOLDS: Final = 2
#: What the proof of a payment repeats the fields of: a bill, or the lease the rent is for.
_REPEATED_BY_A_PROOF: Final = frozenset({"bills", "contracts"})
#: What the phrases say of these does not stand when the page leans to nothing and `_denies`
#: agrees: a land register speaks like a birth certificate, a data sheet like a manual.
_DOUBTED: Final = frozenset({"bills", "identity", "manuals"})
#: The name of a proof is looked for in this many lines, with a letter wrong in about nine.
#: "Conta paga" is too short for that: "Conta PagFácil" is one letter away.
_FIRST_LINES: Final = 8
_LETTERS_PER_ERROR: Final = 9
#: How many phrases `ordo explain` prints before it counts the rest.
_SHOWN: Final = 5

#: How many dated amounts make a page a list of movements, and how many orders a manual.
_ROWS: Final = 4
_STEPS: Final = 3
#: How many ordinary words of a manual those orders need, when it has no phrase of its own.
_STEPS_BACKED_BY: Final = 7
#: How many articles, each on a line of its own, make a page a law.
_ARTICLES: Final = 3
#: How many questions make it a leaflet, a questionnaire or an exam.
_QUESTIONS: Final = 4
#: How many fields left blank make a page a form.  A contract leaves its signatures.
_BLANKS: Final = 5

#: The code line of a passport or an identity card, which a scan reads more reliably than
#: the words around it.
_MACHINE_LINE: Final = re.compile(r"^[PIAC][A-Z<][A-Z]{3}[A-Z0-9<]{20,}$", re.MULTILINE)
#: The numbered fields of a European driving licence: 4a is when it was issued, 4b expires.
_LICENCE_FIELDS: Final = re.compile(r"(?<!\w)4a\b.{0,200}(?<!\w)4b\b", re.IGNORECASE | re.DOTALL)
#: The digits under a boleto: 47 for a bank, 48 beginning with 8 for a utility or a tax.
_BOLETO_LINE: Final = re.compile(
    r"\b\d{5}[. ]?\d{5} ?\d{5}[. ]?\d{6} ?\d{5}[. ]?\d{6} ?\d ?\d{14}\b"
    r"|\b8\d{10}[- ]?\d(?: ?\d{11}[- ]?\d){3}\b"
)
#: The number the Brazilian central bank gives a Pix that was made.
_PIX_NUMBER: Final = re.compile(r"\bE\d{8}20\d{10}[A-Za-z0-9]{11}\b")
#: "TILL 4 TRANS 0123", which a shop prints on every receipt.
_TILL_LINE: Final = re.compile(
    r"\b(?:till|reg(?:ister)?|pos|pdv|caixa|cx|terminal|term|str?)\W{0,3}\d{1,5}\b.{0,25}"
    r"\b(?:trans?|trn|txn|seq|coo|op|oper|cashier|operador|opr)\b",
    re.IGNORECASE,
)
#: "************3307": how a slip prints the card that paid.
_HIDDEN_CARD: Final = re.compile(r"(?<!\S)[*xX]{8,}[ -]?\d{4}\b")
#: Paid, said by a stamp, by a line of its own or by a balance of zero.
_STAMPED: Final = re.compile(
    r"^[^\w\n]*(?:invoice|fatura|nota)\b.{0,30}\b(?:paid|paga|quitada)[^\w\n]*$"
    r"|^[^\w\n]*(?:(?:payment |bill |invoice )?status|situação)(?: d[aeo] \w+)?\W{1,12}"
    r"(?:paid|pag[oa]|quitad[oa]|liquidad[oa])[^\w\n]*$"
    r"|^[^\w\n]*(?:(?:fully |already )?paid(?: in full)?|pag[oa]|quitad[oa]|liquidad[oa])[^\w\n]*$"
    r"|^[^\w\n]*(?:outstanding |remaining |closing |total )?"
    r"balance(?: due| outstanding| remaining)?"
    r"[^\w\n]*(?:[A-Z]{3}|[$£€])?\W{0,2}0[.]00[^\w\n]*$",
    re.IGNORECASE | re.MULTILINE,
)
#: A day, the way people write it next to "paid": "12/03/2024", "2024-03-12", "12 de março" or
#: "March 12".  An amount is not one: "Paid 0.00".
_MONTH: Final = r"(?:jan|fe[bv]|ma[riy]|a[bp]r|ju[nl]|aug|ago|se[pt]|oct|out|nov|de[cz])[a-zç]{0,6}"
_PAID_DAY: Final = (
    r"(?:\d{1,2}(?P<mark>[/.-])\d{1,2}(?P=mark)\d\d|\d{4}[/.-]\d\d[/.-]\d\d"
    rf"|\d{{1,2}}(?:st|nd|rd|th|º)?[ /.-]?(?:of |de )?{_MONTH}\b"
    rf"|{_MONTH}[. ]{{1,2}}\d{{1,2}}(?:st|nd|rd|th)?(?![\d%]|\.\d))"
)
#: Before "paid", these say that it is still to happen, or tell of the bill before.
_NOT_PAID: Final = (
    "not|not yet|not been|if|when|until|unless|once|be|you|already"
    "|não|nao|não foi|nao foi|se|for|ser|será|sera|caso|quando"
)
#: Paid, said in the middle of a line, which may be about the bill before: "you paid on 2 Dec".
#: "Paid $49.00 on March 12" and "Pago via Pix em 09/05/2024" say it as well.
_PAID_ON: Final = re.compile(
    r"\b(?=[pqld])"
    + "".join(rf"(?<!\b{words} )" for words in _NOT_PAID.split("|"))
    + r"(?:paid in full|paid (?:on )?\d{1,2}[ -][a-z]{3}"
    r"|(?:pag[oa]|quitad[oa]|liquidad[oa]|d[ée]bito(?: autom[áa]tico)? efetuado) em \d"
    r"|(?:paid|pag[oa]|quitad[oa]|liquidad[oa])\b"
    r"(?:[^\w\n]{0,3}(?:(?:us|r)(?=\$)|(?:usd|gbp|eur|brl) )?"
    r"[^\w\n]{0,2}(?!0+[.,]0)\d[\d.,]{0,12})?"
    r"(?: (?:by|via|with|using|in|com|por|pel[oa]|n[oa])"
    r"(?: (?!(?:will|shall|is|are|due|será|vence)\b)[^\s]{1,20}){1,4}?(?= (?:on|em|dia|no dia) ))?"
    rf"[^\w\n]{{0,20}}(?:(?:on|em|dia|no dia)\b[^\w\n]{{1,3}}(?:the )?)?{_PAID_DAY})",
    re.IGNORECASE,
)
#: When a bill was paid and how much, in folded words: "data do pagamento 18 11 2026".  The
#: names of other columns may stand between a name and its value.
_DATE_WORDS: Final = (
    r"(?:\d{1,2} (?:de )?(?:\d{1,2}|[a-z]{3,9}) (?:de )?\d{2,4}|\d{4} \d\d \d\d"
    r"|[a-z]{3,9} \d{1,2} \d{4})\b"
)
_COLUMNS: Final = r"(?:(?:valor|total|pago|banco|agencia|hora|amount|paid|method) ){0,6}"
_PAID_WHEN: Final = re.compile(
    r" (?:data (?:do|de|da) (?:pagamento|arrecadacao|quitacao|recebimento|debito|credito"
    r"|operacao)"
    r"|(?:pag[oa]|quitad[oa]|liquidad[oa]|compensad[oa]|recebid[oa]) em"
    r"|payment date|date paid|date of payment"
    r"|(?:payment )?(?:received|paid|posted|made|sent|cleared|cashed)(?: on)?"
    r"|date (?:received|sent)|payment of [\d ]+ on)"
    rf" {_COLUMNS}{_DATE_WORDS}"
)
_PAID_HOW_MUCH: Final = re.compile(
    r" (?:valor (?:pago|arrecadado|recebido|recolhido|cobrado|do pagamento)"
    r"|total (?:pago|arrecadado|recebido|recolhido)(?: no periodo)?"
    r"|amount paid|amount received|payment amount|total paid|total received|total debit"
    r"|payment of|sum of)"
    r" (?:(?:r|rs|usd|gbp|eur|brl) )?\d+ \d"
)
#: Words only the office that collected a tax writes, once it has.
_COLLECTED: Final = re.compile(
    rf" (?:data d[ae] arrecadacao {_COLUMNS}{_DATE_WORDS}"
    r"|(?:valor|total) (?:arrecadado|recolhido) (?:no periodo )?(?:r )?\d+ \d)"
)
#: The same two facts as the heads of columns, with the values in a row further down.
_WHEN_COLUMN: Final = re.compile(
    r" (?:data (?:do|de|da) (?:pagamento|arrecadacao|quitacao|recebimento)|payment date"
    r"|date paid|date of payment|date received) "
)
_HOW_MUCH_COLUMN: Final = re.compile(
    r" (?:(?:valor|total) (?:pago|arrecadado|recebido|recolhido)|amount paid|amount received"
    r"|total paid|total received) "
)
#: Those of them that a bill in Portuguese has no reason to print, unless of an earlier one.
_PAID_COLUMN: Final = re.compile(
    r" (?:data (?:do|de|da) (?:pagamento|arrecadacao|quitacao|recebimento)"
    r"|(?:valor|total) (?:pago|arrecadado|recebido|recolhido)) "
)
#: "Data do pagamento ___/___/___", which the bank fills in when it takes the money.
_NOT_FILLED: Final = re.compile(
    r"(?:pagamento|pago|arrecada\w+|recebi\w+|paid|payment|received|date)\b[^\w\n]{0,9}"
    r"(?:_{3,}|/ */)",
    re.IGNORECASE,
)
#: What somebody who was paid signs.
_CLEARED: Final = re.compile(r" (?:plena|geral|irrevogavel|damos|dou|dando) quitacao | taxes paid ")
#: "Last payment received 28 October": the bill before this one.
_BEFORE: Final = re.compile(
    r"\b(?:last|previous|prior|history|ultim[oa]s?|anterior(?:es)?|historico)\b",
    re.IGNORECASE,
)
#: How many characters before a payment such a word is looked for in.
_BEFORE_CHARS: Final = 45
#: An amount owed that is zero: nothing to pay, whatever else the page says.
_NOTHING_OWED: Final = re.compile(
    r"\b(?:amount|balance|total)(?: now)? due\W{0,6}(?:[A-Z]{3}|R\$|[$£€])?\W{0,3}0[.,]00\b"
    r"|\bdo not need to pay anything\b|\bnothing to pay\b|\bnada a pagar\b",
    re.IGNORECASE,
)
_DAY: Final = (
    r"(?:\d{2}[A-Z]{3}\d{2}\b|\d{4}-\d\d-\d\d|\d{1,2}[/.-](?:\d{1,2}|[A-Za-z]{3})\b"
    r"|\d{1,2} [A-Za-z]{3,9}\b|[A-Z][a-z]{2} \d{1,2}\b)"
)
_DATED: Final = re.compile(rf"^\W*{_DAY}")
#: A bank writes a debit as "35,00D".
_DATED_AMOUNT: Final = re.compile(rf"^[^\w\n]*{_DAY}.*\d[.,]\d\d[CD]?\b", re.MULTILINE)
#: What somebody said, or a list of names between quotation marks.
_QUOTED: Final = re.compile(r"\s*[\"'\u201c\u201d\u2018\u00ab]|(?:[^\"\n]*\"){4}")
#: "Name ________", "Name ............" or "[Name of tenant]": a form, a certificate or a
#: worksheet that nobody has filled in.
_BLANK: Final = re.compile(
    r"(?<=[\w):$€£.º])[ \t]{0,4}_{5,}|(?<=[\w):$€£º])[ \t]{0,4}\.{12,}(?![.\s]*[:\d])"
    r"|\[[A-Za-zÀ-ÿ][^\W\d_]+(?: [^\W\d_]+){1,6}\]"
)
#: "Art. 579. O comodato é ...": a law, which has the words of the contracts it is about.
_ARTICLE: Final = re.compile(r"^[^\w\n]*Art(?:igo|\.)? ?\d{1,4}\b", re.MULTILINE)
#: A line that asks something: "What is insured?"
_QUESTION: Final = re.compile(r"\w\?[ \t]*$", re.MULTILINE)
#: "Understanding your electricity account", when that is how the page begins.
_TEACHES: Final = re.compile(
    r"\W*(?:how|why|understand\w*|tips|(?:a |your )?guide to|como|por ?que|entenda|entendendo"
    r"|saiba|conheça|dicas)\b",
    re.IGNORECASE,
)
#: A line that begins by telling the reader what to do, with or without a number before it.
_STEP: Final = re.compile(
    r"^[^\w\n]*(?:(?:step|passo)\s*)?(?:(?:\d{1,2}|[A-H](?=[.)]))\s*[.):–-]*\s*)?(?:(?:to|para)\s+)?"  # noqa: RUF001
    # Two letters come first, which saves trying every order on a page of numbers.
    rf"(?=[^\W\d_]{{2}})(?:{'|'.join(ORDERS)})\s+\w+",
    re.IGNORECASE | re.MULTILINE,
)
#: Money to the cent, and not a rate.
_AMOUNT: Final = re.compile(r"(?<![\d.,])\d{1,3}(?:[., ]?\d{3})*[.,] ?\d\d(?!\d|[.,]\d|\s?%)")
#: In whole units: "$1,500", or "1,12,408" the way India writes it.
_ROUND_AMOUNT: Final = re.compile(
    r"(?:R\$|[$£€]) ?\d{1,3}(?:[.,]\d{3})+\b|(?<![\d,])\d{1,2}(?:,\d\d){1,3},\d{3}\b"
)
#: An order anywhere on the page: "press", "do not open", "desligue".
_ORDER: Final = re.compile(rf"\b(?:{'|'.join(ORDERS)})\b", re.IGNORECASE)
#: What a page tells of a person, folded, and hardly ever of a car, a shop or a boiler.
_OF_A_PERSON: Final = re.compile(
    r"\b(?:birth|born|dob|nationality|citizen(?:ship)?|surname"
    r"|given names?|maiden|mother|father|spouses?|bride|groom|marriage|deceased|voter"
    r"|social security|driv(?:ing|er(?:'?s)?) licen[cs]e|carta de conducao|habilitacao"
    r"|nasc(?:iment\w*|id[oa])?|naturalidade|nacionalidade|filiacao|mae|estado civil"
    r"|conjuges?|nubentes?|casamento|falecid[oa]|obito|eleitora?|cpf)\b"
)
#: What it tells of an animal, which has a date of birth and a name as well.
_OF_AN_ANIMAL: Final = re.compile(
    r"\b(?:breed|breeder|microchip\w*|pedigree|kennel|pelagem|canil|especie)\b"
)
#: What a book or a paper says of itself, folded.  News and family stories do without.
_PUBLISHED: Final = re.compile(
    r"\b(?:isbn|issn|doi|abstract|chapter|preface|foreword|contents|edition|edited|editors?"
    r"|publish(?:ed|ers?)|volume|vol|figure|fig|references|bibliography|introduction"
    r"|conclusions?|authors?|translated|illustrat\w+|poems?|novel|lecture|theorem|et al"
    r"|keywords|w(?:orking|hite) ?paper|thesis|dissertation|report|magazine|journal"
    r"|quarterly|university"
    r"|resumo|capitulo|prefacio|sumario|edicao|editora|organizador\w*|figura|tabela"
    r"|referencias|bibliografia|introducao|conclus(?:ao|oes)|autor(?:a|es)?|traducao"
    r"|ilustrac\w+|poemas?|romance|contos?|cronicas?|palavras-chave|tese|dissertacao"
    r"|monografia|relatorio|cartilha|revista|universidade)\b"
)
#: "Dear Anna," on a line of its own, folded: a letter, whatever it tells.
_GREETS: Final = re.compile(
    r"^[^\w\n]*(?:(?:my|minha|meu) )?(?:dear(?:est)?|querid\w+|car[oa]|prezad\w+|hi|hello|ola|oi)\b"
    r"[^.\n]{0,40}$",
    re.MULTILINE,
)
#: The average share a page needs to be filed by its weights: a page of prose that says it was
#: published, one that does not, and any other page.
_SHARE_PUBLISHED: Final = 0.55
_SHARE_UNPUBLISHED: Final = 0.8
_SHARE: Final = 0.65
#: "How to read your credit card bill": a heading that is about a document, and not its name.
_ABOUT: Final = re.compile(
    r"\W*(?:\d+\W+)?(?:how|why|what|when|understand\w*|tips|como|por ?que|o que|quando|entenda"
    r"|entendendo|saiba|conheça|dicas|things|ways|coisas|passos)\b",
    re.IGNORECASE,
)
#: "Termination of the tenancy agreement", "Modelo de contrato de locação".
_NOT_ITSELF: Final = re.compile(
    r"\W*(?:termination|cancellation|cancelling|end(?:ing)? of|breach|sample|specimen|template"
    r"|draft|(?:modelo|exemplo|minuta|rescisão|cancelamento|encerramento|término|fim) d[aeo]s?)\b",
    re.IGNORECASE,
)
#: "P A I D", the way a heading is sometimes spaced out.
_SPACED_OUT: Final = re.compile(r"(?<![A-Za-z])(?:[A-Z] ){2,}[A-Z](?![A-Za-z])")
#: "DRlVER LICENCE" and "C0NTRATO": the two letters a scan of capitals gets wrong most often.
_SMALL_L_FOR_I: Final = re.compile(r"(?<=[A-Z])l(?=[A-Z])|\bl(?=[A-Z]{3})")
_ZERO_FOR_O: Final = re.compile(r"(?<=[A-Z])0(?=[A-Z])|\b0(?=[A-Z]{3})")
_COLUMN_GAP: Final = re.compile(r"\s{2,}|\t")
#: "Invoice 2041" or "Invoice no. 2041": a one-word title with its number.
_NUMBERED: Final = re.compile(r"\W*\w+\W*(?:(?:(?:no|nº|n|#)\W*)?[\w/.-]*\d[\w/.-]*\W*)?", re.I)
_TOKEN: Final = re.compile(r"[^\W_]+")
#: The small words a title may be followed by, as in "Receipt for your payment".
_LINKS: Final = frozenset(
    _TOKEN.findall(
        "de do da dos das e para por em no na n com of for from to by and with in on your"
    )
)

#: A heading made of a kind of document and what it is about: "Contrato de ..." with anything
#: after it, "... Agreement" with anything before.  None of these words is ever in one: a line
#: that has them is a sentence, or tells of the document without being it.
_TALK: Final = frozenset(
    _TOKEN.findall(
        "o os um uma sao foi ser tem nao que se ou seu sua pode deve este esta esse essa ao sobre"
        " modelo minuta exemplo cancelamento rescisao encerramento termino aviso carta pedido"
        " the is are was be has have this that these those not or if it i we you our may must will"
        " can should about before after without sample template draft example termination ending"
        " cancellation breach notice letter request end cancel"
    )
)
#: The least and the most words of such a heading.
_MADE_WORDS: Final = range(2, 13)
#: What the number of a document is written after.
_NUMBER_WORDS: Final = frozenset({"no", "n", "nr", "ref", "number", "numero"})


@dataclass(frozen=True, slots=True)
class Verdict:
    """The category a text belongs to, and the phrases that say so."""

    #: A key of `SLUGS`.
    category: str
    #: ordo's own phrases, heaviest first, and never text copied out of the document.
    phrases: tuple[str, ...]
    #: Whether no phrase settled it, and the whole page was weighed.
    weighed: bool = False

    @property
    def detail(self) -> str:
        """What `ordo explain` prints."""
        if self.weighed and not self.phrases:
            return "weighed the whole page, and no single word stood out"
        shown = ", ".join(f'"{phrase}"' for phrase in self.phrases[:_SHOWN])
        more = len(self.phrases) - _SHOWN
        if self.weighed:
            return f"weighed the whole page, and these words counted most: {shown}"
        return f"found the words {shown}" + (f" and {more} more" if more > 0 else "")


def read_words(text: str) -> Verdict | None:
    """The category `text` belongs to, or `None` when its words do not settle it.

    The phrases ordo knows are asked first, and what they say stands.  What they leave is
    weighed as a whole, and that answer needs more: see `ordo.classify.learned`.
    """
    if len(unicodedata.normalize("NFKD", text)) > _UNFOLDS * len(text):
        return None
    repaired = _SPACED_OUT.sub(lambda match: match[0].replace(" ", ""), text)
    repaired = _ZERO_FOR_O.sub("O", _SMALL_L_FOR_I.sub("I", repaired))
    page = _Page.of(repaired)
    if page.belongs_nowhere():
        return None
    verdict = _by_phrases(repaired, page)
    if verdict is not None and verdict.category not in _DOUBTED:
        return verdict
    likeness = read_likeness(text)
    if verdict is None:
        return _by_weight(likeness, text, repaired, page)
    # A letter from the electricity company has every word of its bill, so for bills the
    # models are enough.
    taken_back = likeness.is_nothing and verdict.category == "bills"
    doubted = likeness.category == NOTHING and _denies(verdict.category, repaired, page)
    return None if taken_back or doubted else verdict


def _by_weight(likeness: Opinion, text: str, repaired: str, page: _Page) -> Verdict | None:
    """What the page resembles as a whole, if that is clear and the page does not deny it."""
    least = _SHARE
    if likeness.category == "reading":
        # News, homework and family stories are prose too.
        published = _PUBLISHED.search(fold(text))
        least = _SHARE_PUBLISHED if published else _SHARE_UNPUBLISHED
    enough = len(text.split()) >= _FEWEST_WEIGHED and likeness.is_sure(least)
    if not enough or _denies(likeness.category, repaired, page):
        return None
    return Verdict(likeness.category, likeness.words(), weighed=True)


def _denies(category: str, text: str, page: _Page) -> bool:
    """Whether the page says outright that it is not of a category it resembles."""
    if _unfit(category, text, page):
        return True
    if category == "statements":
        return not (_AMOUNT.search(text) or _ROUND_AMOUNT.search(text))
    if category == "identity":
        # A car, a shop and a boiler have certificates with a holder and a number too.
        folded = fold(text)
        of_a_person = _OF_A_PERSON.search(folded) or _LICENCE_FIELDS.search(text)
        return not of_a_person or bool(_OF_AN_ANIMAL.search(folded))
    if category == "manuals":
        # A data sheet has the model and the voltage, and tells nobody what to do.
        return not _ORDER.search(text)
    if category != "bills":
        return category == "reading" and bool(_GREETS.search(fold(text)))
    # With no amount on it, or with a word that it was paid, it does not stay a bill.
    found: dict[str, dict[str, int]] = {one: {} for one in CATEGORIES}
    found["receipts"], found["bills"] = {"resembles": _USUAL}, {"resembles": _USUAL}
    _shapes(text, found)
    _settle(text, page, found)
    return not found["bills"] or _opens_as_a_proof(text, CATEGORIES["bills"])


def _by_phrases(text: str, page: _Page) -> Verdict | None:
    """What the phrases found on the page settle, if they do."""
    found = {category: page.evidence(words) for category, words in CATEGORIES.items()}
    _shapes(text, found)
    _settle(text, page, found)

    best = max(found, key=lambda category: sum(found[category].values()))
    evidence = found.pop(best)
    total = sum(evidence.values())
    signs = [weight for weight in evidence.values() if weight > _USUAL]
    # What was paid stays in triage, and never goes to the runner-up.
    if best == "receipts" or total < _ENOUGH:
        return None
    shared = frozenset(map(_phrase, evidence))
    rival = max(_against(other, shared) for other in found.values())
    # The phrases that belong nowhere are never halved: they are there to stop a filing.
    nowhere = sum(_unshared(page.evidence(NEITHER), shared)) + _unfit(best, text, page)
    settled = total >= _MARGIN * max(rival, nowhere)
    if not settled or len(signs) < _needed(best, evidence, page, rival, nowhere):
        return None
    if best in _REPEATED_BY_A_PROOF and _opens_as_a_proof(text, CATEGORIES[best]):
        return None
    return Verdict(best, tuple(sorted(evidence, key=lambda one: -evidence[one])))


def declared_slugs(config: Config) -> Mapping[str, str]:
    """Each category the configuration has, with the slug it goes by there."""
    declared = {category.slug for category in config.categories}
    return {
        category: slug
        for category, portuguese in SLUGS.items()
        for slug in (portuguese, category)
        if slug in declared
    }


def _needed(best: str, evidence: Mapping[str, int], page: _Page, rival: float, nowhere: int) -> int:
    """How many signs `best` needs, given how well the rest of the page agrees."""
    total = sum(evidence.values())
    titled = _TITLE in evidence.values()
    named = titled or page.is_headed(CATEGORIES[best])
    if best == "statements" and not named and "dated amounts" not in evidence:
        # The minutes of a club and a leaflet about savings speak of balances too.
        return _SIGNS if total >= _PLENTY else _SIGNS + 1
    if best == "manuals" and not page.is_headed(CATEGORIES[best]):
        # A recipe, a workout and what to do in a fire are steps with warnings as well.
        return _SIGNS
    plenty = total >= _PLENTY and best != "contracts"
    needed = _SIGNS_WITH_NAME if named or plenty else _SIGNS
    clear = total >= max(_PLENTY, _CLEAR_OF_RIVALS * rival, _CLEAR_OF_NOWHERE * nowhere)
    # The proof that a bill was paid has its title and its fields, and a scan can lose the rest.
    headed = any(" " in title for title in _titles_of(CATEGORIES[best]).intersection(page.titles))
    return needed - 1 if headed and clear and best != "bills" else needed


def _unfit(best: str, text: str, page: _Page) -> int:
    """What the shape of the page says against filing it: a blank form, a law, a leaflet."""
    against = _ENOUGH * (sum(1 for _ in _BLANK.finditer(text)) // _BLANKS)
    filed = _filed_titles()
    if not any(" " in title and title in filed for title in page.titles) and _at_least(
        _ARTICLES, _ARTICLE.finditer(text)
    ):
        against += 2 * _ENOUGH
    if best != "manuals":
        # An article on how to read a bill repeats every word of one.
        if _TEACHES.match(text):
            against += 4 * _ENOUGH
        elif _at_least(_QUESTIONS, _QUESTION.finditer(text)):
            against += 2 * _ENOUGH
    return against


def _against(evidence: Mapping[str, int], shared: frozenset[str]) -> float:
    """What a second category weighs against the first.

    Ordinary words the first one has as well say nothing about which of the two it is.
    """
    weights = _unshared(evidence, shared)
    halved = max(evidence.values(), default=0) == _USUAL
    return sum(weights) / 2 if halved else sum(weights)


def _unshared(evidence: Mapping[str, int], shared: frozenset[str]) -> list[int]:
    return [
        weight
        for phrase, weight in evidence.items()
        if weight > _USUAL or _phrase(phrase) not in shared
    ]


def _shapes(text: str, found: dict[str, dict[str, int]]) -> None:
    """Add to `found` what the shape of the page says, whatever its words.

    A shape that other documents share only backs a category that has words of its own.
    """
    if not _AMOUNT.search(text):
        found["receipts"], found["bills"] = {}, {}
        # A pension or a fund may be told in whole pounds.
        if not _ROUND_AMOUNT.search(text):
            found["statements"] = {}
    if _MACHINE_LINE.search(text):
        found["identity"]["machine-readable line"] = _TITLE
    if _LICENCE_FIELDS.search(text):
        found["identity"]["licence fields"] = _TITLE
    if found["bills"] and _BOLETO_LINE.search(text):
        found["bills"]["payment line"] = _TITLE
    # A recipe and a list of errands give orders as well.
    manual = found["manuals"].values()
    backed = max(manual, default=0) > _USUAL or sum(manual) >= _STEPS_BACKED_BY
    if backed and _at_least(_STEPS, _STEP.finditer(text)):
        found["manuals"]["numbered steps"] = _TITLE
    if found["statements"] and _at_least(_ROWS, _DATED_AMOUNT.finditer(text)):
        found["statements"]["dated amounts"] = _STRONG
    if _PIX_NUMBER.search(text):
        found["receipts"]["Pix number"] = _STRONG
    if found["receipts"] and _HIDDEN_CARD.search(text):
        found["receipts"]["hidden card number"] = _STRONG
    if _TILL_LINE.search(text):
        found["receipts"]["till line"] = _STRONG
    paid = _STAMPED.search(text) or _tells(_PAID_ON, text)
    if paid:
        found["receipts"]["marked as paid"] = _STRONG
    if paid or _NOTHING_OWED.search(text):
        found["bills"] = {}


def _tells(payment: re.Pattern[str], text: str) -> bool:
    """Whether `text` says `payment`, and not of an earlier bill."""
    return any(
        not _BEFORE.search(text, max(0, match.start() - _BEFORE_CHARS), match.start())
        for match in payment.finditer(text)
    )


def _settle(text: str, page: _Page, found: dict[str, dict[str, int]]) -> None:
    """Tell a bill from the proof that it was paid, which repeats its fields.

    The proof has a name of its own and says when or how much was paid.  A bill can print
    that name over the slip it leaves for the bank, and tell of the payment before.
    """
    when, how_much = _tells(_PAID_WHEN, page.words), _tells(_PAID_HOW_MUCH, page.words)
    named = page.is_a_proof()
    if named and any(map(page.says, SCHEDULED)):
        found["receipts"], found["bills"] = {}, {}
        return
    if named and (when or how_much):
        # The bank, the account, the landlord and the tenant are fields of the payment.
        for category in ("statements", "contracts"):
            if not page.is_headed(CATEGORIES[category]):
                found[category] = {}
    elif not (_tells(_COLLECTED, page.words) or (when and how_much)):
        if page.begins_as_a_proof() or _may_be_paid(text, page, named=named):
            found["bills"] = {}
        return
    if named or found["bills"]:
        found["receipts"]["fields of a paid bill"] = _STRONG
    found["bills"] = {}


def _may_be_paid(text: str, page: _Page, *, named: bool) -> bool:
    """Whether the page has the columns of a payment, or clears a debt.

    That is too little for a receipt, and too much for a bill.
    """
    if _CLEARED.search(page.words):
        return True
    columns = [_tells(_WHEN_COLUMN, page.words), _tells(_HOW_MUCH_COLUMN, page.words)]
    told = any(columns) if named else all(columns) or _tells(_PAID_COLUMN, page.words)
    return told and not _NOT_FILLED.search(text)


def _opens_as_a_proof(text: str, best: Words) -> bool:
    """Whether the page names the proof of a payment before `best`, however badly scanned.

    A bill has that name lower down, over the slip the bank keeps.
    """
    lines = [line for line in text[:_HEAD_CHARS].splitlines() if _TOKEN.search(line)]
    for line in lines[:_FIRST_LINES]:
        cells = map(_letters, _COLUMN_GAP.split(line))
        if any(_starts_with(cell, name) for cell in cells if cell for name in _proof_letters()):
            return True
        if not _titles_of(best).isdisjoint(_headings(line)):
            return False
    return False


def _starts_with(line: str, name: str, errors: int | None = None) -> bool:
    """Whether `line` begins with `name`, less a few letters misread, lost or added."""
    if errors is None:
        errors = (len(name) - 2) // _LETTERS_PER_ERROR
    same = next((i for i, (a, b) in enumerate(zip(line, name, strict=False)) if a != b), None)
    if same is None:
        return len(name) - len(line) <= errors
    if not errors:
        return False
    line, name = line[same:], name[same:]
    return (
        _starts_with(line[1:], name[1:], errors - 1)
        or _starts_with(line, name[1:], errors - 1)
        or _starts_with(line[1:], name, errors - 1)
    )


def _at_least(count: int, matches: Iterator[re.Match[str]]) -> bool:
    return any(number >= count for number, _ in enumerate(matches, start=1))


@dataclass(frozen=True, slots=True)
class _Page:
    """A text made comparable: its folded words, and the titles found near the top."""

    words: str
    vocabulary: frozenset[str]
    #: In the order they were found.
    titles: tuple[str, ...]

    @classmethod
    def of(cls, text: str) -> _Page:
        words = [_repair(_fold(word)) for word in _TOKEN.findall(text)]
        titles: dict[str, None] = {}
        for line in text[:_HEAD_CHARS].splitlines():
            # A line of a statement can say "Invoice 2041 paid" and is still a line of it.
            # What a message is quoted as saying is not the name of the page either.
            if not (_DATED.match(line) or _QUOTED.match(line)):
                titles.update(dict.fromkeys(_headings(line)))
        return cls(f" {' '.join(words)} ", frozenset(words), tuple(titles))

    def says(self, phrase: str) -> bool:
        folded = _phrase(phrase)
        # Most phrases are not on the page, and their first word tells soonest.
        return folded.partition(" ")[0] in self.vocabulary and f" {folded} " in self.words

    def belongs_nowhere(self) -> bool:
        """Whether the page says outright that it is a quote, a form or the like."""
        if any(map(self.says, NOT_YET)):
            return True
        nowhere = _titles_of(NEITHER)
        filed = _filed_titles()
        first = next((t for t in self.titles if t in nowhere or (" " in t and t in filed)), "")
        return first in nowhere and first not in filed

    def is_headed(self, words: Words) -> bool:
        """Whether a heading says the name of this category, in one word or in more."""
        return not _titles_of(words).isdisjoint(self.titles)

    def is_a_proof(self) -> bool:
        """Whether a heading names the proof of a payment."""
        return any(map(_names_a_proof, self.titles))

    def begins_as_a_proof(self) -> bool:
        """Whether that is the first heading, and not the name of a slip further down."""
        return any(map(_names_a_proof, self.titles[:1]))

    def evidence(self, words: Words) -> dict[str, int]:
        """The phrases of one category found here, with what each is worth."""
        if any(map(self.says, words.never)):
            return {}
        if words.needs and not any(map(self.says, words.needs)):
            return {}
        found: dict[str, int] = {}
        # One title, the longest.  A page that says "Contrato" twice is not twice a contract.
        titled = [title for title in words.titles if _phrase(title) in self.titles]
        if titled:
            title = max(titled, key=len)
            found[title] = _TITLE if " " in _phrase(title) else _USUAL
        made = [title for title in words.made if title in self.titles]
        if made and _TITLE not in found.values():
            found = {made[0]: _TITLE}
        counted: list[range] = []
        for weight, phrases in ((_STRONG, words.strong), (_USUAL, words.usual)):
            for phrase in sorted(filter(self.says, phrases), key=len, reverse=True):
                place = self._place(phrase, counted)
                if place and not _within(phrase, found):
                    found[phrase] = weight
                    counted.append(place)
        return found

    def _place(self, phrase: str, counted: Iterable[range]) -> range | None:
        """Where the page says `phrase` in words that no other phrase has counted.

        "Thank you for shopping" and "shopping with us" may be one sentence, and one sign.
        """
        folded = f" {_phrase(phrase)} "
        at = self.words.find(folded)
        while at >= 0:
            place = range(at + 1, at + len(folded) - 1)
            if not any(place.start < one.stop and one.start < place.stop for one in counted):
                return place
            at = self.words.find(folded, at + 1)
        return None


def _headings(line: str) -> Iterator[str]:
    """The known titles on one line, read whole and then column by column."""
    if sum(1 for _ in _AMOUNT.finditer(line)) > 1:
        return
    cells = [cell for cell in _COLUMN_GAP.split(line.strip()) if cell]
    if len(cells) >= _TABLE_CELLS:
        # A row of a table names other things.  A page may still print its name before them.
        yield from (title for title in _titles_in(cells[0]) if " " in title)
        return
    yield from _titles_in(line)
    for column, cell in enumerate(cells if len(cells) > 1 else ()):
        for title in _titles_in(cell):
            if " " in title or not column or _NUMBERED.fullmatch(cell):
                yield title


def _titles_in(line: str) -> Iterator[str]:
    """The known titles on one line, folded.

    A title inside a longer one is not reported: "Recibo do pagador" is a part of a boleto,
    and not a "Recibo".
    """
    written = _TOKEN.findall(line)
    if not 0 < len(written) <= _TITLE_WORDS:
        return
    folded = [_repair(_fold(word)) for word in written]
    known = _known_titles()
    covered = 0
    named = False
    for start, word in enumerate(written):
        if start and (_ABOUT.match(line) or _NOT_ITSELF.match(line)):
            return
        if word[0].islower():
            continue
        for end in range(len(written), max(start, covered), -1):
            title = " ".join(folded[start:end])
            # A single word is too common to be a title anywhere but at the start.
            if title in known and (end - start > 1 or start == 0):
                # "Payment received is shown below" is a sentence.
                if end < len(written) and written[end].islower() and folded[end] not in _LINKS:
                    break
                covered = end
                named = named or " " in title
                yield title
                break
    if not named and len(written) in _MADE_WORDS and _TALK.isdisjoint(folded):
        yield from _made_from(written, folded)


def _made_from(written: list[str], folded: list[str]) -> Iterator[str]:
    """The kinds of heading in `Words.made` that this one is."""
    # "Equipment Hire Agreement No. 4417"
    last = len(folded)
    while last and (folded[last - 1] in _NUMBER_WORDS or not folded[last - 1].isalpha()):
        last -= 1
    if last < _MADE_WORDS.start:
        return
    begins, ends = _made_titles()
    # "Any other hire agreement" is a piece of a sentence, "Equipment Hire Agreement" is not.
    if all(word[0].isupper() for word in written[:last] if _fold(word) not in _LINKS):
        yield from _kind_of(ends, (" ".join(folded[at:last]) for at in range(1, last)))
    if written[0][0].isupper():
        yield from _kind_of(begins, (" ".join(folded[:at]) for at in range(last - 1, 0, -1)))


def _kind_of(kinds: Mapping[str, str], phrases: Iterable[str]) -> Iterator[str]:
    """The first of `phrases` that is a kind of title, as it is written in `Words.made`."""
    yield from islice((kinds[phrase] for phrase in phrases if phrase in kinds), 1)


@cache
def _folded(phrases: tuple[str, ...]) -> frozenset[str]:
    return frozenset(map(_phrase, phrases))


def _titles_of(words: Words) -> frozenset[str]:
    return _folded(words.titles).union(words.made)


@cache
def _made_titles() -> tuple[dict[str, str], dict[str, str]]:
    """The kinds of heading of `Words.made`, by how they begin and by how they end."""
    made = [title for words in (*CATEGORIES.values(), NEITHER) for title in words.made]
    begins = {_phrase(title): title for title in made if title.endswith("…")}
    return begins, {_phrase(title): title for title in made if title.startswith("…")}


@cache
def _known_titles() -> frozenset[str]:
    return _filed_titles() | _titles_of(NEITHER)


def _names_a_proof(title: str) -> bool:
    """Whether `title` is one of `PROOFS`, or begins with one: "Payment receipt for rent"."""
    return any(f"{title} ".startswith(f"{proof} ") for proof in _folded(PROOFS))


@cache
def _filed_titles() -> frozenset[str]:
    return frozenset().union(*map(_titles_of, CATEGORIES.values()))


def _letters(line: str) -> str:
    """The letters of `line` with nothing between them, and a zero read as the letter."""
    return "".join(char for char in _fold(line.replace("0", "o")) if char.isalpha())


@cache
def _proof_letters() -> tuple[str, ...]:
    return tuple(map(_letters, PROOFS))


def _within(phrase: str, others: Iterable[str]) -> bool:
    """Whether `phrase` is part of one already counted, and so says nothing new."""
    return any(f" {_phrase(phrase)} " in f" {_phrase(other)} " for other in others)


def _repair(word: str) -> str:
    """`word`, or the one long word of the vocabulary that is a single letter away from it.

    A scan reads "vencimenlo" and "beneficiárjo".  Only long words, and never by the last
    letter alone, which is where "locador" becomes "locadora".
    """
    known = _long_words()
    if not _REPAIR_LETTERS <= len(word) <= _longest() or word in known.get(word, ()):
        return word
    close = {
        candidate
        for key in _shortened(word)
        for candidate in known.get(key, ())
        if _one_letter_apart(word, candidate)
    }
    return close.pop() if len(close) == 1 else word


@cache
def _long_words() -> Mapping[str, frozenset[str]]:
    """The long words of the vocabulary, under themselves and themselves less one letter."""
    index: defaultdict[str, set[str]] = defaultdict(set)
    for words in (*CATEGORIES.values(), NEITHER):
        for phrase in (*words.titles, *words.strong, *words.usual, *words.needs, *words.never):
            for word in _phrase(phrase).split():
                if len(word) >= _REPAIR_LETTERS - 1:
                    for key in _shortened(word):
                        index[key].add(word)
    return {key: frozenset(words) for key, words in index.items()}


@cache
def _longest() -> int:
    """The length of the longest word that can be one letter away from the vocabulary."""
    return max(map(len, _long_words())) + 1


def _shortened(word: str) -> Iterator[str]:
    yield word
    for at in range(len(word)):
        yield word[:at] + word[at + 1 :]


def _one_letter_apart(misread: str, word: str) -> bool:
    """Whether one letter was changed, lost or added, and not only at the end."""
    if misread[:-1] in (word, word[:-1]) or word[:-1] == misread:
        return False
    short, long = sorted((misread, word), key=len)
    if len(long) - len(short) > 1:
        return False
    at = next((i for i, (a, b) in enumerate(zip(short, long, strict=False)) if a != b), len(short))
    return short[at + (len(short) == len(long)) :] == long[at + 1 :]


def _fold(word: str) -> str:
    """`word` without case or accents."""
    split = unicodedata.normalize("NFKD", word.casefold())
    return "".join(char for char in split if not unicodedata.combining(char))


@cache
def _phrase(phrase: str) -> str:
    """One of ordo's own phrases as folded words with one space between them."""
    return " ".join(map(_fold, _TOKEN.findall(phrase)))
