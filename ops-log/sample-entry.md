# Sample entry

A real incident, retold generically. Names, dates, paths and the product
it happened to have all been changed; the sequence, the wrong theories
and the numbers that ended them are as they were. It is here because
"write it like this" is easier to follow than "write it well".

---

## 2026-03-11 08:40 - the parser was throwing away complete answers

**What happened.** A generation lane calls a model and asks for a strict
JSON object. For three days every long output came back "empty content"
and the topic behind it was demoted, while every short output on the
identical code path succeeded. Three long topics were scored down to
0.56, 0.46 and 0.44 for a fault that was never theirs.

**Evidence.**

    long attempts        : 3, all HTTP 200, all stop_reason=end_turn
    parsed result        : {} every time
    reproductions        : 6 identical calls, 6 clean parses
                           (15,881 / 27,259 / 19,629 chars)
    failing answer sizes : 13,193 and 17,917 bytes

Six clean reproductions of the exact failing call is the detail that
made this expensive. Whatever broke the parse was somewhere in the
middle of a 15,000 character answer, and head-and-tail logging could see
both ends and miss it.

**Wrong theories, and what killed each one.**

1. The model's output token ceiling. Probed the live API directly:
   returned 200 with 14,974 characters of valid JSON.
2. Prompt size. Measured it: 424 tokens.
3. An HTTP 400 sitting in the log. Counted requests: it belonged to a
   different call. All three long attempts returned 200.
4. Truncation. Logged the tail: a closing brace and a natural stop
   reason. The answer was complete.

Not one of these fell to an argument. Every one fell to a measurement,
and each was argued confidently first.

**What finally found it.** We stopped fixing and made the failure
describe itself: the parser now writes the ENTIRE unparseable answer to
`<your-repo>/data/parse_failures/`, newest 20 kept. The next failure
left the whole text on disk and the decoder named the exact character:

    Invalid control character at: line 1 column 3518 (char 3517)

**Cause.** The model writes paragraph breaks inside JSON string values
as literal newlines, and strict JSON forbids a raw control character
inside a string. The decoder rejected the entire answer. The caller saw
an empty object, reported "content was missing or empty", and the
scoring logic punished the topic for it. A complete 1,338 word document
was discarded because of one byte 3,500 characters in.

It read as intermittent because it is content-dependent. A
multi-paragraph long answer almost always contains a raw newline; a
one-paragraph short answer usually does not. That is the entire reason
short outputs published all day while every long one died.

**Fix.** A lenient decoder for this call site: permit raw control
characters inside strings, loosen nothing structurally. Verified against
both captured failures, 13,193 and 17,917 bytes, previously empty, now
parsing to complete documents of 1,338 and 1,264 words with every
required key present. Two regression tests: one built from the real
captured text, one asserting that truncated and non-JSON answers still
fail, because "the parser accepts everything now" would be a worse bug
than the one being fixed.

**Also fixed, found while fixing.** The capture wrote to an absolute
path, so the test suite dropped junk artifacts into the production
capture directory within minutes of shipping. The directory keeps only
the newest 20 files, so test junk could have evicted the very failure it
exists to catch. Both tests now patch the writer out; verified the
directory is untouched by a full run.

**Residual.** The three demoted topics recover on their own as the queue
cycles, which is slower than re-scoring them by hand but does not need a
migration. The generalisable rule, now proved four times in three days:
when a fix does not take, stop fixing and make the failure describe
itself, and keep the WHOLE artifact, because logging both ends of an
answer will not show you a single bad byte in the middle.
