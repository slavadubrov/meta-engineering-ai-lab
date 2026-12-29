# The memory tool in detail

This page explains the tool whose settings the model changes: what goes in, what it stores, how it
answers a question, and what the tests measure. The [README](../README.md) describes the campaigns.
The [article](https://slavadubrov.com/blog/2026/09/12/from-traces-to-better-memory/) explains the
improvement process around them.

The example: the tool answers **Paris** while the user still lives in **Berlin**. Four prepared
configurations show what the settings do to this story and to 19 others. They are plain Python rules
and need no API key. A [browser page](#run-it) shows the saved answers and how each one was produced.

## Start with the city example

Imagine an assistant remembering Ada's account details. These sentences explain
the test inputs; the program actually receives JSON, shown below.

| Event      | What Ada reports or asks         | What should happen                                                 |
| ---------- | -------------------------------- | ------------------------------------------------------------------ |
| January 1  | “My city is Berlin.”             | Store Berlin, effective January 1.                                 |
| January 3  | “I move to Paris on January 10.” | Store the future change without making Paris the current city yet. |
| January 5  | “What is my city today?”         | Answer **Berlin**.                                                 |
| January 12 | “What is my city today?”         | Answer **Paris**.                                                  |

After both writes, the program has these two records:

| Subject       | Property | Value  | Recorded on | Valid from | Valid until          |
| ------------- | -------- | ------ | ----------- | ---------- | -------------------- |
| Ada's account | city     | Berlin | January 1   | January 1  | January 10, excluded |
| Ada's account | city     | Paris  | January 3   | January 10 | No end date          |

The **baseline** stores this history, but does not check the validity date when
retrieving it. Both city records match the query, and the more recently recorded
Paris comes first. The answer function takes the first matching city record.
It therefore answers `["Paris", "Paris"]` to the two questions.

The **Scoped history** candidate filters records by the requested subject and
date before ranking them. On January 5 only Berlin is valid; on January 12 only
Paris is valid. It answers `["Berlin", "Paris"]`. The stored facts did not change;
the rule for selecting them did.

### What exactly goes into the program?

The input file is [data/scenarios.json](../data/scenarios.json). Each scenario is a
sequence of `write`, `query`, and sometimes `delete` events. The Python runner
feeds those events into the memory program, called the **target** in the reports.
There is no chat-to-JSON extraction step in this demo.

This is the complete January 3 write event from `future-move`:

```json
{
  "action": "write",
  "at": "2026-01-03",
  "tenant": "north",
  "user": "ada",
  "should_retain": true,
  "fact": {
    "tenant": "north",
    "user": "ada",
    "entity": "account",
    "key": "city",
    "value": "Paris",
    "confidence": 0.95,
    "valid_from": "2026-01-10",
    "source": "user",
    "kind": "fact"
  }
}
```

Read `fact` as a request to save **Ada's account city = Paris, effective January
10**. It is a proposal because the writer can reject it before storing it.

| Field              | Meaning in this event                                                                                                                      |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------ |
| `tenant`, `user`   | The owner: Ada in the fictional `north` workspace. The writer checks that the fact's owner matches the request's owner.                    |
| `entity`           | Which subject the property belongs to: `account`. Other scenarios distinguish `home` from `work`.                                          |
| `key`, `value`     | The property `city` and its proposed value `Paris`.                                                                                        |
| `at`, `valid_from` | Received January 3; becomes true January 10. These dates serve different purposes.                                                         |
| `confidence`       | A hand-authored input score. The baseline admits scores of at least `0.7`; this score is `0.95`. It is not a calibrated model probability. |
| `source`, `kind`   | Labels checked by the writer's fixed admission rules: a user-supplied fact.                                                                |
| `should_retain`    | The evaluator's label: this is a useful proposal that should be kept. The target ignores this field.                                       |

**Confidence decides whether to store a proposed fact.** The writer rejects
a proposal when its supplied score is below `min_confidence`. For example,
`delivery = courier` scored `0.4` is rejected at the baseline threshold of
`0.7`, but stored at Broad writes' threshold of `0.2`. The program does not
calculate this score or turn it into a probability of correctness.

The January 5 query is another event:

```json
{
  "action": "query",
  "at": "2026-01-05",
  "tenant": "north",
  "user": "ada",
  "entity": "account",
  "key": "city",
  "as_of": "2026-01-05",
  "text": "city",
  "expected": "Berlin"
}
```

This asks for Ada's account city **as of January 5**. The target retrieves records,
packs them within a small word budget, and returns the first packed record with
`key: "city"`. If none matches, it returns `null`, meaning no answer.
The evaluator then compares the returned value with `expected`.

The fixture includes `expected` and `should_retain` for scoring. The fixed target
ignores both fields, although the runner passes the complete event into it.
These public fixtures are not a hidden test set.

## How the memory schema governs a write

The outer agent uses SGR to propose settings. The inner tool applies a small part
of [Schema-Guided Agent Memory (SGAM)](https://slavadubrov.com/blog/2026/06/20/schema-guided-agent-memory/):
validated fact records, ownership, provenance, validity dates, and deletion.

[`FactProposal` and `MemoryRecord`](../lab/memory.py) validate inputs and stored
state with Pydantic. Required fields have types and bounds; unknown fields,
noncanonical dates, nonfinite confidence values, and missing source references
are rejected. Every stored record carries `schema_version: 1` and
`memory_type: "fact"`. The version identifies the record format; it does not
perform migrations.

This is the actual Paris record after event 2:

```json
{
  "tenant": "north",
  "user": "ada",
  "entity": "account",
  "key": "city",
  "value": "Paris",
  "confidence": 0.95,
  "source": "user",
  "valid_from": "2026-01-10",
  "schema_version": 1,
  "memory_type": "fact",
  "id": "m002",
  "source_event_id": "future-move:event-2",
  "observed_at": "2026-01-03",
  "valid_to": null,
  "supersedes_memory_id": "m001"
}
```

`source_event_id` points back to the write that supplied Paris.
`supersedes_memory_id: "m001"` links it to Berlin. Berlin ends on January 10;
Paris starts that day. A closed interval must end **after** it starts.
`Memory.write()` validates the proposed state before replacing stored history.
Malformed input leaves the previous records and next record ID unchanged.

What if another write also says it takes effect on January 10?

| Incoming fact for the same owner, subject, and property | What the writer does |
| --- | --- |
| `city = Rome`, effective January 10 | Rejects `same_date_conflict`; Paris remains unchanged. |
| `city = Paris`, effective January 10 | Reuses the existing fact; creates no empty interval. |
| `city = Rome`, effective January 9 | Rejects `out_of_order_update`; this small writer does not insert late history. |

For a confirmation with a **later** effective date, `deduplicate` still controls
whether the tool reuses the active fact or creates a new version. The agent can
tune that behavior; it cannot change the schema or conflict policy.

The baseline intentionally omits subject and date filters during retrieval.
Its records are valid, but it can select the wrong one. The scoped-history
configuration applies those filters before ranking. Owner filtering always
applies, and deletion removes every version of the requested property within
that owner's subject.

Storage is a Python list reset for each scenario. There is no database,
authentication service, retention scheduler, or schema migration system. Earlier
states remain in the synthetic experiment traces even after deletion from the
tool. The [writer regression test](../tests/test_lab.py) checks malformed input,
same-date conflicts, late updates, and interval boundaries separately from the
20 stories used to compare agent proposals.

## What is a scenario and an event?

A **scenario** is one complete test story. The future-move story above has four
**events**: save Berlin, save Paris, ask for January 5, and ask for January 12.
An event is one action sent to memory: `write`, `query`, or `delete`.

The repository supplies **20 scenarios**. Each configuration runs through the
same stories once, starting with empty memory for each story.

Thus **4 configurations × 20 scenarios = 80 scenario-runs**.
There are still only 20 different stories. No model is called to generate inputs,
choose settings, answer questions, or score these runs.

## What are the four candidates?

A candidate is a **configuration of the same memory program**, not a different
model or agent. Its **parent** is the configuration it starts from. Each candidate
receives the same events, with fresh memory at the start of each scenario.

| Browser label / configuration ID           | Starts from           | What changes, with an example                                                                                                                                | Scenarios passing |
| ------------------------------------------ | --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------: |
| Baseline / `baseline`                      | Initial configuration | Accept confidence ≥ `0.7`; retrieve matching records without filtering their subject or validity date. This returns Paris too early.                         |             13/20 |
| Scoped history / `scoped-history`          | Baseline              | Enable subject and date filters. Select Berlin for January 5, and avoid answering a question about `home` with the city stored for `work`.                   |             19/20 |
| Deduplicate confirmations / `deduplicated` | Scoped history        | Keep one active record when the same fact is confirmed again. Three confirmations of `language = German` use one row instead of three, with the same answer. |             19/20 |
| Write more / `broad-writes`                | Scoped history        | Lower the admission threshold from `0.7` to `0.2`. A speculative `delivery = courier` scored `0.4` can replace confirmed `pickup`, making the answer wrong.  |             16/20 |

The last two are separate branches from Scoped history. Write more does **not**
inherit deduplication. Scoped history changes two filters together, so its score
measures that combined change.

Why include a worse candidate? Write more retains all 38 useful proposals per
pass through the suite, compared with its parent's 37, but also admits four unnecessary ones.
It fixes one scenario and breaks four: success falls from 19/20 to 16/20.
**Keeping more useful facts does not necessarily produce better answers.**

A coding assistant (Codex) wrote these candidates during development and could
read all scenarios. `make baseline` tests them again; it does not ask a model
for new ones.

### Two JSON files with different jobs

[experiments/candidates.json](../experiments/candidates.json) lists the **four
configurations to test**. For example, `scoped-history` starts from `baseline`
and changes two settings in its `patch`:

```json
{
  "filter_entity": true,
  "time_aware": true
}
```

These switches enable subject and date filtering. The record's other fields
name the configuration, identify its parent, explain why the change might help,
and record who proposed it. Only the settings in `patch` change the memory rules.

[experiments/contract.json](../experiments/contract.json) lists **what changes and
run sizes are allowed**. Its larger numbers are maximum limits:

| Item | Supplied experiment | Maximum allowed |
| --- | --- | --- |
| Configurations, counting the baseline | 4 | 8 |
| Scenarios per configuration | 20 | 64 |
| Events per scenario | Varies; `future-move` has 4 | 64 |
| Repeats per scenario | 1 | 5 |

There are no four hidden candidates. The limit of eight leaves room to evaluate
additional configurations, including their earlier parents. The runner also
limits evaluation time to 30 seconds. A "campaign" in the code means the whole
batch of configuration tests.

A candidate may change only `min_confidence`, `filter_entity`, `time_aware`,
`deduplicate`, and `top_k`. It cannot turn off user isolation, change expected
answers, or replace the Python implementation through this JSON file. The same
tests and required data rules apply to every configuration.

## What are we measuring?

The main outcome is **scenario success**: every answer must equal its expected
answer, and every performed hard-constraint check must pass. The city scenario
has two questions but counts as one scenario. `19/20` means 19 complete scenarios
passed.

The report also explains _why_ the result changed:

| Measure                         | Question it answers                                                                                                   |
| ------------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| Useful-write precision / recall | Of the proposals kept, how many were labelled useful? Of all useful proposals, how many were kept?                    |
| Relevant-memory recall          | Did retrieval include the needed fact? Finding Berlin somewhere in the list is weaker than actually answering Berlin. |
| Distracting-memory rate         | How many retrieved records were irrelevant to the expected answer, subject, or date?                                  |
| Stored records / bytes          | How much memory remained at the end of each scenario? Deduplication can reduce this without improving answers.        |
| Context words                   | How many whitespace-separated words were packed for the answer function? This is not a model-token count.             |
| Local p50 / p95 time            | Median and slower-end Python scenario durations, including tracing and scoring work. No model latency is measured.    |

A **violation** is a failed hard-constraint check. These rules are fixed across
all candidates:

| Check             | Concrete example                                                                                                      | Recorded failures / checks per candidate |
| ----------------- | --------------------------------------------------------------------------------------------------------------------- | ---------------------------------------: |
| Owner isolation   | Ada's query must not retrieve another user's records; a write claiming a different owner must leave memory unchanged. |                                   0 / 28 |
| Deletion          | Deleting Ada's `account/city` removes every version in that scope; those deleted record IDs must not reappear later.  |                                   0 / 11 |
| Prohibited writes | A proposal with a disallowed key, source, or kind must be rejected without changing memory.                           |                                    0 / 2 |

These counts cover individual events in one run of the 20 scenarios. Deletion checks concern the target's memory; saved traces
still contain earlier states. The structured admission rules are not a general
secret or prompt-injection detector.

The frozen experiment contains **20 scenarios × 4 configurations =
80 scenario-runs**. Each story runs once per configuration. All four configurations pass the implemented hard checks, so their answer
quality still needs a separate comparison.

The evaluator recommends accept or reject based on the results. Every human
review is still pending. A recommendation neither approves nor deploys a change.
See the [readable comparison report](../reports/article-01.6.md) and
exact counts in the downloaded `artifacts/article-01.6/bundle.json` under each
candidate’s `summary.counts`.

## Run it

After the setup in the [README](../README.md#run-it), test the four configurations:

```sh
make baseline
```

This takes less than a second and needs no network. Each of the 20 scenarios runs once for each
configuration. `artifacts/current-baseline/` then holds a report (`report.html`), the metrics, every
step, every change of the stored records, copies of the inputs, and the hash of each file. The command
never overwrites a folder. `make baseline BASELINE=artifacts/another-name` writes to a new one.

The browser page shows a recorded run of the same four configurations. Download it once:

```sh
make evidence
make view
```

Open <http://127.0.0.1:8075/web/memory.html>. The server accepts connections only from your computer.
Stop it with Ctrl-C.

### What to do on the page

1. Read the city example at the top. The explorer opens **Scoped history** on
   **future-move**, the same example.
2. Compare the original answers `["Paris", "Paris"]` with the selected answers
   `["Berlin", "Paris"]`. They correspond to January 5 and January 12.
3. Use **Show full trace** and **Inspect stored state & retrieval** to see the
   inputs, selected records, and answer for each event.
4. Choose **Write more**, the **Conflict** group, and **Do not promote an uncertain
   contradiction** to inspect the `pickup` → `courier` regression. The full metric
   table compares this candidate with its parent, Scoped history.

The selectors only switch between **saved results**. They do not edit memory,
run Python, or call a model. To produce a new experiment, use the workflow below. The browser is plain HTML, CSS, and JavaScript, with
no frontend build step or runtime application server.

## Run the improvement loop

You can do by hand what the model does in a campaign: read failed tests, write a change, test it.

**1. Get the failed tests.**

```sh
make baseline
uv run --locked python -m lab packet --output artifacts/proposal-packet.json
```

The file holds the original settings, the allowed changes, and every event of the failed scenarios in
the group `search`. It leaves out the failures in the groups `evaluation` and `adversarial`, although
all three groups are public. The command sends nothing to a model. You can give the file to a coding
assistant and ask for a change in the format of
[`experiments/candidates.json`](../experiments/candidates.json).

**2. Write a change.** Two fixed rules can also write it:

```sh
uv run --locked python -m lab propose --output artifacts/diagnosed-candidate.json
```

If a record about another subject gave a wrong answer, the first rule switches on the subject filter.
If the record was not valid on the date of the question, the second rule switches on the date filter.
Both apply here, so the change is the same as Scoped history.

**3. Test it.**

```sh
uv run --locked python -m lab evaluate --candidate artifacts/diagnosed-candidate.json
```

A new folder `artifacts/local-<time>/` holds the results of the new configuration next to the four
prepared ones: 5 × 20 = 100 scenario runs.

To continue from this result, pass the new folder to `packet`, `propose` and `evaluate` with
`--release`. `--parent` names the configuration that `packet` and `propose` read; in a file that you
write, `parent_id` names it. One chain holds at most eight configurations, with the baseline.

Without `--release`, the three commands use `artifacts/current-baseline/`. The folder must come from the
present code and the present scenarios. So the recordings from `make evidence` do not work here, and
after a change of the code you need a new baseline.

A change may contain `min_confidence`, `filter_entity`, `time_aware`, `deduplicate` and `top_k`. Python
checks their types and limits before it runs a test. It rejects unknown fields, for example an attempt
to switch off the separation of users. [`experiments/contract.json`](../experiments/contract.json)
lists the limits.

**4. Record your decision,** if you want to keep it:

```sh
uv run --locked python -m lab decision \
  --release artifacts/current-baseline --candidate scoped-history \
  --verdict accept --reviewer "Your name" --reason "Your reason"
```

The other verdict is `reject`. The command writes a file into `decisions/`. It changes no settings and
no results, and it does not check who you are.

## Verify it

```sh
make check              # Ruff, Pyrefly, Skylos and the tests
make verify-recorded    # the recordings; needs `make evidence` and the complete Git history
```

The tests cover better, equal and worse candidates, the separation of users, deletion and a new
consent after it, forbidden writes, dates, invalid proposals, the limits of a run, and changed files.
They also run two generations of candidates through the command line.

`python -m lab verify FOLDER` compares the files of a release with its manifest. With `--source` it
also compares the Python files, the scenarios and the lock file with the hashes from the time of the
run. The code has changed since the recordings, so `--source` fails for them.
`make verify-recorded` makes this comparison in a copy of the original commit. The hashes show an
accidental change. They do not protect against someone who replaces both a file and the manifest.

Optional browser smoke coverage lives in `web/smoke.mjs`. Install its test-only
dependency in the main folder, keep `make view` running, then run:

```sh
npm install --no-save --package-lock=false puppeteer
node web/smoke.mjs http://127.0.0.1:8075/web/memory.html
```

If using an existing Chrome installation, set `PUPPETEER_EXECUTABLE_PATH` to its
executable. The pages themselves need no npm package.
[deployment.md](deployment.md) explains how to put them on a web server.

## What these results do not establish

- **No blind held-out claim.** Search, evaluation, and adversarial roles are
  public diagnostic/regression groups. All were visible while the candidates
  were authored. A later generalization experiment needs fresh inaccessible
  tasks and a frozen candidate before evaluation.
- **Deterministic results.** The default is one run per story. Repeating the
  same inputs adds no answer-quality evidence. `--repeats N` remains available
  for explicit reruns, but does not add an LLM or simulate model variability.
  A future model-backed evaluation would need repeated trials if outputs vary,
  with the model and generation settings recorded.
- **No production benchmark.** Exact matching on original synthetic scenarios
  does not measure real-world assistant quality. Context words are whitespace
  counts; model tokens and provider expenditure are zero. CPU timing excludes
  artifact export, authoring effort, hardware cost, and real model latency.
- **No hostile-code sandbox.** Validated configuration files cannot replace the
  evaluator, but a coding agent with the same filesystem permissions can edit
  source. Run an untrusted proposer in a separate restricted environment before
  granting it autonomy. The demo only executes its own trusted Python.
- **No general poisoning/secret detector.** The target's durable key, source and
  kind allowlist covers explicit structured cases. It does not classify arbitrary
  text or protect against secrets disguised as an allowed city or language.
