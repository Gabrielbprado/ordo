"""Unit tests for configuration loading and validation."""

from __future__ import annotations

import http.client
import re
import textwrap
import urllib.request
from pathlib import Path

import pytest

from ordo.config.loader import load_config, parse_config
from ordo.config.models import CATEGORY_SLUG_PATTERN, TRIAGE_SLUG, Config, printable_host
from ordo.errors import ConfigError


def minimal(home: Path, **overrides: str) -> str:
    body = textwrap.dedent(f"""
        version = 1
        mode = "shadow"

        [triage]
        destination = "{home}/Documentos/_triagem"

        [[watch]]
        path = "{home}/Downloads"

        [[categories]]
        slug = "nf"
        label = "Notas fiscais"
        destination = "{home}/Documentos/financeiro/notas"
    """).lstrip()
    return body + overrides.get("extra", "")


class TestValidConfig:
    def test_parses_a_minimal_configuration(self, tmp_path: Path) -> None:
        config = parse_config(minimal(tmp_path))

        assert config.mode == "shadow"
        assert len(config.categories) == 1
        assert config.categories[0].slug == "nf"
        assert config.watch[0].path == tmp_path / "Downloads"

    def test_applies_documented_defaults(self, tmp_path: Path) -> None:
        config = parse_config(minimal(tmp_path))

        assert config.naming.rename is True
        assert config.naming.template == "{date}__{category}__{slug}{ext}"
        assert config.safety.duplicate_disposal == "trash"
        assert config.safety.cross_fs_source_disposal == "unlink"
        assert config.journal.retention_days == 180
        assert "*.part" in config.watch[0].ignore_globs
        assert "*.crdownload" in config.watch[0].ignore_globs

    def test_expands_tilde_in_paths(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HOME", str(tmp_path))
        config = parse_config(
            textwrap.dedent("""
                [triage]
                destination = "~/Documentos/_triagem"

                [[watch]]
                path = "~/Downloads"
            """)
        )
        assert config.triage.destination == tmp_path / "Documentos" / "_triagem"
        assert config.watch[0].path == tmp_path / "Downloads"

    def test_allowed_roots_are_exactly_the_declared_destinations(self, tmp_path: Path) -> None:
        config = parse_config(minimal(tmp_path))

        assert set(config.allowed_roots) == {
            tmp_path / "Documentos" / "financeiro" / "notas",
            tmp_path / "Documentos" / "_triagem",
        }

    def test_destination_lookup_covers_triage(self, tmp_path: Path) -> None:
        config = parse_config(minimal(tmp_path))

        assert config.destination_for("nf") == tmp_path / "Documentos" / "financeiro" / "notas"
        assert config.destination_for(TRIAGE_SLUG) == tmp_path / "Documentos" / "_triagem"
        with pytest.raises(ValueError, match="unknown category"):
            config.destination_for("inexistente")

    def test_rule_extensions_are_normalized(self, tmp_path: Path) -> None:
        config = parse_config(
            minimal(
                tmp_path,
                extra=textwrap.dedent("""
                    [[rules]]
                    name = "notas"
                    category = "nf"
                    extensions = [".PDF", "Xml"]
                """),
            )
        )
        assert config.rules[0].extensions == ("pdf", "xml")

    def test_configuration_is_immutable(self, tmp_path: Path) -> None:
        config = parse_config(minimal(tmp_path))
        with pytest.raises(ValueError, match="frozen"):
            config.mode = "auto"


class TestRejectedConfig:
    def test_unknown_key_is_rejected_with_a_line_number(self, tmp_path: Path) -> None:
        source = minimal(tmp_path, extra="\n[naming]\nrenmae = true\n")

        with pytest.raises(ConfigError) as caught:
            parse_config(source)

        message = str(caught.value)
        assert "renmae" in message
        assert "line" in message
        assert "typo" in message

    def test_syntax_error_reports_the_toml_message(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="not valid TOML"):
            parse_config("this is not toml = = =")

    def test_missing_triage_is_rejected(self) -> None:
        with pytest.raises(ConfigError, match="triage"):
            parse_config('version = 1\nmode = "shadow"\n')

    def test_invalid_mode_lists_the_alternatives(self, tmp_path: Path) -> None:
        source = minimal(tmp_path).replace('mode = "shadow"', 'mode = "automatico"')

        with pytest.raises(ConfigError) as caught:
            parse_config(source)

        assert "shadow" in str(caught.value)

    def test_destination_in_a_forbidden_zone_is_rejected(self, tmp_path: Path) -> None:
        source = minimal(tmp_path).replace(
            f'destination = "{tmp_path}/Documentos/financeiro/notas"',
            'destination = "/etc/ordo"',
        )

        with pytest.raises(ConfigError) as caught:
            parse_config(source)

        assert "system directory" in str(caught.value)

    def test_relative_destination_is_rejected(self, tmp_path: Path) -> None:
        source = minimal(tmp_path).replace(
            f'destination = "{tmp_path}/Documentos/financeiro/notas"',
            'destination = "documentos/notas"',
        )
        with pytest.raises(ConfigError, match="absolute"):
            parse_config(source)

    def test_duplicate_category_slug_is_rejected(self, tmp_path: Path) -> None:
        source = minimal(
            tmp_path,
            extra=textwrap.dedent(f"""
                [[categories]]
                slug = "nf"
                label = "Outra"
                destination = "{tmp_path}/Documentos/outra"
            """),
        )
        with pytest.raises(ConfigError, match="more than once"):
            parse_config(source)

    def test_triage_slug_cannot_be_claimed_by_a_category(self, tmp_path: Path) -> None:
        # The triage slug is protected by the slug pattern itself rather than
        # by a separate check, so this test is what keeps the two in sync: if
        # TRIAGE_SLUG ever becomes pattern-valid, this fails loudly.
        assert re.match(CATEGORY_SLUG_PATTERN, TRIAGE_SLUG) is None

        source = minimal(tmp_path).replace('slug = "nf"', f'slug = "{TRIAGE_SLUG}"')
        with pytest.raises(ConfigError, match="should match pattern"):
            parse_config(source)

    def test_rule_pointing_at_an_unknown_category_is_rejected(self, tmp_path: Path) -> None:
        source = minimal(
            tmp_path,
            extra=textwrap.dedent("""
                [[rules]]
                name = "orfa"
                category = "inexistente"
                extensions = ["pdf"]
            """),
        )
        with pytest.raises(ConfigError) as caught:
            parse_config(source)

        message = str(caught.value)
        assert "inexistente" in message
        assert "available" in message

    def test_rule_that_matches_nothing_is_rejected(self, tmp_path: Path) -> None:
        source = minimal(
            tmp_path,
            extra=textwrap.dedent("""
                [[rules]]
                name = "vazia"
                category = "nf"
            """),
        )
        with pytest.raises(ConfigError, match="matches nothing"):
            parse_config(source)

    def test_invalid_regex_is_rejected(self, tmp_path: Path) -> None:
        source = minimal(
            tmp_path,
            extra=textwrap.dedent("""
                [[rules]]
                name = "quebrada"
                category = "nf"
                name_pattern = "([unclosed"
            """),
        )
        with pytest.raises(ConfigError, match="valid regular expression"):
            parse_config(source)

    def test_destination_inside_a_watched_folder_is_rejected(self, tmp_path: Path) -> None:
        # Otherwise ordo would keep re-processing its own output forever.
        source = minimal(tmp_path).replace(
            f'destination = "{tmp_path}/Documentos/financeiro/notas"',
            f'destination = "{tmp_path}/Downloads/organizados"',
        )
        with pytest.raises(ConfigError, match="re-processing its own output"):
            parse_config(source)

    def test_template_without_extension_is_rejected(self, tmp_path: Path) -> None:
        source = minimal(
            tmp_path,
            extra='\n[naming]\ntemplate = "{date}__{slug}"\n',
        )
        with pytest.raises(ConfigError, match=r"must include \{ext\}"):
            parse_config(source)

    def test_template_with_an_unknown_field_lists_the_valid_ones(self, tmp_path: Path) -> None:
        source = minimal(
            tmp_path,
            extra='\n[naming]\ntemplate = "{data}__{slug}{ext}"\n',
        )
        with pytest.raises(ConfigError) as caught:
            parse_config(source)

        message = str(caught.value)
        assert "data" in message
        assert "category" in message, "the error must list the fields that do exist"

    def test_bad_slug_explains_the_format(self, tmp_path: Path) -> None:
        source = minimal(tmp_path).replace('slug = "nf"', 'slug = "Notas Fiscais"')
        with pytest.raises(ConfigError) as caught:
            parse_config(source)
        assert "lowercase" in str(caught.value)

    def test_several_problems_are_all_reported(self, tmp_path: Path) -> None:
        source = minimal(tmp_path).replace('mode = "shadow"', 'mode = "invalido"')
        source = source.replace('label = "Notas fiscais"', 'rotulo = "Notas fiscais"')

        with pytest.raises(ConfigError) as caught:
            parse_config(source)

        message = str(caught.value)
        assert message.startswith("3 problem(s)"), message


class TestExtractSection:
    """The `[extract]` limits, and the messages a wrong one produces."""

    def test_the_defaults_are_what_the_documentation_says(self, tmp_path: Path) -> None:
        section = parse_config(minimal(tmp_path)).extract
        assert section.enabled is True
        assert section.max_input_size_mb == 64
        assert section.timeout_seconds == 10.0
        assert section.max_chars == 4000
        assert section.pdf_max_pages == 2
        assert section.image_include_gps is False
        assert section.allow_plugins is False
        assert section.disabled_extractors == ()

    def test_sizes_are_derived_rather_than_written_twice(self, tmp_path: Path) -> None:
        section = parse_config(minimal(tmp_path)).extract
        assert section.max_input_bytes == 64 * 1024 * 1024
        assert section.max_output_bytes == 8 * 1024 * 1024
        assert section.max_memory_bytes == 512 * 1024 * 1024
        assert section.max_member_bytes == 4 * 1024 * 1024

    def test_values_can_be_overridden(self, tmp_path: Path) -> None:
        extra = "\n[extract]\nmax_chars = 1000\npdf_max_pages = 5\nallow_plugins = true\n"
        section = parse_config(minimal(tmp_path, extra=extra)).extract
        assert section.max_chars == 1000
        assert section.pdf_max_pages == 5
        assert section.allow_plugins is True

    def test_a_number_out_of_range_explains_the_range(self, tmp_path: Path) -> None:
        """The first section where a wrong number is plausible, not a typo."""
        extra = "\n[extract]\nmax_chars = 0\n"
        with pytest.raises(ConfigError) as caught:
            parse_config(minimal(tmp_path, extra=extra))
        message = str(caught.value)
        assert "max_chars" in message
        assert "at least 200" in message

    def test_an_upper_bound_is_explained_too(self, tmp_path: Path) -> None:
        extra = "\n[extract]\ntimeout_seconds = 9999\n"
        with pytest.raises(ConfigError, match="at most 120"):
            parse_config(minimal(tmp_path, extra=extra))

    def test_a_zero_bound_is_explained(self, tmp_path: Path) -> None:
        extra = "\n[extract]\npdf_max_pages = 0\n"
        with pytest.raises(ConfigError, match="greater than 0"):
            parse_config(minimal(tmp_path, extra=extra))

    def test_an_unknown_key_is_a_typo_rather_than_a_setting(self, tmp_path: Path) -> None:
        extra = "\n[extract]\nmax_charss = 1000\n"
        with pytest.raises(ConfigError, match="does not know this key"):
            parse_config(minimal(tmp_path, extra=extra))

    def test_the_output_budget_can_always_reach_the_character_ceiling(self, tmp_path: Path) -> None:
        """Guaranteed by the bounds, so there is no validator to trip."""
        extra = "\n[extract]\nmax_chars = 32000\nmax_output_size_mb = 1\n"
        section = parse_config(minimal(tmp_path, extra=extra)).extract
        assert section.max_output_bytes >= section.max_chars * 4


class TestClassifySection:
    """The `[classify]` section, and the two things it refuses."""

    def test_it_is_off_by_default(self, tmp_path: Path) -> None:
        """A feature that reads your documents is switched on deliberately."""
        section = parse_config(minimal(tmp_path)).classify
        assert section.enabled is False

    def test_the_defaults_are_what_the_documentation_says(self, tmp_path: Path) -> None:
        section = parse_config(minimal(tmp_path)).classify
        assert section.provider == "local"
        assert section.model == "qwen2.5:7b"
        assert section.host == "http://127.0.0.1:11434"
        assert section.timeout_seconds == 120.0
        assert section.confidence_threshold == 0.6
        assert section.cache is True

    def test_values_can_be_overridden(self, tmp_path: Path) -> None:
        extra = '\n[classify]\nenabled = true\nmodel = "gemma3:4b"\nconfidence_threshold = 0.8\n'
        section = parse_config(minimal(tmp_path, extra=extra)).classify
        assert section.enabled is True
        assert section.model == "gemma3:4b"
        assert section.confidence_threshold == 0.8

    def test_a_local_provider_pointed_at_another_machine_is_refused(self, tmp_path: Path) -> None:
        """Otherwise excerpts cross the network under a name that says they do not."""
        extra = '\n[classify]\nhost = "http://192.168.1.50:11434"\n'
        with pytest.raises(ConfigError, match="not this machine"):
            parse_config(minimal(tmp_path, extra=extra))

    def test_localhost_by_name_is_accepted(self, tmp_path: Path) -> None:
        extra = '\n[classify]\nhost = "http://localhost:11434"\n'
        assert parse_config(minimal(tmp_path, extra=extra)).classify.host.endswith("11434")

    def test_a_host_that_is_not_http_is_refused(self, tmp_path: Path) -> None:
        extra = '\n[classify]\nhost = "127.0.0.1:11434"\n'
        with pytest.raises(ConfigError, match="http://"):
            parse_config(minimal(tmp_path, extra=extra))

    def test_a_provider_that_does_not_exist_is_refused(self, tmp_path: Path) -> None:
        extra = '\n[classify]\nprovider = "openai"\n'
        with pytest.raises(ConfigError, match="local"):
            parse_config(minimal(tmp_path, extra=extra))

    def test_a_threshold_outside_zero_to_one_is_refused(self, tmp_path: Path) -> None:
        extra = "\n[classify]\nconfidence_threshold = 1.5\n"
        with pytest.raises(ConfigError, match="at most 1"):
            parse_config(minimal(tmp_path, extra=extra))

    def test_an_unknown_key_is_a_typo(self, tmp_path: Path) -> None:
        extra = "\n[classify]\nmodell = 3\n"
        with pytest.raises(ConfigError, match="does not know this key"):
            parse_config(minimal(tmp_path, extra=extra))


class TestTheRemoteProvider:
    """`local` is a promise and is enforced strictly; `remote` is a warning
    and is allowed to be over-cautious.  That asymmetry is the design."""

    def test_https_to_a_real_host_is_accepted(self, tmp_path: Path) -> None:
        extra = '\n[classify]\nprovider = "remote"\nhost = "https://api.example.com/v1"\n'
        section = parse_config(minimal(tmp_path, extra=extra)).classify
        assert section.provider == "remote"

    def test_plaintext_to_another_machine_is_refused(self, tmp_path: Path) -> None:
        """The excerpt and the API key would both cross the network in clear."""
        extra = '\n[classify]\nprovider = "remote"\nhost = "http://api.example.com/v1"\n'
        with pytest.raises(ConfigError, match="not https"):
            parse_config(minimal(tmp_path, extra=extra))

    def test_plaintext_to_loopback_is_allowed(self, tmp_path: Path) -> None:
        """A local vLLM behind an OpenAI-compatible API is a real deployment.

        Calling it remote costs it consent and forced redaction, which is
        stricter than the truth rather than looser — so it is permitted.
        """
        extra = '\n[classify]\nprovider = "remote"\nhost = "http://127.0.0.1:8000/v1"\n'
        assert parse_config(minimal(tmp_path, extra=extra)).classify.provider == "remote"

    def test_resemblance_with_a_host_elsewhere_is_refused(self, tmp_path: Path) -> None:
        """The embedding model is asked at `host`, and it is always local."""
        extra = (
            '\n[classify]\nprovider = "remote"\nhost = "https://api.example.com/v1"\n'
            "neighbours = true\n"
        )
        with pytest.raises(ConfigError, match="on this machine") as failure:
            parse_config(minimal(tmp_path, extra=extra))
        assert "neighbours = false" in str(failure.value)

    def test_refusing_resemblance_does_not_repeat_the_host(self, tmp_path: Path) -> None:
        extra = (
            '\n[classify]\nprovider = "remote"\n'
            'host = "https://ana:made-up-password@api.example.com/v1"\nneighbours = true\n'
        )
        with pytest.raises(ConfigError) as failure:
            parse_config(minimal(tmp_path, extra=extra))
        assert "made-up-password" not in str(failure.value)

    def test_resemblance_with_a_remote_provider_here_is_accepted(self, tmp_path: Path) -> None:
        extra = (
            '\n[classify]\nprovider = "remote"\nhost = "http://127.0.0.1:8000/v1"\n'
            "neighbours = true\n"
        )
        assert parse_config(minimal(tmp_path, extra=extra)).classify.neighbours is True

    def test_a_host_elsewhere_without_resemblance_is_accepted(self, tmp_path: Path) -> None:
        extra = (
            '\n[classify]\nprovider = "remote"\nhost = "https://api.example.com/v1"\n'
            "neighbours = false\n"
        )
        assert parse_config(minimal(tmp_path, extra=extra)).classify.neighbours is False

    @pytest.mark.parametrize("name", ["x:cloud", "x:20b-cloud", "X:Cloud", "usuario/x:CLOUD "])
    @pytest.mark.parametrize(
        "section",
        [
            'provider = "local"\nmodel = "{name}"\n',
            'provider = "local"\nneighbours = true\nembedding_model = "{name}"\n',
            'provider = "remote"\nhost = "http://127.0.0.1:8000/v1"\n'
            'neighbours = true\nembedding_model = "{name}"\n',
        ],
        ids=["model", "embedding", "embedding-remote"],
    )
    def test_a_model_named_as_running_on_ollamas_servers_is_refused(
        self, tmp_path: Path, section: str, name: str
    ) -> None:
        extra = "\n[classify]\n" + section.format(name=name)
        with pytest.raises(ConfigError, match="runs on Ollama's servers") as failure:
            parse_config(minimal(tmp_path, extra=extra))
        assert "choose a model that runs here" in str(failure.value)

    @pytest.mark.parametrize(
        "name", ["cloudy:7b", "cloud-tools:7b", "usuario/cloud", "cloud", "x-cloud", "x:cloudy"]
    )
    def test_a_name_that_only_mentions_a_cloud_is_accepted(self, tmp_path: Path, name: str) -> None:
        extra = f'\n[classify]\nmodel = "{name}"\nneighbours = true\nembedding_model = "{name}"\n'
        section = parse_config(minimal(tmp_path, extra=extra)).classify
        assert (section.model, section.embedding_model) == (name, name)

    def test_a_cloud_model_is_only_refused_where_it_would_be_used_as_local(
        self, tmp_path: Path
    ) -> None:
        """A remote provider is redacted and consented to, whatever the name."""
        extra = (
            '\n[classify]\nprovider = "remote"\nhost = "https://api.example.com/v1"\n'
            'model = "x:cloud"\nembedding_model = "x:cloud"\n'
        )
        assert parse_config(minimal(tmp_path, extra=extra)).classify.model == "x:cloud"

    def test_leaving_the_host_at_the_ollama_default_is_refused(self, tmp_path: Path) -> None:
        """It means one key was changed and the other was forgotten."""
        extra = '\n[classify]\nprovider = "remote"\n'
        with pytest.raises(ConfigError, match="still the local default"):
            parse_config(minimal(tmp_path, extra=extra))

    @pytest.mark.parametrize("provider", ["local", "remote"])
    @pytest.mark.parametrize(
        "host",
        [
            "https://usuario:segredo@api.example.com/v1",
            "http://localhost:segredo@example.com",
            "https://segredo@api.example.com/v1",
            "https://usuario:segredo/1#2@api.example.com",
            "HTTPS://usuario:segredo@api.example.com/v1",
            "usuario:segredo@api.example.com",
        ],
    )
    def test_a_host_with_credentials_is_refused_without_repeating_them(
        self, tmp_path: Path, provider: str, host: str
    ) -> None:
        """The host is printed and recorded, so a password in it would be too."""
        extra = f'\n[classify]\nprovider = "{provider}"\nhost = "{host}"\n'
        with pytest.raises(ConfigError, match="api_key_env") as refused:
            parse_config(minimal(tmp_path, extra=extra))

        assert "classify.host" in str(refused.value)
        assert "segredo" not in str(refused.value)

    @pytest.mark.parametrize("provider", ["local", "remote"])
    @pytest.mark.parametrize(
        "host",
        [
            "https://api.example.com/v1?key=segredo",
            "https://api.example.com/v1#segredo",
            "http://localhost:11434/?segredo",
            "api.example.com?key=segredo",
        ],
    )
    def test_a_host_with_something_after_the_address_is_refused_without_repeating_it(
        self, tmp_path: Path, provider: str, host: str
    ) -> None:
        extra = f'\n[classify]\nprovider = "{provider}"\nhost = "{host}"\n'
        with pytest.raises(ConfigError, match=r"as in https://api\.example\.com/v1") as refused:
            parse_config(minimal(tmp_path, extra=extra))

        assert "classify.host" in str(refused.value)
        assert "api_key_env" in str(refused.value)
        assert "segredo" not in str(refused.value)

    @pytest.mark.parametrize(
        ("host", "shown"),
        [
            ("https://api.example.com:8443/v1", "https://api.example.com:8443/v1"),
            ("http://[::1]:8000/v1", "http://[::1]:8000/v1"),
            ("https://ana:segredo@api.example.com/v1", "https://api.example.com/v1"),
            ("https://segredo@intranet", "https://intranet"),
            ("https://ana:seg/re@do@intranet/v1", "https://intranet/v1"),
            ("ana:segredo@intranet", "intranet"),
            ("https://api.example.com/v1?key=segredo", "https://api.example.com/v1"),
            ("https://api.example.com/v1#segredo", "https://api.example.com/v1"),
            ("https://ana:segredo@intranet/v1?key=segredo", "https://intranet/v1"),
            ("https://ana:se?gredo@intranet", "https://(not shown)"),
            ("https://api.example.com/v1?key=se@gredo", "https://(not shown)"),
        ],
    )
    def test_an_address_is_shown_without_its_secrets(self, host: str, shown: str) -> None:
        assert printable_host(host) == shown

    @pytest.mark.parametrize("neighbours", ["true", "false"])
    @pytest.mark.parametrize("provider", ["local", "remote"])
    @pytest.mark.parametrize(
        "host",
        [
            "https://http://localhost",
            "http://http://localhost:11434",
            "http://localhost:80.evil.example",
            "http://localhost:x%40evil.example%3A80",
            "http://evil.example%2F:80",
            "http://%6cocalhost:11434",
            "http://[::1%25eth0]:11434",
            "http://localhost:",
            "http://localhost:99999",
            "http://localhost:-1",
            "http://localhost:11434:80",
            "http://[::1]evil.example",
            "http://evil.example[::1]",
            "http://[::1",
            "http://local\\thost:11434",
            "http://localhost :11434",
            "http://localhost\\\\evil.example",
            "http://localhost:11434/a b",
            "http://localhost:11434/v1/é",
            "https://a..example",
            "http://",
            "http:///v1",
        ],
    )
    def test_a_host_that_is_not_a_usable_address_is_refused(
        self, tmp_path: Path, provider: str, host: str, neighbours: str
    ) -> None:
        """Refused here, because later it is a traceback or another machine."""
        extra = (
            f'\n[classify]\nprovider = "{provider}"\nhost = "{host}"\nneighbours = {neighbours}\n'
        )
        with pytest.raises(ConfigError, match="not a usable address") as refused:
            parse_config(minimal(tmp_path, extra=extra))

        assert "classify.host" in str(refused.value)
        assert "evil" not in str(refused.value)
        assert "11434" not in str(refused.value)

    @pytest.mark.parametrize("provider", ["local", "remote"])
    @pytest.mark.parametrize(
        "server", ["::1", "::1:11434", "2001:db8::7", "2001:db8:0:0:0:0:0:7:8443"]
    )
    def test_ipv6_without_brackets_is_refused_with_the_right_form(
        self, tmp_path: Path, provider: str, server: str
    ) -> None:
        extra = f'\n[classify]\nprovider = "{provider}"\nhost = "https://{server}/v1"\n'
        with pytest.raises(ConfigError, match="not a usable address") as refused:
            parse_config(minimal(tmp_path, extra=extra))

        assert "write IPv6 in brackets, as in http://[::1]:11434" in str(refused.value)
        assert "2001" not in str(refused.value)

    @pytest.mark.parametrize("path", ["", "/", "/v1", "/ana%40exemplo/v1"])
    @pytest.mark.parametrize(
        "server",
        ["127.0.0.1", "localhost", "LOCALHOST", "LocalHost:11434", "[::1]", "[::1]:11434"],
    )
    def test_every_spelling_of_this_machine_is_local(
        self, tmp_path: Path, server: str, path: str
    ) -> None:
        """And the connection really goes there: `urllib` reads the same name."""
        host = f"http://{server}{path}"
        extra = f'\n[classify]\nprovider = "local"\nhost = "{host}"\n'
        assert parse_config(minimal(tmp_path, extra=extra)).classify.host == host

        request = urllib.request.Request(f"{host}/api/chat")
        connection = http.client.HTTPConnection(request.host)
        assert connection.host.lower() in {"127.0.0.1", "localhost", "::1"}

    @pytest.mark.parametrize(
        "host",
        [
            "http://localhost.evil.example",
            "http://127.0.0.1.evil.example:11434",
            "http://evil.example/localhost",
            "http://evil.example#localhost",
            "http://evil.example?localhost:80",
            "http://ｌocalhost",  # noqa: RUF001 — a full-width letter
            "http://127.0.0.2",
        ],
    )
    def test_a_name_that_only_resembles_this_machine_is_not_local(
        self, tmp_path: Path, host: str
    ) -> None:
        extra = f'\n[classify]\nprovider = "local"\nhost = "{host}"\n'
        with pytest.raises(ConfigError, match=r"classify"):
            parse_config(minimal(tmp_path, extra=extra))

    @pytest.mark.parametrize(
        "host",
        [
            "https://api.example.com",
            "https://api.example.com:8443/v1",
            "https://api.example.com/ana%40exemplo/v1",
            "https://my_gateway.example/v1",
            "https://modelo-açaí.example/v1",
            "https://[2001:db8::1]:8443/v1",
        ],
    )
    def test_an_ordinary_remote_address_is_accepted(self, tmp_path: Path, host: str) -> None:
        extra = f'\n[classify]\nprovider = "remote"\nhost = "{host}"\n'
        assert parse_config(minimal(tmp_path, extra=extra)).classify.host == host

    @pytest.mark.parametrize("provider", ["local", "remote"])
    @pytest.mark.parametrize(
        ("server", "written_as"),
        [
            ("例え.invalid", "xn--r8jz45g.invalid"),
            ("модель.invalid:8443", "xn--d1acsbk1g.invalid"),
        ],
    )
    def test_a_server_name_the_request_cannot_carry_is_refused_with_the_one_it_can(
        self, tmp_path: Path, provider: str, server: str, written_as: str
    ) -> None:
        extra = f'\n[classify]\nprovider = "{provider}"\nhost = "https://{server}/v1"\n'
        with pytest.raises(ConfigError, match=f"write that name as {written_as}") as refused:
            parse_config(minimal(tmp_path, extra=extra))
        assert "classify.host" in str(refused.value)

        extra = f'\n[classify]\nprovider = "remote"\nhost = "https://{written_as}/v1"\n'
        assert parse_config(minimal(tmp_path, extra=extra)).classify.host.endswith("invalid/v1")

    def test_the_key_variable_is_a_name_not_a_key(self, tmp_path: Path) -> None:
        extra = '\n[classify]\napi_key_env = "sk-not-a-variable-name"\n'
        with pytest.raises(ConfigError, match="api_key_env"):
            parse_config(minimal(tmp_path, extra=extra))

    def test_the_default_variable_is_what_the_documentation_says(self, tmp_path: Path) -> None:
        assert parse_config(minimal(tmp_path)).classify.api_key_env == "ORDO_API_KEY"


class TestPrivacySection:
    """One key a person can differ on, and the ones they cannot."""

    def test_the_local_provider_is_not_redacted_by_default(self, tmp_path: Path) -> None:
        """Redaction costs signal, and buys nothing for a model on this machine."""
        assert parse_config(minimal(tmp_path)).privacy.redact_local is False

    def test_reasoning_is_kept_by_default(self, tmp_path: Path) -> None:
        assert parse_config(minimal(tmp_path)).privacy.keep_reasoning is True

    def test_both_can_be_turned_around(self, tmp_path: Path) -> None:
        extra = "\n[privacy]\nredact_local = true\nkeep_reasoning = false\n"
        section = parse_config(minimal(tmp_path, extra=extra)).privacy
        assert section.redact_local is True
        assert section.keep_reasoning is False

    def test_there_is_no_way_to_switch_off_a_detector(self, tmp_path: Path) -> None:
        """It would empty the only promise this section makes."""
        extra = '\n[privacy]\ndisabled_detectors = ["cpf"]\n'
        with pytest.raises(ConfigError, match="does not know this key"):
            parse_config(minimal(tmp_path, extra=extra))

    def test_retention_is_enforced_by_default(self, tmp_path: Path) -> None:
        assert parse_config(minimal(tmp_path)).journal.enforce_retention is True


class TestLoadFromDisk:
    def test_loads_an_existing_file(self, tmp_path: Path) -> None:
        path = tmp_path / "config.toml"
        path.write_text(minimal(tmp_path), encoding="utf-8")
        assert isinstance(load_config(path), Config)

    def test_missing_file_points_at_init(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigError, match="ordo init"):
            load_config(tmp_path / "ausente.toml")

    def test_error_message_names_the_file(self, tmp_path: Path) -> None:
        path = tmp_path / "config.toml"
        path.write_text(minimal(tmp_path).replace('mode = "shadow"', 'mode = "x"'), "utf-8")

        with pytest.raises(ConfigError) as caught:
            load_config(path)

        assert str(path) in str(caught.value)
