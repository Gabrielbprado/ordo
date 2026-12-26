"""Default locations and the starting taxonomy `ordo init` proposes."""

from __future__ import annotations

import os
from pathlib import Path

__all__ = [
    "SUGGESTED_CATEGORIES",
    "SUGGESTED_RULES",
    "default_config_path",
    "default_state_dir",
    "xdg_config_home",
    "xdg_data_home",
]


def xdg_config_home() -> Path:
    raw = os.environ.get("XDG_CONFIG_HOME")
    if raw:
        return Path(raw)
    return Path.home() / ".config"


def xdg_data_home() -> Path:
    raw = os.environ.get("XDG_DATA_HOME")
    if raw:
        return Path(raw)
    return Path.home() / ".local" / "share"


def default_config_path() -> Path:
    return xdg_config_home() / "ordo" / "config.toml"


def default_state_dir() -> Path:
    """Where the journal and caches live.

    Under `$XDG_DATA_HOME` rather than `$XDG_CONFIG_HOME`: this is state the
    user never edits by hand, and `~/.config` is a forbidden destination
    anyway.
    """
    return xdg_data_home() / "ordo"


#: What `ordo init` offers as a starting point.  Deliberately small: a
#: taxonomy the user recognises beats a comprehensive one they ignore.
#: `directory` is relative to the documents root chosen by the wizard.
#:
#: The descriptions are the only thing the classifier is shown besides the
#: slug, so where two categories could take the same document they have to say
#: what separates them.  `nf` and `boletos` are the pair that needs it: a
#: recibo and a boleto are both a page with a value and a CNPJ on it, and
#: naming the examples on each side settles nothing.  What settles it is the
#: axis — already paid, or still owed — so both descriptions lead with that.
SUGGESTED_CATEGORIES: tuple[tuple[str, str, str, str], ...] = (
    (
        "nf",
        "Notas fiscais",
        "financeiro/notas-fiscais",
        "Comprovante de algo já pago ou já entregue, sem valor a vencer: "
        "nota fiscal, recibo, cupom",
    ),
    (
        "boletos",
        "Boletos e faturas",
        "financeiro/boletos",
        "Cobrança ainda a pagar, com vencimento e valor devido: boleto, fatura, carnê",
    ),
    ("extratos", "Extratos", "financeiro/extratos", "Extratos bancários e de cartão"),
    ("contratos", "Contratos", "juridico/contratos", "Contratos, termos e propostas assinadas"),
    ("documentos", "Documentos pessoais", "pessoal", "Documentos de identificação e certidões"),
    ("manuais", "Manuais", "referencia/manuais", "Manuais, guias e documentação de produtos"),
    (
        "leitura",
        "Leitura",
        "leitura",
        "Texto longo para ler: livro, artigo, trabalho acadêmico, relatório, revista",
    ),
    ("imagens", "Imagens", "imagens", "Fotos, capturas de tela e imagens em geral"),
    ("instaladores", "Instaladores", "software", "Pacotes e instaladores de programas"),
)

#: Deterministic rules that need no classifier at all.  These run first and
#: cost nothing, which is the point of the cascade.
SUGGESTED_RULES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("imagens", "imagens", ("jpg", "jpeg", "png", "gif", "webp", "avif", "heic", "svg")),
    ("instaladores", "instaladores", ("rpm", "deb", "appimage", "flatpakref", "exe", "msi")),
)
