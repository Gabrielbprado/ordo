"""`ordo consent`, `ordo purge` and `ordo export`, driven as a user drives them.

The cases that carry weight are the refusals: a scan that stops because nothing
was agreed to, a purge that stops because a file's fate is open, and a consent
prompt that records nothing unless the word is typed.  Each of them is the point
of the command it belongs to.
"""

from __future__ import annotations

import json
import stat
import textwrap
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from ordo.cli.main import app
from ordo.errors import OrdoError
from ordo.journal.cache import ClassificationCache
from ordo.journal.store import Journal, PlannedOperation
from ordo.pipeline.decision import Decision
from ordo.privacy.consent import RELAY_NOTE, ConsentTerms, consent_path, store_consent

runner = CliRunner()

#: An identifier and an address, each split by a character nobody sees.
HIDDEN_CPF = "529.982\u200b.247-25"
HIDDEN_EMAIL = "ana\u200b@example.com"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    # Wide, so `doctor` does not wrap a detail out of reach of an assertion.
    monkeypatch.setenv("COLUMNS", "400")
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "Downloads").mkdir()
    (tmp_path / "Documentos" / "_triagem").mkdir(parents=True)
    (tmp_path / "Documentos" / "nf").mkdir(parents=True)
    (tmp_path / "state").mkdir()
    yield tmp_path


def write_config(home: Path, *, extra: str = "") -> Path:
    path = home / "config.toml"
    path.write_text(
        textwrap.dedent(f"""
            version = 1

            [triage]
            destination = "{home}/Documentos/_triagem"

            [[categories]]
            slug = "nf"
            label = "Notas fiscais"
            destination = "{home}/Documentos/nf"
        """).lstrip()
        + extra,
        encoding="utf-8",
    )
    return path


REMOTE = textwrap.dedent("""
    [classify]
    enabled = true
    provider = "remote"
    host = "https://api.example.com/v1"
    model = "gpt-4o-mini"
""")


def invoke(home: Path, *args: str, extra: str = "", stdin: str | None = None) -> Result:
    config = write_config(home, extra=extra)
    return runner.invoke(
        app,
        ["-c", str(config), "--state-dir", str(home / "state"), *args],
        input=stdin,
    )


def shown(result: Result) -> str:
    """What a person running the command would actually read.

    `CliRunner` invokes `app` directly, so an `OrdoError` raised by a command
    escapes as `result.exception` instead of reaching `main()`, which is what
    renders it with `error(str(exc))`. Joining the two keeps these assertions
    about the text a user sees rather than about the harness.
    """
    if isinstance(result.exception, OrdoError):
        return f"{result.stdout}{result.exception}"
    return result.stdout


def planned(home: Path, name: str) -> PlannedOperation:
    return PlannedOperation(
        source_path=home / "Downloads" / name,
        planned_path=home / "Documentos" / "nf" / name,
        content_hash="a" * 64,
        hash_algorithm="sha256",
        size_bytes=10,
        mtime_ns=1,
        category="nf",
        decided_by="rule",
        mode="auto",
    )


