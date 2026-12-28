from lr.align import verify_finding, numbered
from lr.common import cost_usd
from lr.dupes import tfidf, tokens, pairs
from lr.report import readiness, difficulty_band, READY, FIX, HUMAN, SEND_BACK

TESTS = {"tests/test_outputs.py": "import os\n\ndef test_file():\n    assert os.path.exists('/app/out.csv')\n    assert open('/app/out.csv').read().count(',') == 3\n"}


def finding(**kw):
    base = {"requirement": "r", "instruction_says": "nothing", "test_file": "tests/test_outputs.py",
            "line_start": 4, "line_end": 4, "quote": "os.path.exists('/app/out.csv')", "severity": "minor"}
    base.update(kw)
    return base


def test_quote_inside_cited_lines_is_kept():
    assert verify_finding(finding(), TESTS)


def test_quote_not_in_file_is_dropped():
    assert not verify_finding(finding(quote="/app/result.json"), TESTS)


def test_wrong_file_or_far_lines_is_dropped():
    assert not verify_finding(finding(test_file="tests/other.py"), TESTS)
    assert not verify_finding(finding(line_start=40, line_end=41), TESTS)


def test_whitespace_differences_are_tolerated():
    assert verify_finding(finding(quote="  assert   os.path.exists('/app/out.csv')\n"), TESTS)


def test_numbered_lines():
    assert numbered("a\nb").splitlines()[1] == "   2| b"


def test_cost():
    assert cost_usd("claude-opus-5-6", {"input_tokens": 1_000_000, "output_tokens": 0}) == 4.0
    assert cost_usd("claude-sonnet-5-6", {"output_tokens": 1_000_000, "cache_read_input_tokens": 1_000_000}) == 10.1


def test_duplicate_rule_needs_same_category_below_high_bar():
    docs = {"a": tokens("recover the secret key from the git repository history"),
            "b": tokens("recover the secret key from the git repository history quickly"),
            "c": tokens("train a small neural network on images")}
    v = tfidf(docs)
    assert pairs(v, 0.4, 0.99, {"a": "x", "b": "y", "c": "x"}) == []
    assert [p["b"] for p in pairs(v, 0.4, 0.99, {"a": "x", "b": "x", "c": "x"})] == ["b"]


def probe(u, r):
    return {"flags": {"passes_untouched_work": u, "rejects_reference_solution": r, "verifier_did_not_report": False}}


def test_readiness_levels():
    assert readiness(probe(False, False), {"findings": []}, [])[0] == READY
    assert readiness(probe(True, False), None, [])[0] == SEND_BACK
    assert readiness(probe(False, True), None, [])[0] == SEND_BACK
    f = finding(severity="would_fail_a_reasonable_solution")
    assert readiness(probe(False, False), {"findings": [f]}, [])[0] == FIX
    assert readiness(probe(False, False), {"findings": [finding()]}, [])[0] == READY  # minor stays a note
    assert readiness(probe(False, False), None, [{"other": "x", "similarity": 0.5}])[0] == FIX
    assert readiness(probe(False, False), {"error": "stop_reason=refusal"}, [])[0] == HUMAN
    assert readiness(probe(False, True), {"error": "x"}, [])[0] == SEND_BACK


def test_band():
    assert difficulty_band({}) == "not_sampled"
    assert difficulty_band({"m": [1.0, 1.0]}) == "always_solved"
    assert difficulty_band({"m": [0.0, None]}) == "never_solved"
    assert difficulty_band({"m": [1.0, 0.0]}) == "sometimes_solved"
    assert difficulty_band({"m": [0.0, 0.0]}, {"m": ["stopped_refusal", "stopped_refusal"]}) == "declined"


from lr.lint import lint_files

GOOD = {"instruction.md": "Do the thing.", "task.toml": "[metadata]\ndifficulty='easy'\ncategory='x'\n[verifier]\ntimeout_sec=1\n[agent]\ntimeout_sec=1\n[environment]\ndocker_image='a:b'\n",
        "tests/test.sh": "pytest; echo 1 > /logs/verifier/reward.txt", "solution/solve.sh": "echo hi"}


def test_lint_clean_task():
    assert lint_files(GOOD) == []


def test_lint_structure_and_drift():
    bad = dict(GOOD); del bad["solution/solve.sh"]
    assert [x["level"] for x in lint_files(bad)] == ["block"]
    drift = dict(GOOD, **{"solution/solve.sh": "apt-get install -y dpkg-dev=1.22.21\npip install requests numpy==2.0\npip install -e .\ngit clone https://github.com/a/b.git"})
    texts = " ".join(x["text"] for x in lint_files(drift))
    assert "dpkg-dev=1.22.21" in texts and "requests" in texts and "numpy" not in texts
    assert "local package" in texts and "default branch" in texts
    local = dict(GOOD, **{"tests/test_outputs.py": "requests.get('http://localhost:8080')\nclone git@localhost:/git/p"})
    assert lint_files(local) == []
