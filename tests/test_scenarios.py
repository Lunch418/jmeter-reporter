"""End-to-end scenarios on synthetic Jenkins archives: TUI (real key presses) and CLI.

The XML files are written here independently of the project code, the way the Jenkins
Performance plugin writes them: average = integer division, percentile index =
floor(n * p) - 1, '_' instead of ':' and '/' in dashboard tags. n = 37 on purpose, so
n * p is not a whole number and the JMeter and Jenkins formulas differ.
"""
import asyncio
import csv
import math
import random
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HEADER = ['timeStamp', 'elapsed', 'label', 'responseCode', 'responseMessage', 'threadName',
          'dataType', 'success', 'failureMessage', 'bytes', 'sentBytes', 'grpThreads',
          'allThreads', 'URL', 'Latency', 'IdleTime', 'Connect']
LABELS = ['01 · Вход', '02 · Мои документы', '03 · Справочно: TC / транзакция',
          '04 · Журнал (событий)']


def plugin_tag(label):
    return label.replace(':', '_').replace('/', '_')


def make_jtl(path, labels=LABELS, n=37, seed=1, tail=''):
    rnd = random.Random(seed)
    rows, ts = [], 1798048174644
    for _ in range(n):
        for label in labels:
            elapsed = int(rnd.expovariate(1 / 150)) + 3
            ok = rnd.random() > 0.1
            rows.append({'timeStamp': ts, 'elapsed': elapsed, 'label': label,
                         'responseCode': '200' if ok else '500',
                         'responseMessage': 'OK' if ok else 'Internal Server Error',
                         'threadName': 'Группа 1-1', 'dataType': 'text',
                         'success': 'true' if ok else 'false', 'failureMessage': '',
                         'bytes': 100, 'sentBytes': 50, 'grpThreads': 1, 'allThreads': 1,
                         'URL': 'https://example.test/api', 'Latency': elapsed,
                         'IdleTime': 0, 'Connect': 1})
            ts += elapsed + rnd.randint(1, 50)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, HEADER)
        writer.writeheader()
        writer.writerows(rows)
        f.write(tail)
    return rows


def jenkins_stats(rows):
    grouped = {}
    for r in rows:
        grouped.setdefault(r['label'], []).append(r)
    result = {}
    for label, items in grouped.items():
        v = sorted(r['elapsed'] for r in items)
        n = len(v)
        pick = lambda p: v[max(0, math.floor(n * p) - 1)]  # noqa: E731
        result[label] = {'n': n, 'avg': sum(v) // n, 'min': v[0], 'max': v[-1],
                         'med': pick(0.5), 'p90': pick(0.9), 'p95': pick(0.95),
                         'err': round(100 * sum(r['success'] == 'false' for r in items) / n, 2)}
    return result


def write_xml(folder, rows, skew=0, which=('std', 'dash')):
    st = jenkins_stats(rows)
    folder.mkdir(parents=True, exist_ok=True)
    if 'std' in which:
        lines = ['<?xml version="1.0"?>', '<results>']
        for label, s in st.items():
            lines += ['<api>', f'\t<uri>{label}</uri>', f"\t<samples>{s['n']}</samples>",
                      f"\t<average>{s['avg'] + skew}</average>", f"\t<min>{s['min']}</min>",
                      f"\t<median>{s['med']}</median>", f"\t<ninetieth>{s['p90']}</ninetieth>",
                      f"\t<ninetyFifth>{s['p95']}</ninetyFifth>", f"\t<max>{s['max']}</max>",
                      '\t<httpCode>200</httpCode>', f"\t<errors>{s['err']}</errors>", '</api>']
        (folder / 'standardResults.xml').write_text('\n'.join(lines + ['</results>']),
                                                    encoding='utf-8')
    if 'dash' in which:
        lines = ['<?xml version="1.0"?>', '<results>']
        for section, fields in (('average', [('currentBuildAvg', 'avg')]),
                                ('median', [('currentBuildMed', 'med')]),
                                ('percentile', [('currentBuild90Line', 'p90'),
                                                ('currentBuild95Line', 'p95')])):
            lines.append(f'<{section}>')
            for label, s in st.items():
                for tag, key in fields:
                    t = plugin_tag(label)
                    lines += [f'\t<{t}>', f'\t\t<{tag}>{s[key] + skew}</{tag}>', f'\t</{t}>']
            lines.append(f'</{section}>')
        (folder / 'dashBoard_jmeter.xml').write_text('\n'.join(lines + ['</results>']),
                                                     encoding='utf-8')


