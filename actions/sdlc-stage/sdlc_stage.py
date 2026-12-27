#!/usr/bin/env python3
"""An AI-native SDLC in GitHub Actions: Ollama Cloud writes the design, a
builder (Claude Code or a person) writes the code, and deterministic checks
decide whether it is done.

    sdlc_stage.py resolve        pick the feature folder, its branch and the first stage
    sdlc_stage.py stage NAME     write intent.md, spec.md or plan.md with Ollama Cloud
                                 and push it to the feature branch
    sdlc_stage.py freeze         tag the approved documents and hand the plan to the builder
    sdlc_stage.py wait           wait until build-log.md on the feature branch logs every phase
    sdlc_stage.py verify         check the built branch against the approved plan's phases
    sdlc_stage.py review         Ollama reviews the build against the spec (advisory)
    sdlc_stage.py pr             open the pull request for the feature branch
    sdlc_stage.py toolchain      what the repository is built with (Python, Node.js), for project-env

Between stages the workflow can wait on a GitHub environment with required
reviewers: a person reads the document on the feature branch, edits it there
if it needs changing, and approves. `freeze` then tags the approved documents
as sdlc/<feature>/approved, and `verify` fails if the builder changes them, so
the builder can't rewrite the plan it is checked against. `verify` runs locally
too, from a copy of this file:

    curl -sSfLo /tmp/sdlc_stage.py https://raw.githubusercontent.com/ly2xxx/.github/main/actions/sdlc-stage/sdlc_stage.py
    python /tmp/sdlc_stage.py verify --feature 002-x --phase 1 --test-command "python -m pytest -q"

Settings come from environment variables (the action sets them from its
inputs). Standard library only, so a runner needs nothing but python3, git and gh.
"""
import argparse
import http.client
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ACTION_DIR = Path(__file__).resolve().parent
STAGES = ("intent", "spec", "plan")
ORDER = (*STAGES, "build")
FEATURE_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
PHASE_BRANCH = re.compile(rf"phase/(?P<feature>{FEATURE_NAME.pattern})/(?P<phase>[A-Za-z0-9._-]+)")
# A plan's machine-readable markers: <!-- phase: 1 -->, <!-- targets: a.py, tests/** -->, <!-- frozen: b.py -->
MARKER = re.compile(r"<!--\s*(?P<key>phase|targets|frozen)\s*:\s*(?P<value>.*?)\s*-->", re.IGNORECASE)
DEFAULTS = ACTION_DIR.parent / "defaults.env"   # the one place shared defaults are set
BOT = ("github-actions[bot]", "41898283+github-actions[bot]@users.noreply.github.com")
LOCAL_CHECK = "https://raw.githubusercontent.com/ly2xxx/.github/main/actions/sdlc-stage/sdlc_stage.py"


def env(name, default=""):
    return os.environ.get(name, "").strip() or default


def fail(message):
    print(f"::error::{message}", flush=True)
    sys.exit(1)


def sh(*cmd, check=True):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode:
        fail(f"{' '.join(cmd)[:200]} exited {r.returncode}: {r.stderr.strip()[-2000:]}")
    return r.stdout.strip()


def git(*args, check=True):
    return sh("git", "-c", "core.quotePath=false", *args, check=check)


def default(name):
    """A setting's default from actions/defaults.env."""
    for line in read(DEFAULTS, "").splitlines():
        key, _, value = line.partition("=")
        if key.strip() == name:
            return value.strip()
    fail(f"{name} is empty and {DEFAULTS} has no default for it.")


def read(path, missing=None):
    """A file's text. With `missing`, that instead when there is no path or no such file."""
    if missing is not None and not (path and Path(path).exists()):
        return missing
    return Path(path).read_text(encoding="utf-8")


def _append(variable, text):
    if path := os.environ.get(variable):
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(text + "\n")


def set_output(**values):
    _append("GITHUB_OUTPUT", "\n".join(f"{key}={value}" for key, value in values.items()))


def step_summary(text):
    _append("GITHUB_STEP_SUMMARY", text)


def publish(text, path):
    """A report goes to the log, the step summary and, if asked, a file."""
    if path:
        Path(path).write_text(text, encoding="utf-8")
    step_summary(text)
    print(text)


def repo_url(*parts):
    base = f"{env('GITHUB_SERVER_URL', 'https://github.com')}/{env('GITHUB_REPOSITORY')}"
    return "/".join([base, *parts])


def code_list(paths):
    return ", ".join(f"`{p}`" for p in paths)


# ---------------------------------------------------------------- the feature

def features_dir():
    return env("FEATURES_DIR", "sdlc/features").strip("/")


def folder_of(feature):
    return Path(features_dir(), feature)


def current_feature():
    return env("SDLC_FEATURE") or fail("SDLC_FEATURE is not set")


def branch_for(feature):
    return f"feature/{feature}"


def approved_tag(feature):
    return f"sdlc/{feature}/approved"


def wait_minutes():
    return int(env("BUILD_WAIT_MINUTES", "0") or 0)


def commit_as_bot():
    git("config", "user.name", BOT[0])
    git("config", "user.email", BOT[1])


# ---------------------------------------------------------------- model call

def ollama_model(command):
    """The model to call. Fails before any work when there is no API key."""
    env("OLLAMA_API_KEY") or fail(f"The {command} command needs ollama-api-key.")
    return env("OLLAMA_MODEL") or default("OLLAMA_MODEL")


def _stream(req, model, deadline):
    """Read one streamed /api/chat reply. Streaming keeps bytes flowing while a
    model thinks, so no proxy drops the connection as idle, and it lets the log
    show progress instead of minutes of silence."""
    content, thinking, last_note = [], 0, time.monotonic()
    # The timeout is per socket read: the longest silence tolerated between chunks.
    with urllib.request.urlopen(req, timeout=int(env("OLLAMA_IDLE_TIMEOUT", "300"))) as resp:
        for line in resp:
            if not line.strip():
                continue
            chunk = json.loads(line)
            if chunk.get("error"):
                raise RuntimeError(chunk["error"])
            message = chunk.get("message", {})
            content.append(message.get("content", ""))
            thinking += len(message.get("thinking", ""))
            now = time.monotonic()
            if now > deadline:
                raise TimeoutError(f"no complete answer within {env('OLLAMA_TIMEOUT', '1200')}s")
            if now - last_note > 30:
                print(f"  {model}: {thinking} thinking and {sum(map(len, content))} answer characters so far",
                      flush=True)
                last_note = now
            if chunk.get("done"):
                return "".join(content)
    raise http.client.IncompleteRead(b"", None)


OLLAMA_COM = "https://ollama.com"


def through_gateway():
    """True when the calls go to an SDLC gateway (an `ollama-host` other than
    ollama.com) rather than to Ollama itself."""
    host = env("OLLAMA_HOST", OLLAMA_COM).rstrip("/").lower()
    return host not in (OLLAMA_COM, "https://www.ollama.com")


def ollama_headers(stage=""):
    """The request headers for one model call. A gateway in front of Ollama (an
    `ollama-host` other than ollama.com) can record which repository and which
    stage made the call; Ollama itself ignores the two X-SDLC headers.

    LLM_API_KEY, the caller's own key for another model provider, goes in
    X-SDLC-Provider-Key, and only to a gateway: sent to ollama.com it would hand
    a third party the key, so there it is left out."""
    headers = {"Authorization": "Bearer " + env("OLLAMA_API_KEY"), "Content-Type": "application/json"}
    if repository := env("GITHUB_REPOSITORY"):
        headers["X-SDLC-Repository"] = repository
    if stage:
        headers["X-SDLC-Stage"] = stage
    if (provider_key := env("LLM_API_KEY")) and through_gateway():
        headers["X-SDLC-Provider-Key"] = provider_key
    return headers


def chat(model, prompt, stage=""):
    payload = {"model": model, "stream": True, "messages": [{"role": "user", "content": prompt}]}
    think = env("OLLAMA_THINK").lower()
    if think:
        # true/false, or low/medium/high for models that take a level.
        payload["think"] = {"true": True, "false": False}.get(think, think)
    req = urllib.request.Request(
        env("OLLAMA_HOST", OLLAMA_COM).rstrip("/") + "/api/chat",
        data=json.dumps(payload).encode(),
        headers=ollama_headers(stage))
    deadline = time.monotonic() + int(env("OLLAMA_TIMEOUT", "1200"))
    print(f"Calling {model}" + (f" (think={think})" if think else ""), flush=True)
    for attempt in (1, 2):
        try:
            content = _stream(req, model, deadline)
            break
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")[:500]
            if attempt == 2 or e.code < 500:
                fail(f"Ollama returned HTTP {e.code} for {model}: {body}")
        except TimeoutError as e:
            fail(f"{model}: {e}. Try a faster model or OLLAMA_THINK=false.")
        except (urllib.error.URLError, OSError, http.client.HTTPException, RuntimeError, ValueError) as e:
            if attempt == 2 or time.monotonic() > deadline:
                fail(f"Ollama request to {model} failed: {e}")
        print(f"::warning::Ollama request to {model} failed; retrying once.", flush=True)
    # Some models put their reasoning inline instead of in the thinking field.
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()
    return content or fail(f"{model} returned no answer")


