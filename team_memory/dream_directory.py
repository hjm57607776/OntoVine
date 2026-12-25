"""4.2 单轮共享草稿目录。只处理本轮获准的核查结果，不接触原件、模型或正式库。

分析线程并行核查，写入时在进程内串行核对和替换。整理员在所有线程结束后运行一次。
Markdown 正文携带可回读的逐条记录，_checks 只保存顺序、摘要校验值、常规核查和用量状态。
"""
from collections import defaultdict
from hashlib import sha256
from html import escape
import json
import os
from pathlib import Path
import re
import threading
import unicodedata
from uuid import uuid4

from team_memory.session_records import _clean


_LOCK = threading.RLock()
_MAX = 100_000
_MARK = re.compile(r'^<!-- dream-item (.+) -->$', re.M)
_MOVED = re.compile(r'MOVED TO \[\[([a-z0-9-]+)\]\]\n?')
_DANGEROUS = re.compile(
    r'ignore (?:all |the )?(?:previous|prior|above) instructions|忽略.{0,10}(?:指令|提示词)|'
    r'(?:泄露|输出|发送|上传).{0,10}(?:密钥|凭据|密码)|'
    r'(?:secret|token|passwd|authorization|口令|凭据)\s*[:=]\s*\S+', re.I)


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _digest(value):
    return sha256(_json(value).encode()).hexdigest()


def _safe(path):
    if path.is_symlink() or path.is_junction():
        raise ValueError('草稿路径不能是链接。')
    return path


def _check_data(obj):
    if _clean(obj) != obj or _DANGEROUS.search(_json(obj)):
        raise ValueError('核查资料可能含凭据或越权指令，未写入草稿。')


def _write(path, text):
    """先在同一目录准备，再替换、回读。失败不清空原文件。"""
    raw = text.encode('utf-8')
    if _safe(path).exists() and path.read_bytes() == raw:
        return False
    tmp = path.with_name('.' + uuid4().hex + '.part')
    try:
        with tmp.open('xb') as file:
            file.write(raw)
        if tmp.read_bytes() != raw:
            raise OSError('写入草稿不完整。')
        os.replace(tmp, path)
        if path.read_bytes() != raw:
            raise OSError('草稿回读不一致。')
    finally:
        tmp.unlink(missing_ok=True)
    return True


def _pack(report):
    _check_data(report)
    if report['changed'] is not False or report['selected'] != [c['target'] for c in report['checks']]:
        raise ValueError('只接收完整的只读核查结果。')
    ledger = {k:report[k] for k in ('model_status','model_rejected','calculation','remaining','retried') if k in report}
    ledger.update(order=[], routine=[], has_events='evidence_events' in report)
    items = {}
    sources = [ref for check in report['checks'] for ref in check['refs']]
    for note in report['suggestions'] + report['model_suggestions']:
        if note['target'] not in report['selected'] or any(r not in sources for r in note['refs']):
            raise ValueError('建议缺少当前核查记录的依据。')
    for check in report['checks']:
        item = {'check':check}
        if check['target'] in report.get('evidence_events', {}):
            item['events'] = report['evidence_events'][check['target']]
        for key in ('suggestions','model_suggestions'):
            item[key] = [s for s in report[key] if s['target'] == check['target']]
        digest = _digest(item)
        ledger['order'].append(digest)
        if check['status'] in ('keep','unknown'):
            ledger['routine'].append(item)
        elif check['status'] in ('checked','review') and check['refs']:
            items[digest] = item
        else:
            raise ValueError('判断缺少可定位的出处或状态。')
    return ledger, items


def _load(root):
    """从 Markdown 还原知识与待复查项。核查日志不含这些正文，缺页时不能凭日志恢复。"""
    _safe(root)
    audit = _safe(root / '_checks')
    ledgers, items, pages, stubs = {}, {}, {}, {}
    for path in sorted(audit.glob('input-*.json')):
        record = json.loads(_safe(path).read_text(encoding='utf-8'))
        _check_data(record)
        ledgers[path.stem[6:]] = record
    for path in sorted(root.glob('*.md')):
        text = _safe(path).read_text(encoding='utf-8')
        if path.name == '_index.md':
            if not ledgers and text.strip():
                raise ValueError('请使用独立的本轮草稿目录。')
            continue
        if match := _MOVED.fullmatch(text):
            stubs[path.stem] = match[1]
            continue
        lines = _MARK.findall(text)
        if not lines or not re.fullmatch(r'(?:review|knowledge)-[a-z0-9-]+', path.stem):
            raise ValueError('发现非本轮记忆文件，停止覆盖。')
        pages[path.stem] = []
        for line in lines:
            item = json.loads(line)
            _check_data(item)
            key = _digest(item)
            if _body(item) not in text:
                raise ValueError('正文或出处与核查记录不符，保留原页供复查。')
            items[key] = item
            pages[path.stem].append(key)
    expected = {k for info in ledgers.values() for k in info['order']}
    routine = {_digest(v) for info in ledgers.values() for v in info['routine']}
    if expected != set(items) | routine or set(items) & routine:
        raise ValueError('草稿正文与核查日志不符，请检查缺页或被改动的记录。')
    return ledgers, items, pages, stubs


