# How it was built: Run trace piece 2

> This is an example for [the design](run-trace.md). The run is real, but its page was put together afterwards from the documents, the git history and the logs. *Not kept today* marks what a run throws away now and would keep.

**Built, and every check passed.** 27 December 2026, 04:49 to 05:09 UTC, 20 min 22 s. [The run](https://github.com/ly2xxx/.vdlc-shows/actions/runs/52058940563) · [pull request 83](https://github.com/ly2xxx/.vdlc-shows/pull/83) · [the documents](https://github.com/ly2xxx/.vdlc-shows/tree/main/sdlc/features/009-run-trace-piece-2-the-page)

**Read these first:**

- The review saw 14 of the 21 changed files, the last of them cut short. **None of the program's 7 files** (`__main__.py`, `episode.py`, `page.py`, `record.py`, `sourced.py`, `trace.py`, `write.py`) was in its question: the diff has 91,978 letters and was cut at 60,000.
- The first plan was refused, and asked for once more.
- The review calls 9 of 43 behaviours partly met or untested.

## The steps

```text
20:22  the run
 0:03  ├ find the feature
 0:18  ├ 1 intent.md
 0:16  │  └ ask the model
 0:45  ├ 2 spec.md
 0:43  │  └ ask the model
 2:10  ├ 3 plan.md
 1:26  │  ├ ask the model
       │  ├ rule: refused (coverage)
 0:42  │  ├ ask the model again
       │  └ rules: passed
 0:02  ├ 4 freeze the plan
11:04  ├ 4 wait for the build
 2:28  │  ├ phase 1
 2:46  │  ├ phase 2
 2:27  │  └ phase 3
       ├ 5 security scan
 2:33  ├ 5 verify
 1:37  │  ├ the whole test suite
 0:02  │  ├ phase 1's checks
 0:01  │  ├ phase 2's checks
 0:52  │  └ phase 3's checks
 1:08  ├ 5 review
 1:08  │  └ ask the model
 0:03  └ 6 open the pull request
```

The rest, about two minutes, is GitHub starting a machine for each step.

**People:** the review gates opened by themselves within seconds, and nobody edited intent.md, spec.md or plan.md after the model.

## The tries of the plan

**Try 1: refused.**

- *Coverage* needed a row for each of the 6 "Done when" items of intent.md, found 5.
- <details><summary>The refused plan</summary>*Not kept today.*</details>

**Try 2: passed.** Every phase has a marker, targets, a definition of done and a Verify block, and the coverage has all 6 items.

## From each requirement to its check

The plan says which phase delivers what. Code joined that with the tests in the finished branch and with the review's table. The verdict is the model's opinion; the tests are not.

1. When notes are being saved, each finished script gets recorded evidence for its lines about the news; sourced.numbered …<br>[phase 1](https://github.com/ly2xxx/.vdlc-shows/pull/80) · the review calls 4 of 9 partly met or untested: 2, 5, 8, 9
2. trace.join reads every job’s notes into one run record with version, trace id, show, episode, run URL, warnings for …<br>[phase 2](https://github.com/ly2xxx/.vdlc-shows/pull/81) · the review found every behaviour met
3. short_version(notes) summarises within 12,000 letters with no prompt/answer and trace saves it as Markdown beside each …<br>[phase 2](https://github.com/ly2xxx/.vdlc-shows/pull/81) · the review calls 2 of 5 partly met or untested: 22, 23
4. The workflow sets RUN_NOTES, each stage uploads hand-notes as a work-trace-… artifact with if: always(), …<br>[phase 3](https://github.com/ly2xxx/.vdlc-shows/pull/82) · the review calls 1 of 7 partly met or untested: 31
5. Private non-JSON answers are left out like their questions; a command with --episode gives its span the episode …<br>[phase 1](https://github.com/ly2xxx/.vdlc-shows/pull/80), [phase 2](https://github.com/ly2xxx/.vdlc-shows/pull/81), [phase 3](https://github.com/ly2xxx/.vdlc-shows/pull/82) · the review calls 2 of 11 partly met or untested: 36, 42
6. The existing tests still pass.<br>the final verification · the review found every behaviour met

**Tests the plan promised:** 34 of 40 are in the finished branch under that name.

<details><summary>Not found under that name: 6</summary>

- Phase 2: `test_short_version_is_limited_and_has_no_prompts`, `test_trace_command_warns_once_when_page_raises`
- Phase 3: `test_always_runs_after_a_failed_step`, `test_continue_on_error_continues_the_job`, `test_no_job_gains_permissions`, `test_stand_in_answers_name_the_facts`

</details>

*Checked by hand for this example:* tests with other names cover all six, but the build log doesn't say so.

## The build

- **Phase 1: RAG (chapter 6): the fact behind every line**<br>[Pull request 80](https://github.com/ly2xxx/.vdlc-shows/pull/80), open for 2:28. Its own checks: 78 tests, 1.5 s. Tries before that: *not kept today*.
- **Phase 2: OpenTelemetry (chapter 8): one trace from every machine's notes**<br>[Pull request 81](https://github.com/ly2xxx/.vdlc-shows/pull/81), open for 2:46. Its own checks: 69 tests, 0.8 s. Tries before that: *not kept today*.
- **Phase 3: OpenTelemetry (chapter 8): the notes travel with the run**<br>[Pull request 82](https://github.com/ly2xxx/.vdlc-shows/pull/82), open for 2:27. Its own checks: 57 tests, 52 s. Tries before that: *not kept today*.

## The rules

- *Scope* needed only files that the plan names, found 20 changed, none outside: **passed**
- *Frozen files* needed no change, found none: **passed**
- *Contract* needed intent.md, spec.md and plan.md as approved, found them unchanged: **passed**
- *Whole test suite* needed exit code 0, found 0 (833 passed, 2 skipped): **passed**
- *Security scan*: **passed**

## What the model was asked

**1 intent.md**: 60,049 letters: the instructions 1,560, the design 11,960.

- In full: the start of `README.md`, `requirements.in`, `requirements.txt`, `vdlc_shows/report.py`, `tests/test_record.py`, `vdlc_shows/record.py`, `tests/stand_in.py`, `vdlc_shows/timing.py`, `tests/test_project.py`, `vdlc_shows/episode.py`
- Cut short: `vdlc_shows/trace.py`
- Left out, no room: `tests/actions.py`, `tests/test_episode.py`, `tests/test_rehearsal.py`, `tests/test_trace.py`, `tests/test_workflow.py`, `tests/test_write.py`, `vdlc_shows/__main__.py`, `vdlc_shows/short.py`, `vdlc_shows/write.py`

**2 spec.md**: 60,051 letters: the instructions 1,523, the design 11,960, the documents before 6,073, facts from the code 12,337.

- In full: the start of `README.md`, `requirements.in`, `requirements.txt`, `vdlc_shows/report.py`, `tests/test_record.py`, `vdlc_shows/record.py`, `tests/stand_in.py`, `vdlc_shows/timing.py`
- Cut short: `tests/test_project.py`
- Left out, no room: `tests/actions.py`, `tests/test_episode.py`, `tests/test_rehearsal.py`, `tests/test_trace.py`, `tests/test_workflow.py`, `tests/test_write.py`, `vdlc_shows/__main__.py`, `vdlc_shows/episode.py`, `vdlc_shows/short.py`, `vdlc_shows/trace.py`, `vdlc_shows/write.py`

**3 plan.md**: 59,593 letters: the instructions 6,135, the design 11,960, the documents before 19,367, facts from the code 12,337.

- In full: the start of `README.md`, `requirements.in`, `requirements.txt`
- Left out, no room: `tests/actions.py`, `tests/stand_in.py`, `tests/test_episode.py`, `tests/test_project.py`, `tests/test_record.py`, `tests/test_rehearsal.py`, `tests/test_trace.py`, `tests/test_workflow.py`, `tests/test_write.py`, `vdlc_shows/__main__.py`, `vdlc_shows/episode.py`, `vdlc_shows/record.py`, `vdlc_shows/report.py`, `vdlc_shows/short.py`, `vdlc_shows/timing.py`, `vdlc_shows/trace.py`, `vdlc_shows/write.py`

**5 review**: the approved documents and 60,000 of the diff's 91,978 letters.

- In full or cut short: 14 files
- Left out, no room: `vdlc_shows/__main__.py`, `vdlc_shows/episode.py`, `vdlc_shows/page.py`, `vdlc_shows/record.py`, `vdlc_shows/sourced.py`, `vdlc_shows/trace.py`, `vdlc_shows/write.py`

Every question went to `deepseek-v4.1-flash:cloud`. Tokens and the whole of each question: *not kept today*.

## What is left out

- How the builder worked between the pull requests. The run doesn't see it, only what was pushed.
- The keys, and the address of a gateway if there is one. They are never written down.
