"""Narrow authentication and terminal quota signals for the subscription CLIs."""
import json
import os
import re
import subprocess


def claude_only():
    """Require both explicit choices. Never infer a provider from a connector."""
    return (os.getenv("BRAIN_DREAM_PROVIDER", "").lower() == "claude"
            and os.getenv("BRAIN_DREAM_MODEL") in ("opus", "sonnet", "haiku"))


def subscription_environment():
    # Keep the host's subscription login (HOME), PATH, and a narrow set of
    # OS/locale settings. Never give GitHub/DB tokens to the model process.
    allowed = ("HOME", "PATH", "USER", "LOGNAME", "LANG", "LC_ALL", "TERM",
               "TMPDIR", "XDG_CONFIG_HOME", "CODEX_HOME", "CLAUDE_CONFIG_DIR")
    return {key: os.environ[key] for key in allowed if key in os.environ}


class SubscriptionQuotaExhausted(RuntimeError):
    """Codex stopped this turn because its ChatGPT usage window is exhausted."""


# Codex exec serializes only a message in turn.failed.error. Match the upstream
# UsageLimitReachedError formatter, including its retry time. Workspace spend caps,
# model entitlements, route overload and API credit errors have different formats.
# https://github.com/openai/codex/blob/4a7cc49/codex-rs/protocol/src/error.rs#L872-L985
_RETRY_TIME = r"(?:[A-Z][a-z]{2} \d{1,2}(?:st|nd|rd|th), \d{4} )?\d{1,2}:\d{2} [AP]M"
_USAGE_LIMIT = re.compile(
    r"You['’]ve hit your usage limit\. (?:Try again |"
    r"(?:Visit |Upgrade to Pro \(https://chatgpt\.com/explore/pro\), visit )"
    r"https://chatgpt\.com/settings/usage to purchase more credits or try again )"
    rf"(?:later|at {_RETRY_TIME})\."
)


def codex_exhausted(stdout):
    """Accept only the final provider failure event, never model text or stderr."""
    lines = stdout.rstrip().rsplit("\n", 1)
    try:
        event = json.loads(lines[-1])
    except (ValueError, RecursionError):
        return False
    if not isinstance(event, dict) or event.get("type") != "turn.failed":
        return False
    error = event.get("error")
    if not isinstance(error, dict):
        return False
    message = error.get("message")
    # Some wrappers also expose app-server's broader discriminator. A different
    # discriminator conflicts with a subscription-window failure. The code alone
    # also covers disallowed models and API billing and cannot authorize fallback.
    for field in ("codexErrorInfo", "codex_error_info"):
        if field in error and error[field] != "usageLimitExceeded":
            return False
    return isinstance(message, str) and _USAGE_LIMIT.fullmatch(message) is not None


def require_codex_subscription(workdir, env, timeout):
    """Refuse a non-subscription profile before Codex's forced-login policy can sign it out."""
    check = subprocess.run(["codex", "login", "status"], cwd=workdir, env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=min(timeout, 20), check=False)
    # The CLI writes its login method to stderr. Other methods may print masked keys.
    lines = check.stderr.splitlines()
    if check.returncode or not lines or lines[-1] != "Logged in using ChatGPT":
        raise RuntimeError("Codex requires a stored ChatGPT subscription login")


CLAUDE_SETTINGS = '{"forceLoginMethod":"claudeai","disableAllHooks":true,"fastMode":false}'
CLAUDE_BASE = ["claude", "--safe-mode", "--settings", CLAUDE_SETTINGS]


def require_claude_subscription(workdir, env, timeout):
    """Verify the keychain login before giving Claude any raw or wiki material."""
    check = subprocess.run([*CLAUDE_BASE, "auth", "status"], cwd=workdir, env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=min(timeout, 20), check=False)
    try:
        status = json.loads(check.stdout)
    except (ValueError, RecursionError):
        status = None
    if (check.returncode or not isinstance(status, dict)
            or status.get("loggedIn") is not True or status.get("authMethod") != "claude.ai"
            or status.get("apiProvider") != "firstParty"
            or status.get("subscriptionType") not in ("pro", "max", "ultra", "team", "enterprise")
            or status.get("apiKeySource") not in (None, "none")):
        raise RuntimeError("Claude Code requires a stored, paid Claude.ai subscription login")
