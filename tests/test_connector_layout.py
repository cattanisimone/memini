"""The integration index, examples and Python readers must agree with the installed catalog."""
from pathlib import Path
import re

from secondbrain.extractors.instances import load_instances
from secondbrain.extractors.source_catalog import catalog
from secondbrain.extractors.sources import simulate

ROOT = Path(__file__).resolve().parents[1]
GUIDES = ROOT / "integrations/connectors"


def test_every_profile_has_a_discoverable_disabled_example():
    index = (GUIDES.parent / "README.md").read_text()
    profiles = {p["id"]: p for p in catalog()}
    examples = []
    for family in {p["source"] for p in profiles.values()}:
        assert f"(connectors/{family}/)" in index
        guide = (GUIDES / family / "README.md").read_text()
        assert "(examples.yaml)" in guide
        assert f"(../../../src/secondbrain/connectors/{family}/" in guide
        for spec in load_instances(GUIDES / family / "examples.yaml").values():
            name = spec.options["access"]["tool_profile"]
            examples.append(name)
            assert f"`{name}`" in guide
            assert spec.type == "source" and spec.adapter == family == profiles[name]["source"]
            assert not spec.enabled and spec.schedule is None
            assert simulate(spec)["models_called"] == 0
    assert sorted(examples) == sorted(profiles)


def test_connector_guide_links_resolve_in_the_checkout():
    guides = [GUIDES.parent / "README.md", *GUIDES.rglob("README.md"),
              ROOT / "src/secondbrain/connectors/README.md"]
    for page in guides:
        for link in re.findall(r"\]\(([^)#]+)", page.read_text()):
            if "://" not in link:
                assert (page.parent / link).exists(), (page, link)


def test_original_launcher_and_new_connector_imports_share_one_contract():
    from secondbrain.connectors import catalog as current
    from secondbrain.connectors.core import agents, collection, contracts
    from secondbrain.extractors import source_agents, source_catalog, sources

    assert source_catalog.PROFILES is current.PROFILES
    assert source_catalog.example is current.example
    assert source_catalog.validate is current.validate
    assert source_agents.Agent is agents.Agent
    assert source_agents.VerifiedTools is agents.VerifiedTools
    for name in ("Request", "Record", "Page", "Binding", "Model"):
        assert getattr(sources, name) is getattr(contracts, name)
    assert sources.source_collector is collection.source_collector
    assert sources.simulate is collection.simulate


def test_instance_readers_use_the_same_factories_after_reorganization():
    from secondbrain.connectors.ai.agent import conversations
    from secondbrain.connectors.calendar.google import event_record
    from secondbrain.connectors.chat.slack import slack_search
    from secondbrain.connectors.mail.gmail import message_record
    from secondbrain.connectors.meetings.agent import AgendaEvent, NoteRef, meetings
    from secondbrain.connectors.projects.github_gh import github
    from secondbrain.connectors.providers.google import google_api, google_mcp
    from secondbrain.connectors.providers.microsoft import work_iq
    from secondbrain.extractors import source_agents, source_github, source_google

    assert source_agents.slack_search is slack_search
    assert source_agents.AgendaEvent is AgendaEvent
    assert source_agents.NoteRef is NoteRef
    assert source_agents.meetings is meetings
    assert source_agents.conversations is conversations
    assert source_agents.work_iq is work_iq
    assert source_github.github is github
    assert source_google.google_api is google_api
    assert source_google.google_mcp is google_mcp
    assert source_google.event_record is event_record
    assert source_google.message_record is message_record


def test_file_imports_and_combined_mail_account_keep_their_public_api(tmp_path):
    import memini_collector_mail as previous_mail
    from secondbrain import collectors
    from secondbrain.connectors.ai.chatgpt_export import chat_text
    from secondbrain.connectors.files import imports
    from secondbrain.connectors.mail import account, eml

    assert previous_mail.exported_note is eml.exported_note
    assert previous_mail.account is account.account
    assert previous_mail.register is account.register
    assert collectors.chat_text is chat_text
    assert collectors.CATALOG is imports.CATALOG
    assert collectors.import_selected is imports.import_selected
    sample = tmp_path / "note.eml"
    sample.write_bytes(b"Subject: Sample\n\nOrbit")
    receipts = [api.import_selected("mail", sample, enabled=True, writer=lambda key, data: (key, data))
                for api in (collectors, imports)]
    assert receipts[0] == receipts[1]
    assert receipts[0][1] == {"text": "Imported from mail\n\nOrbit"}
