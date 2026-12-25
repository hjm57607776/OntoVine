"""Offline advisory review of the DISCOVER and ALIGN drafts.

Only identifier and structural checks can report definite errors. Chinese
patterns are cues for human review, never instructions to modify a proposal.
"""
import re
import unicodedata
from collections import Counter, defaultdict

_NUMBER = r'(?:[零一二两三四五六七八九十百千万]+|\d+(?:\.\d+)?)'
_RATIO = re.compile(rf'{_NUMBER}分之{_NUMBER}|'
                    rf'(?<!\d)\d+/\d+(?!\d)|{_NUMBER}(?:倍|%)|[×*]\d+(?:\.\d+)?')
_PERSON = re.compile(r'(?:研究员|工程师|审查员|审核员|复核人|发言人|用户|同事|成员|专家|操作员)'
                     r'(?:[甲乙丙丁戊己庚辛壬癸]|[A-Z]\d*|\d+|[\u4e00-\u9fff]{2,3}老师)$')
_BATCH = re.compile(r'(?:第?[A-Za-z0-9_.\-甲乙丙丁一二三四五六七八九十]+批(?:次)?|'
                    r'(?:批次|算例|项目|工况)[A-Za-z0-9_.\-甲乙丙丁]+)$')
_DOC = re.compile(r'(?:(?:新版|旧版|现行|第\d+版)?(?:规程|文件|纪要|报告|标准|材料|手册|文献|规范)'
                  r'[A-Za-z0-9_.\-甲乙丙丁]+|[A-Z][A-Z0-9_\-]*\d+(?:@\d+)?)$')
_QUOTED = r'[“「《"]([^”」》"\n]+)[”」》"]'
_ADD = re.compile(r'(?:新增|增加|新建|补充|添加)(?:一个|以下|类别|概念)?'
                  r'([“「《"][^。；;\n]{1,180}?)(?:等)?(?:概念|类别|类目)')
_SCOPE = re.compile(r'仅(?:在|限|指|用于)|只(?:限|适用|用于)|(?:范围|条件|工况)(?:内|下)|'
                    r'本(?:批|次|例)|第\d+行|(?:规程|文件)[A-Za-z0-9\-]+中')
_EQ = {'等于', '等同于', '相等', '=', '=='}


def _text(value):
    return value.strip() if isinstance(value, str) else ''


def _compact(value):
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', _text(value)))


def _instance(name, meaning, documents):
    term = _compact(name)
    if _BATCH.fullmatch(term):
        return '批次或个别工况'
    if _PERSON.fullmatch(term):
        return '具体参与者'
    if re.match(r'(?:一个|某一|该)(?:被讨论的)?对象', meaning) and re.search(r'\d', term):
        return '具名对象'
    if term in documents or _DOC.fullmatch(term):
        return '材料或对象编号'
    return ''


def _suggested_concepts(text):
    """Only count explicitly quoted lists ending with a concept marker."""
    for block in _ADD.findall(_compact(text)):
        remainder = re.sub(_QUOTED, '', block)
        if not re.sub(r'[、,及和与等]', '', remainder):
            yield from re.findall(_QUOTED, block)