class TestConsent:
    def test_it_reports_that_there_is_no_record(self, home: Path) -> None:
        result = invoke(home, "consent", "--show", extra=REMOTE)
        assert result.exit_code == 0
        assert "No consent record" in result.stdout

    def test_the_panel_names_the_host_the_model_and_the_ceiling(self, home: Path) -> None:
        """A person agrees on the strength of having read this."""
        result = invoke(home, "consent", extra=REMOTE, stdin="no\n")
        assert "api.example.com" in result.stdout
        assert "gpt-4o-mini" in result.stdout
        assert "4000 characters" in result.stdout

    @pytest.mark.parametrize("command", ["consent", "doctor"])
    @pytest.mark.parametrize(
        ("host", "said"),
        [
            ("http://127.0.0.1:8000/v1", True),
            ("http://localhost:11434/v1", True),
            ("https://api.example.com/v1", False),
        ],
    )
    def test_a_server_here_may_pass_the_text_on_and_that_is_said(
        self, home: Path, command: str, host: str, said: bool
    ) -> None:
        extra = REMOTE.replace("https://api.example.com/v1", host)
        result = invoke(home, command, extra=extra, stdin="no\n")

        assert host in result.stdout
        assert (RELAY_NOTE in result.stdout) is said

    def test_the_panel_admits_what_redaction_does_not_catch(self, home: Path) -> None:
        """Promising more than it delivers is the failure to avoid here."""
        result = invoke(home, "consent", extra=REMOTE, stdin="no\n")
        assert "Names are NOT removed" in result.stdout

    def test_anything_but_the_word_records_nothing(self, home: Path) -> None:
        result = invoke(home, "consent", extra=REMOTE, stdin="yes\n")
        assert result.exit_code == 1
        assert "Nothing was recorded" in result.stdout
        assert not consent_path(home / "state").exists()

    def test_the_word_records_it(self, home: Path) -> None:
        result = invoke(home, "consent", extra=REMOTE, stdin="agree\n")
        assert result.exit_code == 0
        assert consent_path(home / "state").is_file()

    def test_the_record_is_readable_only_by_its_owner(self, home: Path) -> None:
        invoke(home, "consent", extra=REMOTE, stdin="agree\n")
        mode = consent_path(home / "state").stat().st_mode
        assert stat.S_IMODE(mode) == 0o600

    def test_consenting_without_a_remote_provider_is_refused(self, home: Path) -> None:
        """The panel would have to invent a host and a model to describe."""
        result = invoke(home, "consent", stdin="agree\n")
        assert result.exit_code == 1
        assert "nothing to consent to" in result.stdout

    def test_revoking_removes_it(self, home: Path) -> None:
        invoke(home, "consent", extra=REMOTE, stdin="agree\n")
        result = invoke(home, "consent", "--revoke", extra=REMOTE)

        assert "withdrawn" in result.stdout
        assert not consent_path(home / "state").exists()

    def test_revoking_nothing_says_so(self, home: Path) -> None:
        result = invoke(home, "consent", "--revoke", extra=REMOTE)
        assert result.exit_code == 0
        assert "no consent record to withdraw" in result.stdout

    def test_a_changed_model_stops_covering_the_configuration(self, home: Path) -> None:
        invoke(home, "consent", extra=REMOTE, stdin="agree\n")
        moved_on = REMOTE.replace("gpt-4o-mini", "gpt-5")

        result = invoke(home, "consent", "--show", extra=moved_on)

        assert "no longer covers" in result.stdout
        assert "gpt-4o-mini" in result.stdout


class TestTheGate:
    """A remote provider without a matching record stops the command."""

    def test_a_scan_refuses_and_says_what_to_run(self, home: Path) -> None:
        (home / "Downloads" / "nota.txt").write_text("uma nota", encoding="utf-8")

        result = invoke(home, "scan", str(home / "Downloads"), extra=REMOTE)

        assert result.exit_code == 1
        assert "ordo consent" in shown(result)
        assert "no consent record" in shown(result)

    def test_it_refuses_once_rather_than_per_file(self, home: Path) -> None:
        """Otherwise a folder of two hundred files looks organized and is not."""
        for index in range(3):
            (home / "Downloads" / f"{index}.txt").write_text("nota", encoding="utf-8")

        result = invoke(home, "scan", str(home / "Downloads"), extra=REMOTE)

        assert shown(result).count("ordo consent") == 1

    def test_a_stale_record_names_what_changed(self, home: Path) -> None:
        invoke(home, "consent", extra=REMOTE, stdin="agree\n")
        (home / "Downloads" / "nota.txt").write_text("uma nota", encoding="utf-8")

        result = invoke(
            home,
            "scan",
            str(home / "Downloads"),
            extra=REMOTE.replace("api.example.com", "api.elsewhere.com"),
        )

        assert result.exit_code == 1
        assert "api.example.com" in shown(result)


