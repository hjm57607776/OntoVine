"""Bounded, local text extraction. No document rendering, URL resolution or formula evaluation."""
import csv
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import posixpath
import re
import subprocess
import sys
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

_MAX_CHARS = 1_200_000
_MAX_PARTS = 20_000
_MAX_FRAGMENT = 640
_MAX_EXPANDED = 32 * 1024**2
_CONTROL = re.compile(r'[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\ud800-\udfff]')
_SECRET = re.compile(r'(?i)(?:\bsk-[a-z0-9_-]{8,}|\bbearer\s+[^\s,;"]+|-----BEGIN [\w ]*PRIVATE KEY'
                     r'|(?:api[_-]?key|password|access_token|client_secret|密钥|密码)\s*["\x27]?\s*[:=]\s*\S)')
_INVALID = '附件格式不符、内容损坏或功能不受支持，请导出为文本后重试。'
_TOO_LONG = '附件正文过长，请拆分到每份 120 万字、2 万段以内。'
_EMPTY = '未找到可阅读的正文。扫描件请先做文字识别。'


class ExtractionError(ValueError):
    """Only these fixed user-facing messages can leave the parser."""


def check_text(text):
    if _CONTROL.search(text):
        raise ExtractionError('附件含有控制字符或非文本内容。')
    if _SECRET.search(text):
        raise ExtractionError('请先移除附件中的连接凭据。')


def _parts(records):
    fragments = []
    total = 0
    for location, text in records:
        check_text(location)
        check_text(text)
        text = text.strip()
        total += len(text)
        if total > _MAX_CHARS:
            raise ExtractionError(_TOO_LONG)
        if not text:
            continue
        for start in range(0, len(text), _MAX_FRAGMENT):
            part = text[start:start + _MAX_FRAGMENT]
            label = location
            if len(text) > _MAX_FRAGMENT:
                label += f' · 字符 {start+1}–{start+len(part)}'
            if part.strip():
                fragments.append((label, part))
            if len(fragments) > _MAX_PARTS:
                raise ExtractionError(_TOO_LONG)
    if not fragments:
        raise ExtractionError(_EMPTY)
    return fragments


def _text(raw, is_csv):
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeError:
        raise ExtractionError('文本附件请先另存为 UTF-8 编码。') from None
    if len(text) > _MAX_CHARS:
        raise ExtractionError(_TOO_LONG)
    check_text(text)
    if is_csv:
        lines = csv.reader(StringIO(text, newline=''), strict=True)
        start = 1
        for row in lines:
            end = lines.line_num
            if len(row) > 16384:
                raise ExtractionError(_TOO_LONG)
            if any(x.strip() for x in row):
                span = str(start) if start == end else f'{start}–{end}'
                yield f'CSV 第 {span} 行', '\t'.join(row)
            start = end + 1
    else:
        for line, value in enumerate(StringIO(text, newline=None), 1):
            yield f'第 {line} 行', value


def _pdf(raw):
    from pypdf import PdfReader, apply_configuration
    if not raw.startswith(b'%PDF-'):
        raise ExtractionError(_INVALID)
    with apply_configuration(disable_legacy_handling=True, jbig2dec_binary=None,
                             page_tree_maximum_entries=1000, page_tree_maximum_page_entries=1000,
                             stream_decoding_work_maximum_length=_MAX_EXPANDED,
                             stream_parsing_work_maximum_count=200000,
                             zlib_maximum_output_length=_MAX_EXPANDED,
                             xform_maximum_invocations_per_extraction=200):
        reader = PdfReader(BytesIO(raw), strict=True, xref_stream_maximum_entries=100000)
        if reader.is_encrypted:
            raise ExtractionError('请先解除 PDF 加密。')
        if len(reader.pages) > 300:
            raise ExtractionError('请拆分为每份不超过 300 页的 PDF。')
        for i, page in enumerate(reader.pages, 1):
            yield f'PDF 第 {i} 页', page.extract_text()


def _xml(doc, path):
    from defusedxml.ElementTree import fromstring
    if doc.getinfo(path).file_size > 16 * 1024**2:
        raise ExtractionError(_TOO_LONG)
    return fromstring(doc.read(path), forbid_dtd=True)


_W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'
_X = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
_R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'


def _paragraph(p):
    values = []
    for node in p.iter():
        if node.tag == _W+'t' and node.text:
            values.append(node.text)
        elif node.tag in (_W+'br', _W+'tab', _W+'cr'):
            values.append(' ')
    return ''.join(values)


def _word(doc):
    body = _xml(doc, 'word/document.xml').find(_W+'body')
    if body is None:
        raise ExtractionError(_INVALID)
    paragraph = table = 0
    for node in body:
        if node.tag == _W+'p':
            paragraph += 1
            yield f'Word 第 {paragraph} 段', _paragraph(node)
        elif node.tag == _W+'tbl':
            table += 1
            for i, row in enumerate(node.findall(_W+'tr'), 1):
                values = [' '.join(_paragraph(p) for p in cell.iter(_W+'p'))
                          for cell in row.findall(_W+'tc')]
                yield f'Word 表 {table} 第 {i} 行', '\t'.join(values)


def _string(item):
    return ''.join(t.text or '' for t in item.iter(_X+'t'))


def _cell(c, strings):
    formula = c.find(_X+'f')
    if formula is not None:
        # The cached value may be stale. Never execute formulas or follow their references.
        return '='+formula.text if formula.text else '[公式]'
    kind = c.get('t', 'n')
    if kind == 'inlineStr':
        return _string(c)
    value = c.findtext(_X+'v', '')
    if kind == 's':
        index = int(value)
        if not 0 <= index < len(strings):
            raise ExtractionError(_INVALID)
        return strings[index]
    if kind == 'b':
        return 'TRUE' if value == '1' else 'FALSE'
    return value