def run_cli(*args):
    proc = subprocess.run([sys.executable, str(ROOT / 'convert.py'), *map(str, args)],
                          capture_output=True, text=True, encoding='utf-8', errors='replace')
    return proc.returncode, proc.stdout + proc.stderr


# ------------------------------------------------------------------ CLI ----

def test_cli_jenkins_archive_with_odd_sample_count_verifies(tmp_path):
    archive = tmp_path / 'Telegram Desktop' / 'archive(1)' / 'archive'
    rows = make_jtl(archive / 'reports' / 'jmeter.jtl')
    write_xml(archive, rows)
    code, out = run_cli(archive / 'reports' / 'jmeter.jtl', archive / 'dashBoard_jmeter.xml',
                        archive / 'standardResults.xml', tmp_path / 'r.xlsx', '--strict-verify')
    assert code == 0 and 'расхождений нет' in out, out


def test_cli_xml_from_another_run_fails_strict_verify(tmp_path):
    rows = make_jtl(tmp_path / 'jmeter.jtl', seed=7)
    write_xml(tmp_path, rows, skew=50)
    code, out = run_cli(tmp_path / 'jmeter.jtl', tmp_path / 'dashBoard_jmeter.xml',
                        tmp_path / 'standardResults.xml', tmp_path / 'r.xlsx', '--strict-verify')
    assert code == 1 and 'расхожд' in out, out


def _dashboard_one(path, tag, avg):
    path.write_text('<?xml version="1.0"?>\n<results>\n<average>\n'
                    f'\t<{tag}>\n\t\t<currentBuildAvg>{avg}</currentBuildAvg>\n\t</{tag}>\n'
                    '</average>\n</results>', encoding='utf-8')


def test_cli_ambiguous_replaced_label_is_not_guessed(tmp_path):
    rows = make_jtl(tmp_path / 'jmeter.jtl', labels=['01 · A: b', '01 · A/ b'], seed=8)
    write_xml(tmp_path, rows, which=('std',))
    _dashboard_one(tmp_path / 'dashBoard_jmeter.xml', '01 · A_ b',
                   jenkins_stats(rows)['01 · A: b']['avg'])
    code, out = run_cli(tmp_path / 'jmeter.jtl', tmp_path / 'dashBoard_jmeter.xml',
                        tmp_path / 'standardResults.xml', tmp_path / 'r.xlsx')
    assert code == 0 and '01 · A_ b' in out and 'расхожд' in out, out


def test_cli_exact_label_beats_replaced_one(tmp_path):
    rows = make_jtl(tmp_path / 'jmeter.jtl', labels=['01 · A: b', '01 · A_ b'], seed=9)
    write_xml(tmp_path, rows, which=('std',))
    _dashboard_one(tmp_path / 'dashBoard_jmeter.xml', '01 · A_ b',
                   jenkins_stats(rows)['01 · A_ b']['avg'])
    code, out = run_cli(tmp_path / 'jmeter.jtl', tmp_path / 'dashBoard_jmeter.xml',
                        tmp_path / 'standardResults.xml', tmp_path / 'r.xlsx')
    assert code == 0 and 'расхождений нет' in out, out


# ------------------------------------------------------------------ TUI ----

def _tui():
    pytest.importorskip('textual')
    from jmeter_reporter import tui
    return tui


async def _drive(app, pilot, root, target):
    """Walk the tree with Home/Down/Enter like a user until target is selected."""
    tui = _tui()
    tree = app.query_one(tui.FileTree)
    parts = target.relative_to(root).parts
    await pilot.press('home')
    await pilot.pause()
    for i in range(len(parts)):
        want = root.joinpath(*parts[:i + 1])
        for _ in range(200):
            node = tree.cursor_node
            if node is not None and node.data and Path(str(node.data.path)) == want:
                break
            await pilot.press('down')
            await pilot.pause()
        else:
            raise AssertionError(f'not in the tree: {want}')
        if want.is_dir() and tree.cursor_node.is_expanded:
            continue
        await pilot.press('enter')
        for _ in range(40):
            await pilot.pause(0.05)
            if want.is_file() or tree.cursor_node.is_expanded:
                break
    await pilot.pause(0.1)


async def _build(app, pilot):
    from textual.worker import WorkerState
    await pilot.press('ctrl+r')
    await pilot.pause(0.1)
    deadline = time.monotonic() + 60
    while any(w.group in ('build', 'preview')
              and w.state in (WorkerState.PENDING, WorkerState.RUNNING) for w in app.workers):
        assert time.monotonic() < deadline, 'build did not finish in 60 s'
        await pilot.pause(0.05)
    await pilot.pause(0.1)


