# The classification benchmark

ordo's classifier does one thing: it reads an excerpt of a document and picks a category
from a closed list, or sends the file to triage. This directory exists to say, with a
number, how well a given classifier does that, and in particular how well it does it
**without a language model**: keywords plus resemblance to documents already filed.

It is development tooling. It is not part of the `ordo` wheel (`pyproject.toml` ships
`src/ordo` only) and nothing in `src/` imports it.

There are three parts: the **corpus**, which is the documents and their labels, the
**scorer**, one command that scores any classifier against them, and
[**`learned/`**](#where-ordos-weights-come-from), which makes the weights ordo ships. The scores are about
synthetic documents. **They are not real-world accuracy**, and
[the last section](#what-this-benchmark-cannot-tell-you) says why.

## The criterion

A document of one of the seven categories ends in exactly one of three ways:

| Outcome | The classifier | Counted as |
| --- | --- | --- |
| **correct** | filed it in its own category | a success |
| **wrong** | filed it in another category | an error |
| **triage** | did not file it | neither: not a success, not a wrong folder |

These three add up to all such documents, and that is what each share is a share of.
**Filed** is correct plus wrong.

A **distractor** belongs in no category. It is counted apart, as a share of the
distractors: filing one is an error, and leaving it in triage never adds to "correct".

**Errors among all filed** puts both errors together: wrong documents plus filed
distractors, over everything that was filed. **It is the error rate to judge a classifier
by:** sending more to triage does not dilute it, and it counts the distractors that
"wrong" leaves out. Its value depends on how many distractors the corpus has, so quote
"distractors filed" beside it.

What keeps the figures honest:

- **The figures to quote are the held-out ones, from a set nobody has used.** Thirteen of
  the fifteen templates of every category, in each language, live in modules named
  `held_out_*`. Do not read them, and do not choose a keyword or a threshold by looking at
  their score. Tune on the others. The command scores them only when asked, with
  `--held-out`: ask once the classifier is finished.
- **A set wears out.** Whoever sees a score and then changes the classifier has learned
  something from that set. **All five sets here are used up**, and
  [the next section](#the-five-held-out-sets) says what each one was for. If you change
  what the classifier answers, no score on them proves the new version. It needs a new
  set, written by someone who has not seen the classifier, committed before it is scored,
  and scored once. Say which set a figure is from.
- **No classifier is scored on a template it learned from.** The held-out templates are
  scored by a classifier built from all the tuning ones; the tuning ones are scored in two
  halves, each by a classifier built from the other half.
- **It sees what ordo would show it**: the text normalized and cut at 4000 characters, the
  file name and the media type. No label, no template id.
- **One set is few templates.** The third, the fourth and the fifth have 60 each. 42 of
  them have a category, 21 per language, so one template that always goes to the wrong
  folder is 2.4% of the set. Raising `--renders` repeats the same templates; it does not
  add evidence. So this benchmark can show that a classifier is bad. It cannot show that
  one is wrong less than 2% of the time.
- **Read each language, not only the total.** A classifier that files everything in one
  language and almost nothing in the other still has a fair total.

## The five held-out sets

| Set | Modules | Templates | What it was for |
| --- | --- | --- | --- |
| first | `held_out_pt`, `held_out_en` | 60 | Read, and used to tune the phrases. |
| second | `held_out_2_*` | 20 | A check. The phrases were changed because of its first score. |
| third | `held_out_3_*` | 60 | Failed an early version for finding too little. Then a rehearsal, scored many times while the classifier changed. |
| fourth | `held_out_4_*` | 60 | Scored once as a proof, and **that version failed**: it filed one distractor. The classifier was changed after it, so it is a rehearsal now. |
| fifth | `held_out_5_*` | 60 | **The proof.** Scored once, on a finished version. Nothing in the classifier was changed because of it. |

The criterion, from [issue 4](https://github.com/Gabrielbprado/ordo/issues/4): no document
in a wrong folder, no distractor filed, and at least 60% correct in each language, at two
seeds. The third, fourth and fifth sets were committed before they were first scored, and
published only after the fifth had been.

ordo at commit `705d295`, each set alone, five documents per template. Per language and
seed, a set has 105 documents with a category and 45 distractors:

| Set | Seed | Correct, Portuguese | Correct, English | Wrong folder | Distractors filed |
| --- | --- | --- | --- | --- | --- |
| **fifth, the proof** | 0 | 70 (66.7%) | 67 (63.8%) | 0 | 0 of 90 |
| **fifth, the proof** | 100 | 71 (67.6%) | 67 (63.8%) | 0 | 0 of 90 |
| fourth, a rehearsal | 0 | 76 (72.4%) | 80 (76.2%) | 0 | 0 of 90 |
| fourth, a rehearsal | 100 | 73 (69.5%) | 79 (75.2%) | 0 | 0 of 90 |
| third, a rehearsal | 0 | 71 (67.6%) | 66 (62.9%) | 0 | 0 of 90 |
| third, a rehearsal | 100 | 70 (66.7%) | 64 (61.0%) | 0 | 0 of 90 |

**These are invented documents. None of these figures is real-world accuracy.** The proof
was one score on the fifth set, at commit `3b277b1`; the two rows above repeat it on later
code and give the same numbers. The rehearsals are optimistic: the classifier was changed
after somebody saw how it did on those sets. Everything that is not correct waits in
triage.

To repeat a row:

```sh
python -m bench.score --held-out held_out_5 --seed 0
python -m bench.score --held-out held_out_5 --seed 100
```

The scorer prints "the figures to quote" above any held-out set. It does not know which
ones are used up.

Where ordo started from, before it filed documents by their words (the first two held-out
sets, seed 0, five documents per template):

| | documents | correct | wrong | triage | distractors | distractors filed |
| --- | --- | --- | --- | --- | --- | --- |
| Portuguese | 140 | 0 (0.0%) | 0 (0.0%) | 140 (100.0%) | 60 | 0 (0.0%) |
| English | 140 | 0 (0.0%) | 0 (0.0%) | 140 (100.0%) | 60 | 0 (0.0%) |
| **total** | 280 | 0 (0.0%) | 0 (0.0%) | 280 (100.0%) | 120 | 0 (0.0%) |

Its rules look at the file's type, and no document type has a rule, so every document
waited in triage.

The default classifier, `ordo_today`, is the code `ordo run` goes through, with the
configuration `ordo init` writes and no model: the rules, then the words.
`src/ordo/classify/vocabulary.py` has the phrases and `src/ordo/classify/keywords.py`
weighs them. They were chosen by reading official forms and laws, the tuning templates and
the first held-out set. What the phrases do not settle goes to the weights that
`src/ordo/classify/learned.py` reads, and how sure those must be was set by looking at the
scores on the sets used before the fifth. So a score on any of those is optimistic and is
not one to quote. `receipts` always scores zero: the words leave every receipt in triage,
because an unpaid bill filed as a receipt is a forgotten bill. So the most ordo can score
is 85.7%.

## What is in the corpus

Synthetic documents, in Portuguese (Brazil) and English (mostly United States and United
Kingdom), each labelled with one of the seven categories of [TAXONOMY.md](TAXONOMY.md) or
with `triage`. A triage document is a *distractor*: a CV, a recipe, a boarding pass,
something that belongs in no category. Filing one anyway is the worst error the benchmark
counts, because it is the one a user does not see happen.

A document is not stored. It is produced by a **template**: a function that takes a random
number generator and writes one document, differently each time, with sections that come
and go, blocks that change places and wording that varies the way it does between two real
issuers. Each template declares what real-world document it imitates and whether it is
`hard`: atypical, noisy, short, or easy to confuse with another category, while still
having exactly one right answer under the taxonomy. There are 300: per language, fifteen
for each category and 45 distractors. All but 40 are held out: 260, in five sets.

```
bench/
  TAXONOMY.md             the labelling policy; the authority on every label
  score.py                the scorer
  corpus/
    api.py                Doc and Template: the whole contract
    pools.py              shared, category-neutral names, numbers, money, dates, layout, file names
    noise.py              OCR damage, and the cut ordo makes before it classifies
    templates/            one module per writer, found automatically
      pt.py, en.py        the tuning templates
      held_out_pt.py, held_out_en.py   the first held-out set, since read for tuning
      held_out_2_pt.py, held_out_2_en.py   the second, used as a check
      held_out_3_pt.py, held_out_3_en.py   the third, used as a rehearsal
      held_out_4_pt.py, held_out_4_en.py   the fourth, which one version failed
      held_out_5_pt.py, held_out_5_en.py   the fifth, the proof; used up too
      _example.py         two worked templates; not part of the corpus
    __main__.py           check, build, show
  learned/
    pages.py              writes the pages the weights are learned from
    kinds_*.txt           what each kind of document is called, asks for and says
    sentences_*.txt       what any page may say
    __main__.py           learns the weights, and compares them with the package or replaces them
```

## Where ordo's weights come from

`src/ordo/classify/learned.bin.gz` is made by one command, in under a minute:

```sh
uv run --with scikit-learn==1.10.0 python -m bench.learned           # are they the ones in the package?
uv run --with scikit-learn==1.10.0 python -m bench.learned --write   # replace them
```

scikit-learn is needed only to learn. ordo reads the weights with Python alone, and
scikit-learn is not a dependency of the project, not even for development.

They are learned from about 12,400 pages that a program makes up from the descriptions in
`kinds_*.txt`. No page is a real document, and no template of the corpus is among them.
The two are still by the same kind of author, so
[the limits below](#what-this-benchmark-cannot-tell-you) hold here too. With another
version of scikit-learn or on another processor the last digit of a weight may differ, and
the command then says that they are not the same.

## Running it

From the repository root, with the project's virtualenv:

```sh
python -m bench.score                              # score ordo as it is, on the tuning templates
python -m bench.score --held-out                   # and on the five held-out sets, all used up
python -m bench.score --held-out held_out_5        # the same, with one held-out set alone
python -m bench.score --classifier bench.score:ordo_today --seed 0 --renders 5   # or name another
python -m bench.corpus check                       # every template, every rule; exit 1 on any problem
python -m bench.corpus check --only pt             # one module of bench/corpus/templates
python -m bench.corpus show pt/bills/energy-bill --seed 3    # one document, to read
python -m bench.corpus build --seed 0 --renders 5 --out /tmp/corpus   # writes corpus.jsonl
pytest tests/unit/test_bench_corpus.py tests/unit/test_bench_score.py
```

`--classifier` names a function that receives labelled documents and returns the
classifier: a function from one document to a category of `bench.corpus.api.CATEGORIES` or
`"triage"`. One that does not learn from examples ignores its argument:

```python
from collections.abc import Sequence

from bench.score import Classifier, Labelled, Seen


def build(documents: Sequence[Labelled]) -> Classifier:
    def classify(seen: Seen) -> str:  # seen.text, seen.filename, seen.media_type
        return "contracts" if "locatário" in seen.text.lower() else "triage"

    return classify
```

`build` writes `corpus.jsonl`, one document per line, with the keys `id` (the template's),
`lang`, `category`, `hard`, `held_out`, `seed`, `filename`, `media_type` and `text`.
Template `T` at seed `N` is always the same document, so a line can be reproduced with `show T --seed N`.
From Python the same thing is two imports:

```python
from bench.corpus.templates import load_templates

for template in load_templates():
    doc = template.doc(seed)  # doc.text, doc.filename, doc.media_type
```

`doc.text` is what an extractor hands over *before* ordo cleans it. What a classifier
actually sees is that text normalized and cut at 4000 characters, and
`bench.corpus.noise.truncate_like_extraction(doc.text)` returns exactly that, by calling
the two functions ordo's own runner calls. The scorer uses that, not `doc.text`.

Renders of one template are siblings: the same skeleton with different contents. A
classifier that learns from examples must never be scored on a document whose sibling it
has seen. The scorer splits by template id, not by document.

## Writing a template

Start from [corpus/templates/_example.py](corpus/templates/_example.py). Add a module to
`bench/corpus/templates/` with a module-level `TEMPLATES` list; there is no registry to
edit. A module whose name starts with `_` is left out of the corpus. A template in a
`held_out_*` module also says `held_out=True`; `check` refuses one that is in the wrong
place.

```python
import random

from bench.corpus import noise, pools
from bench.corpus.api import Doc, Template


def _energy_bill(rng: random.Random) -> Doc:
    ...
    return Doc(text, pools.filename(rng, "pt", "conta de luz"))


TEMPLATES = [
    Template(
        id="pt/bills/energy-bill",  # lang/category/name, unique
        lang="pt",  # "pt" or "en"
        category="bills",  # one of the seven, or "triage"
        imitates="conta de energia de distribuidora, PDF digital",
        hard=False,
        render=_energy_bill,
    ),
]
```

**Write what the extractor hands over, not what the page looks like.**

| The file is | ordo reads it with | So the text is |
| --- | --- | --- |
| a digital PDF | `pdftotext -layout`, first two pages | columns padded with spaces, side-by-side blocks sharing lines: `pools.columns`, `pools.side_by_side` |
| a scanned PDF | tesseract | plain lines in reading order, no columns, with mistakes: `noise.ocr_noise` |
| `.docx`, `.odt` | the office reader | one paragraph per line; a table is one cell per line |
| `.xlsx`, `.ods` | the office reader | the distinct text cells, one per line; no numbers, no grid |
| `.pptx`, `.odp` | the office reader | slide text, one paragraph per line |
| `.txt`, `.md`, `.csv`, `.html` | read as text | the file itself (HTML with its tags removed) |

Only the first two pages of a PDF are read. A forty-page contract shows its title, its
parties and its first clauses, and never its signatures.

**Everything that varies comes from the generator.** No global `random`, no clock
(`pools.date` instead of `date.today()`), no iteration over a `set`, no `hash`. Month names
come from `pools.date_text`, not from `%B`, which follows the machine's locale.

**Names, numbers, money, dates and file names come from `pools`.** That is what keeps "who
is mentioned" from identifying the category. A bank, a utility or a publisher is composed
from `pools.brand`: `f"Banco {pools.brand(rng, 'br')} S.A."`. Money is whole cents, so a
total is the sum of its lines. Give `pools.filename` a hint, so that every category has
the same share of files that name themselves.

**No number may be somebody's.** `pools.cpf` and `pools.cnpj` have the right shape and a
wrong check digit, and phone numbers use area codes nobody has. Never write a real one, and
never a payment line copied from a real bill.

**Nothing may give away that the document was made up.** No "sample", "test", "example",
"lorem", "synthetic", "fictitious", nor "amostra", "teste", "exemplo", "sintético",
"fictício", in the text or in the file name. The checker refuses them as whole words.

**The label must follow from the page**, by the rules in TAXONOMY.md. A document those
rules cannot decide does not belong in the benchmark.

`check` fails on: an exception; the same seed giving two different documents, within one
process or across two; text under 80 or over 12000 characters once normalized; a marker
word; an unknown category or language; an id that is not `lang/category/name` or is used
twice; two seeds giving identical text; a file name that is a path, has no extension, or
has one ordo does not read by content; a module that reads the clock.

## What this benchmark cannot tell you

It is worth being exact about this, because a benchmark that overstates itself is worse
than none.

- **The documents are synthetic, and a language model wrote them.** Each template imitates
  the layout and wording of a real kind of document from the model's knowledge of such
  documents, not from a sample of real ones. Forty in the first two held-out sets also
  follow the structure of a public document, one each. The two pull requests that added
  them list the links, so do not open those either if you write a classifier. The later
  sets drew on public pages too, some of them seen only as a search result, and their
  links are not listed. That is still a weaker test than real documents.
  Real paperwork is stranger than anyone's idea of it: unexpected issuers, broken
  extractions, three languages on one page. A score here is closer to an upper bound than
  to a prediction of what happens in somebody's downloads folder.
- **The same kind of author wrote both sides.** A classifier tuned against this corpus is
  tuned against one writer's notion of a bill. Vocabulary the writer did not think of is
  vocabulary the benchmark does not test.
- **Templates make documents that resemble their siblings.** A method that works by
  resemblance looks better than it is unless it is scored on templates it has never seen.
  The scorer does that. Even so, two templates by one writer are more alike than two real
  issuers.
- **Ambiguity is excluded by rule.** The taxonomy leaves out any document it cannot
  decide, so the corpus says nothing about how often real documents are undecidable, and
  that is exactly where a classifier should answer triage.
- **The mix is not the real mix.** How many bills there are against how many contracts,
  and how many distractors against all of them, reflects how many templates were written.
  Per-category figures mean something; a single overall accuracy means much less.
- **Extraction is imitated, not run.** The text is what `pdftotext -layout`, tesseract or
  the office reader would plausibly produce, and `ocr_noise` is a model of OCR mistakes,
  not tesseract. No file is ever created, extracted or probed.
- **File names are a guess.** About half carry a hint of what the file is; that share is
  an assumption, not a measurement, and it is the same in every category by construction.
- **No company is real.** People, companies and identifiers are invented. A few pages name a
  real public body, or a product such as Windows or WhatsApp. A real classifier may lean on
  issuers it recognises; here there are next to none to recognise.
- **No identifier checks out.** CPF and CNPJ numbers fail their check digits on purpose, so
  that none can be a real person's, and the check digits of a boleto line are random. A
  classifier that verifies them finds nothing to verify here, and scores lower than it
  would on real paperwork.
- **Two languages, few countries.** Brazilian Portuguese, and English mostly from the
  United States and the United Kingdom. The fourth set also has documents from Australia,
  Canada, India, Ireland and New Zealand, a few of each. Nothing is claimed about any other.
- **Reproducible, within limits.** The same seed gives the same corpus for the same code.
  Across Python versions that is an observation, not a promise: the worked examples build
  byte for byte the same under 3.11, 3.12 and 3.14, but Python guarantees only
  `random.random()` from one version to the next, not `choice` or `shuffle`.
