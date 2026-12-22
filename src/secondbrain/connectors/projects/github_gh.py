"""Read a permitted organization's ProjectV2 issue cards through an existing gh login."""
from __future__ import annotations

import json
import os
import subprocess

from ...extractors.framework import instant
from ..core.contracts import Binding, Page, Record, require


def graphql(query, variables):
    # No shell, GraphQL fragments, URLs or options from an instance. Pin the host.
    env = {**os.environ, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"}
    for key in ("GH_DEBUG", "GH_FORCE_TTY", "GH_HOST"):
        env.pop(key, None)
    process = subprocess.run(["gh", "api", "--hostname", "github.com", "graphql", "--input", "-"],
                             input=json.dumps({"query": query, "variables": variables}), text=True,
                             capture_output=True, timeout=60, env=env)
    require(not process.returncode and len(process.stdout) <= 8_000_000)
    reply = json.loads(process.stdout)
    require(isinstance(reply, dict) and not reply.get("errors") and isinstance(reply.get("data"), dict))
    return reply["data"]


def project_query(fields):
    parameters = "".join(f", $name{i}: String!" for i in range(len(fields)))
    checks = " ".join(f"field{i}: field(name:$name{i}) {{ ... on ProjectV2FieldCommon {{ name }} }}"
                      for i in range(len(fields)))
    values = " ".join(f"f{i}: fieldValueByName(name:$name{i}) " + """{
        ... on ProjectV2ItemFieldTextValue { text }
        ... on ProjectV2ItemFieldDateValue { date }
        ... on ProjectV2ItemFieldNumberValue { number }
        ... on ProjectV2ItemFieldSingleSelectValue { name }
        ... on ProjectV2ItemFieldIterationValue { title }
    }""" for i in range(len(fields)))
    return ("query($org:String!, $number:Int!, $q:String!, $after:String" + parameters + """) {
        organization(login:$org) {
          projectV2(number:$number) {
            """ + checks + """
            items(first:25, after:$after, query:$q) {
              pageInfo { hasNextPage endCursor }
              nodes {
                updatedAt
                """ + values + """
                content { __typename ... on Issue { id number title url state updatedAt } }
              }
            }
          }
        }
    }""")


def project_page(request):
    org, number = request.container.split("/")
    variables = {"org": org, "number": int(number), "q": request.query, "after": request.cursor}
    variables.update({f"name{i}": name for i, name in enumerate(request.fields)})
    data = graphql(project_query(request.fields), variables)
    board = data["organization"]["projectV2"]
    for i, name in enumerate(request.fields):
        require((board[f"field{i}"] or {}).get("name") == name)
    items = board["items"]
    require(isinstance(items["nodes"], list))
    rows = []
    for item in items["nodes"]:
        issue = item["content"]
        require(issue and issue["__typename"] != "RedactedProjectV2Item")
        if issue["__typename"] in ("DraftIssue", "PullRequest"):
            continue
        require(issue["__typename"] == "Issue" and issue["url"].startswith("https://github.com/"))
        lines = [f"#{issue['number']} {issue['title']} ({issue['state']})"]
        for i, name in enumerate(request.fields):
            field = item[f"f{i}"]
            if field is not None:
                require(isinstance(field, dict) and len(field) == 1)
                lines.append(f"{name}: {next(iter(field.values()))}")
        modified = max(instant(item["updatedAt"]), instant(issue["updatedAt"]))
        rows.append(Record(issue["id"], modified, issue["url"], "\n".join(lines)))
    info = items["pageInfo"]
    require(type(info["hasNextPage"]) is bool)
    cursor = info["endCursor"] if info["hasNextPage"] else None
    require(not info["hasNextPage"] or cursor)
    return Page(rows, cursor)


def github(login, boards):
    """The allowed unit is the entire board, including issues in other repositories."""
    def read(request):
        if request.cursor is None:
            data = graphql("query { viewer { login } }", {})
            require((data.get("viewer") or {}).get("login") == login)
        return project_page(request)

    return Binding("github-gh", frozenset(boards), read, full=True)
