"""从已提取原子和模型草稿建立只读复核清单。没有发布、改名或写库入口。"""
from collections import Counter, defaultdict
from copy import deepcopy
from hashlib import sha256
import json
import re

from .class_comparison import PARTS, _expand, compare
from .ontology_review import (_compact, _instance, _suggested_concepts, _text,
                              _EQ, _RATIO, _SCOPE, review)


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                             separators=(',', ':')).encode()).hexdigest()


def _mentions(proposal, alignment):
    for item in proposal.get('概念', []):
        yield '概念草案', item
    for item in alignment.get('对照', []):
        # “建议”是自由文本。只拆出明确标成拟增概念的引号组，保留整段对照供人看。
        for name in _suggested_concepts(item.get('建议')):
            yield '对照建议', {'名称': name, '依据': [item['编号']], '原建议': item['建议']}


def _inspect_statement(row, atoms):
    """保留限定和依据，不能从‘甲等于乙的某个比例’导出甲、乙相等。"""
    left, predicate, right = (_compact(row.get(k)) for k in ('主语', '关系', '宾语'))
    original = deepcopy(row)
    scope = _text(row.get('限定'))
    evidence = [atoms[k]['陈述'] for k in row['依据'] if _text(atoms[k].get('陈述'))]
    ratios = list(dict.fromkeys(m[0] for text in [scope, *evidence]
                                for m in _RATIO.finditer(_compact(text))))
    if predicate in _EQ and ratios:
        # 不把数字相等、方向正确、条件充分当作已知。只识别连续的正向句式。
        pattern = re.compile(re.escape(left) + r'(?:等于|=)' + re.escape(right) + r'的?')
        quotes = []
        for text in evidence:
            source = _compact(text)
            start = pattern.search(source)
            if start and (m := _RATIO.match(source, start.end())) and m[0] in ratios:
                quotes.append(text)
        item = {'原说法': original, '建议': '核对有条件的换算', '比例线索': ratios,
                '原子陈述': evidence, '直接等同': False}
        if len(ratios) == 1 and quotes and scope and ratios[0] in _compact(scope):
            item['候选表达'] = {'结果量': row['主语'], '参照量': row['宾语'],
                                '比例原文': ratios[0], '原限定': scope, '依据': list(row['依据'])}
        else:
            item['建议'] = '比例、方向或条件不明确，保留原句待核'
        return item
    return {'原说法': original, '建议': '保留为待核说法，不推广成类别公理'}


def _inspection(candidate, meta, classes, signature):
    """结构化定义需另行提供。复核意见只对当前输入有效。"""
    if not isinstance(meta, dict) or meta.get('复核标识') != signature:
        return {'建议': '待核', '待核原因': '草案、原子依据或已有类已变化，请重新复核。'}
    fields = meta.get('对照要素')
    if not isinstance(fields, dict) or fields.get('名称') != candidate['名称']:
        return {'建议': '待核', '待核原因': '未确认该候选的结构化对照要素。'}
    if not _text(meta.get('核对说明')):
        return {'建议': '待核', '待核原因': '缺少定义和适用条件的区分说明。'}
    stable = meta.get('区别稳定') is True
    shared = meta.get('共同属性归属', {})
    if not isinstance(shared, dict) or not all(isinstance(v, str) for v in shared.values()):
        return {'建议': '待核', '待核原因': '共同属性的归属尚未核实。'}
    result = compare(fields, classes, stable=stable, shared=shared)
    # 已有类可能仅因本次漏给约束而未命中，不能据此另起大类。
    if result['建议'] == '提议大类':
        index, expanded = _expand(classes)
        for key in index:
            existing, _ = expanded[key]
            required = {k: v for k, v in existing.items() if k.startswith('定义·')}
            need = {'定义·' + k: v for k, v in fields['定义'].items()}
            shared_keys = required.keys() & need.keys()
            if not shared_keys or all(required[k] == need[k] for k in shared_keys):
                result.update(建议='待核', 待核原因='已有定义尚不能排除，先核对缺失条件或约束。', 理由='')
                break
    return result