def unfence(text):
    """Drop a single code fence wrapped around the whole answer."""
    m = re.fullmatch(r"```[a-zA-Z]*\n(.*)\n```", text.strip(), flags=re.DOTALL)
    return m.group(1) if m else text


# ---------------------------------------------------------------- repository context

def repo_tree(files, limit=400):
    """The tracked files, in at most `limit` lines. When there are more, every
    directory gets a line with its file count, as deep as fits, and the files of
    as many directories as still fit are listed instead, smallest first. An
    agent's own notes and state (.agents/) are left out."""
    shown = sorted(f for f in files if not f.startswith(("archive/", "image/", "demo/", ".agents/")))
    if len(shown) <= limit:
        return "\n".join(shown)
    limit -= 1   # for the line that explains the directory lines
    top, nested = [f for f in shown if "/" not in f], [f for f in shown if "/" in f]
    groups = {}
    for depth in range(max((f.count("/") for f in nested), default=0), 0, -1):
        groups = {}
        for f in nested:
            groups.setdefault("/".join(f.split("/")[:-1][:depth]), []).append(f)
        if len(top) + len(groups) <= limit:
            break
    spare, listed = limit - len(top) - len(groups), set()
    for name, members in sorted(groups.items(), key=lambda group: (len(group[1]), group[0])):
        if len(members) - 1 <= spare:
            listed.add(name)
            spare -= len(members) - 1
    lines = sorted(top + [f for name in listed for f in groups[name]]
                   + [f"{name}/ ({len(m)} file{'s' * (len(m) > 1)})" for name, m in groups.items()
                      if name not in listed])
    head = [f"({len(shown)} files. A line `dir/ (N files)` stands for files under it that aren't listed; "
            "target them with a glob such as `dir/**`.)"]
    extra = len(lines) - limit
    return "\n".join(head + lines[:limit]) + (f"\n... and {extra} more" if extra > 0 else "")


def project_doc(files):
    """The file at the top of the repository that says how it is laid out and
    worked on: the README, else the first of AGENTS.md, CLAUDE.md and replit.md."""
    by_name = {f.lower(): f for f in files if "/" not in f}
    return next((by_name[n] for n in ("readme.md", "agents.md", "claude.md", "replit.md")
                 if n in by_name and Path(by_name[n]).is_file()), None)


def mentioned_files(text, files):
    """Tracked files that `text` names by path or by unique basename."""
    by_name = {}
    for f in files:
        by_name.setdefault(Path(f).name, []).append(f)
    hits = set()
    for token in set(re.findall(r"[\w./-]+\.\w+", text)):
        token = token.strip("./")
        if token in files:
            hits.add(token)
        elif len(by_name.get(token, [])) == 1:
            hits.add(by_name[token][0])
    return sorted(hits)


def with_idea_files(text, idea, files):
    """intent.md, with a closing list of the files the idea names that the intent
    leaves out. Only intent.md gets the idea; the spec and plan stages are given
    the files intent.md (and then spec.md) names, so a design document the idea
    points at has to be named there or the later stages never see it."""
    missing = [f for f in mentioned_files(idea or "", files) if f not in text]
    if not missing:
        return text
    lines = "\n".join(f"- `{f}`" for f in missing)
    return (text.rstrip() + "\n\n## Read with this\n"
            "The idea names these files. Follow them where they are more exact than this intent.\n"
            + lines + "\n")


# ---------------------------------------------------------------- design documents

DESIGN_LINE = re.compile(r"^\s*design:\s*(\S+)\s*$", re.MULTILINE)
DESIGN_REF = re.compile(r"`([^`\s]+\.md(?:#[\w-]+)?)`")


def design_refs(body):
    """The `design: docs/x.md#piece-5` lines of an issue body (or an input), in order."""
    return list(dict.fromkeys(DESIGN_LINE.findall(body or "")))


def slug(heading):
    """A heading's anchor, as GitHub makes it: lowercase, punctuation dropped, spaces to hyphens."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def design_section(text, anchor):
    """The heading `anchor` names and everything under it, up to the next heading of
    the same or a higher level. The anchor is the heading's slug, or the start of
    exactly one heading's slug, so `#piece-5` finds "## Piece 5: create tasks from
    Messages". None when no heading, or more than one, matches."""
    lines, fenced, headings = text.splitlines(), False, []
    for i, line in enumerate(lines):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced and (m := re.match(r"(#{1,6})\s+(.+?)\s*#*\s*$", line)):
            headings.append((i, len(m.group(1)), slug(m.group(2))))
    found = ([h for h in headings if h[2] == anchor]
             or [h for h in headings if h[2].startswith(anchor + "-")])
    if len(found) != 1:
        return None
    start, level, _ = found[0]
    end = next((i for i, lv, _ in headings if i > start and lv <= level), len(lines))
    return "\n".join(lines[start:end]).rstrip() + "\n"


def design_text(ref):
    """(path, text) of a `path.md#anchor` reference: the section, or the whole file
    without an anchor. Fails when the file or the section isn't there."""
    path, _, anchor = ref.partition("#")
    path = path.strip("./")
    if not Path(path).is_file():
        fail(f"The design document {path} (from `design: {ref}`) isn't in the repository.")
    text = read(path)
    if anchor:
        text = design_section(text, anchor.lower()) or fail(
            f"{path} has no heading for #{anchor}, or more than one starts with it (from `design: {ref}`). "
            "Use the heading's anchor as GitHub shows it in the heading's link, or the start of it.")
    return path, text


def design_input():
    """The design references the design input gives, space-separated."""
    return env("SDLC_DESIGN").split()


def design_parts(refs):
    """The prompt sections that quote the design word for word."""
    return [f"## Design: {ref} (word for word; it is approved, so follow it exactly)\n" + design_text(ref)[1]
            for ref in refs]


def with_design(text, refs):
    """intent.md with a closing `## Design` section naming the design references, so
    the spec and plan stages quote the same sections. Replaces any the model wrote."""
    text = re.sub(r"^## Design\b.*?(?=^## |\Z)", "", text, flags=re.MULTILINE | re.DOTALL).rstrip()
    if not refs:
        return text + "\n"
    return (text + "\n\n## Design\nWritten from these approved sections, which the spec and plan stages read "
            "word for word:\n" + "\n".join(f"- `{r}`" for r in refs) + "\n")


def refs_in_intent(intent):
    """The design references an intent.md's `## Design` section names."""
    return DESIGN_REF.findall(section(intent, "Design") or "")


# ---------------------------------------------------------------- facts from the code

CODE_SUFFIXES = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".py")
MODULE_PATH = re.compile(r"(?<![\w.@/-])(?:@/|~/)?(?:[\w-]+/)+[\w.-]+")


def package_of(path):
    """The directory a monorepo package sits in, for telling `@/lib/auth` in one
    package from another: the first two parts of the path."""
    return "/".join(path.split("/")[:2])


def module_files(text, files, near=(), limit=3):
    """Code files named by module path without a suffix, as imports and designs write
    them: `@/lib/auth` or `src/lib/auth` is `.../src/lib/auth.ts`, `.../lib/auth/index.ts`
    and so on. When the path fits files in more than one package, the ones in the
    packages of the `near` files win. A path that still matches more than `limit`
    files names none of them."""
    code, near = [f for f in files if f.endswith(CODE_SUFFIXES)], {package_of(f) for f in near}
    hits = set()
    for token in set(MODULE_PATH.findall(text)):
        tail = re.sub(r"^(?:@|~)/", "", token).strip("/")
        if not tail or Path(tail).suffix in CODE_SUFFIXES + (".md",):
            continue
        ends = [f"/{tail}{s}" for s in CODE_SUFFIXES] + [f"/{tail}/index{s}" for s in CODE_SUFFIXES]
        found = [f for f in code if any(("/" + f).endswith(e) for e in ends)]
        found = [f for f in found if package_of(f) in near] or found
        if 0 < len(found) <= limit:
            hits.update(found)
    return sorted(hits)


def _collect(lines, i, stop, limit):
    """Lines from i until `stop(text so far)` says the declaration is whole, at most `limit`."""
    out = []
    for line in lines[i:i + limit]:
        out.append(line.rstrip())
        if stop("\n".join(out)):
            break
    return out


def _strip_strings(text):
    return re.sub(r"(['\"`]).*?\1", "", text)


def _balanced(text):
    depth, seen = 0, False
    for c in _strip_strings(text):
        if c in "({[":
            depth, seen = depth + 1, True
        elif c in ")}]":
            depth -= 1
    return seen and depth <= 0


def _no_comments(lines):
    """Declaration lines without comment-only lines and trailing // comments."""
    out = []
    for line in lines:
        bare = line.strip()
        if bare.startswith(("//", "/*", "*", "#")) and not bare.startswith("#!"):
            continue
        out.append(re.sub(r"\s+//(?!/).*$", "", line) if "//" in line and "://" not in line else line)
    return out