class TestPurge:
    def test_with_no_scope_it_erases_nothing(self, home: Path) -> None:
        """It follows `scan --apply`, not `run --dry-run`: this is irreversible."""
        with Journal(home / "state" / "journal.sqlite3") as journal:
            journal.record(planned(home, "a.pdf"), state="applied")

        result = invoke(home, "purge")

        assert result.exit_code == 0
        assert "1 recorded operation" in result.stdout
        with Journal(home / "state" / "journal.sqlite3") as journal:
            assert len(journal.recent()) == 1

    def test_it_always_says_what_it_did_not_touch(self, home: Path) -> None:
        result = invoke(home, "purge")
        assert "not touched" in result.stdout
        assert "trash" in result.stdout

    def test_all_with_yes_empties_it(self, home: Path) -> None:
        with Journal(home / "state" / "journal.sqlite3") as journal:
            journal.record(planned(home, "a.pdf"), state="applied")

        result = invoke(home, "purge", "--all", "--yes")

        assert "Removed 1 operation" in result.stdout
        with Journal(home / "state" / "journal.sqlite3") as journal:
            assert journal.recent() == []

    def test_declining_the_confirmation_erases_nothing(self, home: Path) -> None:
        with Journal(home / "state" / "journal.sqlite3") as journal:
            journal.record(planned(home, "a.pdf"), state="applied")

        result = invoke(home, "purge", "--all", stdin="n\n")

        assert "Nothing was erased" in result.stdout
        with Journal(home / "state" / "journal.sqlite3") as journal:
            assert len(journal.recent()) == 1

    def test_it_refuses_while_an_operation_is_in_flight(self, home: Path) -> None:
        """That row is the only thing standing between a file and being lost."""
        with Journal(home / "state" / "journal.sqlite3") as journal:
            journal.record(planned(home, "preso.pdf"), state="pending")

        result = invoke(home, "purge", "--all", "--yes")

        assert result.exit_code == 1
        assert "ordo doctor" in result.stdout


