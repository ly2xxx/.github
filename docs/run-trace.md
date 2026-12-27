# Run trace: every pipeline run says how it built the feature

A person who asks for a feature gets a pull request, but can't see how it came about: why the first plan was
refused, what the model was shown and what had no room, how often a phase failed before it passed. Most of it is
in job logs that nobody opens and that GitHub deletes, or nowhere. With this, every run leaves its own trace: a
page to read on a phone, and the same as JSON. [An example](run-trace-example.md) shows the page of a real run.
It is built in 3 pieces, in order: two here, the last one in the plugin `ly2xxx/sdlc-github`.

Each phase has one idea of the book 《企业级AgentOS架构设计与工程实践》 in its title, so that its pull request
can be read beside that chapter. Only the book's table of chapters was at hand, not its text.

## Rules for every piece

- **A trace never stops a run.** Whatever goes wrong with notes, the page or its branch is one `::warning::`; the
  job's result, exit code and outputs stay as they are without it.
- **No new permission.** A job asks for nothing that `sdlc.yml` and `sdlc-phase.yml` don't ask for today. A caller
  that grants less would fail at the start, and every caller uses `@main`.
- **It stays in the caller's repository.** Nothing is sent anywhere else, and the usage ping stays as it is.
- **Never written down:** the values of `OLLAMA_API_KEY`, `LLM_API_KEY` and `GH_TOKEN`, and a gateway's address
  (say "a gateway"). GitHub hides secrets in logs, not in files, so the code replaces them before it saves.
- **Notes are data.** A job that wrote them ran the project's code. Check their shape when reading, never take a
  path, a branch or a command from them, and show their text as text: no HTML, link, mention or fence of its own.
- **Standard library only**, Python 3.11 and up, as the scripts here. So chapter 2's idea is built with
  dataclasses, not with Pydantic itself, and the docstring says so.
- **Each new module's docstring** names the book's idea, says what is ours, and what the real tool would add.
- **Tests**: pytest in `tests/`, no network, no key; the `repo` and `outputs` fixtures of `tests/conftest.py`.
  A phase adds to `README.md` or `actions/sdlc-stage/README.md` what a person has to know, in plain words.
- **Never in scope**: what the model is asked, what the checks decide, the documents' format, a new service, the
  Dependabot monitor.

## Facts the plan must not guess

Read from the code on 27 December 2026.

- Every job but the review gates and the security scan runs `actions/sdlc-stage/sdlc_stage.py` with one command, through `main()`. Step
  4 runs it twice in one job (`freeze`, `wait`). `actions/project-env` calls it too (`toolchain`), without notes.
- `sdlc_stage.py` must also work alone: people download that one file and run `verify`. So it imports the new
  modules in a `try`, and without them it takes no notes. A module called `trace` would be Python's own.
- `fail()` prints `::error::` and calls `sys.exit(1)`; `verify` ends with `sys.exit(0 or 1)`. Both raise SystemExit.
- `chat(model, prompt, stage)` is the only door to the model: at most 2 requests. `_stream` returns only the words
  and drops the last chunk, where Ollama puts `prompt_eval_count` and `eval_count`; a gateway may leave them out.
- `prompt_parts(stage, folder, files, budget, idea)` returns `(parts, sources)`. A part begins with its heading; a
  file's is `### <path>`, and a file that was cut ends with `... (truncated)`. Named files without room are dropped
  without a word. `review` cuts the diff at `MAX_CONTEXT_CHARS` (60,000), and files in it are in alphabetical order.
- `plan_problems(plan, intent)` returns sentences; `stage` asks once more when there are any, and drops the first
  plan. `verify` builds `rows` of `(name, command, exit code, output)`, and `outside`, `frozen`, `tampered`.
- `parse_phases(plan)` gives `id`, `name`, `targets`, `frozen`, `dod`, `verify`. A line of `dod` names a test file and
  a test in backticks. `## Coverage` has the columns Done when, Spec behaviours (`1–9`, `20, 21`), Phase. The
  review's table has `#`, Behaviour, Evidence, Status (`✅`, `⚠️`, `❌`). The model writes all three: any may be odd.
- `changed_files` ignores everything in the feature's own folder.
- The callers' token has `contents: write` and `pull-requests: write` for a run, `contents: read` for the Phase
  check. It can't read Actions, so a job's times come from its own notes.