def _column(col):
    index = 0
    for ch in col:
        index = index * 26 + ord(ch) - 64
    return index


def _excel(doc):
    sheets = _xml(doc, 'xl/workbook.xml').find(_X+'sheets')
    rels = _xml(doc, 'xl/_rels/workbook.xml.rels')
    paths = {item.get('Id'): item.get('Target') for item in rels
             if item.get('Type', '').endswith('/worksheet') and item.get('TargetMode', 'Internal') == 'Internal'}
    strings = []
    if 'xl/sharedStrings.xml' in doc.namelist():
        strings = [_string(item) for item in _xml(doc, 'xl/sharedStrings.xml').findall(_X+'si')]
    if sheets is None or len(sheets) > 100:
        raise ExtractionError(_INVALID)
    processed = set()
    for sheet in sheets.findall(_X+'sheet'):
        if sheet.get('state', 'visible') != 'visible':
            continue
        name = sheet.attrib['name']
        if not 1 <= len(name) <= 64:
            raise ExtractionError(_INVALID)
        path = posixpath.join('xl', paths[sheet.attrib[_R+'id']]).lstrip('/')
        if not re.fullmatch(r'xl/worksheets/[^/]+\.xml', path) or path in processed:
            raise ExtractionError(_INVALID)
        processed.add(path)
        root = _xml(doc, path)
        hidden = set()
        for col in root.iter(_X+'col'):
            if col.get('hidden') in ('1', 'true'):
                start, end = int(col.get('min')), int(col.get('max'))
                if not 1 <= start <= end <= 16384:
                    raise ExtractionError(_INVALID)
                hidden.update(range(start, end + 1))
        last = 0
        for row in root.iter(_X+'row'):
            number = int(row.get('r', last + 1))
            if not last < number <= 1048576:
                raise ExtractionError(_INVALID)
            last = number
            if row.get('hidden') in ('1', 'true'):
                continue
            fields = []
            length = 0
            for c in row.findall(_X+'c'):
                match = re.fullmatch(r'([A-Z]{1,3})([1-9][0-9]{0,6})', c.attrib['r'])
                if not match or int(match[2]) != number or _column(match[1]) > 16384:
                    raise ExtractionError(_INVALID)
                if _column(match[1]) in hidden:
                    continue
                value = _cell(c, strings)
                if value.strip():
                    length += len(value)
                    if length > _MAX_CHARS:
                        raise ExtractionError(_TOO_LONG)
                    fields.append(f'{match[1]}: {value}' if value.startswith('=') else f'{match[1]}={value}')
            yield f'工作表「{name}」第 {number} 行', ' | '.join(fields)


def _office(raw, suffix):
    if not raw.startswith(b'PK\x03\x04'):
        raise ExtractionError(_INVALID)
    with ZipFile(BytesIO(raw)) as doc:
        entries = doc.infolist()
        if len(entries) > 2048 or sum(i.file_size for i in entries) > _MAX_EXPANDED:
            raise ExtractionError('Office 附件解压后过大，请拆分后重试。')
        names = set()
        for info in entries:
            name = info.filename.casefold()
            if (name in names or info.orig_filename != info.filename or name.startswith('/')
                    or '\\' in name or ':' in name or '..' in name.split('/')
                    or name.endswith('vbaproject.bin') or info.flag_bits & 1
                    or info.compress_type not in (ZIP_STORED, ZIP_DEFLATED)):
                raise ExtractionError(_INVALID)
            names.add(name)
        if suffix == 'docx':
            yield from _word(doc)
        else:
            yield from _excel(doc)


def _worker():
    # The child receives bytes over stdin, never user-controlled filenames or command arguments.
    runtime = Path(__file__).resolve().parents[1] / '.runtime'
    if sys.prefix == sys.base_prefix and runtime.is_dir():
        sys.path.insert(0, str(runtime))
    if sys.platform.startswith('linux'):
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2, 512 * 1024**2))
    try:
        raw = sys.stdin.buffer.read()
        suffix = sys.argv[1]
        records = _pdf(raw) if suffix == 'pdf' else _office(raw, suffix)
        result = _parts(records)
    except ExtractionError as exc:
        result = str(exc)
    except ImportError:
        result = '文档解析依赖未安装，请使用 requirements.txt 安装。'
    except Exception:
        result = _INVALID
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode())


def extract(suffix, raw):
    if suffix in ('txt', 'md', 'csv'):
        try:
            return _parts(_text(raw, suffix == 'csv'))
        except csv.Error:
            raise ExtractionError('CSV 格式有误或单元格过长。') from None
    if suffix not in ('pdf', 'docx', 'xlsx'):
        raise ExtractionError(_INVALID)
    # Bound parser lifetime, discard third-party diagnostics and avoid passing credentials on.
    env = {k: v for k, v in os.environ.items()
           if k.upper() in {'SYSTEMROOT', 'WINDIR', 'PATH', 'TEMP', 'TMP', 'PYTHONPATH'}}
    try:
        proc = subprocess.run([sys.executable, '-B', '-P', str(Path(__file__).resolve()), suffix],
                              input=raw, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=15, env=env, check=True)
        result = json.loads(proc.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        raise ExtractionError('解析超时或失败，请拆分文档后重试。') from None
    if isinstance(result, str):
        raise ExtractionError(result)
    return result


if __name__ == '__main__':
    _worker()
