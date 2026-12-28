"""Public MCP discovery checks use synthetic descriptors and never call a gateway."""
import pytest

from scripts.check_mcp import check_tools


def descriptor(name, scope):
    schemes = [{"type": "oauth2", "scopes": [scope]}]
    return {"name": name, "securitySchemes": schemes, "_meta": {"securitySchemes": schemes},
            "annotations": {"readOnlyHint": name != "capture", "destructiveHint": False,
                            "idempotentHint": True, "openWorldHint": name.startswith("project_")}}


def test_smoke_checks_optional_projects_and_all_four_types(monkeypatch):
    monkeypatch.delenv("BRAIN_EXPECT_IDEAS", raising=False)
    base = [descriptor(name, "brain:read") for name in ("search", "fetch", "context", "changes", "explain")]
    base.append(descriptor("capture", "brain:capture"))
    assert len(check_tools(base)) == 6
    projects = [descriptor("project_" + action, "brain:read") for action in ("list", "tree", "history", "fetch")]
    assert len(check_tools(base + projects)) == 10
    for invalid in [base + projects[:1], base + [base[0]], base + [descriptor("idea_comment", "brain:ideas")]]:
        with pytest.raises(RuntimeError):
            check_tools(invalid)
    for hint in list(projects[0]["annotations"]):
        original = projects[0]["annotations"].pop(hint)
        with pytest.raises(RuntimeError, match="boolean"):
            check_tools(base + projects)
        projects[0]["annotations"][hint] = 1
        with pytest.raises(RuntimeError, match="boolean"):
            check_tools(base + projects)
        projects[0]["annotations"][hint] = original
    projects[0]["_meta"]["securitySchemes"] = []
    with pytest.raises(RuntimeError, match="OAuth"):
        check_tools(base + projects)