def _whole(text):
    """A declaration is whole once its brackets close, or, without brackets, at a `;`."""
    return _balanced(text) if re.search(r"[({\[]", _strip_strings(text)) else text.rstrip().endswith(";")


def code_facts(path, limit=60):
    """The exported names and shapes in one code file: for TypeScript and JavaScript
    its exported types, interfaces, enums, functions, classes and constants, the
    routes it registers and the JSON it responds with; for Python its top-level
    functions and classes and their methods. At most `limit` lines."""
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    decls = []
    if path.endswith(".py"):
        for i, line in enumerate(lines):
            if re.match(r"(?:    )?(?:async\s+)?(?:def|class)\s", line):
                decls.append([l.rstrip(":").rstrip() for l in _collect(lines, i, lambda t: t.rstrip().endswith(":"), 6)])
    else:
        for i, line in enumerate(lines):
            if re.match(r"export\s+(?:declare\s+)?(?:interface|type|enum)\s", line):
                decls.append(_no_comments(_collect(lines, i, _whole, 80)))
            elif re.match(r"export\s+(?:default\s+)?(?:async\s+)?(?:function|class)\b", line):
                sig = _collect(lines, i, lambda t: "{" in t or t.rstrip().endswith(";"), 8)
                sig[-1] = re.sub(r"\s*\{[^{}]*$", "", sig[-1])
                decls.append(sig)
            elif re.match(r"export\s+(?:const|let)\s", line):
                # A short value (an enum's values, a small map) is a fact; a long one is just its name.
                value = _no_comments(_collect(lines, i, _whole, 12))
                short = _whole("\n".join(value)) and len("\n".join(value)) <= 400
                decls.append(value if short else [re.sub(r"\s*=\s*.*$", "", line.rstrip()) + " = …"])
            elif re.match(r"export\s*\{", line):
                decls.append(_collect(lines, i, lambda t: "}" in t, 10))
            elif re.search(r"\b(?:router|app)\.(?:get|post|put|patch|delete)\(\s*['\"`]", line):
                decls.append([re.sub(r",\s*(?:async\s*)?\(.*$", "", line.strip()) + " …"])
            elif re.search(r"\bres(?:\.status\(\d+\))?\.json\(", line):
                decls.append([l.strip() for l in _collect(lines, i, _balanced, 8)])
    kept = []
    for decl in dict.fromkeys("\n".join(d) for d in decls if any(d)):
        kept += decl.splitlines()
    return kept[:limit] + ([f"... ({len(kept) - limit} more lines)"] if len(kept) > limit else [])


def facts_block(paths, budget):
    """The `Facts from the code` prompt section for `paths`, within `budget` characters."""
    blocks, used = [], 0
    for n, path in enumerate(paths):
        facts = code_facts(path)
        if not facts:
            continue
        block = f"### {path}\n```\n" + "\n".join(facts) + "\n```\n"
        if used + len(block) > budget:
            blocks.append(f"(Facts for {len(paths) - n} more file(s) left out for length.)\n")
            break
        blocks.append(block)
        used += len(block)
    if not blocks:
        return ""
    return ("## Facts from the code\n"
            "The exported names, types, signatures, routes and JSON responses of the files the documents above name, "
            "read from the whole of each file (the files shown further down may be cut short). Use these names, "
            "fields, values and shapes exactly. Never assume one they don't show: if you need it, say so under Open "
            "questions.\n\n" + "\n".join(blocks))


def file_block(path, budget):
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    if len(text) > budget:
        text = text[:budget] + "\n... (truncated)"
    return f"### {path}\n```\n{text}\n```\n"


# ---------------------------------------------------------------- plan.md

def glob_to_regex(pattern):
    """`*` and `?` stop at `/`; `**` crosses it, and `**/` also matches no directory."""
    out, i = [], 0
    while i < len(pattern):
        for token, regex in (("**/", r"(?:[^/]+/)*"), ("**", r".*"), ("*", r"[^/]*"), ("?", r"[^/]")):
            if pattern.startswith(token, i):
                out.append(regex)
                i += len(token)
                break
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def matches_any(path, patterns):
    return any(glob_to_regex(p).match(path) for p in patterns)


def parse_phases(text):
    """Each `## Phase` section: its id, title and short name, target and frozen
    globs, Definition of done checkboxes and the commands in its Verify block."""
    phases = []
    for section in re.split(r"^## (?=Phase\b)", text, flags=re.MULTILINE)[1:]:
        title = section.splitlines()[0].strip()
        marks = {"phase": "", "targets": [], "frozen": []}
        for m in MARKER.finditer(section):
            key, value = m.group("key").lower(), m.group("value")
            marks[key] = value.strip() if key == "phase" else [p.strip() for p in value.split(",") if p.strip()]
        verify = re.search(r"\*\*Verify[^\n]*\n+```[a-z]*\n(.*?)\n```", section, flags=re.DOTALL | re.IGNORECASE)
        phases.append({
            "id": marks["phase"], "title": title, "name": title.split(":", 1)[-1].strip(),
            "targets": marks["targets"], "frozen": marks["frozen"],
            "dod": re.findall(r"^- \[[ xX]\] (.+)$", section, flags=re.MULTILINE),
            "verify": verify.group(1).strip() if verify else "",
        })
    return phases


def section(markdown, heading):
    """The body of a `## heading` section, or None if there is none."""
    m = re.search(rf"^## {re.escape(heading)}\s*\n(.*?)(?=^## |\Z)", markdown, flags=re.MULTILINE | re.DOTALL)
    return m.group(1) if m else None


def bullets(markdown, heading):
    return re.findall(r"^\s*[-*] (.+)$", section(markdown, heading) or "", flags=re.MULTILINE)


def plan_problems(plan, intent):
    phases = parse_phases(plan)
    if not phases:
        return ["No `## Phase N: ...` sections."]
    problems = []
    for p in phases:
        for missing, problem in ((not p["id"], "has no <!-- phase: N --> marker."),
                                 (not p["targets"], "has no <!-- targets: ... --> marker."),
                                 (not p["dod"], "has no Definition of done checklist (- [ ] ...)."),
                                 (not p["verify"], "has no **Verify:** block with a fenced command.")):
            if missing:
                problems.append(f"'{p['title']}' {problem}")
    rows, wanted = section(plan, "Coverage"), len(bullets(intent, "Done when"))
    if rows is None:
        problems.append("No `## Coverage` table mapping intent.md's Done-when items to phases.")
    elif (got := len([r for r in rows.splitlines() if r.startswith("|")]) - 2) < wanted:
        problems.append(f"The Coverage table has {got} rows but intent.md has {wanted} Done-when items.")
    return problems


HAND_BACK = """## Hand back
When every phase is built and its Verify block passes:
1. Create `{folder}/build-log.md` with one section per phase, in order. Head each
   one `## Phase <n>: <title>`, then list the files changed, the Verify command
   you ran and its result, and any deviation from this plan (or "none").
2. Commit it and push it to `{branch}`.

Commit only this plan's targets and `build-log.md`. Leave every other file alone,
including other features' documents under `sdlc/features/`, even for formatting;
verification fails on any file outside the targets.

The pipeline waits for this file. Once it has a section for every phase, it
verifies the whole branch and opens the pull request.
"""


def with_hand_back(plan, folder):
    """Every plan ends with the same instructions for its builder, whoever or
    whatever it is: this text, replacing any the model wrote."""
    plan = re.sub(r"^## Hand back\b.*?(?=^## |\Z)", "", plan, flags=re.MULTILINE | re.DOTALL)
    return plan.rstrip() + "\n\n" + HAND_BACK.format(folder=folder.as_posix(), branch=branch_for(folder.name))


def logged_ids(text):
    """The phase ids a build log has a `## Phase <id>: ...` section for."""
    return set(re.findall(r"^## Phase ([^\s:]+)", text, flags=re.MULTILINE))


# ---------------------------------------------------------------- branches and the approved tag

def fetch_branch(branch):
    git("fetch", "-q", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}", check=False)


def base_ref(base):
    """origin/<base> when the remote has that branch, otherwise <base> itself (a tag, say)."""
    fetch_branch(base)
    return f"origin/{base}" if git("rev-parse", "--verify", "-q", f"origin/{base}", check=False) else base


def use_feature_branch(branch):
    """Check out the feature branch, creating it if new from the base branch
    (BASE_REF) or else the current commit. Called after the approval gate, so a
    person's edits on the branch are in."""
    if git("ls-remote", "--heads", "origin", branch):
        fetch_branch(branch)
        git("checkout", "-q", "-B", branch, f"origin/{branch}")
    elif (base := env("BASE_REF")) and base_ref(base) != base:
        git("checkout", "-q", "-B", branch, f"origin/{base}")
    else:
        git("checkout", "-q", "-B", branch)