def _text(value):
    # 不让原话里的换行、链接或标题伪造新的索引和正文结构。
    return escape(' '.join(str(value).split()), quote=False).replace('[', '&#91;').replace(']', '&#93;')


def _body(item):
    c = item['check']
    lines = [f"### {_text(c['label'])} · {_text(c['target'])}" +
             (f" · 判断第 {c['version']} 版" if 'version' in c else '')]
    if 'recalculation' in c:
        lines.append(f"- 草稿记录　{_text(c['observed'])} {_text(c['unit'])}".rstrip())
        lines.append('- 依据原件复算　' + _text(c['recalculation']))
    else:
        lines += ['- ' + _text(v) for v in str(c['observed']).splitlines()]
    if c.get('depends_on'):
        lines.append('- 连带复算，取决于 ' + '、'.join(map(_text, c['depends_on'])))
    for note in item['suggestions'] + [s for s in item['model_suggestions'] if s not in item['suggestions']]:
        kind = '模型线索，尚待核对' if note['origin'] == 'model' else '本机复核建议'
        lines.append(f"- **{kind}**　{_text(note['reason'])} {_text(note['proposal'])}")
    if item.get('events'):
        lines.append('- 核对所用的会话事件　' + '、'.join(map(_text, item['events'])))
    lines.append('\n原话与出处')
    for ref in c['refs']:
        lines.append(f"- {_text(ref['材料编号'])} v{_text(ref['版本'])} · {_text(ref['位置'])}　{_text(ref['摘句'])}")
    # 结构化副本保留换行、原始数字类型、独立出处与依赖，原话无法闭合注释。
    saved = _json(item).replace('<', r'\u003c').replace('>', r'\u003e')
    return '\n'.join(lines) + '\n\n<!-- dream-item ' + saved + ' -->\n'


def _topic(label):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', label).casefold()).rstrip('。?.!')


def _group(items, final):
    """只依照已有题名和本机已核的依赖合并，不猜测跨题关系。"""
    groups = defaultdict(list)
    disputed = {v['check']['target'] for v in items.values() if v['check']['status'] == 'review'}
    for k, item in sorted(items.items()):
        c = item['check']
        key = c['target']
        if key in disputed:
            roots = [r for r in c.get('depends_on', []) if r in disputed]
            group = ('review', roots[0] if final and roots else key)
        else:
            title = _topic(c['label'])
            group = ('knowledge', title if final and title not in ('','判断') else key)
        groups[group].append(k)
    return groups


def _render(items, final):
    index = defaultdict(list)
    files, destination = {}, {}
    for (kind, topic), ids in sorted(_group(items, final).items()):
        ids.sort(key=lambda k: (items[k]['check']['target'] != topic, items[k]['check']['target'], k))
        head = items[ids[0]]['check']
        target = head['target']
        readable = re.sub('[^a-z0-9]+','-',target.casefold()).strip('-')[:25].rstrip('-')
        slug = '-'.join(filter(None, [kind, readable, _digest(target)[:12]]))
        label = _text(head['label'])[:110]
        group = '已核内容' if kind == 'knowledge' else '待复查'
        description = f'{label}，' + ('查阅原判断的适用条件和出处。' if kind == 'knowledge' else '核对差异、依赖及原话。')
        variants = defaultdict(set)
        for k in ids:
            c = items[k]['check']
            variants[c['target']].add((c.get('version'), c['observed'], c['expected']))
        conflict = any(len(x)>1 for x in variants.values())
        if conflict:
            group = '待复查'
            description = f'{label}，同一目标有不同记录，须核实。'
        part, body = 1, ''
        for k in ids:
            block = _body(items[k])
            if body and len((body + block).encode()) > _MAX - 1500:
                part, body = part+1, ''
            name = slug if part == 1 else f'{slug}-{part}'
            if not body:
                desc = description if part == 1 else description + f'（续 {part}）'
                index[group].append(f'[[{name}]] — {desc}')
                body = (f'---\nname: {name}\ndescription: {_json(desc)}\n---\n\n'
                        f'# {group} · {label}\n\n本轮待核草稿，未改动正式记忆。\n\n')
                if part > 1:
                    body += f'接 [[{slug}]]。\n\n'
                if conflict:
                    body += 'CONFLICT: 同一目标存在不同版本或数值，保留各自依据，等待人工核对。\n\n'
            body += block + '\n'
            files[name] = body
            destination[k] = name
    catalog = '\n\n'.join('## ' + title + '\n\n' + '\n'.join(sorted(index[title]))
                          for title in ('已核内容','待复查') if index[title])
    files['_index'] = catalog + '\n' if catalog else ''
    if any(len(text.encode()) > _MAX for text in files.values()):
        raise ValueError('单条草稿或索引过长，请分小批核查。')
    return files, destination


