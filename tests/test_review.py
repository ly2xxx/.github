"""What the review stage shows the model of a change, and what it says about the rest."""
import re

import pytest

import sdlc_stage as s
from conftest import FEATURE, git


def part(path, letters):
    head = f"diff --git a/{path} b/{path}\n"
    return head + ("+" * 9 + "\n") * ((letters - len(head)) // 10)


def names(text):
    return re.findall(r"^diff --git .* b/(.+)$", text, flags=re.MULTILINE)


def test_a_diff_that_fits_stays_exactly_as_it_is():
    diff = (part("docs/a.md", 400) + part("app/z.py", 400)).strip()
    assert s.review_diff(diff, len(diff)) == (diff, [], [])


def test_in_a_long_diff_program_code_comes_first_and_the_smallest_first():
    paths = {"README.md": 300, "app/big.py": 900, "app/small.py": 300, "docs/guide.md": 9000, "package-lock.json": 200, "sdlc/features/001-x/build-log.md": 400,
             "src/__tests__/a.ts": 300, "src/b.spec.ts": 350, "tests/fixtures/x.json": 420, "tests/test_a.py": 500, "app/logo.svg": 100, "requirements.txt": 200}
    text, cut, missing = s.review_diff("".join(part(*one) for one in sorted(paths.items())), 11000)
    assert names(text) == ["requirements.txt", "app/small.py", "app/big.py", "src/__tests__/a.ts", "src/b.spec.ts", "tests/fixtures/x.json", "tests/test_a.py",
                           "README.md", "sdlc/features/001-x/build-log.md", "docs/guide.md"]
    assert (cut, missing) == (["docs/guide.md"], ["app/logo.svg", "package-lock.json"])


def test_a_file_is_cut_at_the_end_of_a_line_and_the_budget_holds():
    text, cut, missing = s.review_diff(part("app/a.py", 3005) + part("app/b.py", 5005) + part("app/c.py", 6005), 6007)
    assert (cut, missing) == (["app/b.py"], ["app/c.py"])
    assert 5990 < len(text) <= 6007 and text.endswith("+++++++++\n") and part("app/a.py", 3005) in text


def test_a_file_with_room_for_a_few_lines_only_is_not_shown():
    text, cut, missing = s.review_diff(part("app/a.py", 3000) + part("app/b.py", 5000), 3900)
    assert names(text) == ["app/a.py"] and (cut, missing) == ([], ["app/b.py"])


def test_one_line_that_is_too_long_is_not_shown_in_part():
    assert s.review_diff("diff --git a/x.js b/x.js\n+" + "x" * 9000, 5000) == ("diff --git a/x.js b/x.js\n", ["x.js"], [])


@pytest.fixture
def review(repo, monkeypatch, tmp_path):
    """Runs the review of what the test commits; gives the question and the report."""
    monkeypatch.setenv("SDLC_FEATURE", FEATURE)
    monkeypatch.setenv("OLLAMA_API_KEY", "key")
    asked = []
    monkeypatch.setattr(s, "chat", lambda model, prompt, stage="": asked.append(prompt) or "### Verdict\nMeets the spec. Fine.")

    def run(files, budget="60000"):
        for path, text in files.items():
            (repo / path).parent.mkdir(parents=True, exist_ok=True)
            (repo / path).write_text(text)
        git(repo, "add", ".")
        git(repo, "commit", "-q", "-m", "build")
        monkeypatch.setenv("MAX_CONTEXT_CHARS", budget)
        monkeypatch.setattr("sys.argv", ["sdlc_stage.py", "review", "--report", str(tmp_path / "review.md")])
        s.main()
        return asked[-1], (tmp_path / "review.md").read_text()
    return run


def test_a_review_that_sees_everything_says_nothing_about_it(review, repo):
    question, report = review({"app/greet.py": "def greet():\n    return 'hello'\n", "docs/a.md": "# A\n"})
    diff = git(repo, "diff", "--no-color", "origin/main...HEAD", "--", ".", *(f":(exclude)sdlc/features/{FEATURE}/{n}.md" for n in s.STAGES))
    assert question.endswith(f"\n\n## Diff\n```diff\n{diff}\n```") and "not shown" not in question.partition("## Diffstat")[2]
    assert "Fine." in report and "Not shown" not in report


def test_a_long_change_names_what_the_review_did_not_see(review):
    question, report = review({"app/greet.py": "a = 1\n" * 100, "docs/a b.md": "words\n" * 900, "tests/test_é.py": "b = 2\n" * 300, "app/grüße.py": "c = 3\n" * 50}, "4500")
    assert names(question) == ["app/grüße.py", "app/greet.py", "tests/test_é.py"]
    assert "## Changed, but not shown\n" in question and question.endswith("- `docs/a b.md`")
    assert "**This review didn't see everything.**" in report and "Not shown: `docs/a b.md`." in report and "Cut short" not in report
    assert report.index("didn't see everything") < report.index("### Verdict")


def test_a_renamed_and_a_deleted_file_keep_their_names(review, repo):
    git(repo, "mv", "tests/test_old.py", "tests/test_new.py")
    git(repo, "rm", "-q", "README.md")
    question, _ = review({"app/greet.py": "a = 1\n" * 300}, "1500")
    assert names(question) == ["app/greet.py"] and question.endswith("- `tests/test_new.py`\n- `README.md`")
    assert "- `app/greet.py` (only its start is shown)\n" in question


def test_many_unseen_files_are_counted_in_the_report(review):
    question, report = review({f"app/m{i:02}.py": "a = 1\n" * 200 for i in range(20)}, "3000")
    assert question.count("- `app/") == 19 and "`app/m11.py` and 8 more." in report and "`app/m12.py`" not in report