class TestExport:
    def test_it_writes_one_json_document_to_stdout(self, home: Path) -> None:
        with Journal(home / "state" / "journal.sqlite3") as journal:
            journal.record(planned(home, "nota.pdf"), state="applied")

        result = invoke(home, "export")
        document = json.loads(result.stdout)

        assert document["ordo_version"]
        assert len(document["operations"]) == 1
        assert document["operations"][0]["category"] == "nf"

    def test_the_consent_record_travels_with_it(self, home: Path) -> None:
        invoke(home, "consent", extra=REMOTE, stdin="agree\n")

        document = json.loads(invoke(home, "export", extra=REMOTE).stdout)

        assert document["consent"]["host"] == "https://api.example.com/v1"

    def test_no_record_is_null_rather_than_missing(self, home: Path) -> None:
        document = json.loads(invoke(home, "export").stdout)
        assert document["consent"] is None

    def test_a_file_is_written_readable_only_by_its_owner(self, home: Path) -> None:
        """It holds every filename ordo ever organized."""
        target = home / "export.json"
        result = invoke(home, "export", "--output", str(target))

        assert result.exit_code == 0
        assert stat.S_IMODE(target.stat().st_mode) == 0o600

    def test_it_will_not_silently_replace_a_file(self, home: Path) -> None:
        target = home / "export.json"
        target.write_text("importante", encoding="utf-8")

        result = invoke(home, "export", "--output", str(target))

        assert result.exit_code == 1
        assert target.read_text(encoding="utf-8") == "importante"

    def test_force_replaces_it(self, home: Path) -> None:
        target = home / "export.json"
        target.write_text("antigo", encoding="utf-8")

        assert invoke(home, "export", "--output", str(target), "--force").exit_code == 0
        assert json.loads(target.read_text(encoding="utf-8"))

    def test_writing_a_file_warns_that_it_is_not_redacted(self, home: Path) -> None:
        result = invoke(home, "export", "--output", str(home / "export.json"))
        assert "not redacted" in result.stdout

    def test_redact_strips_personal_data_from_the_free_text(self, home: Path) -> None:
        """For attaching to a bug report, which is why it is not the default."""
        with Journal(home / "state" / "journal.sqlite3") as journal:
            journal.record(planned(home, "cpf-52998224725.pdf"), state="applied")

        document = json.loads(invoke(home, "export", "--redact").stdout)

        assert "52998224725" not in json.dumps(document)
        assert document["redacted"] is True

    def test_redact_sees_through_an_invisible_character(self, home: Path) -> None:
        self._record_hidden(home)

        document = json.loads(invoke(home, "export", "--redact").stdout)
        operation = document["operations"][0]
        remembered = document["classifications"][0]

        assert operation["source_path"] == "/home/ana/Downloads/[CPF] a.txt"
        assert operation["planned_path"] == "/home/ana/nf/[CPF] a.txt"
        assert operation["applied_path"] == "/home/ana/nf/[CPF] a.txt"
        assert operation["decision_detail"] == "matched [CPF]"
        assert operation["reasoning"] == "from [EMAIL]"
        assert operation["error"] == "could not read 7[CPF]"
        assert remembered["reasoning"] == "from [EMAIL]"
        assert remembered["title_slug"] == "recibo-[CPF]"

    def test_without_redact_an_invisible_character_is_exported_as_it_is(self, home: Path) -> None:
        self._record_hidden(home)

        document = json.loads(invoke(home, "export").stdout)
        operation = document["operations"][0]

        assert operation["source_path"] == f"/home/ana/Downloads/{HIDDEN_CPF}  a.txt"
        assert operation["reasoning"] == f"from {HIDDEN_EMAIL}"
        assert operation["error"] == f"could not read 7\u200b{HIDDEN_CPF}"
        assert document["classifications"][0]["reasoning"] == f"from {HIDDEN_EMAIL}"
        assert document["classifications"][0]["title_slug"] == "recibo-52998224725"

    @pytest.mark.parametrize(
        ("host", "shown_as"),
        [
            ("https://api.example.com/v1", "https://api.example.com/v1"),
            ("https://ana:segredo@api.example.com/v1", "https://[TOKEN]@api.example.com/v1"),
            ("https://ana:seg/re@do@intranet", "https://[TOKEN]@intranet"),
            ("https://api.example.com/v1?key=segredo", "https://api.example.com/v1?[TOKEN]"),
        ],
    )
    def test_redact_leaves_out_credentials_in_an_old_consent_record(
        self, home: Path, host: str, shown_as: str
    ) -> None:
        """The configuration refuses them now; a record from before is still there."""
        terms = ConsentTerms(provider="remote", host=host, model="m", max_excerpt_chars=4000)
        store_consent(home / "state", terms)

        redacted = json.loads(invoke(home, "export", "--redact").stdout)["consent"]
        complete = json.loads(invoke(home, "export").stdout)["consent"]

        assert redacted == complete | {"host": shown_as}
        assert complete["host"] == host

    @pytest.mark.parametrize(
        "host", ["https://ana:segredo@api.example.com/v1", "https://api.example.com/v1?k=segredo"]
    )
    @pytest.mark.parametrize("command", [["consent", "--show"], ["run", "{file}"], ["doctor"]])
    def test_no_command_prints_the_secret_of_an_old_consent_record(
        self, home: Path, host: str, command: list[str]
    ) -> None:
        terms = ConsentTerms(
            provider="remote", host=host, model="gpt-4o-mini", max_excerpt_chars=4000
        )
        store_consent(home / "state", terms)
        file = home / "Downloads" / "a.txt"
        file.write_text("recibo", encoding="utf-8")
        result = invoke(home, *(part.format(file=file) for part in command), extra=REMOTE)

        assert "https://api.example.com/v1" in shown(result)
        assert "segredo" not in shown(result) + result.output

    def _record_hidden(self, home: Path) -> None:
        """One operation and one remembered answer, in every free-text field.

        The paths are made up rather than under `home`: the name of a temporary
        directory can be random enough to be taken for a token.
        """
        operation = replace(
            planned(home, "a.txt"),
            source_path=Path(f"/home/ana/Downloads/{HIDDEN_CPF}  a.txt"),
            planned_path=Path(f"/home/ana/nf/{HIDDEN_CPF}  a.txt"),
            decision_detail=f"matched {HIDDEN_CPF}",
            reasoning=f"from {HIDDEN_EMAIL}",
        )
        with Journal(home / "state" / "journal.sqlite3") as journal:
            record = journal.record(operation, state="applied")
            with journal.transaction() as cursor:
                cursor.execute(
                    "UPDATE operations SET applied_path = planned_path, error = ? WHERE id = ?",
                    (f"could not read 7\u200b{HIDDEN_CPF}", record.id),
                )
            ClassificationCache(journal).put(
                content_hash="a" * 64,
                taxonomy_fingerprint="t",
                prompt_version="1",
                decision=Decision(
                    category="nf",
                    decided_by="llm_local",
                    detail="",
                    title_slug="recibo-52998224725",
                    reasoning=f"from {HIDDEN_EMAIL}",
                ),
                model="m",
            )

    def test_the_default_export_is_complete(self, home: Path) -> None:
        """An export for yourself should not be missing what you asked for."""
        with Journal(home / "state" / "journal.sqlite3") as journal:
            journal.record(planned(home, "cpf-52998224725.pdf"), state="applied")

        document = json.loads(invoke(home, "export").stdout)

        assert "52998224725" in json.dumps(document)


