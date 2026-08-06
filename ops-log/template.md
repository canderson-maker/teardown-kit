# The ops log

One append-only markdown file per system. Newest entry at the top. The
agent writes it, you read it, and neither of you rewrites history.

This is the cheapest habit in the kit and the one that pays for the
others. When the machine has been running unattended for six weeks, the
log is the only witness.

## Three rules

**1. Every entry is dated, and the date is real.**
`## YYYY-MM-DD HH:MM - one line saying what happened`. Local time is
fine, but pick one and never mix. An undated note is a rumour.

**2. Failures get the full detail. Successes get one line.**
This feels backwards for about a week. Then something breaks at 3am and
you find the answer already written down, because the entry that
mattered was the one nobody wanted to write. Include the wrong theories
you argued and what killed each one; the sequence of dead ends is what
stops the next person repeating them.

**3. Numbers over adjectives.**
Not "uploads were slow". "Upload took 4m12s against a 40s median, 6 of 7
runs." Not "spend was high". "$47.20 against a $50 cap, 14 calls." An
adjective is an opinion with the evidence removed, and in six weeks you
will not remember what you meant by "high".

Corollary: if you cannot produce the number, write "unmeasured". That is
also information, and it is the honest version of the adjective.

## Entry template

```markdown
## YYYY-MM-DD HH:MM - the headline, stated as an outcome

**What happened.** Two or three sentences. What the system was doing,
what it produced, what it should have produced.

**Evidence.** The measurements. Log lines, counts, durations, exit
codes, file sizes. Paths where the artifacts live.

**Wrong theories, and what killed each one.** One line per theory. This
section is the reason anyone reads old entries.

1. <theory> - <the measurement that ruled it out>

**Cause.** One paragraph, only once you can point at it. If you cannot,
write "unknown" and say what would settle it. A guess written as a cause
is worse than an open question, because it closes the file.

**Fix.** What changed, and what you did to prove it. Name the tests. If
you shipped without proof, say so here in those words.

**Residual.** What is still true and still wrong. What you decided not
to fix, and why. What would make you revisit it.
```

## Two habits that make the log worth keeping

**Write the entry before you fix, not after.** The version written after
the fix always makes the sequence look tidier than it was, and the mess
is the useful part.

**Never delete an entry that turned out wrong.** Add a correction below
it and leave the original standing. "We were confident about X for two
days and X was false" is the highest-value sentence in an ops log.