def _scenario(root, jtl, picks=()):
    """Select jtl with the keyboard, optionally pick XML files, build. Returns field values and log."""
    tui = _tui()
    from textual.widgets import Input, RichLog

    async def go():
        app = tui.ReportApp(root)
        async with app.run_test(size=(170, 46)) as pilot:
            await pilot.pause(0.2)
            await _drive(app, pilot, root, jtl)
            for xml in picks:
                await _drive(app, pilot, root, xml)
            value = lambda w: app.query_one(w, Input).value  # noqa: E731
            app.query_one('#tz-custom', Input).value = '+05:00'
            await _build(app, pilot)
            log = '\n'.join(str(line.text) for line in app.query_one('#log', RichLog).lines)
            return value('#standard'), value('#dashboard'), value('#output'), log

    return asyncio.run(go())


def test_tui_jenkins_archive_layout_end_to_end(tmp_path):
    archive = tmp_path / 'Telegram Desktop' / 'archive(1)' / 'archive'
    rows = make_jtl(archive / 'reports' / 'jmeter.jtl')
    write_xml(archive, rows)
    std, dash, out, log = _scenario(tmp_path, archive / 'reports' / 'jmeter.jtl')
    assert std == str(archive / 'standardResults.xml')
    assert dash == str(archive / 'dashBoard_jmeter.xml')
    assert 'совпали' in log, log
    assert Path(out).parent == archive / 'reports' and Path(out).exists()


def test_tui_nearest_xml_wins(tmp_path):
    rows = make_jtl(tmp_path / 'reports' / 'jmeter.jtl', seed=5)
    write_xml(tmp_path / 'reports', rows)
    write_xml(tmp_path, rows, skew=999)  # wrong numbers one level up
    std, _, _, log = _scenario(tmp_path, tmp_path / 'reports' / 'jmeter.jtl')
    assert std == str(tmp_path / 'reports' / 'standardResults.xml')
    assert 'совпали' in log, log


def test_tui_too_far_xml_is_not_used_but_report_is_built(tmp_path):
    deep = tmp_path / 'a' / 'b' / 'c'
    rows = make_jtl(deep / 'jmeter.jtl', seed=4)
    write_xml(tmp_path, rows)  # three levels up
    std, dash, out, log = _scenario(tmp_path, deep / 'jmeter.jtl')
    assert (std, dash) == ('', '')
    assert 'не найден рядом с JTL' in log
    assert 'Готово' in log and Path(out).exists()


def test_tui_only_dashboard_present(tmp_path):
    rows = make_jtl(tmp_path / 'jmeter.jtl', seed=6)
    write_xml(tmp_path, rows, which=('dash',))
    std, dash, _, log = _scenario(tmp_path, tmp_path / 'jmeter.jtl')
    assert std == '' and dash.endswith('dashBoard_jmeter.xml')
    assert 'standardResults.xml не найден' in log
    assert 'dashBoard_jmeter.xml не найден' not in log
    assert 'совпали' in log, log


def test_tui_manual_xml_pick_with_enter_replaces_found_ones(tmp_path):
    rows = make_jtl(tmp_path / 'run' / 'jmeter.jtl', seed=13)
    write_xml(tmp_path / 'run', rows, skew=7)      # found automatically, but wrong
    write_xml(tmp_path / 'другая папка', rows)      # the right ones, picked by hand
    std, dash, _, log = _scenario(
        tmp_path, tmp_path / 'run' / 'jmeter.jtl',
        picks=[tmp_path / 'другая папка' / 'standardResults.xml',
               tmp_path / 'другая папка' / 'dashBoard_jmeter.xml'])
    assert 'другая папка' in std and 'другая папка' in dash
    assert 'совпали' in log, log


def test_tui_broken_xml_gives_clean_error(tmp_path):
    rows = make_jtl(tmp_path / 'jmeter.jtl', seed=10)
    write_xml(tmp_path, rows)
    (tmp_path / 'standardResults.xml').write_text('<results><api><uri>x</uri>', encoding='utf-8')
    _, _, _, log = _scenario(tmp_path, tmp_path / 'jmeter.jtl')
    assert 'Traceback' not in log and 'standardResults' in log, log


def test_tui_killed_test_with_cut_last_line_still_builds(tmp_path):
    rows = make_jtl(tmp_path / 'jmeter.jtl', seed=12, tail='1798048999999,12,01 · Вход,20')
    write_xml(tmp_path, rows)
    _, _, out, log = _scenario(tmp_path, tmp_path / 'jmeter.jtl')
    assert 'Готово' in log and 'Traceback' not in log, log
    assert Path(out).exists()
