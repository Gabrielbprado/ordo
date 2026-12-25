"""The record that lets text leave, and everything that takes it back.

The tests worth reading twice are the four invalidation cases.  A consent
record that keeps counting after the model, the host or the excerpt ceiling
changed is worse than no record at all: it is a written claim that somebody
agreed to something they were never shown.
"""

from __future__ import annotations

import json
import stat
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from ordo.errors import ConsentError
from ordo.privacy.consent import (
    POLICY_VERSION,
    RECORD_VERSION,
    ConsentTerms,
    consent_path,
    describe_mismatch,
    load_consent,
    revoke_consent,
    store_consent,
)

TERMS = ConsentTerms(
    provider="remote",
    host="https://api.example.com/v1",
    model="gpt-4o-mini",
    max_excerpt_chars=4000,
)


@pytest.fixture
def state_dir(tmp_path: Path) -> Path:
    return tmp_path / "state"


class TestRoundTrip:
    def test_nothing_is_recorded_until_something_is(self, state_dir: Path) -> None:
        assert load_consent(state_dir) is None

    def test_what_is_written_is_what_comes_back(self, state_dir: Path) -> None:
        stored = store_consent(state_dir, TERMS)
        loaded = load_consent(state_dir)
        assert loaded == stored
        assert loaded is not None
        assert loaded.terms == TERMS

    def test_the_moment_is_recorded_in_utc(self, state_dir: Path) -> None:
        moment = datetime(2026, 8, 9, 12, 30, tzinfo=UTC)
        record = store_consent(state_dir, TERMS, now=moment)
        assert record.granted_at == "2026-08-09T12:30:00+00:00"

    def test_it_is_readable_only_by_its_owner(self, state_dir: Path) -> None:
        """It names a host, a model and what is sent there.  0600."""
        store_consent(state_dir, TERMS)
        mode = consent_path(state_dir).stat().st_mode
        assert stat.S_IMODE(mode) == 0o600

    def test_the_document_is_readable_by_a_person(self, state_dir: Path) -> None:
        """`cat` is a supported way to find out what you agreed to."""
        store_consent(state_dir, TERMS)
        payload = json.loads(consent_path(state_dir).read_text(encoding="utf-8"))
        assert payload["host"] == TERMS.host
        assert payload["policy_version"] == POLICY_VERSION
        assert payload["fields"]


class TestRevocation:
    def test_removing_the_file_is_revoking(self, state_dir: Path) -> None:
        store_consent(state_dir, TERMS)
        assert revoke_consent(state_dir) is True
        assert load_consent(state_dir) is None

    def test_revoking_nothing_says_so_rather_than_failing(self, state_dir: Path) -> None:
        assert revoke_consent(state_dir) is False


