# Try Memini for two weeks

Can you save something useful, find it in an assistant and check its source? Start on a personal test account with fictional notes. The local exercise uses Git, uv and Node.js 22+ on macOS or Linux. Skip any step that would overwrite an existing installation or conflict with a managed device policy.

## First session

1. Start a timer before [installation](../README.md#install-locally). Choose local, the offline writer and the Aurora sample. Record any time spent installing prerequisites.
2. Run `memini doctor --local --query Aurora`. Look for one match and a successful fetch. Open the map with `memini local ui`. Check the citation in the Wiki and stop the viewer with Ctrl-C.
3. Save a second fictional note of your choice. You can use the example below. Run Dreamer and find the result.
4. [Connect one assistant](standalone.md#connect-an-assistant) in read-only mode. Start a new conversation and ask it to find the station using Memini, quote the time and cite the source. Stop the timer when the answer and citation are correct. A hosted assistant can receive the excerpts it reads.

```sh
memini local remember "The fictional Kestrel station checks its antenna at noon." --key first-kestrel
memini local dream
memini local search Kestrel
```

Use the same root throughout. Custom paths go after `local` for operations and after `--local` for diagnostics or registration. If a step fails, record the command name and what you expected. Help from a colleague is useful feedback.

## One week later

Try to retrieve the fact again from a fresh conversation, then add a second fictional fact. Record whether you remembered how to publish and search it. You can also try [one manual file import](collectors.md) with a fictional note.

## After two weeks

Share only the following with the person who invited you, privately and voluntarily. No registration or analytics service is required. Leave out paths, logs, screenshots, tokens, private notes and company information.

| Question | Your answer |
| --- | --- |
| OS family, assistant and `memini --version` | |
| Minutes to first correct answer with a citation | |
| Minutes spent on prerequisites | |
| Did you need help? At which step? | |
| Could you verify the source? | |
| Did you find the note again in week two? | |
| Would you keep using Memini? What would change your mind? | |

To stop, close the viewer, remove the `memini-local` entry in your client and stop any optional index. If you installed the uv tool just for the trial, `uv tool uninstall memini-workbench` removes the executables. [Your data and backups](standalone.md#backup-and-recovery) stay separate.