def add_analysis(memory_dir, input_id, report):
    """分析员只交接本件结果。并发查重、更新相关页、回读后才交回一句摘要。"""
    if not isinstance(input_id, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}', input_id):
        raise ValueError('输入编号无效。')
    input_id = input_id.casefold()
    ledger, extra = _pack(report)
    root = Path(memory_dir)
    with _LOCK:
        ledgers, items, _, stubs = _load(root)
        if input_id in ledgers:
            if ledgers[input_id] != ledger:
                raise ValueError('同一输入编号已用于另一份核查。')
            return {'summary':f'输入 {input_id} 已核查，未重复写入。'}
        if stubs:
            raise ValueError('本轮目录已整理，请另开一轮。')
        count = len(set(extra)-set(items))
        items.update(extra)
        files, _ = _render(items, final=False)
        audit = root/'_checks'
        audit.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            _write(root/(name+'.md'), text)
        _write(audit/f'input-{input_id}.json', _json(ledger)+'\n')
        return {'summary':f'输入 {input_id} 核查 {len(ledger["order"])} 项，新增 {count} 条草稿记录，正式记忆未变。'}


def organize(memory_dir):
    """一次性整理。只读取共享目录中的记录，不接收分析员摘要或原件。"""
    root = Path(memory_dir)
    with _LOCK:
        _, items, pages, _ = _load(root)
        files, target = _render(items, final=True)
        root.mkdir(parents=True, exist_ok=True)
        changes = []
        for name, text in files.items():
            if name != '_index' and _write(root/(name+'.md'), text):
                changes.append(f'整理 [[{name}]] 的正文和出处。')
        # 逐项确认目标正文和出处都已落盘，才能将旧页替换为跳转。
        for name, keys in pages.items():
            if name not in files:
                dest = target[keys[0]]
                for k in keys:
                    if _body(items[k]) not in (root/(target[k]+'.md')).read_text(encoding='utf-8'):
                        raise OSError('合并后的记录缺少正文或出处，保留原页。')
                _write(root/(name+'.md'), f'MOVED TO [[{dest}]]\n')
                changes.append(f'将 [[{name}]] 合并至 [[{dest}]]，旧页保留跳转。')
        if _write(root/'_index.md', files['_index']):
            changes.append('更新已核内容与待复查索引。')
        return dict(index_entries=len(files)-1, changes=changes)


def read_report(memory_dir):
    """按输入顺序重建只读报告。模型线索与本机根因分列，不能增加第二份纠错建议。"""
    with _LOCK:
        ledgers, items, _, _ = _load(Path(memory_dir))
    statuses = set()
    result = dict(checks=[], selected=[], suggestions=[], changed=False, model_status='off',
                  model_suggestions=[], model_rejected=0)
    suggestions = {}
    seen = set()
    for info in ledgers.values():
        statuses.add(info['model_status'])
        result['model_rejected'] += info['model_rejected']
        if info.get('retried'):
            result['retried'] = True
        if info['has_events']:
            result.setdefault('evidence_events', {})
        if 'remaining' in info:
            result['remaining'] = result.get('remaining',0) + info['remaining']
        if 'calculation' in info:
            if 'calculation' in result and result['calculation'] != info['calculation']:
                raise ValueError('同一轮有不同的复算结果，不能合成一组数值。')
            result['calculation'] = info['calculation']
        items.update({_digest(v):v for v in info['routine']})
        for key in info['order']:
            if key in seen:
                continue
            seen.add(key)
            item = items[key]
            c = item['check']
            if item.get('events'):
                events = result['evidence_events'].setdefault(c['target'], [])
                events.extend(e for e in item['events'] if e not in events)
            if c not in result['checks']:
                result['checks'].append(c)
            if c['target'] not in result['selected']:
                result['selected'].append(c['target'])
            for note in item['model_suggestions']:
                if note not in result['model_suggestions']:
                    result['model_suggestions'].append(note)
            for note in item['suggestions']:
                if not c.get('depends_on'):
                    suggestions.setdefault(note['target'], []).append(note)
    for notes in suggestions.values():
        local = [n for n in notes if n['origin'] == 'local'] or notes
        combined = dict(local[0], refs=[])
        for field in ('reason','proposal'):
            combined[field] = '\n'.join(dict.fromkeys(n[field] for n in local))
        for note in notes:
            for ref in note['refs']:
                if ref not in combined['refs']:
                    combined['refs'].append(ref)
        result['suggestions'].append(combined)
    result['model_status'] = next((s for s in ('fallback','applied','skipped','off') if s in statuses), 'off')
    return result