def review(proposal, records, alignment):
    """Return a JSON-safe list of findings without changing any input."""
    problems = []

    def flag(item, rule, reason, action, refs=(), level='待核'):
        problems.append(dict(item=item, rule=rule, reason=reason, action=action,
                             evidence=list(refs), level=level))

    def invalid(item, reason, action='请按输入清单核对名称、编号和版本。'):
        flag(item, '结构与标识', reason, action, level='结构错误')

    def rows(value, section):
        if not isinstance(value, list):
            invalid(section, '应提供列表。')
            return []
        result = []
        for i, row in enumerate(value, 1):
            if not isinstance(row, dict):
                invalid(f'{section}第{i}项', '应提供含字段的记录。')
            else:
                result.append(row)
        return result

    def unique(seq, key, label):
        found = {}
        for i, row in enumerate(seq, 1):
            name = _text(row.get(key))
            if not name:
                invalid(f'{label}第{i}项', f'缺少有效的{key}。')
            elif name in found:
                invalid(f'{label}「{name}」', f'{key}重复，引用无法唯一定位。')
            else:
                found[name] = row
        return found

    if not isinstance(proposal, dict):
        invalid('本体草案', '应提供包含概念和关系等字段的对象。')
        proposal = {}
    if not isinstance(alignment, dict):
        invalid('对照', '应提供包含对照列表的对象。')
        alignment = {}
    atoms = unique(rows(records, '原子记忆'), '编号', '原子记忆')
    sections = {s: rows(proposal.get(s, []), s) for s in ('概念', '关系', '别名', '说法')}
    concepts = unique(sections['概念'], '名称', '概念')
    relations = unique(sections['关系'], '名称', '关系')
    aligned = unique(rows(alignment.get('对照', []), '对照'), '编号', '对照')
    pointers = {}
    for key, atom in atoms.items():
        material = atom.get('核过的材料', {})
        pointers[key] = {p for p in material if _text(p)} if isinstance(material, dict) else set()
    documents = {_compact(ptr.split('@', 1)[0]) for source in pointers.values() for ptr in source}
    used = set()

    def references(item, row):
        raw = row.get('依据')
        if not isinstance(raw, list) or not raw:
            invalid(item, '依据为空或没有使用原子编号列表。')
            return []
        ids = []
        for ref in raw:
            key = _text(ref)
            if not key or key not in atoms:
                invalid(item, f'依据「{key or "空值"}」未对应输入中的原子版本。')
            elif key in ids:
                flag(item, '重复引用', f'原子「{key}」被重复列出。', '核对同一原子是否被重复计数。', [key])
            else:
                ids.append(key)
        used.update(ids)
        return ids

    def check_kind(item, name, definition, refs):
        cue = _instance(name, definition, documents)
        if cue:
            flag(item, '实例与类别', f'「{name}」像{cue}，未必指一类可重复出现的对象。',
                 '请确认它能否涵盖多个实例。若只指这一个对象，保留为实例、来源或情境。', refs)

    for row in sections['概念']:
        name, meaning, parent = (_text(row.get(k)) for k in ('名称', '含义', '上位'))
        item = f'概念「{name}」'
        refs = references(item, row)
        if not meaning:
            invalid(item, '缺少概念含义。', '请补充可核实的定义，含义不明时暂缓归类。')
        if parent and parent not in concepts:
            invalid(item, f'上位「{parent}」未在概念表中声明。')
        ancestor = parent
        visited = set()
        while ancestor in concepts and ancestor not in visited:
            if ancestor == name:
                invalid(item, '沿上位关系回到自身。', '核对父类，解除循环后再检查继承关系。')
                break
            visited.add(ancestor)
            ancestor = _text(concepts[ancestor].get('上位'))
        check_kind(item, name, meaning, refs)
        definition = _compact(meaning)
        if _RATIO.search(definition) or (_SCOPE.search(definition) and not _instance(name, meaning, documents)):
            flag(item, '定义与限定', '定义含比例、特定场景或出处限制，可能把一次说法扩大为通用定义。',
                 '对照原句核实哪些条件属于术语本身。仅在本次成立的比例和条件应随说法保留。', refs)

    for row in sections['关系']:
        name = _text(row.get('名称'))
        item = f'关系「{name}」'
        references(item, row)
        for side in ('起点', '终点'):
            endpoint = _text(row.get(side))
            if endpoint not in concepts:
                invalid(item, f'{side}「{endpoint or "空值"}」不在概念表中。')

    def is_subtype(child, parent):
        path = set()
        while child in concepts and child not in path:
            if child == parent:
                return True
            path.add(child)
            child = _text(concepts[child].get('上位'))
        return False

    for row in sections['说法']:
        a, rel, b = (_text(row.get(k)) for k in ('主语', '关系', '宾语'))
        item = f'说法「{a} → {rel} → {b}」'
        refs = references(item, row)
        if rel not in relations:
            invalid(item, f'关系「{rel or "空值"}」未声明。')
        for term, side, label in [(a,'起点','主语'), (b,'终点','宾语')]:
            target = _text(relations.get(rel, {}).get(side))
            if not term:
                invalid(item, f'缺少{label}。')
            elif target in concepts and not is_subtype(term, target):
                if term in concepts:
                    invalid(item, f'{label}「{term}」与关系{side}「{target}」及其子类不符。')
                else:
                    flag(item, '端点待核', f'{label}「{term}」未声明类别，可能是实例或数值。',
                         f'核对该项是否属于「{target}」，不要为匹配端点而新建类别。', refs)
        if _compact(rel) in _EQ:
            ratio = _RATIO.search(_compact(row.get('限定')))
            if not ratio:
                for ref in refs:
                    text = _compact(atoms[ref].get('陈述'))
                    if a and b and _compact(a) in text and _compact(b) in text:
                        ratio = _RATIO.search(text)
                        if ratio:
                            break
            if ratio:
                flag(item, '相等与比例', f'关系写成“{rel}”，限定或原句另含比例“{ratio[0]}”。单看两端可能读成两个量相等。',
                     '核对比例是否修饰这两个量。若确实为换算，连同比例、方向、条件保留，避免直接断言二者相等。', refs)
        locations = Counter(loc for ref in refs for loc in pointers[ref])
        shared = sorted(k for k,v in locations.items() if v > 1)
        if shared:
            flag(item, '同源提示', '多条原子共引同一材料位置「'+'、'.join(shared)+'」。',
                 '核对是否只转述同一来源。共用出处本身不能证明存在多份独立依据。', refs, '范围提醒')

    for row in sections['别名']:
        alias, target, scope = (_text(row.get(k)) for k in ('原词', '对应', '范围'))
        item = f'别名「{alias} → {target}」'
        refs = references(item, row)
        if not alias or target not in concepts:
            invalid(item, '缺少原词或对应概念未声明。')
        if scope and scope not in ('通用', '全局', '不限', '所有场景'):
            flag(item, '局部别名', f'仅声明在“{scope}”这一范围内对应。',
                 '保留原词及范围，扩大适用范围前另核依据。', refs, '范围提醒')
        else:
            flag(item, '别名范围', '没有具体适用范围，现有引文未必支持全局等同。',
                 '请说明适用语境，检查其他场景是否有不同含义。', refs)

    additions = set()
    for key, row in aligned.items():
        item = f'对照「{key}」'
        if key not in atoms:
            invalid(item, '对照编号未对应输入中的原子版本。')
            continue
        names = list(dict.fromkeys(_suggested_concepts(row.get('建议'))))
        for name in names:
            if name not in concepts:
                additions.add(name)
            check_kind(f'{item}拟增「{name}」', name, '', [key])
        if names:
            flag(item, '概念扩充', '建议列出“'+'、'.join(names)+'”。提到的新词不一定都需要成为新类别。',
                 '依次排查已有概念、别名、实例和局部条件。须保留的区别由人工决定，不按数量自动拒绝。', [key])
        if not pointers[key] and (names or row.get('能否完整表达') is False):
            flag(item, '依据范围', '该原子未附已核对的材料位置，目前只能确认存在这条陈述。',
                 '新增定义或确认术语等同前，核对相应原件、版本及适用范围。', [key], '范围提醒')

    levels = Counter(p['level'] for p in problems)
    stats = dict(records=len(atoms), concepts=len(concepts), relations=len(relations),
                 aliases=len(sections['别名']), statements=len(sections['说法']),
                 proposal_records=len(used), aligned_records=len(aligned),
                 suggested_concepts=len(additions), findings=len(problems),
                 by_level={key: levels[key] for key in ('结构错误', '待核', '范围提醒')},
                 by_rule=dict(Counter(p['rule'] for p in problems)))
    return dict(problems=problems, stats=stats, suggested_concepts=sorted(additions),
                scope='只检查输入草案及对照。结构错误可按标识复查，待核项由中文表达、比例和名称模式提示，范围提醒不代表错误。'
                      '对照只统计明确列出的新增概念，不证明原件真实、语义等同或证据独立。未改名、合并或发布。')
