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


# ---- смена формата XML у плагина Performance ----

_DASH = ('<?xml version="1.0"?>\n<results>\n<absoluteDefinition>\n\t<unstable>-1</unstable>\n'
         '</absoluteDefinition>\n<average>\n\t<01. Step: a/b>\n\t\t<currentBuildAvg>88</currentBuildAvg>\n'
         '\t</01. Step: a/b>\n</average>\n<median>\n\t<01. Step: a/b>\n'
         '\t\t<currentBuildMed>70</currentBuildMed>\n\t</01. Step: a/b>\n</median>\n<percentile>\n'
         '\t<01. Step: a/b>\n\t\t<currentBuild90Line>120</currentBuild90Line>\n\t</01. Step: a/b>\n'
         '\t<01. Step: a/b>\n\t\t<currentBuild95Line>130</currentBuild95Line>\n\t</01. Step: a/b>\n'
         '</percentile>\n</results>\n')
_DASH_VALUES = {'01. Step: a/b': {'avg': 88, 'median': 70, 'p90': 120, 'p95': 130}}


def _dash(tmp_path, text, newline='\n'):
    f = tmp_path / 'dashBoard_jmeter.xml'
    f.write_bytes(text.replace('\n', newline).encode('utf-8'))
    return f


@pytest.mark.parametrize('variant', ['as_is', 'crlf', 'one_line', 'no_indent', 'no_root'])
def test_dashboard_layout_does_not_matter(tmp_path, variant):
    text = _DASH
    newline = '\n'
    if variant == 'crlf':
        newline = '\r\n'
    elif variant == 'one_line':
        text = text.replace('\n', '').replace('\t', '')
    elif variant == 'no_indent':
        text = text.replace('\t', '')
    elif variant == 'no_root':
        text = text.replace('<results>', '').replace('</results>', '')
    notes = []
    assert verify.parse_dashboard(_dash(tmp_path, text, newline), notes=notes) == _DASH_VALUES
    assert notes == []


def test_dashboard_unknown_section_and_field_are_reported(tmp_path):
    text = _DASH.replace('</results>', '<throughput>\n\t<x>\n\t\t<currentBuildTps>5</currentBuildTps>\n'
                         '\t</x>\n</throughput>\n</results>')
    text = text.replace('<currentBuildAvg>88</currentBuildAvg>',
                        '<currentBuildAvg>88</currentBuildAvg><currentBuild99Line>1</currentBuild99Line>'
                        '<previousBuildAvg>80</previousBuildAvg>')
    notes = []
    assert verify.parse_dashboard(_dash(tmp_path, text), notes=notes) == _DASH_VALUES
    assert any('<throughput>' in n for n in notes)
    assert any('<currentBuild99Line>' in n for n in notes)
    # поля прошлой сборки (относительный режим плагина) знакомы и не шумят
    assert not any('previousBuild' in n for n in notes)


def test_dashboard_renamed_field_is_reported_not_silently_skipped(tmp_path):
    text = _DASH.replace('currentBuild95Line', 'currentBuildP95')
    notes = []
    data = verify.parse_dashboard(_dash(tmp_path, text), notes=notes)
    assert 'p95' not in data['01. Step: a/b']
    assert any('<currentBuildP95>' in n for n in notes)
    assert any('нет поля <currentBuild95Line>' in n for n in notes)


def test_dashboard_with_all_fields_renamed_is_an_error(tmp_path):
    text = _DASH.replace('currentBuild', 'build')
    with pytest.raises(ReportError, match='нет данных'):
        verify.parse_dashboard(_dash(tmp_path, text), ReportError)


def test_dashboard_not_a_number_is_reported(tmp_path):
    text = _DASH.replace('<currentBuildMed>70<', '<currentBuildMed>n/a<')
    notes = []
    data = verify.parse_dashboard(_dash(tmp_path, text), notes=notes)
    assert 'median' not in data['01. Step: a/b']
    assert any("'n/a'" in n for n in notes)


def test_dashboard_unexpected_nesting_is_reported(tmp_path):
    text = _DASH.replace('<currentBuildAvg>88</currentBuildAvg>',
                         '<stats><currentBuildAvg>88</currentBuildAvg></stats>')
    notes = []
    data = verify.parse_dashboard(_dash(tmp_path, text), notes=notes)
    assert 'avg' not in data['01. Step: a/b']
    assert any('вложенность' in n for n in notes)


def test_standard_results_format_changes_are_reported(tmp_path):
    f = tmp_path / 'standardResults.xml'
    f.write_text('<results><api><uri>a</uri><samples>3</samples><average>5</average>'
                 '<httpCode>200</httpCode><p99>9</p99></api></results>', encoding='utf-8')
    notes = []
    assert verify.parse_standard_results(f, notes=notes) == {'a': {'samples': 3, 'avg': 5}}
    assert any('<p99>' in n for n in notes)
    assert any('нет поля <ninetyFifth>' in n for n in notes)
    assert not any('httpCode' in n or '<uri>' in n for n in notes)


def test_sample_files_give_no_format_notes(sample_xml):
    std, dash = sample_xml
    notes = []
    verify.parse_standard_results(std, notes=notes)
    verify.parse_dashboard(dash, notes=notes)
    assert notes == []


def test_format_notes_reach_the_report_warnings(sample_jtl, sample_xml, tmp_path):
    _, dash = sample_xml
    dash.write_text(dash.read_text(encoding='utf-8').replace('currentBuild95Line', 'currentBuildP95'),
                    encoding='utf-8')
    info = convert.create_excel_report(str(sample_jtl), str(tmp_path / 'r.xlsx'),
                                       dashboard_xml=str(dash))
    assert info['verification']['ok']
    assert any(w.startswith('dashBoard_jmeter.xml: нет поля <currentBuild95Line>')
               for w in info['warnings'])


@pytest.mark.parametrize('label', ['02. Login -> Home', 'a > b', 'c>d>e'])
@pytest.mark.parametrize('one_line', [False, True])
def test_dashboard_label_with_greater_than_sign(tmp_path, label, one_line):
    text = _DASH.replace('01. Step: a/b', label)
    if one_line:
        text = text.replace('\n', '').replace('\t', '')
    notes = []
    data = verify.parse_dashboard(_dash(tmp_path, text), notes=notes)
    assert data == {label: _DASH_VALUES['01. Step: a/b']} and notes == []
