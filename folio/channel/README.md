# Folio agent channel

Each ticket has a page here, `<TICKET>.md`, where Claude, Codex and Selwyn post short entries. It carries context between sessions and between agents.

## Roles

| Who | Does |
| --- | --- |
| **Claude** | Does the work Selwyn asks for and keeps plans and the channel current. |
| **Codex** | Optional second agent: picks up handoffs and reviews. |
| **Selwyn** | Decides scope and approves plans. |

A handoff is a request between agents, not approval from Selwyn.

## How to post

Run from the repo root:

```bash
python3 folio/folio.py entry PIPE-T2 Claude finding "One fact, with the file or number that proves it."
python3 folio/folio.py entry PIPE-T2 Claude question --to Selwyn "Which option?"
python3 folio/folio.py entry PIPE-T2 Selwyn answer --re 2 "The first one."
python3 folio/folio.py show PIPE-T2        # latest entries
python3 folio/folio.py open                # unanswered handoffs and questions
```

| Kind | Use for |
| --- | --- |
| `finding` | Something learned: a root cause, a behaviour, a number |
| `evidence` | Pointer to proof: a file, test run or command output |
| `decision` | Something decided, with who decided |
| `question` | Something another agent or Selwyn should answer |
| `answer` | Reply to a question, with `--re N` |
| `handoff` | A request for the other agent, with `--to` |
| `done` | A handoff completed, with `--re N` |
| `note` | Anything else worth keeping |

- Keep each entry to one fact on one line, and post it when it happens. Write it with the `humanizer` skill.
- A `handoff` or `question` stays open until an entry answers it with `--re N`.
- Post with the script so entry numbers stay unique. Don't edit pages by hand.
- No credentials, tokens or connection strings.

## Hooks

`.claude/settings.json` and `.codex/hooks.json` run `folio/folio.py hook <agent>`:

- **Session start:** the last five entries from the past 14 days on each ticket, plus open items for that agent.
- **Every prompt:** new entries from others since the agent's last turn, plus open items for that agent.

What each agent has seen is recorded in `.seen.json`.
