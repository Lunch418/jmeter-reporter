"""Cross-check of JTL-computed statistics against Jenkins/JMeter XML artifacts.

standardResults.xml  - valid XML, one <api> per label with samples/average/min/
                       median/ninetieth/ninetyFifth/max/errors.
dashBoard_jmeter.xml - NOT valid XML (tags look like <01. Step name>), so its
                       tags are read with a regex and a stack: sections <average>,
                       <median>, <percentile> with currentBuildAvg/Med/90Line/95Line.
"""
import re
import xml.etree.ElementTree as ET

# our stats key -> (label in report, tolerance)
STANDARD_FIELDS = {
    'samples': ('samples', 0),
    'average': ('avg', 0),
    'min': ('min', 0),
    'median': ('median', 0),
    'ninetieth': ('p90', 0),
    'ninetyFifth': ('p95', 0),
    'max': ('max', 0),
    'errors': ('error_pct', 0.01),
}
DASHBOARD_FIELDS = {
    'currentBuildAvg': ('avg', 0),
    'currentBuildMed': ('median', 0),
    'currentBuild90Line': ('p90', 0),
    'currentBuild95Line': ('p95', 0),
}

# Перцентили, для которых в статистике есть отдельное значение по формуле Jenkins.
JENKINS_KEYS = {'median': 'jenkins_median', 'p90': 'jenkins_p90', 'p95': 'jenkins_p95'}