class TestWhatInvalidatesIt:
    """Each of these means the record no longer describes what would happen."""

    def test_a_matching_record_covers_the_terms(self, state_dir: Path) -> None:
        record = store_consent(state_dir, TERMS)
        assert describe_mismatch(record, TERMS) is None

    def test_no_record_at_all(self) -> None:
        assert describe_mismatch(None, TERMS) == "there is no consent record"

    @pytest.mark.parametrize(
        "host",
        [
            "https://ana:segredo@{}",
            "https://{}?key=segredo",
        ],
    )
    def test_an_old_host_is_named_without_its_secret(self, state_dir: Path, host: str) -> None:
        """The configuration refuses such a host now; the record is from before."""
        address = "api.example.com/v1"
        record = store_consent(state_dir, replace(TERMS, host=host.format(address)))

        same = describe_mismatch(record, TERMS)
        other = describe_mismatch(record, replace(TERMS, host="https://intranet/v1"))
        assert same is not None
        assert same.startswith(f"the address you agreed to, https://{address}, also had")
        assert other == f"you agreed to send this to https://{address}, not https://intranet/v1"

    def test_a_different_host(self, state_dir: Path) -> None:
        record = store_consent(state_dir, TERMS)
        elsewhere = replace(TERMS, host="https://api.elsewhere.com/v1")
        assert describe_mismatch(record, elsewhere) == (
            "you agreed to send this to https://api.example.com/v1, "
            "not https://api.elsewhere.com/v1"
        )

    def test_a_different_model(self, state_dir: Path) -> None:
        record = store_consent(state_dir, TERMS)
        other = replace(TERMS, model="claude-sonnet-5")
        message = describe_mismatch(record, other)
        assert message is not None
        assert "gpt-4o-mini" in message

    def test_a_different_policy_version(self, state_dir: Path) -> None:
        record = store_consent(state_dir, TERMS)
        stale = replace(record, policy_version="0")
        message = describe_mismatch(stale, TERMS)
        assert message is not None
        assert "the terms changed" in message

    def test_a_wider_excerpt_than_was_agreed_to(self, state_dir: Path) -> None:
        """The subtle one: eight times as much of every document."""
        record = store_consent(state_dir, TERMS)
        wider = replace(TERMS, max_excerpt_chars=32_000)
        message = describe_mismatch(record, wider)
        assert message is not None
        assert "4000" in message and "32000" in message

    def test_a_narrower_excerpt_is_still_covered(self, state_dir: Path) -> None:
        """Less than was agreed to leaves nothing to ask about again."""
        record = store_consent(state_dir, TERMS)
        assert describe_mismatch(record, replace(TERMS, max_excerpt_chars=1000)) is None

    def test_redaction_being_switched_off(self, state_dir: Path) -> None:
        record = store_consent(state_dir, TERMS)
        message = describe_mismatch(record, replace(TERMS, redacted=False))
        assert message is not None
        assert "redacted" in message

    def test_a_new_field_in_the_request(self, state_dir: Path) -> None:
        record = store_consent(state_dir, TERMS)
        more = replace(TERMS, fields=(*TERMS.fields, "the file's full path"))
        message = describe_mismatch(record, more)
        assert message is not None
        assert "different fields" in message


class TestARecordThatCannotBeBelieved:
    """Refusing beats reading optimistically: this file is a permission."""

    def test_a_record_from_a_newer_ordo_is_refused(self, state_dir: Path) -> None:
        store_consent(state_dir, TERMS)
        path = consent_path(state_dir)
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["record_version"] = RECORD_VERSION + 1
        path.write_text(json.dumps(payload), encoding="utf-8")

        with pytest.raises(ConsentError, match="newer ordo"):
            load_consent(state_dir)

    def test_damaged_json_is_refused(self, state_dir: Path) -> None:
        state_dir.mkdir(parents=True)
        consent_path(state_dir).write_text("{not json", encoding="utf-8")
        with pytest.raises(ConsentError, match="readable JSON"):
            load_consent(state_dir)

    def test_a_missing_field_is_refused(self, state_dir: Path) -> None:
        store_consent(state_dir, TERMS)
        path = consent_path(state_dir)
        payload = json.loads(path.read_text(encoding="utf-8"))
        del payload["model"]
        path.write_text(json.dumps(payload), encoding="utf-8")

        with pytest.raises(ConsentError, match="malformed"):
            load_consent(state_dir)

    def test_a_mistyped_field_is_refused(self, state_dir: Path) -> None:
        store_consent(state_dir, TERMS)
        path = consent_path(state_dir)
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["max_excerpt_chars"] = "lots"
        path.write_text(json.dumps(payload), encoding="utf-8")

        with pytest.raises(ConsentError, match="malformed"):
            load_consent(state_dir)


class TestFingerprint:
    def test_it_ignores_the_excerpt_ceiling(self) -> None:
        """Because that comparison is `<=`, not equality."""
        assert TERMS.fingerprint == replace(TERMS, max_excerpt_chars=99).fingerprint

    def test_it_changes_with_the_host(self) -> None:
        assert TERMS.fingerprint != replace(TERMS, host="https://elsewhere/v1").fingerprint

    def test_the_recipe_is_pinned(self) -> None:
        """A golden, because changing how this is computed is not a refactor.

        Any change to the canonical form silently invalidates every consent
        record in the world and asks every user again.  That may be the right
        thing to do — it is what `POLICY_VERSION` is for — but it must be a
        decision somebody made, not a side effect of tidying a dictionary.
        """
        assert TERMS.fingerprint == "24f1cfdcc59f49c7"