def stage(proposal, records, alignment, classes, annotations=None):
    """输入为旧 O/L 草案、原子和结构化已有类。可按复核标识补交人工要素。"""
    audit = review(proposal, records, alignment)
    out = {'草案检查': audit, '仅供复核': True, '自动发布': False,
           '已有表达': {}, '名称复核': [], '关系复核': [], '说法复核': [],
           '别名复核': [], '对照原文': deepcopy(alignment), '分组': {}}
    if audit['stats']['by_level']['结构错误']:
        out['暂停原因'] = '先修正标识或结构错误，保留输入，不产生关联建议。'
        return out
    try:
        index, expanded = _expand(classes)
        names = defaultdict(list)
        for key, (fields, origins) in expanded.items():
            names[_compact(index[key]['名称'])].append(key)
            out['已有表达'][key] = {
                '名称': index[key]['名称'], '上位': index[key].get('上位'),
                '字段': {part: {f.split('·', 1)[1]: {'值': value, '声明于': origins[f]}
                             for f, value in fields.items() if f.startswith(part + '·')} for part in PARTS}}
    except (KeyError, TypeError, ValueError, RecursionError) as error:
        out['暂停原因'] = '已有类不能完整展开，请先核对上位链、定义和声明。' + str(error)
        return out

    atoms = {r['编号'].strip(): r for r in records}
    docs = {_compact(loc.split('@')[0]) for r in records
            for loc in (r.get('核过的材料') or {}) if isinstance(loc, str)}
    version = _digest([proposal, records, alignment, classes])
    out['输入摘要'] = version
    items = list(_mentions(proposal, alignment))
    counts = Counter(_compact(item['名称']) for _, item in items)
    groups = defaultdict(list)
    instances = set()
    for source, item in items:
        label = item['名称']
        norm = _compact(label)
        definition = _text(item.get('含义'))
        signature = _digest([version, source, item])
        cue = _instance(label, definition, docs)
        scoped = bool(_SCOPE.search(_compact(definition)) or _RATIO.search(_compact(definition)))
        row = {'来源': source, '原候选': deepcopy(item), '复核标识': signature,
               '同名已有类': names.get(norm, []), '含局部限定线索': scoped}
        annotation = (annotations or {}).get(label)
        if cue:
            instances.add(norm)
            row.update(处理='疑似实例', 原因=cue + '。核实后按实例或出处登记，不直接建类。')
        elif counts[norm] > 1 or len(names.get(norm, [])) > 1:
            row.update(处理='同名待辨', 原因='名称规范化后重复，先核对各自的含义和出处，不自动合并。')
        elif annotation is None:
            row.update(处理='核对定义与限定' if scoped else '补对照要素',
                       原因='保留原文。名称相似不足以认定同类，未从文本猜测属性、关系或约束。')
        else:
            result = _inspection(item, annotation, classes, signature)
            row.update(处理=result['建议'], 对照=result, 核对说明=_text(annotation.get('核对说明'))
                       if isinstance(annotation, dict) else '')
        groups[row['处理']].append(label)
        out['名称复核'].append(row)

    for row in proposal.get('说法', []):
        out['说法复核'].append(_inspect_statement(row, atoms))
    for relation in proposal.get('关系', []):
        endpoints = (relation['起点'], relation['终点'])
        reasons = []
        if any(_compact(name) in instances for name in endpoints):
            reasons.append('端点疑似实例，不能直接作关系的类别范围。')
        if any(item.get('比例线索') and item['原说法']['关系'] == relation['名称']
               for item in out['说法复核']):
            reasons.append('有关说法含比例，不应建立两个端点直接相等的关系。')
        out['关系复核'].append({'原关系': deepcopy(relation),
                              '处理': '暂缓采用' if reasons else '核对端点与含义', '原因': reasons})
    for alias in proposal.get('别名', []):
        scope = _text(alias.get('范围'))
        out['别名复核'].append({'原别名': deepcopy(alias), '处理': '仅在原语境复核' if scope else '先补适用范围',
                               '全局替换': False})
    out['分组'] = dict(groups)
    out['统计'] = {'名称候选': len(items), '疑似实例': len(instances),
                  '暂缓关系': sum(x['处理'] == '暂缓采用' for x in out['关系复核']),
                  '含比例的等同说法': sum('比例线索' in x for x in out['说法复核']),
                  '别名待核': len(out['别名复核'])}
    return out
