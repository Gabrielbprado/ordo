"""`ordo stats`: what the cascade has actually been doing.

The question this answers is which layer is doing the work, and it is worth
asking for two opposite reasons.  If the model is deciding almost everything,
some rules are missing and every one written turns a second of inference into a
regular expression.  If the model is deciding almost nothing, it is not earning
the second it costs and could be switched off.

Everything here is read out of the journal and the cache, so it describes what
happened rather than what is configured.  Nothing is written.
"""

from __future__ import annotations

from rich.table import Table
from rich.text import Text

from ordo.cli.context import AppContext
from ordo.cli.render import console, source_label, styled
from ordo.journal.cache import ClassificationCache
from ordo.journal.embeddings import EmbeddingStore

__all__ = ["stats_command"]

#: The order layers are printed in: the cascade's own order, cheapest first, so
#: the shape of the table matches the shape of the pipeline.
_SOURCE_ORDER = ("rule", "cache", "neighbours", "llm_local", "llm_remote", "fallback")


def stats_command(context: AppContext) -> None:
    """Summarize the decisions recorded so far."""
    journal = context.journal
    by_source = journal.count_by_source()
    by_category = journal.count_by_category()
    total = sum(by_source.values())

    if total == 0:
        console.print(
            styled("Nothing has been decided yet. Run ", ("ordo scan", "bold"), " first.")
        )
        return

    console.print(_layers_table(by_source, total))
    console.print()
    console.print(_categories_table(by_category, total))

    entries, reuses = ClassificationCache(journal).totals()
    if entries or reuses:
        console.print()
        console.print(_cache_line(entries, reuses))

    model = context.config.classify.embedding_model
    stored, usable = EmbeddingStore(journal).totals(model=model)
    if stored:
        console.print(_neighbour_line(stored, usable))


def _layers_table(by_source: dict[str, int], total: int) -> Table:
    table = Table(title=f"{total} decision(s) by layer", header_style="bold")
    table.add_column("layer", no_wrap=True)
    table.add_column("decisions", justify="right", no_wrap=True)
    table.add_column("share", justify="right", no_wrap=True)

    # Sorted by the cascade's order, with anything unrecognised after it, so a
    # journal written by a future version still prints rather than dropping rows.
    known = [source for source in _SOURCE_ORDER if source in by_source]
    extra = sorted(source for source in by_source if source not in _SOURCE_ORDER)
    for source in (*known, *extra):
        count = by_source[source]
        table.add_row(source_label(source), str(count), f"{count / total:.0%}")
    return table


def _categories_table(by_category: dict[str, int], total: int) -> Table:
    table = Table(title="where files went", header_style="bold")
    table.add_column("category", no_wrap=True)
    table.add_column("files", justify="right", no_wrap=True)
    table.add_column("share", justify="right", no_wrap=True)
    for category, count in by_category.items():
        table.add_row(category, str(count), f"{count / total:.0%}")
    return table


def _neighbour_line(stored: int, usable: int) -> Text:
    """What the resemblance layer can actually answer from.

    The two numbers differ for an ordinary reason worth naming: a document
    becomes an example only once its move has been applied.  In shadow mode the
    first grows and the second stays at zero, and reporting only the first
    would suggest the layer had something to work with when it had nothing.
    """
    if usable == 0:
        return styled(
            (
                f"{stored} document(s) embedded, none filed yet — resemblance "
                "starts answering once moves are applied.",
                "dim",
            )
        )
    return styled((f"{usable} filed document(s) available to answer by resemblance.", "dim"))


def _cache_line(entries: int, reuses: int) -> str:
    """Say what the cache saved, in inferences rather than in percentages.

    A hit rate is a ratio nobody can act on; "twelve classifications you did
    not have to wait for" is the same fact in the unit the user experiences.
    """
    if reuses == 0:
        return (
            f"{entries} classification(s) remembered; none reused yet — "
            "the saving shows up the next time the same content turns up."
        )
    return (
        f"{entries} classification(s) remembered, reused {reuses} time(s): "
        f"{reuses} inference(s) not paid for."
    )
