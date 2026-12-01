from memtrap.config import Settings
from memtrap.experiments.b0_smoke import run_checks


def test_run_checks_reports_pass_fail_and_catches_exceptions():
    def ok(s, raw): raw["x"] = 1; return "fine"
    def bad(s, raw): raise RuntimeError("boom")
    res, raw = run_checks(Settings(_env_file=None), [("a", ok), ("b", bad)])
    assert res[0] == ("a", True, "fine") and res[1][1] is False and "boom" in res[1][2]
    assert "b" in raw["errors"] and raw["x"] == 1
