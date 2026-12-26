"""Integration tests for `ordo extract` and the extraction checks in `doctor`.

The most important one here is that a document containing rich markup prints
literally.  The excerpt is the part of the output an attacker controls, and
rich reads square brackets as styling, so passing it through as a string would
let a filename or a paragraph restyle the rest of the terminal.
"""

from __future__ import annotations

import json
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from ordo.cli.main import app

runner = CliRunner()


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A self-contained home directory, isolated from the real one."""
    root = tmp_path / "home"
    (root / "Downloads").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(root))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(root / ".config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(root / ".local" / "share"))
    monkeypatch.setenv("ORDO_STATE_DIR", str(root / ".local" / "share" / "ordo"))
    # Wide enough for any path, as in `test_cli.py`.
    monkeypatch.setenv("COLUMNS", "10000")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: root))
    yield root


def invoke(*args: str) -> str:
    result = runner.invoke(app, list(args))
    assert result.exit_code == 0, f"`ordo {' '.join(args)}` failed:\n{result.output}"
    return result.output


def invoke_failing(*args: str) -> str:
    result = runner.invoke(app, list(args))
    assert result.exit_code != 0, f"`ordo {' '.join(args)}` should have failed:\n{result.output}"
    return result.output


def initialized(home: Path) -> None:
    invoke("init", "--yes")


def downloads(home: Path, name: str, payload: bytes) -> Path:
    path = home / "Downloads" / name
    path.write_bytes(payload)
    return path


class TestExtract:
    def test_shows_the_type_the_extractor_and_the_text(self, home: Path) -> None:
        initialized(home)
        path = downloads(home, "nota.txt", b"Contrato de aluguel\n")
        output = invoke("extract", str(path))

        assert "text/plain" in output
        assert "plain" in output
        assert "Contrato de aluguel" in output

    def test_a_document_containing_markup_prints_literally(self, home: Path) -> None:
        """The excerpt is attacker-controlled; rich must not interpret it."""
        initialized(home)
        payload = b"[bold red]ALERTA[/bold red] e [link=http://x]clique[/link]\n"
        path = downloads(home, "malicioso.txt", payload)
        output = invoke("extract", str(path))

        assert "[bold red]ALERTA[/bold red]" in output
        assert "[link=http://x]clique[/link]" in output

    def test_raw_prints_only_the_text(self, home: Path) -> None:
        initialized(home)
        path = downloads(home, "nota.txt", b"linha um\nlinha dois\n")
        output = invoke("extract", str(path), "--raw")

        assert output == "linha um\nlinha dois\n"

    def test_json_carries_the_documented_keys(self, home: Path) -> None:
        initialized(home)
        path = downloads(home, "nota.txt", b"conteudo\n")
        payload = json.loads(invoke("extract", str(path), "--json"))

        assert payload["path"] == str(path)
        assert payload["media_type"] == "text/plain"
        assert payload["extractor"] == "plain"
        assert payload["failure"] is None
        assert payload["text"] == "conteudo"
        assert payload["chars"] == len(payload["text"])
        assert payload["excerpt_hash"]
        assert payload["metadata"]["encoding"] == "utf-8"

    def test_the_ceiling_can_be_narrowed_for_one_look(self, home: Path) -> None:
        initialized(home)
        path = downloads(home, "longo.txt", b"palavra " * 500)
        payload = json.loads(invoke("extract", str(path), "--max-chars", "200", "--json"))

        assert payload["chars"] <= 200
        assert payload["truncated"] is True

    def test_an_archive_lists_its_names(self, home: Path) -> None:
        initialized(home)
        path = home / "Downloads" / "backup.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("2024/notas/nf-1.pdf", "x")
        output = invoke("extract", str(path))

        assert "2024/notas/nf-1.pdf" in output

    def test_a_mismatch_between_name_and_content_is_reported(self, home: Path) -> None:
        initialized(home)
        path = downloads(home, "relatorio.pdf", b"\x7fELF\x02\x01\x01" + b"\x00" * 256)
        output = invoke_failing("extract", str(path))

        assert "mismatch" in output
        assert "application/x-executable" in output

    def test_an_unreadable_file_exits_nonzero_with_a_reason(self, home: Path) -> None:
        initialized(home)
        path = downloads(home, "opaco.bin", bytes(range(256)) * 8)
        output = invoke_failing("extract", str(path))

        assert "no extractor handles" in output

    def test_json_still_parses_on_failure(self, home: Path) -> None:
        initialized(home)
        path = downloads(home, "opaco.bin", bytes(range(256)) * 8)
        result = runner.invoke(app, ["extract", str(path), "--json"])

        assert result.exit_code == 1
        payload = json.loads(result.output)
        assert payload["failure"]
        assert "text" not in payload

    def test_a_directory_is_refused(self, home: Path) -> None:
        initialized(home)
        assert "is not a file" in invoke_failing("extract", str(home / "Downloads"))

    def test_a_symlink_named_on_the_command_line_reads_its_target(self, home: Path) -> None:
        """Naming a path explicitly means "read what this points at".

        The symlink refusal exists so that ordo cannot be tricked while walking
        a directory it was told to organize — `should_consider` still rejects
        one there.  A path the user typed is different in kind, and `run`
        already resolves it the same way, so this stays consistent with it.
        """
        initialized(home)
        target = downloads(home, "alvo.txt", b"conteudo do alvo\n")
        link = home / "Downloads" / "atalho.txt"
        link.symlink_to(target)
        assert invoke("extract", str(link), "--raw") == "conteudo do alvo\n"

    def test_an_empty_file_says_so(self, home: Path) -> None:
        initialized(home)
        assert "empty" in invoke_failing("extract", str(downloads(home, "vazio.txt", b"")))


class TestExtractWritesNothing:
    def test_no_journal_row_and_no_file_moved(self, home: Path) -> None:
        """Read-only by construction, and worth asserting rather than assuming."""
        initialized(home)
        path = downloads(home, "nota.txt", b"conteudo\n")
        before = invoke("history")

        invoke("extract", str(path))

        assert path.exists(), "extraction must never move the file"
        assert invoke("history") == before
        documents = home / "Documents"
        moved = [p for p in documents.rglob("*") if p.is_file()] if documents.exists() else []
        assert moved == [], "extraction must not write into any destination"


class TestExtractionInDoctor:
    def test_reports_the_extractors_and_the_pdf_tool(self, home: Path) -> None:
        initialized(home)
        output = invoke("doctor")

        assert "extractors" in output
        assert "pdf, ocr, office, image, archive, plain" in output
        assert "pdftotext" in output
        assert "tesseract" in output
        assert "procfs" in output

    def test_a_missing_ocr_tool_is_reported_with_what_to_install(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "ordo.cli.commands.setup.tool_available",
            lambda tool: None if tool == "tesseract" else f"/usr/bin/{tool}",
        )
        initialized(home)

        output = invoke("doctor")

        assert "scanned PDFs cannot be read" in output
        assert "tesseract-ocr-por" in output
        assert "tesseract-langpack-por" in output

    def test_the_ocr_tool_does_not_matter_with_ocr_turned_off(self, home: Path) -> None:
        initialized(home)
        config = home / ".config" / "ordo" / "config.toml"
        config.write_text(
            config.read_text(encoding="utf-8").replace(
                "[extract]", '[extract]\ndisabled_extractors = ["ocr"]'
            ),
            encoding="utf-8",
        )

        assert "tesseract" not in invoke("doctor")

    def test_reports_that_no_plugins_are_installed(self, home: Path) -> None:
        initialized(home)
        assert "none installed" in invoke("doctor")

    def test_an_installed_plugin_is_named_but_not_enabled(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        loads = 0

        class Point:
            name = "ordo-ocr"
            dist = type("Dist", (), {"name": "ordo-ocr"})()

            def load(self) -> object:  # pragma: no cover — must never be called
                nonlocal loads
                loads += 1
                return object()

        monkeypatch.setattr(
            "ordo.extract.registry.metadata.entry_points",
            lambda group: [Point()] if group == "ordo.extractors" else [],
        )
        initialized(home)
        output = invoke("doctor")

        assert "ordo-ocr" in output
        assert "not loaded" in output
        assert loads == 0, "doctor must not import a plugin to report it"

    def test_a_disabled_extractor_that_does_not_exist_is_flagged(self, home: Path) -> None:
        initialized(home)
        config = home / ".config" / "ordo" / "config.toml"
        config.write_text(
            config.read_text(encoding="utf-8").replace(
                "[extract]", '[extract]\ndisabled_extractors = ["nao-existe"]'
            ),
            encoding="utf-8",
        )
        assert "names nothing that exists" in invoke("doctor")

    def test_extraction_can_be_turned_off_entirely(self, home: Path) -> None:
        initialized(home)
        assert "ordo extract --redact" in invoke("doctor")
        config = home / ".config" / "ordo" / "config.toml"
        config.write_text(
            config.read_text(encoding="utf-8").replace("[extract]", "[extract]\nenabled = false"),
            encoding="utf-8",
        )
        output = invoke("doctor")
        assert "disabled in [extract]" in output
        assert "personal data is removed" in output
        assert "ordo extract" not in output, "it refuses to read anything now"
        assert "extraction is disabled" in invoke_failing(
            "extract", str(downloads(home, "a.txt", b"oi"))
        )


class TestRedact:
    """`--redact` is what makes the command an honest answer to "what leaves?".

    It asks the function the engine asks, about the same name, text and
    metadata, so a person can point it at their most sensitive document and
    read the result before deciding whether to consent to anything.
    """

    @pytest.fixture
    def sensitive(self, home: Path) -> Path:
        path = home / "Downloads" / "nota.txt"
        path.write_text(
            "NOTA FISCAL\nCliente: Ana, CPF 529.982.247-25\nContato: ana@example.com\n"
            "Numero da nota: 12345678901\n",
            encoding="utf-8",
        )
        return path

    def test_identifiers_become_placeholders(self, home: Path, sensitive: Path) -> None:
        initialized(home)
        output = invoke("extract", "--redact", str(sensitive))

        assert "529.982.247-25" not in output
        assert "[CPF]" in output
        assert "[EMAIL]" in output

    def test_a_number_that_is_not_an_identifier_survives(self, home: Path, sensitive: Path) -> None:
        """Redaction that ate the invoice number would defeat the classifier."""
        initialized(home)
        assert "12345678901" in invoke("extract", "--redact", str(sensitive))

    def test_it_reports_what_it_found_without_showing_it(self, home: Path, sensitive: Path) -> None:
        initialized(home)
        output = invoke("extract", "--redact", str(sensitive))

        assert "1 CPF" in output
        assert "1 EMAIL" in output

    def test_without_the_flag_the_excerpt_is_as_read(self, home: Path, sensitive: Path) -> None:
        """The default is still "exactly what ordo read", which is the point."""
        initialized(home)
        assert "529.982.247-25" in invoke("extract", str(sensitive))

    def test_json_carries_the_redacted_text_and_the_counts(
        self, home: Path, sensitive: Path
    ) -> None:
        initialized(home)
        payload = json.loads(invoke("extract", "--json", "--redact", str(sensitive)))

        assert "[CPF]" in payload["text"]
        assert payload["redacted"]["by_kind"]["CPF"] == 1

    def test_the_excerpt_hash_is_of_the_text_as_read(self, home: Path, sensitive: Path) -> None:
        """It identifies this file's excerpt; a flag must not give it two."""
        initialized(home)
        plain = json.loads(invoke("extract", "--json", str(sensitive)))
        redacted = json.loads(invoke("extract", "--json", "--redact", str(sensitive)))

        assert plain["excerpt_hash"] == redacted["excerpt_hash"]

    def test_raw_pipes_the_redacted_text(self, home: Path, sensitive: Path) -> None:
        initialized(home)
        output = invoke("extract", "--raw", "--redact", str(sensitive))
        assert "[CPF]" in output
        assert "529.982.247-25" not in output

    def test_a_file_with_nothing_to_redact_says_so(self, home: Path) -> None:
        initialized(home)
        path = home / "Downloads" / "contrato.txt"
        path.write_text("Contrato de prestacao de servicos.\n", encoding="utf-8")

        assert "nothing was recognised" in invoke("extract", "--redact", str(path))

    @pytest.fixture
    def signed(self, home: Path) -> Path:
        """Personal data in all three channels, some of it split by U+200B."""
        path = home / "Downloads" / "529.982\u200b.247-25 aluguel.docx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("word/document.xml", "<w:p>Contato: bia@example.com</w:p>")
            archive.writestr(
                "docProps/core.xml",
                "<dc:title>Recibo 529.982.247-25</dc:title>"
                "<dc:creator>ana\u200b@example.com</dc:creator>",
            )
        return path

    def test_json_masks_the_metadata_and_adds_the_name_as_sent(
        self, home: Path, signed: Path
    ) -> None:
        initialized(home)
        payload = json.loads(invoke("extract", "--json", "--redact", str(signed)))

        assert payload["path"] == str(signed)
        assert payload["metadata"] == {"title": "Recibo [CPF]", "author": "[EMAIL]"}
        assert payload["redacted"] == {
            "name": "[CPF] aluguel.docx",
            "spans": 4,
            "by_kind": {"CPF": 2, "EMAIL": 2},
        }

    def test_the_panel_masks_the_metadata_and_shows_the_name_as_sent(
        self, home: Path, signed: Path
    ) -> None:
        initialized(home)
        output = invoke("extract", "--redact", str(signed))

        assert "name sent  [CPF] aluguel.docx" in output
        assert "title  Recibo [CPF]" in output
        assert "author  [EMAIL]" in output
        assert "example.com" not in output
        assert "redacted: 2 CPF, 2 EMAIL" in output

    def test_raw_is_still_only_the_text(self, home: Path, signed: Path) -> None:
        initialized(home)
        assert invoke("extract", "--raw", "--redact", str(signed)) == "Contato: [EMAIL]\n"

    def test_without_the_flag_the_metadata_is_as_read(self, home: Path, signed: Path) -> None:
        initialized(home)
        payload = json.loads(invoke("extract", "--json", str(signed)))
        output = invoke("extract", str(signed))

        assert payload["metadata"] == {
            "title": "Recibo 529.982.247-25",
            "author": "ana\u200b@example.com",
        }
        assert "redacted" not in payload
        assert "Recibo 529.982.247-25" in output
        assert "name sent" not in output
