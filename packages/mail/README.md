# Optional Mail reader

For one manually selected `.eml`, follow [the local file import guide](../../docs/collectors.md#optional-mail-package). The reader only extracts the plain body. It does not open a mail session.

## Authorized account adapter

Install the matching Memini worker and `memini_collector_mail` wheels into
one private virtual environment. Installing the module opens no account,
registers no credentials and schedules no job. To develop from the root run
`python -m pip install -e . -e packages/mail` and
`python -m pytest packages/mail/tests`.

An operator supplies a read-only session context manager, a policy callback
and one ID per account. Example for a fictional station, using a local
`station` module that only the installation owns.

```python
from memini_collector_mail import account, register
from secondbrain.extractors.runner import main
from station import open_station_mail, select_observation

readers = {"polar": account(open_station_mail, select_observation)}
raise SystemExit(main(adapters={"mail": register(readers)}))
```

```yaml
version: 1
extractors:
  - {id: polar, type: api-polling, adapter: mail, enabled: false}
```

Invoke this launcher with `--config readers.yaml validate`. Previewing a
custom reader requires `preview polar --allow-external` and can read real
mail even if publication is disabled. Review permissions before trying it.
Enable the entry and run `run polar` only after review. Keep each ID tied to
one account. No module name in YAML can load executable code.

The factory yields a session with `get(url, params=..., timeout=...)`,
returning responses with `status_code`, `raise_for_status()` and `json()`.
Provide access to Gmail message list and detail only. No account login,
external model or credential storage is built in. The selector receives
the subject, text and observation date. Treat these as sensitive untrusted
input. Apply filters locally before any inference. Return a tuple of kind
and publishable fact, or `None` to skip. Set `mailbox` to the Gmail account
index used in references.

Calendar access is separate and off by default. Setting `calendar_days`
from 1 through 90 explicitly enables primary Calendar reads with that
initial lookahead. Calendar events publish titles, status and times directly
without going through the mail selector. Only grant this access when that
policy is appropriate. Mail and Calendar advance one checkpoint together.
Disable and remove the launcher binding before uninstalling. Leave the Raw
prefix and checkpoint intact if resuming later.