class TestDoctor:
    """What `doctor` says about privacy, and which of it is fatal.

    Consent and the API key are fatal where a down Ollama is not, and the
    difference is real: a model that is not running sends files to triage with
    a reason, while these are a configuration asking for something ordo will
    refuse to do at all.
    """

    def test_a_remote_provider_without_consent_is_a_problem(self, home: Path) -> None:
        result = invoke(home, "doctor", extra=REMOTE)

        assert result.exit_code == 1
        assert "no consent record" in result.stdout
        assert "ordo consent" in result.stdout

    def test_consent_that_matches_is_reported_as_agreed(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("ORDO_API_KEY", "sk-test")
        invoke(home, "consent", extra=REMOTE, stdin="agree\n")

        result = invoke(home, "doctor", extra=REMOTE)

        assert "still matches this configuration" in result.stdout

    def test_a_missing_api_key_names_the_variable(
        self, home: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("ORDO_API_KEY", raising=False)
        invoke(home, "consent", extra=REMOTE, stdin="agree\n")

        result = invoke(home, "doctor", extra=REMOTE)

        assert result.exit_code == 1
        assert "ORDO_API_KEY" in result.stdout
        assert "never from the config file" in result.stdout

    def test_it_does_not_contact_the_provider(self, home: Path) -> None:
        """A diagnostic that phones a third party has told it something."""
        result = invoke(home, "doctor", extra=REMOTE)

        assert "Reachability is not tested" in result.stdout

    def test_redaction_is_always_reported(self, home: Path) -> None:
        result = invoke(home, "doctor")
        assert "ordo extract --redact" in result.stdout

    def test_retention_says_how_long_things_are_kept(self, home: Path) -> None:
        result = invoke(home, "doctor")
        assert "kept for 180 days" in result.stdout

    def test_a_local_provider_asks_for_no_consent(self, home: Path) -> None:
        """Nothing leaves, so there is nothing to have agreed to."""
        local = "\n[classify]\nenabled = true\n"
        result = invoke(home, "doctor", extra=local)

        assert "consent" not in result.stdout


class TestRetentionIsApplied:
    """By the commands that already write, and by no others."""

    def _expired(self, home: Path) -> int:
        with Journal(home / "state" / "journal.sqlite3") as journal:
            record = journal.record(planned(home, "antigo.pdf"), state="applied")
            with journal.transaction() as cursor:
                cursor.execute(
                    "UPDATE operations SET created_at = ? WHERE id = ?",
                    ("2020-01-01T00:00:00+00:00", record.id),
                )
        return record.id

    def _survives(self, home: Path, operation_id: int) -> bool:
        with Journal(home / "state" / "journal.sqlite3") as journal:
            return journal.get(operation_id) is not None

    def test_a_scan_removes_what_has_expired_and_says_so(self, home: Path) -> None:
        operation_id = self._expired(home)

        result = invoke(home, "scan", str(home / "Downloads"))

        assert "retention: removed 1 operation" in result.stdout
        assert not self._survives(home, operation_id)

    def test_reading_the_history_removes_nothing(self, home: Path) -> None:
        """Deleting rows somebody is about to read is a bad surprise."""
        operation_id = self._expired(home)

        invoke(home, "history")

        assert self._survives(home, operation_id)

    def test_exporting_removes_nothing(self, home: Path) -> None:
        """An export that erased part of what it exported would be indefensible."""
        operation_id = self._expired(home)

        invoke(home, "export")

        assert self._survives(home, operation_id)

    def test_it_can_be_switched_off(self, home: Path) -> None:
        operation_id = self._expired(home)
        off = "\n[journal]\nenforce_retention = false\n"

        result = invoke(home, "scan", str(home / "Downloads"), extra=off)

        assert "retention" not in result.stdout
        assert self._survives(home, operation_id)

    def test_nothing_expired_is_reported_as_nothing(self, home: Path) -> None:
        """ "Removed nothing" is not news."""
        with Journal(home / "state" / "journal.sqlite3") as journal:
            journal.record(planned(home, "novo.pdf"), state="applied")

        result = invoke(home, "scan", str(home / "Downloads"))

        assert "retention" not in result.stdout