- A push with `GITHUB_TOKEN` starts no workflow. So a commit on `feature/<f>` after step 5 would leave the pull
  request with a last commit that no check has seen: the trace goes on its own branch.
- A run can wait for days at a review gate, so its artifacts keep the default time, not one day.

## Done

Nothing yet.

## Piece 1: The run's notes

Every job writes down what it does, and shows its own steps at the end of its summary on the run's page.

1. **OpenTelemetry (chapter 8): every step is a span.** `actions/sdlc-stage/run_notes.py`: `span(name, **attributes)`,
   `note(**attributes)`, `event(name, text)`, `failed(why)`. `main()` opens the first span, named after the command.
   One trace id for a run, made from its repository, run id and attempt. Saved to the file in `SDLC_NOTES` at every
   start and end of a span, so a stopped job leaves what it has. Without `SDLC_NOTES` nothing is saved. `action.yml`
   sets it and uploads the file with `if: always()` as `sdlc-notes-<command>-<stage or phase>-<attempt>`.
   `resolve` notes what started the run, `freeze` who edited a document after the model, `wait` each phase it saw.
2. **Pydantic (chapter 2): the notes have a declared shape.** Dataclasses `Event`, `Part`, `Call`, `Rule`, `Span`,
   `Notes`, with the names that `vdlc_shows/record.py` in `ly2xxx/.vdlc-shows` has where they mean the same. `load`
   refuses an unknown, missing or wrong field and names it. Secrets are replaced here, on the way out.
3. **LiteLLM (chapter 4): one door to the model, with notes.** `chat` records each question: the model, requests, time,
   tokens if given, letters of thinking, the answer, and a `Part` for every part of the question: its name, its
   letters, and whether it was whole, cut or left out. A refused plan stays in the notes.
4. **OPA (chapter 7): a rule says what it needed and what it found.** `Rule(name, needed, found, passed, problems)`
   for each thing `plan_problems` and `verify` decide, and a span for each command that `verify` runs. What they
   return and print stays the same, word for word.

Tests: `tests/test_run_notes.py`; the tests there today stay as they are.

## Piece 2: The page of the run

A run ends with a page, and the pull request links it.

1. **OpenTelemetry (chapter 8): one trace from all jobs.** `actions/sdlc-stage/run_page.py`: `join(folder, needs)` puts
   the notes in order. A job without notes has only its result, from `needs`, the workflow's `toJSON(needs)`;
   `page(run)` writes the page as in [the example](run-trace-example.md): what to read first, the steps, the tries of
   the plan with the refused one folded, the rules, what the model was asked, what is left out. The lines to read
   first are written by code: files that a question left out, refused tries, verdicts that aren't ✅.
2. **RAG (chapter 6): from each requirement to its evidence.** `requirements(intent, plan, review, tests)` joins each
   "Done when" item with its behaviours, phases, promised tests and the review's verdict. Code checks that each
   test exists in the branch. What it can't read is said, not guessed.
3. **Temporal (chapter 9): one task, many runs.** `feature_page` lists all runs of a feature, the oldest first, with
   what each did and why the next one was needed. `verify --phase <n>` run by a builder adds its result to
   `checks/phase-<n>.jsonl` in the feature's folder, not on GitHub, so that the page has the tries of each phase.
4. **OpenTelemetry (chapter 8): the notes travel.** A last job in `sdlc.yml`, "7 · How it was built", runs `always()`,
   also after a failure. It writes `<feature>/run-<id>-<attempt>.md` and `.json` and `<feature>/README.md` to the
   branch `sdlc-traces` (made when missing; three tries when another run was faster), puts the page in the job's
   summary and a link in the open pull request, between markers. Input `trace`, default `true`, switches it off.

Tests: `tests/test_run_page.py`, and a whole run with every command, a stand-in for the model and a local origin.

## Piece 3: The skills know the trace

In `ly2xxx/sdlc-github`, as one pull request without the pipeline, which isn't set up there. The skill `sdlc-github`
commits the `checks` files, reads the page before it reports, and passes on what it says to read first. The
epic's skill links the page of each piece in the status file. Here, `docs/study-guide.md` says which module has
which idea, in which phase and pull request.
