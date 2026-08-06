# Three agents, three permission levels

Drop these into `.claude/agents/` in your repo (project scope) or
`$HOME/.claude/agents/` (user scope, every project). Rename them, cut the
parts that do not apply to your work, and keep the shape.

The shape is the point:

| Role | Can write? | Exists to |
|---|---|---|
| `researcher` | no | find out what is true |
| `builder` | yes | change the code |
| `auditor` | no | check the builder's work |

**The orchestrator is not one of these files.** It is your main session:
it holds the plan, decides scope, and delegates. Keeping the plan out of
the specialists is what lets a builder be told "do exactly this" instead
of guessing at intent.

## Why the auditor cannot edit

Because an agent that can fix what it finds will fix it and report a
clean run. That is not a moral failing, it is the incentive you built.
Take the write tools away and the only thing it can produce is a
finding, which is the only thing you wanted from it anyway.

Same reason the builder does not sign off on its own work, and the same
reason a lane cannot approve its own output.

## Why the tool lists are short

Every tool a subagent has is a tool it can use at 3am with nobody
watching. The researcher has no `Write` and no `Bash` because reading is
the whole job. If a role needs a tool once a month, give it that tool
for that task rather than permanently.

None of these agents may take outward actions: no sending, no posting,
no third-party write APIs, no purchases. That belongs to a human behind a
review gate, and it belongs there even when it is slower.

## Done criteria are mandatory

Every file below ends with a "done" section that a reader could check
without trusting the agent's summary. An agent with a fuzzy finish line
stops when it gets bored, and it always reports success.