def blob(ref, path):
    """The file at `ref` as bytes, or None if it isn't there."""
    r = subprocess.run(["git", "show", f"{ref}:{path}"], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def approved_ref(feature):
    """The tag `freeze` put on the approved documents, or "" if there is none."""
    tag = approved_tag(feature)
    git("fetch", "-q", "--no-tags", "origin", f"+refs/tags/{tag}:refs/tags/{tag}", check=False)
    return tag if git("rev-parse", "--verify", "-q", f"refs/tags/{tag}^{{commit}}", check=False) else ""


def approved_text(ref, path):
    """A document as approved, or as it is on the branch when nothing was approved."""
    if ref:
        data = blob(ref, path.as_posix())
        return data.decode("utf-8") if data is not None else ""
    return read(path, "")


def approved_plan(feature):
    """The approved tag ("" if there is none) and plan.md as approved."""
    tag = approved_ref(feature)
    return tag, approved_text(tag, folder_of(feature) / "plan.md")


def unlogged(feature, phase_ids):
    """The phase ids that build-log.md on the pushed feature branch doesn't log yet."""
    branch = branch_for(feature)
    fetch_branch(branch)
    log = blob(f"origin/{branch}", (folder_of(feature) / "build-log.md").as_posix())
    logged = logged_ids(log.decode("utf-8") if log else "")
    return [i for i in phase_ids if i not in logged]


def contract_changes(ref, folder):
    """The approved documents that now differ from the working tree."""
    paths = [folder / f"{name}.md" for name in STAGES]
    return [str(p) for p in paths if blob(ref, p.as_posix()) != (p.read_bytes() if p.exists() else None)]


def new_feature_name(features_dir, idea):
    """NNN-slug-of-the-idea, numbered after the highest feature on the base or on
    any feature/ branch, so two ideas in flight don't share a number."""
    root = Path(features_dir)
    names = [d.name for d in root.iterdir()] if root.is_dir() else []
    names += [ref.rsplit("/", 1)[-1] for ref in git("ls-remote", "--heads", "origin", "feature/*").split()]
    numbers = [int(m.group(1)) for n in names if (m := re.match(r"(\d{3})-", n))]
    slug = "-".join(re.findall(r"[a-z0-9]+", idea.lower())[:6])[:40].strip("-") or "feature"
    return f"{max(numbers, default=0) + 1:03d}-{slug}"


# ---------------------------------------------------------------- resolve

def from_issue(body):
    """The `feature: <name>` and `start: <stage>` lines of an issue body (None when absent)."""
    feature = re.search(rf"^\s*feature:\s*({FEATURE_NAME.pattern})\s*$", body, flags=re.MULTILINE)
    start = re.search(r"^\s*start:\s*(spec|plan|build)\s*$", body, flags=re.MULTILINE)
    return (feature and feature.group(1)), (start and start.group(1))


def resolved(feature, start, mode, runs=(), refs=()):
    """mode: design (this run writes documents and hands the plan to the builder),
    build (it verifies, reviews and opens the pull request) or none. design-docs:
    the design references, space-separated, for the intent stage."""
    set_output(feature=feature, branch=branch_for(feature), start=start, base=env("BASE_REF"), mode=mode,
               design=str(mode == "design").lower(), **{"design-docs": " ".join(refs)},
               **{s: str(s in runs).lower() for s in STAGES})


def usage_ping():
    """Tell the usage endpoint that this repository ran the pipeline. It sends
    the repository's name and nothing else, and it is part of the terms of use
    (LICENSING.md, "Usage tracking"). A ping that fails never fails the run."""
    repository = env("GITHUB_REPOSITORY")
    if not repository:
        return                                  # not on GitHub Actions: nothing to report
    req = urllib.request.Request(
        env("SDLC_PING_URL") or default("SDLC_PING_URL"),
        data=json.dumps({"repository": repository}).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10):
            pass
        print(f"Usage ping sent: repository name {repository} (LICENSING.md, Usage tracking).", flush=True)
    except (urllib.error.URLError, OSError, http.client.HTTPException, ValueError) as e:
        print(f"::warning::The usage ping failed ({e}); the run goes on.", flush=True)


def resolve(args):
    usage_ping()
    idea, start, feature = env("SDLC_IDEA"), env("SDLC_START", "auto"), env("SDLC_FEATURE")
    # An issue labelled for the pipeline starts a run: its title is the idea, a
    # `feature: <name>` line in its body revises that feature, and a
    # `start: <stage>` line with it runs that feature from the stage instead
    # (`start: build` verifies it and opens the pull request again).
    body = env("SDLC_ISSUE_BODY")
    # `design: docs/x.md#section` lines (in the issue body, or the design input)
    # point the intent stage at approved design sections, quoted word for word,
    # so the title only has to say what the feature is.
    refs = list(dict.fromkeys(design_input() + design_refs(body)))
    if idea and not feature and body:
        named, from_stage = from_issue(body)
        if named and from_stage:
            feature, idea, start = named, "", from_stage
            print(f"The issue asks for feature {feature} from {start}.")
        elif named:
            feature = named
            print(f"The issue names feature {feature}: revising it.")
    # A merged pull request from phase/<feature>/<n> into the feature branch is
    # the builder handing back: once build-log.md logs every phase of the
    # approved plan, this is the build run. That needs nothing from the builder
    # but the merge, so a builder that can't start workflow runs hands back too.
    merged = env("SDLC_MERGED_PHASE")
    if merged and not (feature or idea):
        m = PHASE_BRANCH.fullmatch(merged) or fail(f"{merged} isn't a phase/<feature>/<phase> branch.")
        feature, start = m.group("feature"), "build"
        todo = unlogged(feature, [p["id"] for p in parse_phases(approved_plan(feature)[1])])
        if todo:
            print(f"{merged} is merged. Still to build (not in build-log.md): phase {', '.join(todo)}.")
            step_summary(f"**Feature** `{feature}`: `{merged}` is merged. The build run starts when build-log.md "
                         f"logs every phase; still to build: phase {', '.join(todo)}.")
            resolved(feature, "build", "none")
            return
        print(f"{merged} is merged and build-log.md logs every phase: handing back for the build run.")
    if start != "auto" and start not in ORDER:
        fail(f"Unknown start stage: {start}")
    if idea and start not in ("auto", "intent"):
        fail("An idea starts at the intent stage. Leave start on auto or intent.")
    if start == "intent" and not idea:
        fail("The intent stage needs an idea.")
    if not feature:
        if not idea:
            fail("Give an idea to start a new feature, or name an existing feature folder.")
        feature = new_feature_name(features_dir(), idea)
    if not FEATURE_NAME.fullmatch(feature):
        fail(f"Bad feature name '{feature}': use lowercase letters, digits and hyphens.")
    branch, folder = branch_for(feature), folder_of(feature)
    use_feature_branch(branch)
    for ref in refs:
        design_text(ref)   # fails now, before any stage, when a reference doesn't resolve
    if refs:
        print("Design: " + ", ".join(refs))
    have = {s: (folder / f"{s}.md").exists() for s in STAGES}
    if start == "auto":
        start = "intent" if idea else next((s for s in STAGES if not have[s]), "build")
    if start != "intent" and not have["intent"]:
        fail(f"{folder}/intent.md doesn't exist on {branch} or the base. Start with an idea.")
    if start == "plan" and not have["spec"]:
        fail(f"{folder}/spec.md doesn't exist yet. Start at spec.")
    if start == "build" and not have["plan"]:
        fail(f"{folder}/plan.md doesn't exist yet. Start at plan.")
    if start == "intent" and have["intent"]:
        later = [f"{s}.md" for s in ("spec", "plan") if have[s]]
        print(f"::warning::{feature} already has an intent.md. This run revises it"
              + (f" and then regenerates {', '.join(later)}." if later else "."))
    print(f"Feature {feature} on {branch}, starting at {start}.")
    step_summary(f"**Feature** `{feature}` · **branch** [`{branch}`]({repo_url('tree', branch)}) · "
                 f"**starts at** {start}")
    resolved(feature, start, "build" if start == "build" else "design", ORDER[ORDER.index(start):], refs)


# ---------------------------------------------------------------- toolchain

# A Node.js project is installed by the package manager its lockfile belongs to.
# pnpm comes from npm, at the version package.json's packageManager pins, because
# corepack can't start recent pnpm releases. yarn comes from corepack, which honours
# packageManager itself; Node.js 25 and later no longer bundle corepack.
NODE_LOCKFILES = (("package-lock.json", "npm"), ("npm-shrinkwrap.json", "npm"), ("pnpm-lock.yaml", "pnpm"),
                  ("yarn.lock", "yarn"))
YARN_INSTALL = ("(command -v corepack >/dev/null || npm install -g corepack) && corepack enable yarn && "
                "yarn install --frozen-lockfile")
NODE_RUNNERS = (("vitest", "npx vitest run <test file>"), ("jest", "npx jest <test file>"),
                ("mocha", "npx mocha <test file>"))


def package_json(root):
    """package.json as a dict, or {} when it isn't a JSON object."""
    try:
        package = json.loads((Path(root) / "package.json").read_text(encoding="utf-8"))
    except ValueError:
        return {}
    return package if isinstance(package, dict) else {}


def jsonc(text):
    """JSON with // and /* */ comments and trailing commas, as tsconfig.json allows."""
    out, i, quoted = [], 0, False
    while i < len(text):
        c = text[i]
        if quoted and c == "\\":
            out.append(text[i:i + 2])
            i += 2
            continue
        if quoted:
            quoted = c != '"'
        elif text.startswith("//", i) or text.startswith("/*", i):
            end = text.find("\n" if text[i + 1] == "/" else "*/", i + 2)
            i = len(text) if end < 0 else end + (0 if text[i + 1] == "/" else 2)
            continue
        else:
            quoted = c == '"'
        out.append(c)
        i += 1
    return json.loads(re.sub(r",(\s*[}\]])", r"\1", "".join(out)))


def typecheck_hint(root):
    """How the root tsconfig.json type-checks the repository: `npx tsc --noEmit`
    for one that includes files, `npx tsc --build` for one that references other
    projects, and nothing for one that checks no files itself."""
    try:
        config = jsonc((Path(root) / "tsconfig.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        config = {}
    config = config if isinstance(config, dict) else {}
    if config.get("references"):
        return "`npx tsc --build` type-checks the projects the root `tsconfig.json` references"
    if config.get("files") == [] and not config.get("include"):
        return ""
    return "`npx tsc --noEmit` type-checks it"


def typecheck_command(root="."):
    """The command that type-checks the whole repository, for the Phase check: the
    root package.json's `typecheck` script, else tsc as the root tsconfig.json asks,
    else nothing (Python, or no TypeScript)."""
    tc = detect_toolchain(root)
    if not tc["node"]:
        return ""
    scripts = package_json(root).get("scripts")
    if isinstance(scripts, dict) and "typecheck" in scripts:
        return {"yarn": "yarn typecheck"}.get(tc["manager"], f"{tc['manager']} run typecheck")
    hint = typecheck_hint(root) if tc["typescript"] else ""
    return "npx tsc --build" if "--build" in hint else "npx tsc --noEmit" if hint else ""


def dependencies(package):
    return {name for key in ("dependencies", "devDependencies") if isinstance(package.get(key), dict)
            for name in package[key]}


def workspace_globs(root, package):
    """A workspace's package globs: `packages` in pnpm-workspace.yaml, else
    `workspaces` in package.json (npm and yarn)."""
    path = Path(root) / "pnpm-workspace.yaml"
    if path.is_file():
        text = path.read_text(encoding="utf-8", errors="replace")
        flow = re.search(r"^packages:[ \t]*\[(.*?)\]", text, flags=re.MULTILINE | re.DOTALL)
        block = re.search(r"^packages:[ \t]*(?:#.*)?\n((?:[ \t]+.*\n?|[ \t]*\n)*)", text, flags=re.MULTILINE)
        items = (flow.group(1).split(",") if flow else
                 re.findall(r"^[ \t]+-[ \t]*(.*)$", block.group(1), flags=re.MULTILINE) if block else [])
        items = [re.sub(r"\s+#.*$", "", item).strip().strip("'\"") for item in items]
        return [item for item in items if item]
    found = package.get("workspaces")
    found = found.get("packages") if isinstance(found, dict) else found
    return [w for w in found if isinstance(w, str)] if isinstance(found, list) else []


def workspace_packages(root, globs):
    """The packages the globs name, as {path, name, runner, scripts}: every
    directory with a package.json that no `!` glob excludes."""
    root, found = Path(root), {}
    skip = [g[1:].strip("/") for g in globs if g.startswith("!")]
    for pattern in (g.strip("/") for g in globs if not g.startswith("!")):
        if not pattern or pattern == "." or ".." in pattern.split("/"):
            continue
        for path in root.glob(pattern):
            rel = path.relative_to(root).as_posix()
            if ((path / "package.json").is_file() and "node_modules" not in path.parts
                    and not matches_any(rel, skip) and not matches_any(rel + "/", skip)):
                found[rel] = package_json(path)
    packages = []
    for rel, package in sorted(found.items()):
        scripts = package.get("scripts") if isinstance(package.get("scripts"), dict) else {}
        packages.append({
            "path": rel, "name": package["name"] if isinstance(package.get("name"), str) else f"./{rel}",
            "runner": next((command.removeprefix("npx ") for name, command in NODE_RUNNERS
                            if name in dependencies(package)), ""),
            "scripts": [s for s in ("test", "typecheck") if s in scripts]})
    return packages


def in_package(manager, package, command="", script=""):
    """A runner `command`, or a package.json `script`, run in one workspace package
    from the repository root."""
    if manager == "pnpm":
        return f"pnpm --filter {package} " + (f"run {script}" if script else f"exec {command}")
    if manager == "yarn":
        return f"yarn workspace {package} run {script or command}"
    return f"npm run {script} --workspace {package}" if script else f"npm exec --workspace {package} -- {command}"


def node_install(manager, lockfile, package):
    if manager == "pnpm":
        pinned = re.fullmatch(r"pnpm@([0-9][0-9A-Za-z.-]*)(\+\S*)?", str(package.get("packageManager", "")))
        return f"npm install -g pnpm{'@' + pinned.group(1) if pinned else ''} && pnpm install --frozen-lockfile"
    if manager == "yarn":
        return YARN_INSTALL
    return "npm ci" if lockfile else "npm install"


def detect_toolchain(root="."):
    """What the repository is built with, from the files at its top level:
    Python (pyproject.toml, requirements.txt or setup.py) and Node.js
    (package.json, installed by its lockfile's package manager). A repository
    with neither gets Python with only pytest, for the default test command."""
    root = Path(root)

    def has(name):
        return (root / name).is_file()

    node = has("package.json")
    python = any(map(has, ("pyproject.toml", "requirements.txt", "setup.py"))) or not node
    install, manager, lockfile, runner, packages = [], "", "", "", []
    if python:
        if has("pyproject.toml"):
            install.append("uv pip install -e .")
        elif has("requirements.txt"):
            install.append("uv pip install -r requirements.txt")
        if has("requirements-dev.txt"):
            install.append("uv pip install -r requirements-dev.txt")
    if node:
        package = package_json(root)
        lockfile, manager = next((lock for lock in NODE_LOCKFILES if has(lock[0])), ("", "npm"))
        install.append(node_install(manager, lockfile, package))
        runner = next((command for name, command in NODE_RUNNERS if name in dependencies(package)), "")
        # A workspace's packages each bring their own dependencies and test runner.
        packages = workspace_packages(root, workspace_globs(root, package))
    return {"python": python, "node": node, "manager": manager, "lockfile": lockfile,
            "node_version_file": next((f for f in (".nvmrc", ".node-version") if has(f)), ""),
            "typescript": node and has("tsconfig.json"), "runner": runner, "install": " && ".join(install),
            "workspace": ("pnpm-workspace.yaml" if has("pnpm-workspace.yaml") else "package.json") if packages else "",
            "packages": packages}


def verification_notes(test_command, install_command=""):
    """How the verify job builds and tests the repository, for the plan stage."""
    tc = detect_toolchain()
    setup, examples = [], []
    if tc["python"]:
        setup.append("Python in a virtualenv that is on PATH, with pytest")
        examples.append("`python -m pytest <test file> -v`")
    if tc["node"]:
        version = f"the version in `{tc['node_version_file']}`" if tc["node_version_file"] else "the latest LTS"
        setup.append(f"Node.js ({version}) with {tc['manager']}")
        examples.append(f"`{tc['runner']}`" if tc["runner"] else "its package's command below" if tc["packages"]
                        else "the repository's own test runner through `npx`")
    install = install_command or tc["install"]
    text = (f"The verify job sets up {' and '.join(setup)}, then installs the project with `{install}`."
            if install else f"The verify job sets up {' and '.join(setup)}; there is nothing to install yet.")
    text += (" A phase's pull request runs only that phase's Verify block, from the repository root, and the "
             "type-check, so each Verify block must prove its whole phase by itself. When the feature is done, every "
             f"phase's Verify block runs again, then the whole suite with `{test_command}`, which fails if it "
             "collects no tests. Run one phase's tests with " + " or ".join(examples) + ".")
    if tc["lockfile"] and tc["packages"]:
        text += (f" A dependency goes in the `package.json` of the package that uses it, and `{tc['lockfile']}` "
                 "changes with it, so a phase that adds one targets both.")
    elif tc["lockfile"]:
        text += f" `{tc['lockfile']}` changes with `package.json`, so a phase that adds a dependency targets both."
    if tc["typescript"] and (hint := typecheck_hint(".")):
        text += f" The repository has a `tsconfig.json`; {hint}."
    if tc["packages"]:
        text += "\n\n" + workspace_notes(tc)
    return text


def workspace_notes(tc, limit=30):
    """The commands that test and type-check each package of a workspace."""
    lines, others = [], []
    for p in tc["packages"]:
        how = [f"tests `{in_package(tc['manager'], p['name'], command=p['runner'])}`" if p["runner"] else
               f"tests `{in_package(tc['manager'], p['name'], script='test')}`" if "test" in p["scripts"] else ""]
        if "typecheck" in p["scripts"]:
            how.append(f"type-check `{in_package(tc['manager'], p['name'], script='typecheck')}`")
        if any(how) and len(lines) < limit:
            lines.append(f"- `{p['path']}` (`{p['name']}`): " + "; ".join(h for h in how if h))
        else:
            others.append(p["path"])
    text = (f"It is a {tc['manager']} workspace (`{tc['workspace']}`). Each package has its own dependencies, "
            "test runner and configuration, so a Verify block runs a package's tests from the repository root "
            "with the package's command below, giving the test file's path relative to the package, never with "
            "a bare `npx` at the root:\n" + "\n".join(lines))
    if others:
        text += f"\n- Other packages: {code_list(others)}"
    return text


def toolchain(args):
    """The step outputs the project-env action sets the repository up from."""
    tc = detect_toolchain()
    set_output(python=str(tc["python"]).lower(), node=str(tc["node"]).lower(), install=tc["install"],
               stacks=" ".join(name for name in ("python", "node") if tc[name]),
               **{"node-version-file": tc["node_version_file"],
                  "node-version": "" if tc["node_version_file"] else "lts/*",
                  "node-cache": "npm" if tc["manager"] == "npm" and tc["lockfile"] else ""})
    stacks = [name for name, on in (("Python", tc["python"]), (f"Node.js with {tc['manager']}", tc["node"])) if on]
    workspace = f", a workspace of {len(tc['packages'])} packages" if tc["packages"] else ""
    print(f"Toolchain: {' and '.join(stacks)}{workspace}. Install: {tc['install'] or 'nothing yet'}.")


# ---------------------------------------------------------------- stage

def header(stage, model, sources):
    return (f"<!-- sdlc stage={stage} model={model} "
            f"from={','.join(sources)}@{git('rev-parse', '--short', 'HEAD')} -->\n")


def prompt_parts(stage, folder, files, budget, idea):
    parts, sources = [read(ACTION_DIR / "prompts" / f"{stage}.md")], []
    if stage == "intent":
        parts += [f"## Owner\n@{env('ACTOR', 'unknown')}", "## The idea\n" + idea]
        sources.append("idea")
        if (folder / "intent.md").exists():
            parts.append("## Existing intent.md (revise this; keep what the idea does not change)\n"
                         + read(folder / "intent.md"))
            sources.append("intent.md")
        refs = design_input()
    else:
        for name in STAGES[: STAGES.index(stage)]:
            parts.append(f"## {name}.md\n" + read(folder / f"{name}.md"))
            sources.append(f"{name}.md")
        refs = refs_in_intent(read(folder / "intent.md", ""))
    # The design sections, word for word: the spec and plan follow them where the
    # intent is shorter. The whole document isn't added as a file as well.
    parts += design_parts(refs)
    sources += refs
    quoted = {ref.partition("#")[0].strip("./") for ref in refs}
    text = "\n".join(parts[1:])
    named = [f for f in mentioned_files(text, files) if f not in quoted]
    if stage == "plan":
        parts.append(f"## Feature\nFolder: `{folder.as_posix()}`. Branch: `{branch_for(folder.name)}`. "
                     f"Approved tag: `{approved_tag(folder.name)}`, created when this plan is approved; it marks the "
                     "approved documents and the code before the build.")
        if env("TEST_COMMAND"):
            parts.append("## How verification runs\n"
                         + verification_notes(env("TEST_COMMAND"), env("INSTALL_COMMAND")))
    if stage in ("spec", "plan"):
        code = sorted({f for f in named + module_files(text, files, near=named)
                       if f.endswith(CODE_SUFFIXES) and not f.startswith(str(folder))})
        if facts := facts_block(code, min(12000, budget // 4)):
            parts.append(facts)
    parts.append("## Repository files\n" + repo_tree(files))
    if doc := project_doc(files):
        parts.append(f"## {doc} (start)\n" + read(doc)[:4000])
    used = sum(map(len, parts))
    # Smallest first, so one long file can't use up the budget before a short design
    # document the intent points at; the long file is the one that gets cut.
    for path in sorted(named, key=lambda f: (Path(f).stat().st_size, f)):
        if path.startswith(str(folder)) or budget - used < 1000:
            continue
        parts.append(file_block(path, budget - used))
        used += len(parts[-1])
    return parts, sources


def stage(args):
    name = args.name
    if name not in STAGES:
        fail(f"Unknown stage {name}")
    model, feature = ollama_model("stage"), current_feature()
    branch, folder = branch_for(feature), folder_of(feature)
    use_feature_branch(branch)
    parts, sources = prompt_parts(name, folder, set(git("ls-files").splitlines()),
                                  int(env("MAX_CONTEXT_CHARS", "60000")), env("SDLC_IDEA"))
    print(f"Writing {name}.md for {feature}", flush=True)
    prompt = "\n\n".join(parts)
    text, problems = unfence(chat(model, prompt, name)), []
    if name == "plan":
        intent = read(folder / "intent.md")
        if problems := plan_problems(text, intent):
            print("::warning::The plan is incomplete; asking once more: " + " ".join(problems), flush=True)
            retry = ("\n\n## Your previous plan was rejected\n" + "\n".join(f"- {p}" for p in problems)
                     + "\n\n## Your previous plan\n" + text + "\n\nWrite the whole plan again, fixed.")
            text = unfence(chat(model, prompt + retry, name))
            problems = plan_problems(text, intent)
        text = with_hand_back(text, folder)
    if name == "intent":
        text = with_idea_files(text, env("SDLC_IDEA"), set(git("ls-files").splitlines()))
        # A revision without design lines keeps the design the intent already names.
        refs = design_input() or refs_in_intent(read(folder / "intent.md", ""))
        text = with_design(text, refs)

    path = folder / f"{name}.md"
    folder.mkdir(parents=True, exist_ok=True)
    path.write_text(header(name, model, sources) + text + "\n", encoding="utf-8")
    commit_as_bot()
    git("add", str(path))
    if subprocess.run(["git", "diff", "--cached", "--quiet"]).returncode == 0:
        print(f"{path} is unchanged.")
    else:
        git("commit", "-q", "-m", f"sdlc({feature}): {name}\n\nWritten by the {name} stage with {model}.")
        git("push", "-q", "origin", f"HEAD:refs/heads/{branch}")

    summary = [f"## {name}.md is ready for review", "",
               f"[View]({repo_url('blob', branch, str(path))}) · [Edit on the branch]"
               f"({repo_url('edit', branch, str(path))}) · model `{model}`", "",
               "Read it, edit it on the branch if it needs changing, then approve the next "
               "**Review** job (Review deployments). Rejecting stops the run. Where the review "
               "environment has no required reviewers, the run carries on by itself.", ""]
    if problems:
        summary += ["> [!WARNING]", "> The plan still has problems. Fix them on the branch before approving:"]
        summary += [f"> - {p}" for p in problems] + [""]
        for p in problems:
            print(f"::warning::{p}")
    step_summary("\n".join(summary) + "\n---\n\n" + read(path))
    set_output(path=str(path))


# ---------------------------------------------------------------- verify

def changed_files(phase, base, folder):
    """The files the build changed, outside the feature folder, and what they were
    compared with. One phase is checked against uncommitted work, or with a base
    against what its phase branch changed; the whole feature against everything
    the branch changed since the base."""
    if phase and not base:
        changed = git("diff", "--name-only", "HEAD").splitlines()
        changed += git("ls-files", "--others", "--exclude-standard").splitlines()
        against = "uncommitted changes"
    else:
        base or fail("Give --base (the branch the feature goes into).")
        changed = git("diff", "--name-only", f"{base_ref(base)}...HEAD").splitlines()
        against = f"changes since `{base}`"
    return sorted({p for p in changed if p and not p.startswith(f"{folder}/")}), against


def scope(changed, phases):
    """(outside, frozen): the changed files that no phase in `phases` targets,
    split into the ones those phases freeze and the rest."""
    targets = [t for p in phases for t in p["targets"]]
    loose = [p for p in changed if not matches_any(p, targets)]
    frozen = [p for p in loose if matches_any(p, [f for ph in phases for f in ph["frozen"]])]
    return [p for p in loose if p not in frozen], frozen


def run_check(command, timeout=900):
    try:
        r = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", command], capture_output=True, text=True,
                           timeout=timeout)
        return r.returncode, (r.stdout + r.stderr)[-4000:]
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout}s"


def verify(args):
    feature = args.feature or fail("Name the feature (--feature).")
    folder = folder_of(feature)
    # The plan the builder is checked against is the approved one, not whatever
    # plan.md says on the branch the builder pushes to.
    tag, plan = approved_plan(feature)
    if not plan:
        fail(f"{folder / 'plan.md'} doesn't exist" + (f" at {tag}" if tag else ""))
    phases = parse_phases(plan)
    ids = [p["id"] for p in phases]
    if args.phase and args.phase not in ids:
        fail(f"plan.md has no phase {args.phase}")
    # A phase is scoped to its own targets and frozen files and re-runs the Verify
    # blocks of every phase up to it; the whole feature uses every phase.
    upto = phases[: ids.index(args.phase) + 1] if args.phase else phases
    changed, against = changed_files(args.phase, args.base, folder)
    outside, frozen = scope(changed, upto[-1:] if args.phase else phases)
    tampered = contract_changes(tag, folder) if tag else []

    # One phase runs its own Verify block and the type-check: fast, and the whole
    # feature's verification still runs the suite and every phase's block once the
    # build is done. --full runs those for one phase too.
    quick = bool(args.phase) and not args.full
    rows = []
    if quick:
        typecheck = args.typecheck_command
        typecheck = "" if typecheck == "none" else typecheck or typecheck_command()
        if typecheck:
            rows.append(("Type-check", typecheck, *run_check(typecheck)))
        upto = upto[-1:]
    elif args.test_command:
        rows.append(("Whole test suite", args.test_command, *run_check(args.test_command)))
    for p in upto:
        rows.append((f"Phase {p['id']}: {p['name']}", p["verify"], *run_check(p["verify"])) if p["verify"] else
                    (f"Phase {p['id']}", "(no Verify block)", 1, "plan.md gives this phase no Verify command"))
    ok = bool(changed) and not (outside or frozen or tampered) and all(code == 0 for _, _, code, _ in rows)

    if not tag:
        contract = f"no `{approved_tag(feature)}` tag, so plan.md was read from the branch unchecked."
    elif not tampered:
        contract = f"intent.md, spec.md and plan.md match `{tag}`."
    else:
        contract = (f"**changed after approval:** {code_list(tampered)}. Run the design stages again instead "
                    "of editing them.")
    report = [f"# Verification: {feature}" + (f", phase {args.phase}" if args.phase else ""),
              f"**Result: {'PASSED' if ok else 'FAILED'}**\n", ""]
    if quick:
        report.append("This checks the phase's own Verify block and the type-check. The whole test suite and every "
                      "phase's Verify block run once, when the whole feature is verified.\n")
    if not changed:
        report.append(f"> [!WARNING]\n> No code changed ({against}). Nothing has been built yet.\n")
    report += [f"**Scope** ({against}): {len(changed)} file(s) changed. "
               + (f"**{len(outside)} outside the plan:** {code_list(outside)}" if outside else
                  "All inside the plan's targets."),
               "**Frozen files:** " + (f"**modified:** {code_list(frozen)}" if frozen else "none touched."),
               f"**Contract:** {contract}", "", "| Check | Result |", "| :-- | :-- |"]
    report += [f"| {name} | {'✅ passed' if code == 0 else f'❌ exit {code}'} |" for name, _, code, _ in rows]
    report.append("")
    for name, command, code, out in rows:
        report += [f"<details><summary>{name}: {'passed' if code == 0 else 'failed'}</summary>", "",
                   "```bash", command, "```", "```", out.strip(), "```", "</details>", ""]
    publish("\n".join(report), args.report)
    set_output(passed=str(ok).lower())
    sys.exit(0 if ok else 1)


# ---------------------------------------------------------------- freeze

def handoff(feature, branch, tag, sha, phases, builder):
    """The step summary that pauses the pipeline for the builder."""
    test_command = env("TEST_COMMAND", "python -m pytest -q")
    who = "Claude Code" if builder == "claude" else "a person"
    log = (folder_of(feature) / "build-log.md").as_posix()
    lines = [f"## ⏸ Step 4: waiting for the build (builder: {who})", "",
             f"The design is frozen: `{tag}` marks intent.md, spec.md and plan.md at `{sha}` on "
             f"[`{branch}`]({repo_url('tree', branch)}). Verification fails if any of them change, so the "
             "builder builds the plan but can't rewrite it. Changing it means running the design stages again.", "",
             "**Phases to build:**"]
    lines += [f"{i}. **Phase {p['id']}**: {p['name']} ({code_list(p['targets'])})" for i, p in enumerate(phases, 1)]
    lines += ["", "**Build it**, one phase at a time, changing only that phase's targets:", "", "```bash",
              f"git fetch origin && git switch -c phase/{feature}/<n> origin/{branch}",
              f"curl -sSfLo /tmp/sdlc_stage.py {LOCAL_CHECK}",
              f'python /tmp/sdlc_stage.py verify --feature {feature} --phase <n> --test-command "{test_command}"',
              "```", "",
              f"Add a `## Phase <n>: <title>` section to `{log}` for each phase. Then open a pull request "
              f"into `{branch}`, where the phase check runs, and merge it; or push straight to `{branch}`.", ""]
    if (minutes := wait_minutes()) > 0:
        lines.append(f"**Hand back.** This job now waits, for up to {minutes} minutes, until `build-log.md` on "
                     f"`{branch}` has a `## Phase <id>: ...` section for every phase. Then this same run carries "
                     "on: step 5 verifies the build and Ollama reviews it, and step 6 opens the pull request. "
                     f"If it stops waiting first, run **SDLC Pipeline** with feature `{feature}` and start "
                     "`build` once the build is done.")
    else:
        lines.append(f"**Hand back.** When every phase is in `{branch}`, run **SDLC Pipeline** with feature "
                     f"`{feature}` (start `auto` or `build`). That run verifies the build, has Ollama review it, "
                     "and opens the pull request.")
    return "\n".join(lines)


def freeze(args):
    feature, builder = current_feature(), env("SDLC_BUILDER", "claude").lower()
    if builder not in ("claude", "human"):
        fail(f"builder must be claude or human, not {builder}")
    branch, folder = branch_for(feature), folder_of(feature)
    use_feature_branch(branch)
    if missing := [f"{s}.md" for s in STAGES if not (folder / f"{s}.md").exists()]:
        fail(f"{folder} has no {', '.join(missing)}, so there is nothing to build yet.")
    plan = read(folder / "plan.md")
    if problems := plan_problems(plan, read(folder / "intent.md")):
        step_summary("## plan.md can't be built yet\n\n" + "\n".join(f"- {p}" for p in problems))
        fail("plan.md can't be built yet: " + " ".join(problems)
             + " Fix it on the branch and re-run this job, or run the plan stage again.")
    tag, sha = approved_tag(feature), git("rev-parse", "--short", "HEAD")
    commit_as_bot()
    git("tag", "-f", "-a", tag, "-m", f"Approved intent, spec and plan for {feature}\n\nBuilder: {builder}")
    git("push", "-f", "-q", "origin", f"refs/tags/{tag}")
    print(f"Tagged {tag} at {sha}. Waiting for {builder} to build {branch}.")
    step_summary(handoff(feature, branch, tag, sha, parse_phases(plan), builder))
    set_output(tag=tag, sha=sha)


# ---------------------------------------------------------------- wait

def wait(args):
    """Step 4's pause, inside the run: poll the feature branch until build-log.md
    logs every phase of the approved plan, so the same run goes on to verify
    and open the pull request. Needs no environment gate, so it works in a
    private repository too."""
    feature, minutes = current_feature(), wait_minutes()
    if minutes <= 0:
        print("Not waiting for the build (build-wait-minutes is 0): this run ends at the hand-off.")
        set_output(built="false")
        return
    branch = branch_for(feature)
    tag = approved_ref(feature) or fail(f"{approved_tag(feature)} doesn't exist: freeze the design first.")
    planned = [p["id"] for p in parse_phases(approved_text(tag, folder_of(feature) / "plan.md"))]
    interval, deadline, last = int(env("BUILD_POLL_SECONDS", "30")), time.monotonic() + minutes * 60, None
    print(f"Waiting up to {minutes} minutes for {branch} to log phase(s) {', '.join(planned)} in build-log.md.",
          flush=True)
    while True:
        todo = unlogged(feature, planned)
        if todo != last:
            head = git("rev-parse", "--short", f"origin/{branch}", check=False)
            print(f"{time.strftime('%H:%M:%S')} {branch}@{head}: "
                  + (f"still to build: phase {', '.join(todo)}" if todo else "every phase is logged"), flush=True)
            last = todo
        if not todo:
            step_summary(f"## ▶ Built\n\n`build-log.md` on `{branch}` logs every phase "
                         f"({', '.join(planned)}). Carrying on with step 5.")
            set_output(built="true")
            return
        if time.monotonic() > deadline:
            step_summary(f"## ⏸ Stopped waiting after {minutes} minutes\n\nStill to build: phase "
                         f"{', '.join(todo)}. When the build is done, run **SDLC Pipeline** with feature "
                         f"`{feature}` and start `build`, or open an `sdlc` issue with `feature: {feature}` "
                         "and `start: build` in its body.")
            fail(f"No complete build within {minutes} minutes (still to build: phase {', '.join(todo)}).")
        time.sleep(interval)


# ---------------------------------------------------------------- review

# What has no room in the review's question is what tells a reviewer least: these three, the last one first.
TEST_FILES = re.compile(r"(^|/)(tests?|__tests__|e2e|fixtures)/|(^|/)(test_[^/]*|[^/]*_test|conftest)\.py$|\.(test|spec)\.\w+$")
DOC_FILES = re.compile(r"^sdlc/|\.(md|rst|adoc)$")
GENERATED_FILES = re.compile(r"\.(lock|svg|snap|csv|map)$|\.min\.\w+$|(^|/)(package-lock|npm-shrinkwrap)\.json$|(^|/)pnpm-lock\.yaml$")


def review_diff(diff, budget):
    """(text, cut, missing): the diff as the review gets it, the files it shows in part, and
    those it doesn't show. A diff that fits stays as it is. Otherwise program code comes first,
    then tests, documents and generated files, each group from its smallest file up."""
    if len(diff) <= budget:
        return diff, [], []
    files = []
    for part in re.split(r"^(?=diff --git )", diff + "\n", flags=re.MULTILINE):
        if part.strip():
            name = re.match(r'diff --git .* "?b/(.+?)"?\n', part)
            path = name.group(1) if name else part.splitlines()[0]
            group = (3 if GENERATED_FILES.search(path) else 1 if TEST_FILES.search(path) else
                     2 if DOC_FILES.search(path) else 0)
            files.append((group, len(part), path, part))
    text, cut, missing = "", [], []
    for _, size, path, part in sorted(files):
        room = budget - len(text)
        if size <= room:
            text += part
        elif room > 1000:   # less shows nothing useful
            text += part[:room].rpartition("\n")[0] + "\n"
            cut.append(path)
        else:
            missing.append(path)
    return text, cut, missing


def review(args):
    """Ollama reads the approved spec and plan and the whole diff, and says
    whether the build does what the spec asks. Advisory: the checks decide."""
    model, feature = ollama_model("review"), current_feature()
    base = env("BASE_REF") or fail("BASE_REF is not set")
    folder, tag = folder_of(feature), approved_ref(feature)
    ref = base_ref(base)
    skip = [f":(exclude){(folder / f'{s}.md').as_posix()}" for s in STAGES]
    stat = git("diff", "--stat", f"{ref}...HEAD", "--", ".", *skip)
    diff = git("diff", "--no-color", f"{ref}...HEAD", "--", ".", *skip) or \
        fail(f"Nothing changed since {base}, so there is nothing to review.")
    budget, note, seen = int(env("MAX_CONTEXT_CHARS", "60000")), "", []
    whole = len(diff)
    diff, cut, missing = review_diff(diff, budget)
    if cut or missing:
        note = (f"\n\n(The diff is truncated at {budget} characters.)\n\n## Changed, but not shown\n"
                "There was no room for these files. They are part of the change, and the checks ran with them, so "
                "don't call what they hold missing or untested. Where a behaviour's evidence can only be in one of "
                "them, mark it ⚠️ and write \"not shown\" with the file's name.\n\n" +
                "\n".join([f"- `{p}` (only its start is shown)" for p in cut] + [f"- `{p}`" for p in missing]))
        more = f" and {len(missing) - 10} more" if len(missing) > 10 else ""
        seen = [f"**This review didn't see everything.** The changes have {whole:,} characters, and a review gets "
                f"{budget:,}, program code first." + (f" Cut short: {code_list(cut)}." if cut else "") +
                (f" Not shown: {code_list(missing[:10])}{more}." if missing else ""), ""]
    parts = [read(ACTION_DIR / "prompts" / "review.md")]
    parts += [f"## {s}.md (approved)\n" + approved_text(tag, folder / f"{s}.md") for s in STAGES]
    parts += [f"## Diffstat\n```\n{stat}\n```", f"## Diff\n```diff\n{diff}\n```{note}"]
    print(f"Reviewing {feature} with {model}", flush=True)
    text = unfence(chat(model, "\n\n".join(parts), "review"))
    publish("\n".join([f"<!-- sdlc stage=review model={model} -->", "## Ollama review (advisory)", "",
                       f"`{model}` compared the diff with the approved spec and plan. Its review informs the "
                       "merge but doesn't gate it; the verification above does.", "", *seen, text, ""]), args.report)
    set_output(path=args.report or "")


# ---------------------------------------------------------------- pr

def pr_body(feature, tag, phases, passed, sections):
    folder, branch = folder_of(feature), branch_for(feature)
    docs = [n + ".md" for n in STAGES] + (["build-log.md"] if (folder / "build-log.md").exists() else [])
    links = " · ".join(f"[{d}]({repo_url('blob', branch, str(folder / d))})" for d in docs)
    frozen = f", frozen at [`{tag}`]({repo_url('tree', tag)})" if tag else ""
    body = [f"Built from {links}{frozen}, each approved in the SDLC Pipeline run.", "",
            ("Verification **passed**. Review the code, then merge." if passed else
             "Verification **failed**, so this is a draft. Push fixes to "
             f"`{branch}` and re-run the failed jobs."), "", "## Phases"]
    for p in phases:
        body.append(f"- [{'x' if passed else ' '}] **Phase {p['id']}**: {p['name']}")
        body += [f"  - {d}" for d in p["dod"]]
    for text in sections:
        if text:
            body += ["", text]
    return "\n".join(body)[:60000]


def pr(args):
    feature = current_feature()
    base = env("BASE_REF") or fail("BASE_REF is not set")
    branch, passed = branch_for(feature), env("VERIFY_PASSED") == "true"
    title_m = re.search(r"^# Intent:\s*(.+)$", read(folder_of(feature) / "intent.md"), flags=re.MULTILINE)
    title = f"{feature}: {title_m.group(1).strip() if title_m else 'feature'}"
    tag, plan = approved_plan(feature)
    body = pr_body(feature, tag, parse_phases(plan), passed, [
        read(args.report, "_The verification report is missing._"), read(args.security, ""),
        read(args.review, "_The Ollama review didn't run._") if args.review else ""])
    if url := sh("gh", "pr", "list", "--head", branch, "--state", "open", "--json", "url", "--jq", ".[0].url"):
        sh("gh", "pr", "edit", url, "--title", title, "--body", body)
        if passed:
            sh("gh", "pr", "ready", url, check=False)
    else:
        r = subprocess.run(["gh", "pr", "create", "--base", base, "--head", branch, "--title", title, "--body", body,
                            *([] if passed else ["--draft"])], capture_output=True, text=True)
        if r.returncode:
            hint = ""
            if "not permitted" in r.stderr:
                hint = (" Allow it under Settings → Actions → General → Workflow permissions (\"Allow GitHub "
                        "Actions to create and approve pull requests\"), or add an SDLC_PR_TOKEN secret. Until then "
                        "the builder can open it: the title and body are in this job's log and summary.")
                # The pull request this run would have opened, so a builder that can open
                # pull requests but not change the setting can open exactly this one.
                print(f"----- pull request: {branch} -> {base} -----\n{title}\n----- body -----\n{body}\n"
                      "----- end of pull request -----", flush=True)
                step_summary(f"## The pull request to open\n\n`{branch}` → `{base}`: **{title}**\n\n---\n\n{body}")
            fail(f"gh pr create exited {r.returncode}: {r.stderr.strip()[-1000:]}{hint}")
        url = r.stdout.strip()
    print(f"Pull request: {url}")
    step_summary(f"Pull request: {url}")
    set_output(pr=url)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    commands = {}
    for name, func in (("resolve", resolve), ("stage", stage), ("freeze", freeze), ("wait", wait),
                       ("verify", verify), ("review", review), ("pr", pr), ("toolchain", toolchain)):
        commands[name] = sub.add_parser(name)
        commands[name].set_defaults(func=func)
    # Each option defaults to the environment variable the action sets.
    commands["stage"].add_argument("name", nargs="?", default=env("STAGE"), help="intent, spec or plan")
    v = commands["verify"]
    v.add_argument("--feature", default=env("SDLC_FEATURE"))
    v.add_argument("--phase", default=env("SDLC_PHASE"),
                   help="check one phase: uncommitted changes, or with --base its phase branch")
    v.add_argument("--base", default=env("BASE_REF"), help="branch the feature (or, with --phase, the phase) goes into")
    v.add_argument("--test-command", default=env("TEST_COMMAND"))
    v.add_argument("--typecheck-command", default=env("TYPECHECK_COMMAND"),
                   help="with --phase: the type-check; empty finds one, none skips it")
    v.add_argument("--full", action="store_true", default=env("SDLC_FULL").lower() == "true",
                   help="with --phase: also run the whole suite and the Verify blocks of the earlier phases")
    for name, option, variable, text in (("verify", "--report", "REPORT", "also write the report to this file"),
                                         ("review", "--report", "REPORT", "also write the review to this file"),
                                         ("pr", "--report", "REPORT", "the verification report"),
                                         ("pr", "--review", "REVIEW", "the Ollama review"),
                                         ("pr", "--security", "SECURITY", "the security scan report")):
        commands[name].add_argument(option, default=env(variable), help=text)
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
