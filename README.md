# Meta-Engineering AI Lab

An LLM reads the failed tests of a small memory tool and proposes new settings. Python tests every
proposal on 20 stories and keeps the ones that help.

With the original settings, 13 of the 20 stories pass. The model reached 20 of 20 in four calls. A
script that tries all 384 combinations finds the same settings in half a second, without a model.
The lab is for engineers who plan such an improvement loop and want to know when it needs an LLM. It
belongs to the article
[Does tuning need an LLM? A memory tool and a grid search](https://slavadubrov.com/blog/2026/09/12/from-traces-to-better-memory/).

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/diagrams/bath-not-berlin.dark.svg">
  <img alt="Eight cities are stored for Ada. The question asks for the subject primary, whose city is Berlin, the oldest record. The original settings read the three newest records and answer Bath. Reading all eight records or checking the date still gives Bath. Only the check of the subject gives Berlin." src="docs/diagrams/bath-not-berlin.svg" width="840">
</picture>

## Run it

You need [uv](https://docs.astral.sh/uv/) and Make, and about 200 MB of disk space. Nothing in this
part needs an API key.

```bash
git clone https://github.com/slavadubrov/meta-engineering-ai-lab.git
cd meta-engineering-ai-lab
make setup       # 79 packages
make grid        # test all combinations of the settings
```

`make grid` prints how many stories pass:

```text
13 of 20  Original settings
16 of 20  Subject filter only
16 of 20  Date filter only
13 of 20  Deduplication only
14 of 20  min_confidence = 0.6 only
19 of 20  Both filters
20 of 20  The model's final settings

384 configurations tested, 16 pass all 20 stories.
The best one has the settings that the model found.
```

The recorded campaigns of the model are a separate download:

```bash
make evidence    # once: 4.1 MB, 88 MB on disk
make view        # http://127.0.0.1:8075/web/, stop it with Ctrl-C
```

Choose a campaign and one of its calls. The page shows what the model saw, what it proposed and what
Python measured. A second page, "Understand the memory tool", shows the stored records and the
answers for every story.

## How a campaign runs

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/diagrams/four-calls.dark.svg">
  <img alt="Campaign 1 as an exchange between Python and gpt-5.6-luna. 13 of 20 stories pass at the start. The model proposes the subject and date filters: 19 pass. It proposes deduplication: still 19, with fewer stored records. It proposes min_confidence 0.6: 20 pass. The fourth answer is stop. A person decides whether to adopt the settings." src="docs/diagrams/four-calls.svg" width="840">
</picture>

The other two campaigns made the same four decisions. All 12 calls cost $0.04.

1. Python tests the original settings of the tool ([lab/memory.py](lab/memory.py)). A
   [story](data/scenarios.json) is a list of events (`write`, `query`, `delete`) with the expected
   answers. It passes if every answer is right, users stay separate, deleted facts are gone and
   forbidden facts are not stored.
2. The model gets the settings, the limits, all earlier results and the events of the failed stories.
   Its answer has fixed fields: what it saw in which story and event, a hypothesis, the expected
   effect, and a change or `stop` ([lab/agent.py](lab/agent.py)).
3. Python checks the answer before it runs a test. The cited events must exist, the change has one or
   two settings, and the combination must be new. If a check fails, there is no test, and the model
   gets the error with its next request. In an earlier study, three answers cited an event that does
   not exist ([one of them](reports/examples/rejected-response.json)).
4. Python runs the 20 stories with the change ([lab/runner.py](lab/runner.py)). It keeps the change if
   more stories pass, or if the same number pass with fewer stored records.

A campaign ([lab/campaign.py](lab/campaign.py)) ends when the model says `stop`, after four calls, or
when the budget cannot pay the next call. The model may change these five settings and nothing else:

| Setting | Original | What it does |
| --- | --- | --- |
| `filter_entity` | off | reads only records about the subject of the question |
| `time_aware` | off | reads only records that are valid on the date of the question |
| `top_k` | 3 | sets how many records are read, from 1 to 8 |
| `min_confidence` | 0.7 | stores a fact only if its score, from 0 to 1, is at least this high |
| `deduplicate` | off | stores a repeated fact once |

The model's answers follow
[Schema-Guided Reasoning](https://slavadubrov.com/blog/2025/12/28/schema-guided-reasoning-vllm/), the
stored records follow
[Schema-Guided Agent Memory](https://slavadubrov.com/blog/2026/06/20/schema-guided-agent-memory/).
[docs/memory-tool.md](docs/memory-tool.md) follows one story through the tool, with every stored field.

## Did it need an LLM?

Not for this problem. One configuration takes about a millisecond, so a script can test all of them:
six thresholds, three switches and eight values of `top_k` make 384. The script had one advantage: it
takes the six thresholds from the scores in the test data. [reports/settings-grid.md](reports/settings-grid.md)
has the results.

Count the combinations before you build a loop with a model. A model can help when nobody can list the
changes. In the [Agent Harness Lab](https://github.com/slavadubrov/agent-harness-lab-public), for
example, a coding agent rewrites a workflow.

## Test your own change

Write the change as a JSON file. This one reads all records, as in the second column of the first figure:

```bash
make baseline    # once: tests four prepared configurations and saves the results
cat > artifacts/read-more.json <<'EOF'
{
  "id": "read-more",
  "label": "Read all records",
  "parent_id": "baseline",
  "hypothesis": "The right record is stored but not read.",
  "predicted_effect": "More stories pass.",
  "patch": {"top_k": 8},
  "proposer": {"type": "person", "name": "me", "model": "none", "prompt_version": "none"}
}
EOF
uv run --locked python -m lab evaluate \
  --candidate artifacts/read-more.json --output artifacts/read-more
```

The answer is `read-more success=65.0% recommend_reject`: 13 of 20, as before. `artifacts/read-more/`
holds a report and every step of every story. `python -m lab propose` writes such a file with two
fixed rules. `python -m lab packet` writes failed stories and the limits to a file that you can give
to a coding assistant.

## Run your own campaigns

This costs money. The three recorded campaigns cost $0.04 with `gpt-5.6-luna`. Before each call Python
reserves the highest price that the call can have, and it makes no call that exceeds the budget of
$0.50. The code accepts at most $2 and five campaigns.

```bash
echo "OPENAI_API_KEY=your-key" > .env.local    # Git ignores this file
make campaign OUT=artifacts/my-agent-study
```

`artifacts/my-agent-study/report.md` lists every proposal and its result.
[docs/deployment.md](docs/deployment.md) shows how to see your campaigns in the browser.

## Limits

- All 20 stories are public, and the model reads the failed ones. There is no hidden test set, so
  20 of 20 says nothing about other questions.
- The tool gets finished facts with a score that a person wrote. It does not read conversations.
- These are three campaigns with one model. Every change was kept, so they do not show how the model
  reacts when Python rejects one.
- The model returns settings, not code. For an agent that edits files, run the tests in a separate
  process that the agent cannot change.
- The code has changed since the campaigns. To follow the article step by step, use its tag `v0.2.3`.

## Development

`make check` runs Ruff, Pyrefly, Skylos and the tests, which call no model. `make help` lists all
targets. The code has the [MIT license](LICENSE).
