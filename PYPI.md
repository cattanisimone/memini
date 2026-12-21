# Memini

Memini keeps notes in Git and turns them into a searchable wiki with citations.
You can read it in a local browser or connect an assistant over MCP.

## Try it locally

On macOS or Linux, install Git, [uv](https://docs.astral.sh/uv/) and Node.js 22+.
In a new installation, run

```sh
uv tool install --python 3.12 'memini-workbench[local]'
memini init --local
memini doctor --local --query Aurora
memini local ui
```

With the default sample enabled, the check retrieves a fictional note.
Open [the viewer](http://127.0.0.1:8787/) while the last command runs.
Local word search works without cloud credentials or a model download.

## Choose what to import

Text, WhatsApp text excerpts, ChatGPT conversation exports and plain email
bodies ship together. Each reader starts disabled for a new instance.
Choose one file at a time. Preview reports the character count.
Run saves the note and Dreamer publishes it to your local wiki.

```sh
memini collectors list
memini collectors enable mail
memini collectors preview mail example.eml
# After reviewing your file
memini collectors run mail example.eml
memini collectors disable mail
memini local dream
```

Importing a file grants no mailbox access and schedules no jobs.
Keep private adapters, credentials and model choices in your instance.

[Local guide](https://github.com/cattanisimone/memini/blob/main/docs/standalone.md) ·
[Hybrid setup](https://github.com/cattanisimone/memini/blob/main/docs/setup.md) ·
[Import limits](https://github.com/cattanisimone/memini/blob/main/docs/collectors.md) ·
[Upgrade from 0.4](https://github.com/cattanisimone/memini/blob/main/docs/releases.md)
