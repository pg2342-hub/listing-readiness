# listing-readiness

Checks a reinforcement learning taskset before it is listed for sale, tells the vendor what to fix, and lets a buyer try a few tasks on a model before paying.

Demo page: https://pranavgudise.dev/listing-readiness/

It runs on 30 public [Terminal-Bench 2.0](https://github.com/laude-institute/terminal-bench-2) tasks (Harbor format), pinned to one commit. Every task is run for real in its own container.

## What it checks

| Check | What it does | Cost |
|---|---|---|
| Code checks (`lr/lint.py`, `docs/lint.js`) | Required files, a grader that writes a reward, and drift risk: steps in the solution or grader that install whatever a live package index or mirror serves today | Free, seconds |
| Grader probe (`lr/probe.py`) | Runs the task's own grader on the untouched environment (must fail) and after the reference solution (must pass) | Free, about a minute per task |
| Prompt and grader review (`lr/align.py`) | Claude Opus 5.6 lists requirements the tests enforce that the instruction never states. Code keeps a finding only if its quoted test line sits within two lines of the cited lines | $0.45 for 30 tasks (Batch API) |
| Near-duplicates (`lr/dupes.py`) | TF-IDF similarity of each instruction against all 89 public tasks, with a stricter bar across categories | Free |
| Buyer sample (`lr/agent.py`) | Claude agents work each task in its container with a bash tool (30 turns, 15 minutes), twice per model, scored by the task's own grader | About 9 cents per episode on average |

Each task gets one status: **ready**, **fix before listing** (a test expects something the prompt never says, a missing piece, or a near-duplicate), **person reviews** (the automated review did not complete), or **send back** (the grader passes untouched work or fails the reference solution).

## Results on the 30 tasks

- 20 ready, 7 fix before listing, 1 for a person, 2 sent back.
- Both send-backs are environment drift, found by the probe and explained with the `diagnose` workflow: one reference solution pins a package version the Debian mirror no longer serves, and one grader runs an upstream test suite that now fails inside an unpinned dependency. The code checks flag both, plus two more tasks that still pass today.
- The review found 13 requirements, across 8 tasks, that would fail a reasonable solution; every one is tied to a test file and line.
- Buyer sample, 112 episodes on 28 tasks: Claude Opus 5.6 and Claude Sonnet 5.6 solved 23 tasks in all four episodes each, including both tasks labeled hard; 3 split, and both models declined 2 security tasks every time. Only 3 of 28 landed in the band that carries training signal for these models.
- Recorded model spend was $10.77 ($0.45 review, $10.26 agent episodes, $0.06 planted review cases), plus about $1.30 for a batch discarded after fixing a bug in the agent loop.
- Results live in `results/` and the merged report in `docs/data/listing.json`.

## Checking the checker

`lr/planted.py` builds 25 copies of real tasks with one fault planted in each (a grader that always passes, a solution that does nothing, a deleted requirement sentence, a reworded resubmission, a drifting install). Results are in `results/planted.json`. 24 of 25 were caught. The miss was a deleted priority rule in a task whose input list still labels the sources primary, secondary and tertiary, so the rule was arguably still stated.

## Run it yourself

The checks run as GitHub Actions workflows, because the graders download tools while they run. Add your Claude key as the `ANTHROPIC_API_KEY` repository secret, then:

```
gh workflow run grader-probe
gh workflow run prompt-grader-review
gh workflow run buyer-sample -f models='["claude-opus-5-6"]'
gh workflow run planted-faults
```

Each workflow pushes its results to a `results-*` branch. Locally, the code-only parts need Python 3.12:

```
pip install -r requirements.txt
python -m lr.lint && python -m lr.dupes && python -m lr.report
python -m pytest -q tests
```

## Data

Terminal-Bench 2.0 is public. This repo copies no task files, test code, solutions or agent transcripts: findings paraphrase what a test expects and cite its file and line in the source repo, and agent runs keep only turns, time, cost and reward.
