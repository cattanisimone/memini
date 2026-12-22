"""Read grants for authorized agents. The host checks scope before each call."""
from copy import deepcopy
from dataclasses import dataclass

from .contracts import Binding, require


class VerifiedTools:
    """Pin one trusted client's read operations and input schemas.

    discover returns that client's name → inputSchema inventory. The client
    enforces the same restrictions before execution and returns ONE tool receipt.
    A receipt alone cannot prevent an unauthorized request.
    """
    def __init__(self, expected, discover, permit, invoke):
        self.expected = deepcopy(expected)
        self.discover, self.permit, self.invoke = discover, permit, invoke

    def __call__(self, name, args):
        require(name in self.expected and self.expected[name]
                and self.discover().get(name) == self.expected[name])
        require(self.permit(name, deepcopy(args)) is True)
        actual, sent, payload = self.invoke(name, deepcopy(args))
        require(actual == name and sent == args and isinstance(payload, dict)
                and not payload.get("isError") and not payload.get("error"))
        return payload


@dataclass(frozen=True)
class Agent:
    profile: str
    provider: str

    def bind(self, name, containers, read, **grants):
        require(bool(self.profile) and bool(self.provider))
        return Binding(name, frozenset(containers), read, self.profile, self.provider, **grants)
