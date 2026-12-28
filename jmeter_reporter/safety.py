"""Spreadsheet formula injection guards (labels and responses come from the system under test)
and console output that does not crash on non-UTF-8 terminals."""
import codecs
import sys

FORMULA_TRIGGERS = ('=', '+', '-', '@', '\t', '\r')


def csv_safe(value):
    """Для CSV: строка, начинающаяся с = + - @, в Excel стала бы формулой."""
    if isinstance(value, str) and value.startswith(FORMULA_TRIGGERS):
        return "'" + value
    return value


def neutralize_formulas(ws):
    """Ячейки, которые openpyxl принял за формулы (метка '=HYPERLINK(...)'), делает текстом."""
    for row in ws.iter_rows():
        for cell in row:
            if cell.data_type == 'f':
                cell.data_type = 's'


def printable(text):
    """Text for a terminal or a CI log: control characters (ESC, CR, ...) become '?'.

    A label like '01. x\\x1b[1A\\x1b[2KPASS' could otherwise erase a FAIL line in the log.
    """
    return ''.join(ch if ch.isprintable() else '?' for ch in str(text))


def utf8_console(streams=None):
    """Switch stdout/stderr to UTF-8 when they cannot print Cyrillic.

    On Windows a redirected stream (a pipe, a file, a CI log, a Jenkins agent) gets the
    ANSI code page, e.g. cp1252, and the first Russian message raised UnicodeEncodeError.
    A real Windows console and Linux are UTF-8 already and are left alone.
    """
    for stream in streams or (sys.stdout, sys.stderr):
        try:
            name = codecs.lookup(stream.encoding or 'ascii').name
        except (AttributeError, LookupError):
            name = ''
        if name in ('utf-8', 'utf-16', 'utf-32'):
            continue
        try:
            stream.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError, OSError):
            pass  # not a text stream we can change (a test double): leave it