def _number(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return int(value) if value.is_integer() else value


def _note(notes, text):
    if notes is not None and text not in notes:
        notes.append(text)


# Теги <api> в standardResults.xml, которые известны, но не сверяются.
_STANDARD_KNOWN = {'uri', 'httpCode'}


def parse_standard_results(path, error_cls=ValueError, notes=None):
    """label -> {stats key: number} from standardResults.xml.

    notes - необязательный список: в него пишутся признаки того, что формат
    файла не совпадает с ожидаемым (незнакомые или пропавшие поля).
    """
    try:
        with open(path, 'rb') as handle:
            data = handle.read()
        if b'<!DOCTYPE' in data[:4096].upper() or b'<!ENTITY' in data.upper():
            raise ValueError('DTD и сущности в XML не поддерживаются')
        root = ET.fromstring(data)
    except (ET.ParseError, OSError, ValueError) as exc:
        raise error_cls(f"Не удалось прочитать '{path}' как XML: {exc}")
    result = {}
    seen = set()
    for api in root.iter('api'):
        label = (api.findtext('uri') or '').strip()
        if not label:
            continue
        for child in api:
            if child.tag not in STANDARD_FIELDS and child.tag not in _STANDARD_KNOWN:
                _note(notes, f'standardResults.xml: незнакомое поле <{child.tag}> пропущено '
                             f'(формат плагина мог измениться)')
        values = {}
        for tag, (key, _tol) in STANDARD_FIELDS.items():
            number = _number(api.findtext(tag))
            if number is not None:
                values[key] = number
                seen.add(tag)
        result[label] = values
    if not result:
        raise error_cls(f"В '{path}' нет данных <api>: это точно standardResults.xml?")
    for tag in STANDARD_FIELDS:
        if tag not in seen:
            _note(notes, f'standardResults.xml: нет поля <{tag}> - эта метрика не сверяется')
    return result


# Разделы dashBoard_jmeter.xml со значениями. absoluteDefinition и
# relativeDefinition - пороги плагина, для сверки не нужны.
_DASHBOARD_SECTIONS = {'average', 'median', 'percentile'}
_DASHBOARD_SKIP = {'absoluteDefinition', 'relativeDefinition'}
# Метка может содержать '>' ('Шаг -> далее'): тег заканчивается на том '>',
# после которого до следующего '<' (или до конца файла) нет другого '>'.
_TAG_RE = re.compile(r'<(/?)([^<]*?)>(?=[^<>]*(?:<|$))')


def _dashboard_leaves(text):
    """(путь из имен тегов, текст) для каждого тега без вложенных тегов.

    Файл не является XML (метки - имена тегов, в них пробелы и точки), поэтому
    разбираем теги регулярным выражением со стеком. Переносы строк и отступы
    не важны: файл может быть и в одну строку.
    """
    stack = []  # [name, end of opening tag, has children]
    for m in _TAG_RE.finditer(text):
        closing, name = m.group(1), m.group(2).strip()
        if not name or name[0] in '?!' or name.endswith('/'):
            continue
        if not closing:
            if stack:
                stack[-1][2] = True
            stack.append([name, m.end(), False])
            continue
        # Закрывающий тег: ищем парный открывающий (лишние незакрытые отбрасываем).
        for i in range(len(stack) - 1, -1, -1):
            if stack[i][0] == name:
                break
        else:
            continue
        opened = stack[i]
        path = [item[0] for item in stack[:i + 1]]
        del stack[i:]
        if not opened[2]:
            yield path, text[opened[1]:m.start()]


def parse_dashboard(path, error_cls=ValueError, notes=None):
    """label -> {stats key: number} from dashBoard_jmeter.xml (not valid XML).

    notes - необязательный список для признаков смены формата.
    """
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            text = f.read()
    except OSError as exc:
        raise error_cls(f"Не удалось прочитать '{path}': {exc}")
    result = {}
    sections = set()
    seen_fields = set()
    for tags, value in _dashboard_leaves(text):
        if tags and tags[0] == 'results':
            tags = tags[1:]
        if not tags:
            continue
        section = tags[0]
        sections.add(section)
        if section in _DASHBOARD_SKIP:
            continue
        if section not in _DASHBOARD_SECTIONS:
            _note(notes, f'dashBoard_jmeter.xml: незнакомый раздел <{section}> пропущен '
                         f'(формат плагина мог измениться)')
            continue
        if len(tags) != 3:
            _note(notes, f'dashBoard_jmeter.xml: в разделе <{section}> неожиданная '
                         f'вложенность тегов - формат плагина мог измениться')
            continue
        label, field = tags[1], tags[2]
        if field not in DASHBOARD_FIELDS:
            if field.startswith('currentBuild'):
                _note(notes, f'dashBoard_jmeter.xml: незнакомое поле <{field}> пропущено '
                             f'(формат плагина мог измениться)')
            continue
        number = _number(value.strip())
        if number is None:
            _note(notes, f'dashBoard_jmeter.xml: в <{field}> не число: {value.strip()[:20]!r}')
            continue
        result.setdefault(label, {})[DASHBOARD_FIELDS[field][0]] = number
        seen_fields.add(field)
    if not result:
        raise error_cls(f"В '{path}' нет данных: это точно dashBoard_jmeter.xml?")
    for field in DASHBOARD_FIELDS:
        if field not in seen_fields:
            _note(notes, f'dashBoard_jmeter.xml: нет поля <{field}> - эта метрика не сверяется')
    return result


def _tolerance(key):
    for _tag, (k, tol) in {**STANDARD_FIELDS, **DASHBOARD_FIELDS}.items():
        if k == key:
            return tol
    return 0


# В dashBoard_jmeter.xml метка становится именем тега, и плагин Performance
# заменяет в ней ':' и '/' на '_' ('Справочно: a/b' -> 'Справочно_ a_b').
_TAG_UNSAFE_RE = re.compile(r'[:/]')


def _tag_safe(label):
    return _TAG_UNSAFE_RE.sub('_', label.strip())


def compare(stats, expected, source):
    """Сравнить посчитанную статистику с данными из XML.

    stats    - список словарей collect_stats(...) + 'label'
    expected - label -> {key: number} из parse_*
    Возвращает список строк: label, metric, source, expected, actual, ok.
    Метки, которых нет в JTL, дают строку с actual=None и ok=False.
    """
    # Метки сравниваем без пробелов по краям: в JTL бывает 'Раздел ' с хвостовым пробелом.
    by_label = {s['label'].strip(): s for s in stats}
    # Запасной поиск по метке с '_' вместо ':' и '/'; только если такая метка одна.
    by_safe = {}
    for s in stats:
        by_safe.setdefault(_tag_safe(s['label']), []).append(s)
    rows = []
    for label, values in expected.items():
        actual_stats = by_label.get(label.strip())
        if actual_stats is None:
            candidates = by_safe.get(_tag_safe(label), [])
            if len(candidates) == 1:
                actual_stats = candidates[0]
        for key, exp in values.items():
            if actual_stats is None:
                rows.append({'label': label, 'metric': key, 'source': source,
                             'expected': exp, 'actual': None, 'ok': False})
                continue
            # Перцентили в XML посчитаны плагином Performance по своей формуле
            # (stats.jenkins_index), а не как в JMeter: сравниваем с ними.
            act = actual_stats.get(JENKINS_KEYS.get(key), actual_stats[key])
            rows.append({'label': label, 'metric': key, 'source': source,
                         'expected': exp, 'actual': act,
                         'ok': abs(act - exp) <= _tolerance(key) + 1e-9})
    return rows


def summarize(rows):
    mismatches = [r for r in rows if not r['ok']]
    return {'checked': len(rows), 'mismatches': len(mismatches),
            'ok': not mismatches, 'details': mismatches}
