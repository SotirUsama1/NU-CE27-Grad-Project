"""Step 8: the benchmark runner (resume, stop on API errors) with a fake subprocess."""
import importlib.util
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location('run_benchmark', os.path.join(HERE, '..', 'tools', 'run_benchmark.py'))
rb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rb)


def write(path, recs):
    with open(path, 'a', encoding='utf-8') as f:
        for r in recs:
            f.write(json.dumps(r) + '\n')


def test_done_counts(tmp_path):
    p = str(tmp_path / 'b.jsonl')
    write(p, [{'type': 'run', 'scenario': 'S1'}, {'type': 'run', 'scenario': 'S1'},
              {'type': 'llm_attempt', 'scenario': 'S1'},
              {'type': 'run', 'scenario': 'S5B', 'replan': 1},      # a replan call is not a finished run
              {'type': 'mission', 'scenario': 'S5B'}])
    assert rb.done_counts(p) == {'S1': 2, 'S5B': 1}
    assert rb.done_counts(str(tmp_path / 'none.jsonl')) == {}


def fake_run(log_lines_per_call, calls):
    def run(cmd, **kw):
        calls.append(cmd)
        path = cmd[cmd.index('--log') + 1]
        sid = cmd[2]
        write(path, [r for r in log_lines_per_call(sid)])
        return subprocess.CompletedProcess(cmd, 0, stdout='', stderr='')
    return run


def run_main(monkeypatch, tmp_path, argv, recs):
    calls = []
    monkeypatch.setattr(rb, 'ROOT', str(tmp_path))
    monkeypatch.setattr(subprocess, 'run', lambda cmd, **kw: (
        calls.append(cmd) if cmd[1].endswith(('plan.py', 'run_mission.py')) else None) or
        (write(cmd[cmd.index('--log') + 1], recs(cmd[2])) if '--log' in cmd else None) or
        subprocess.CompletedProcess(cmd, 0, stdout='', stderr=''))
    monkeypatch.setattr(sys, 'argv', ['x', '--provider', 'groq'] + argv)
    monkeypatch.setenv('GROQ_API_KEY', 'k')
    rb.main()
    return calls


def ok_recs(sid):
    kind = 'run' if sid in rb.PLAN_SCENARIOS else 'mission'
    return [{'type': kind, 'scenario': sid}]


def test_resume_only_missing_runs(monkeypatch, tmp_path, capsys):
    calls = run_main(monkeypatch, tmp_path, ['--runs', '2', '--scenarios', 'S1', 'S5B'], ok_recs)
    assert [c[2] for c in calls] == ['S1', 'S1', 'S5B', 'S5B']
    assert '--reference' in calls[2] and '--reference' not in calls[0]
    calls = run_main(monkeypatch, tmp_path, ['--runs', '3', '--scenarios', 'S1', 'S5B'], ok_recs)
    assert [c[2] for c in calls] == ['S1', 'S5B']                    # one more of each, nothing repeated
    assert os.path.exists(next(iter(
        os.path.join(d, f) for d, _, fs in os.walk(tmp_path) for f in fs if f.endswith('.md'))))


def test_max_runs_and_api_error_stop(monkeypatch, tmp_path, capsys):
    calls = run_main(monkeypatch, tmp_path, ['--runs', '5', '--scenarios', 'S1', '--max-runs', '2'], ok_recs)
    assert len(calls) == 2
    bad = lambda sid: [{'type': 'llm_attempt', 'outcome': 'api_error', 'scenario': sid},
                       {'type': 'run', 'scenario': sid}]
    tmp2 = tmp_path / 'x'
    tmp2.mkdir()
    calls = run_main(monkeypatch, tmp2, ['--runs', '5', '--scenarios', 'S2'], bad)
    assert len(calls) == 2                                           # stops after 2 failing runs in a row
    assert 'stopped: 2 runs in a row failed' in capsys.readouterr().out


def test_unanswered_runs_are_done_again(tmp_path):
    """A run where every attempt was an API error (a free-tier limit) does not count as finished."""
    p = str(tmp_path / 'b.jsonl')
    write(p, [{'type': 'run', 'scenario': 'S1', 'run': 'a', 'ok': True, 'attempt_outcomes': ['ok']},
              {'type': 'run', 'scenario': 'S1', 'run': 'b', 'ok': False, 'attempt_outcomes': ['api_error']},
              {'type': 'run', 'scenario': 'S5B', 'run': 'c', 'replan': 1, 'ok': False,
               'attempt_outcomes': ['api_error']},
              {'type': 'mission', 'scenario': 'S5B', 'run': 'c'},
              {'type': 'run', 'scenario': 'S5B', 'run': 'd', 'replan': 1, 'ok': True, 'attempt_outcomes': ['ok']},
              {'type': 'mission', 'scenario': 'S5B', 'run': 'd'}])
    assert rb.done_counts(p) == {'S1': 1, 'S5B': 1}
