"""Быстрый генератор строк листа 'Исходные данные' == эталонный row_xml."""
from hypothesis import given, settings, strategies as st

from jmeter_reporter import jtl, rawsheet
from openpyxl.utils import get_column_letter

HEADERS = ['timeStamp', 'elapsed', 'label', 'responseCode', 'bytes', 'URL']
NUMERIC = {'timeStamp', 'elapsed', 'bytes'}
LETTERS = [get_column_letter(i) for i in range(1, len(HEADERS) + 1)]


def _reference(rows, total):
    """То, что fill_sheet писал раньше: row_xml по каждой строке."""
    cut = [0]
    out = []
    for number, row in enumerate(rows[:total], start=2):
        values = []
        for header in HEADERS:
            value = row.get(header, '')
            if header in NUMERIC and jtl.is_int(value):
                value = jtl.to_int(value)
            values.append(value)
        out.append(rawsheet.row_xml(number, values, 7, LETTERS, cut))
    return out, cut[0]


def _fast(rows, total):
    cut = [0]
    out = list(rawsheet._rows_xml(iter(rows), total, HEADERS, NUMERIC, 7, LETTERS, cut))
    return out, cut[0]


cell = st.one_of(
    st.just(''), st.sampled_from(['0', '-0', '007', ' 42 ', '-5', '1' * 18, '1' * 19, '1.5',
                                  'true', '<&>"\'', 'a\x01b', '\u00b2', 'OK']),
    st.text(max_size=30),
    st.integers(-10, 10).map(str),
)
row = st.fixed_dictionaries({h: cell for h in HEADERS})


@settings(max_examples=300, deadline=None)
@given(st.lists(row, max_size=20), st.integers(0, 25))
def test_fast_rows_equal_reference(rows, total):
    assert _fast(rows, total) == _reference(rows, total)


def test_long_cells_are_cut_and_counted_every_time(monkeypatch):
    monkeypatch.setattr(rawsheet, 'MAX_CELL_CHARS', 5)
    rows = [{'label': 'abcdefgh', 'URL': 'abcdefgh'}] * 3
    fast, cut = _fast(rows, 3)
    assert (fast, cut) == _reference(rows, 3) and cut == 6


def test_missing_columns_become_empty_cells():
    assert _fast([{'label': 'x'}], 1) == _reference([{'label': 'x'}], 1)
