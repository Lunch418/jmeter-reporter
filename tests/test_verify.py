import pytest
from openpyxl import load_workbook

from jmeter_reporter import convert
from jmeter_reporter import verify
from jmeter_reporter.errors import ReportError
from jmeter_reporter.jtl import parse_jtl_file
from jmeter_reporter.stats import stats_of_rows


def _stats(sample_jtl):
    rows = parse_jtl_file(str(sample_jtl))
    grouped = {}
    for r in rows:
        grouped.setdefault(r['label'], []).append(r)
    return [dict(stats_of_rows(v), label=k) for k, v in grouped.items()]


def test_standard_results_parsing(sample_xml):
    std, _ = sample_xml
    data = verify.parse_standard_results(std)
    assert '01. Home page' in data
    assert set(data['01. Home page']) == {'samples', 'avg', 'min', 'median', 'p90',
                                          'p95', 'max', 'error_pct'}


def test_dashboard_parsing_handles_invalid_xml(sample_xml):
    _, dash = sample_xml
    # tags like <01. Home page> are not valid XML: the parser must not use ElementTree
    data = verify.parse_dashboard(dash)
    entry = data['01. Home page']
    assert set(entry) == {'avg', 'median', 'p90', 'p95'}


def test_consistent_files_have_no_mismatches(sample_jtl, sample_xml):
    std, dash = sample_xml
    stats = _stats(sample_jtl)
    rows = (verify.compare(stats, verify.parse_standard_results(std), 'std')
            + verify.compare(stats, verify.parse_dashboard(dash), 'dash'))
    summary = verify.summarize(rows)
    assert summary['ok'] and summary['checked'] > 100


def test_mismatch_is_detected(sample_jtl, sample_xml):
    std, _ = sample_xml
    text = std.read_text(encoding='utf-8')
    std.write_text(text.replace('<average>', '<average>9', 1), encoding='utf-8')
    rows = verify.compare(_stats(sample_jtl), verify.parse_standard_results(std), 'std')
    bad = [r for r in rows if not r['ok']]
    assert len(bad) == 1 and bad[0]['metric'] == 'avg'


def test_label_with_trailing_space_matches():
    stats = [{'label': 'Section ', 'samples': 3, 'avg': 10, 'median': 9, 'p90': 12,
              'p95': 12, 'min': 1, 'max': 12, 'error_pct': 0.0}]
    rows = verify.compare(stats, {'Section': {'avg': 10, 'samples': 3}}, 'x')
    assert all(r['ok'] for r in rows)


def test_dashboard_label_with_replaced_colon_and_slash_matches():
    # плагин Performance пишет в dashBoard_jmeter.xml '_' вместо ':' и '/'
    stats = [{'label': 'Note: a/b. ', 'avg': 0, 'median': 0, 'p90': 0, 'p95': 0}]
    rows = verify.compare(stats, {'Note_ a_b. ': {'avg': 0, 'median': 0}}, 'dash')
    assert rows and all(r['ok'] for r in rows)


def test_replaced_label_is_not_guessed_when_ambiguous():
    stats = [{'label': 'A:b', 'avg': 1}, {'label': 'A/b', 'avg': 2}]
    rows = verify.compare(stats, {'A_b': {'avg': 1}}, 'dash')
    assert rows[0]['actual'] is None and not rows[0]['ok']


def test_label_missing_in_jtl_is_flagged():
    rows = verify.compare([], {'Ghost': {'avg': 1}}, 'x')
    assert rows[0]['actual'] is None and not rows[0]['ok']


def test_error_percent_tolerance():
    stats = [{'label': 'A', 'error_pct': 2.5}]
    assert verify.compare(stats, {'A': {'error_pct': 2.5}}, 'x')[0]['ok']
    assert not verify.compare(stats, {'A': {'error_pct': 3.0}}, 'x')[0]['ok']


def test_broken_standard_xml(tmp_path):
    f = tmp_path / 's.xml'
    f.write_text('<results><api>', encoding='utf-8')
    with pytest.raises(ReportError, match='XML'):
        verify.parse_standard_results(f, ReportError)


def test_wrong_files_are_rejected(tmp_path):
    f = tmp_path / 'e.xml'
    f.write_text('<results></results>', encoding='utf-8')
    with pytest.raises(ReportError):
        verify.parse_standard_results(f, ReportError)
    with pytest.raises(ReportError):
        verify.parse_dashboard(f, ReportError)


def test_report_has_no_check_sheet_but_reports_the_result(sample_jtl, sample_xml, tmp_path):
    std, dash = sample_xml
    out = tmp_path / 'r.xlsx'
    info = convert.create_excel_report(str(sample_jtl), str(out), standard_xml=str(std),
                                       dashboard_xml=str(dash))
    # The customer's report has no cross-check page: the result goes to the console / UI only.
    assert info['sheets'] == ['Сводка', 'График времени', 'Исходные данные']
    assert 'Сверка' not in load_workbook(out).sheetnames
    assert info['verification']['ok'] and info['verification']['details'] == []


def test_mismatch_is_reported_outside_the_workbook(sample_jtl, sample_xml, tmp_path):
    std, _ = sample_xml
    std.write_text(std.read_text(encoding='utf-8').replace('<max>', '<max>7', 1),
                   encoding='utf-8')
    out = tmp_path / 'r.xlsx'
    info = convert.create_excel_report(str(sample_jtl), str(out), standard_xml=str(std))
    assert not info['verification']['ok']
    assert any('расхожд' in w for w in info['warnings'])
    assert 'Сверка' not in load_workbook(out).sheetnames
    detail = info['verification']['details'][0]
    assert detail['ok'] is False and {'label', 'metric', 'expected', 'actual'} <= set(detail)


def test_without_xml_there_is_no_verification(sample_jtl, tmp_path):
    info = convert.create_excel_report(str(sample_jtl), str(tmp_path / 'r.xlsx'))
    assert info['verification'] is None and 'Сверка' not in info['sheets']


def test_percentiles_are_compared_with_jenkins_formula():
    # 30 samples 1..30 ms: p95 is 29 in JMeter, 28 in Jenkins XML
    from jmeter_reporter import stats as stats_module
    rows = [{'label': 'Step', 'elapsed': v, 'timeStamp': 1000 + v, 'success': 'true'}
            for v in range(1, 31)]
    s = dict(stats_module.stats_of_rows(rows), label='Step')
    assert s['p95'] == 29 and s['jenkins_p95'] == 28   # report keeps the JMeter value
    checked = verify.compare([s], {'Step': {'p95': 28, 'p90': 27, 'median': 15}}, 'std')
    assert all(r['ok'] for r in checked), checked
    wrong = verify.compare([s], {'Step': {'p95': 29}}, 'std')
    assert not wrong[0]['ok']


def test_stats_without_jenkins_keys_still_compare():
    stats = [{'label': 'S', 'p95': 5, 'avg': 3}]
    rows = verify.compare(stats, {'S': {'p95': 5, 'avg': 3}}, 'x')
    assert all(r['ok'] for r in rows)
