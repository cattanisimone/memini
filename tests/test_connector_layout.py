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
        for spec in load_instances(GUIDES / family / "examples.yaml").values():
            name = spec.options["access"]["tool_profile"]
            examples.append(name)
            assert f"`{name}`" in guide
            assert spec.type == "source" and spec.adapter == family == profiles[name]["source"]
            assert not spec.enabled and spec.schedule is None
            assert simulate(spec)["models_called"] == 0
    assert sorted(examples) == sorted(profiles)


def test_connector_guide_links_resolve_in_the_checkout():
    guides = [GUIDES.parent / "README.md", *GUIDES.rglob("README.md")]
    for page in guides:
        for link in re.findall(r"\]\(([^)#]+)", page.read_text()):
            if "://" not in link:
                assert (page.parent / link).exists(), (page, link)
