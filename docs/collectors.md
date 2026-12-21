# Import one selected file

For an instance with a different Raw layout, use the [writer callback](instance-extensions.md#use-your-own-raw-writer) to reuse selection and validation.

Use a [local instance](standalone.md). Each reader starts disabled. Enabling one permits manual runs for that instance only. It does not open an account, connect to a network, watch a folder or install a job.

| Reader | Input | What goes into Raw |
| --- | --- | --- |
| `text` | UTF-8 `.txt` or `.md` | One note, including literal Markdown |
| `whatsapp` | A selected UTF-8 `.txt` transcript excerpt | All lines, including other speakers and any identifiers in the excerpt |
| `chatgpt` | One conversation object in a `.json` file, optionally in a one-element array | Visible user text on the current branch, from oldest to newest |
| `mail` | One `.eml` message with a plain body | The plain body, which may contain a signature and quoted replies. Headers and attachments are excluded |

Choose a regular file, up to 2 MiB. The imported text and reader label must fit in one 12,000-character serialized note. Select a smaller excerpt if necessary. A run never truncates an oversized note. Memini stores the extracted text with a reader label, without storing the filename or original file. Keep the original separately if needed.

## First import

Create a fictional text file in a new directory. For another instance add `--root PATH` immediately after `collectors` or `local` on every command.

```sh
memini collectors list
memini collectors enable text
printf '%s\n' 'The Kestrel antenna faces east.' > kestrel.txt
memini collectors preview text kestrel.txt
memini collectors run text kestrel.txt
memini collectors disable text
memini local dream
memini local search Kestrel
```

Preview reads the selected file and returns the character count. Inspect the content yourself before committing it. A run saves one note to Raw. Identical extracted text from the same reader returns the original receipt. Changing the text creates a new note. Disabling a reader prevents later imports and keeps existing evidence and history. Restart the viewer to refresh its list of enabled readers. Rebuild an active vector index with `memini local index` after publication.

For ChatGPT, select a single conversation with a `mapping` and `current_node`. The reader follows parent IDs and takes string parts from visible user messages of type `text`. It ignores assistant messages, other branches and attachments. It rejects a multi-conversation array. For WhatsApp, select a text excerpt you have permission to import. There is no sender filtering or media import.

## Optional Mail package

For an existing local uv tool, record the installed version and [all extras](releases.md#upgrade-or-roll-back-with-uv) first. Add the separate Mail package from the same Git tag. Here the only core extra is `local`.

```sh
memini_version=v0.4.0
uv tool install --reinstall --python 3.12 \
  --with "memini-collector-mail @ git+https://github.com/cattanisimone/memini.git@$memini_version#subdirectory=packages/mail" \
  "memini-workbench[local] @ git+https://github.com/cattanisimone/memini.git@$memini_version"
memini collectors enable mail
memini collectors preview mail example.eml
```

Use `memini collectors run mail example.eml` only after review. Enabling this reader gives no access to a mailbox. [Gmail and Calendar](../packages/mail/README.md) require a separately authorized adapter and policy. Scheduled and custom sources use the existing [extractor framework](extractors.md).
