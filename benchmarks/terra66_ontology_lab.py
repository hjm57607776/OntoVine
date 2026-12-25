"""在隔离库中通过 Team、SHACL 和 OWL RL 复核本体行为。运行 python -B -m benchmarks.terra66_ontology_lab。"""
import argparse
import json
from hashlib import sha256
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

BASE = Path(__file__).resolve().parents[1]
if __package__ in (None, ''):
    sys.path.insert(0, str(BASE))

from team_memory import semantics  # 按产品入口载入 .runtime 中的版本
from team_memory.evidence import Originals
from team_memory.team import Team, TEMPLATES
from team_memory.semantics import M
import owlrl
import pyshacl
import rdflib
from rdflib import Graph, Literal, OWL, RDF, RDFS, XSD
from rdflib.namespace import SKOS

# The previous baseline is frozen. Direct future local runs to a separate file.
OUTPUT = BASE / '_build' / 'ontology_regression' / 'ontology.json'
CURRENT = '现行规则'
EXTENDED = '企业扩展'


def copy_sources(root):
    """只复制登记的教学资料。每份先由 Originals.read 校验版本和摘要。"""
    for filename, codes in [('source_manifest.json', ('P1', 'A', 'A-CL', 'B', 'B-CL')),
                            ('case_sources.json', ('A-01', 'R-01'))]:
        originals = Originals(manifest=BASE / filename)
        for code in codes:
            path = originals.read(code)['source']['path']
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(originals.root / path, root / path)


class Lab:
    def __init__(self, root, name, cases):
        self.team = Team(root / (name + '.sqlite3'), Originals(root))
        self.cases = cases

    @property
    def version(self):
        with self.team.db() as db:
            return self.team.schema(db)['v']

    def check(self, name, expected, observed, ok, scope=CURRENT):
        self.cases.append(dict(name=name, expected=expected, observed=observed,
                               ok=bool(ok), scope=scope))

    def reject(self, name, expected, fragment, action, scope=CURRENT):
        """排除无关异常造成的假阳性，复查写入失败后的快照。"""
        before = self.team.describe()
        try:
            action()
        except ValueError as error:
            message = str(error)
        else:
            message = ''
        unchanged = before == self.team.describe()
        outcome = (message.rstrip('。') or '操作获准') + ('。库内快照未变' if unchanged else '。库内快照已变')
        self.check(name, expected, outcome, fragment in message and unchanged, scope)

    def change(self, group='concepts', action='add', **args):
        request = dict(expected=self.version, group=group, action=action,
                       reason='企业复核场景隔离验证', **args)
        preview = self.team.change(**request)
        self.team.change(**request, publish=preview['signature'])
        if action == 'add':
            return next(key for key, item in self.team.describe()[group].items()
                        if item['label'] == args['label'])

    def node(self, kind, label, source):
        self.team.attach(self.version, kind, label, source)
        return next(n['id'] for n in self.team.describe()['nodes'] if n['label'] == label)

    def link(self, relation, a, b, confirmed=True):
        return self.team.attach(self.version, relation, a=a, b=b, confirmed=confirmed)

    def graphs(self):
        return semantics.compile_graph(self.team.describe(), self.team.orig.read)


def material_rules(lab):
    t = lab.team
    batch = lab.change(label='受控批次材料', parent='Material', policy='batch')
    sim = lab.change(label='数值仿真工况', parent=batch, policy='simulation')
    leaf = lab.change(label='二维流动工况', parent=sim)
    lab.reject('拒绝无批次父类的仿真规则', '直接挂在材料下的仿真规则不发布', '带批次要求',
               lambda: lab.change(label='无批次仿真', parent='Material', policy='simulation'))
    lab.reject('祖先要求批次', '公开文献没有批次，不能作为末级工况', '明确批次',
               lambda: lab.node(leaf, '无批次工况', 'P1'))
    lab.reject('子类需要黏度', '有批次的升力时序不能冒充工况卡', '正的运动黏度',
               lambda: lab.node(leaf, '升力工况', 'A-CL'))

    a = lab.node(leaf, 'A工况', 'A')
    b = lab.node(leaf, 'B工况', 'B')
    series = lab.node(batch, 'A时序', 'A-CL')
    ref = lab.node('Material', '参考定义', 'P1')
    g, h = lab.graphs()
    semantics.enforce(g, h)
    facts = t.reason()['facts']
    parents = sorted(y for x, p, y in facts if x == 'A工况' and p == '也属于')
    lab.check('三级继承', '叶类沿仿真、批次、材料三个上级向上推理',
              '推得' + '、'.join(parents), set(parents) == {'数值仿真工况', '受控批次材料', '材料'}
              and (M[a], RDF.type, M.Material) not in g)
    values = [list(g.objects(M[k], M.nuSI)) for k in (a, b, series, ref)]
    lab.check('子类专有属性', '两张工况卡各有一个十进制黏度，普通时序与文献不强制填写',
              'A、B、时序和文献的黏度值依次为 ' + str([list(map(str, xs)) for xs in values]),
              values == [[Literal('0.001', datatype=XSD.decimal)]] * 2 + [[], []])

    # 在真实编译图的副本上制造单一坏值。下列测试只验证形状，不表示界面支持改 RDF。
    for name, prop, value, message, expected in [
        ('父类出处缺失', M.sourcePointer, None, '版本出处', '末级工况不能缺出处'),
        ('父类出处多值', M.sourcePointer, Literal('B v1', datatype=XSD.string), '版本出处', '末级工况不能有两个出处'),
        ('父类批次多值', M.batch, Literal('B', datatype=XSD.string), '明确批次', '同一工况不能同时属于两批'),
        ('子类黏度为零', M.nuSI, Literal('0', datatype=XSD.decimal), '正的运动黏度', '零值被拒绝'),
        ('子类黏度类型错误', M.nuSI, Literal('0.001', datatype=XSD.string), '正的运动黏度', '文本数字被拒绝'),
    ]:
        bad = Graph() + g
        if value is None or prop == M.nuSI:
            bad.remove((M[a], prop, None))
        if value is not None:
            bad.add((M[a], prop, value))
        lab.reject('SHACL · ' + name, expected, message, lambda: semantics.enforce(bad, h))

    review = lab.change(label='单批质控复核', parent='Activity')
    compare = lab.change(label='多工况对比', parent='Activity', policy='compare')
    pair = lab.change(label='双批对照会', parent=compare)
    rel = lab.change('relations', label='校验工况卡', left=review, right=sim)
    act = lab.node(review, 'A批复核', 'A')
    joint = lab.node(pair, '跨批对照', 'P1')
    no_batch = lab.node(review, '未绑定批次的复核', 'P1')
    preview = lab.link(rel, act, a, confirmed=False)
    preview_count = len(t.describe()['edges'])
    lab.link(rel, act, a)
    lab.check('关系端点接受下级分类', '先预览回滚，再确认 A 批复核连接 A 批工况',
              ''.join(preview['checks']) + f"预览后 {preview_count} 条，确认后 {len(t.describe()['edges'])} 条",
              preview_count == 0 and len(t.describe()['edges']) == 1 and '上级分类符合' in preview['checks'][1])
    lab.reject('左端分类错误', '材料不能发起复核', '左端需要', lambda: lab.link(rel, series, a))
    lab.reject('右端分类错误', '时序不属于受限工况子类', '右端需要', lambda: lab.link(rel, act, series))
    g, h = lab.graphs()
    g.add((M[act], M[rel], M[series]))
    lab.reject('SHACL · 先验证再推理', '直接添加错误的范围端点也被形状拒绝', '端点分类',
               lambda: semantics.enforce(g, h))

    lab.reject('默认关系串批', 'A 批活动不能使用 B 工况', '批次不同或缺失', lambda: lab.link('uses', act, b))
    lab.reject('自定义关系串批', '派生类别间的复核关系也要隔离 A、B', '批次不同或缺失',
               lambda: lab.link(rel, act, b))
    lab.reject('单批活动未绑定批次', '无批次活动不能连到 A 工况', '批次不同或缺失',
               lambda: lab.link(rel, no_batch, a))
    lab.link('uses', joint, a)
    one = t.reason()['facts']
    typed = ['跨批对照', '也属于', '跨批对比活动'] in one
    lab.check('对比活动允许分步录入', '对比类型来自声明，先连 A 即可识别类型',
              '只连 A 批时' + ('已推得' if typed else '未推得') + '跨批对比活动类型', typed)
    lab.link('uses', joint, b)
    facts = t.reason()['facts']
    used = sorted(x for x, p, y in facts if p == '被使用于' and y == '跨批对照')
    lab.check('对比子类与逆关系', '明确对比活动同时使用 A、B，逆向可查两张卡',
              '对比活动反查到 ' + '、'.join(used), used == ['A工况', 'B工况']
              and ['跨批对照', '也属于', '跨批对比活动'] in facts)
    reverse = lab.change('relations', label='提供复核输入', left=sim, right='Activity')
    lab.reject('反向自定义关系串批', 'B 工况向 A 批活动提供复核输入应被隔离', '批次不同或缺失',
               lambda: lab.link(reverse, b, act), EXTENDED)
    lab.link(reverse, a, act)
    lab.link(reverse, b, joint)
    saved = {(e['a'], e['b']) for e in t.describe()['edges'] if e['kind'] == reverse}
    lab.check('反向关系同批与对比放行', '允许 A 提供给单批 A，也允许 B 提供给跨批对照',
              f'反向关系共登记 {len(saved)} 条', saved == {(a, act), (b, joint)}, EXTENDED)


def relation_rules(lab):
    t = lab.team
    part = lab.change('relations', label='隶属上级包', left='Collection', right='Collection', policy='transitive')
    peer = lab.change('relations', label='协同复核', left='Collection', right='Collection', policy='symmetric')
    lab.reject('异类对称关系拒绝发布', '对称属性两端的类别须一致', '相同的左右端',
               lambda: lab.change('relations', label='不对等协作', left='Method', right='Material', policy='symmetric'))
    a, b, c, d = [lab.node('Collection', name, 'P1') for name in ('子包', '中包', '总包', '孤立包')]
    for rel in (part, peer):
        lab.link(rel, a, b)
        lab.link(rel, b, c)
    inferred = t.reason()['facts']
    for label, expected in [('隶属上级包', [('子包', '总包')]), ('协同复核', [('中包', '子包'), ('总包', '中包')])]:
        pairs = sorted((x, y) for x, p, y in inferred if p == label)
        lab.check('传递不倒推' if label == '隶属上级包' else '对称不传递',
                  '只新增' + '、'.join(x + '→' + y for x, y in expected),
                  '实际新增' + '、'.join(x + '→' + y for x, y in pairs), pairs == expected)
    lab.reject('相同边去重', '重复边不入库', '已经登记', lambda: lab.link(part, a, b))
    original = lab.version
    data = Graph().parse(data=json.dumps(t.export()), format='json-ld')
    chain = list(data.items(data.value(M.traceMaterial, OWL.propertyChainAxiom)))
    edge = next(e for e in t.describe()['edges'] if e['kind'] == part and e['a'] == a)
    axiom = data.value(predicate=M.edgeId, object=Literal(edge['id']))
    checks = [
        (M.ontology, OWL.versionIRI, M[f'schema/{original}']) in data,
        (M[a], M[part], M[b]) in data and (M[a], M[part], M[c]) not in data,
        (M[b], M[peer], M[a]) not in data and (M[d], RDF.type, M.Collection) in data,
        axiom is not None and (axiom, OWL.annotatedSource, M[a]) in data
        and (axiom, OWL.annotatedTarget, M[b]) in data and (axiom, OWL.annotatedProperty, M[part]) in data
        and (axiom, M.originalTerm, Literal('隶属上级包')) in data
        and (axiom, M.schemaVersion, Literal(edge['v'])) in data,
        chain == [M.fromCase, M.learnedFrom, M.uses],
    ]
    lab.check('JSON-LD 回读', '版本、断言边、独立节点、边注释和属性链可回读，推得的边未混入断言',
              f'RDFLib 解析出 {len(data)} 个三元组，五组核验命中 {sum(checks)} 组', all(checks))

    lab.change('relations', 'edit', key=part, label='归属上级包')
    now, earlier = t.describe(), t.describe(original)
    latest = Graph().parse(data=json.dumps(t.export()), format='json-ld')
    lab.check('更名保留旧术语和定义版本', '关系标识不变，旧版与原始用词可查，旧名成为 SKOS 别名',
              f"旧版为{earlier['relations'][part]['label']}，新版为{now['relations'][part]['label']}，"
              f"断言原词为{edge['term']}",
              earlier['relations'][part]['label'] == '隶属上级包'
              and now['relations'][part]['label'] == '归属上级包'
              and (M[part], SKOS.altLabel, Literal('隶属上级包')) in latest
              and edge in now['edges'] and edge['term'] == '隶属上级包')
    lab.reject('旧版本写入', '更名后旧版请求失效', '定义已更新',
               lambda: t.attach(original, part, a=d, b=c, confirmed=True))
    request = dict(expected=lab.version, group='relations', action='disable', key=part, reason='影响分析')
    preview = t.change(**request)
    lab.link(part, c, d)
    lab.reject('影响范围变化', '同一版本多一条相关边，旧预览不能发布', '影响范围已变化',
               lambda: t.change(**request, publish=preview['signature']))
    lab.change('relations', 'disable', key=part)
    lab.reject('停用后拒绝新边', '停用关系不允许继续写入', '已停用', lambda: lab.link(part, d, a))
    g, h = lab.graphs()
    old_graph = Graph().parse(data=json.dumps(t.export(original)), format='json-ld')
    lab.check('停用保留历史', '旧版本保留断言，现行 RDF 标明弃用且不再导出旧边',
              f"停用标记为 {g.value(M[part], OWL.deprecated)}，现行关系边数 {len(list(g.triples((None, M[part], None))))}",
              (M[part], OWL.deprecated, Literal(True)) in g and not list(g.triples((None,M[part],None)))
              and (M[a], M[part], M[b]) in old_graph and t.describe(original)['relations'][part]['active'])
    lab.change(label='运动黏度')
    lab.reject('术语词表同义词', '运动粘度复用运动黏度', '已有相同名称', lambda: lab.change(label='运动粘度'))
    number = lab.change(label='雷诺数')
    lab.reject('英文缩写与全角规范化', 'ＲＥ 被识别为雷诺数', '已有相同名称', lambda: lab.change(label='ＲＥ'))
    lab.change(action='alias', key=number, label='惯性黏性比')
    lab.reject('登记别名去重', '空格和连字符不能规避已登记的别名', '已有相同名称',
               lambda: lab.change(label='惯性 - 黏性比'))
    lab.reject('更名前的关系名仍占用', '原关系名不能被另建为不同语义的关系', '已有相同名称',
               lambda: lab.change('relations', label='隶属上级包', left='Method', right='Condition'))


def method_rules(lab):
    t = lab.team
    n = Team(t.path, Originals(t.orig.root, role='newcomer'))
    t.record(example=True)
    bare = lab.node('Method', '待分类方法', 'P1')
    cond = lab.node('Condition', '已记录入口速度', 'P1')
    exp = lab.node('Experience', '试验复核案例', 'P1')
    before = t.reason()['facts']
    lab.reject('案例方法缺条件', '未连条件的方法不能成为案例提炼结果', '明确列出适用条件',
               lambda: lab.link('suggests', exp, bare))
    lab.link('requires', bare, cond)
    lab.link('suggests', exp, bare)
    facts = t.reason()['facts']
    kind = ['待分类方法', '也属于', '带有适用条件的方法']
    lab.check('交集与存在限制', '裸方法不推断，连接条件后归入条件方法',
              f'加条件前推得 {before.count(kind)} 条，加条件后推得 {facts.count(kind)} 条',
              kind not in before and kind in facts)
    case = t.desk()['cases'][0]
    targets = set(case['refs'])
    methods = [m['title'] for m in case['methods']]
    traced = {title: {y for x, p, y in facts if p == '可追溯到材料' and x == title}
              for title in [*methods, '待分类方法']}
    lab.check('逆关系与三跳属性链', '两条方法经各自案例和活动回到全部原件，另一案例缺少活动时不串链',
              f"登记 {len(targets)} 份原件，各方法可追溯数量为 " +
              '、'.join(f'{k} {len(v)}' for k, v in traced.items()),
              len(methods) == 2 and len(targets) == 5 and not traced['待分类方法']
              and all(traced[m] == targets and [m, '提炼自', '纠错案例 · R-01'] in facts for m in methods))
    mid = next(m['id'] for m in case['methods'] if m['code'] == 'speed')
    t.decide(mid, 1, '通过', checked=True)
    hidden = not n.find()['hits']
    t.decide(mid, 2, '共享')

    def visible(team):
        return [m['rev'] for m in team.find()['hits'] if m['id'] == mid]

    def advice(profile='known'):
        return [item['state'] for item in n.check('B', profile=profile)['items'] if item.get('id') == mid]

    shared = visible(n)
    outcomes = [advice(p) for p in ('known', 'uniform', 'unknown', 'conflict')]
    lab.check('授权与工况条件', '仅在共享后可见 v3，已知、例外、未知、冲突分别应用、跳过、追问、暂停',
              f"共享前{'不可见' if hidden else '可见'}，共享后版本 {shared}，建议依次为 " +
              '、'.join('/'.join(states) or '无' for states in outcomes),
              hidden and shared == [3] and outcomes == [['apply'], ['skip'], ['ask'], ['pause']])

    lab.change(label='复核交接簿', parent='Collection')
    # 仅修改核验过的临时副本。还原后再次经过原件摘要检查。
    source = t.orig.root / t.orig.record('A')['path']
    content = source.read_bytes()
    try:
        source.write_bytes(content + b'X')
        valid = t.desk()['cases'][0]['valid']
        member, newcomer, offers = visible(t), visible(n), advice()
        lab.check('原件失效后完整成员撤用', '案例标为无效，完整成员不再检索到方法',
                  f"案例{'有效' if valid else '无效'}，完整成员检索到 {len(member)} 个版本", not valid and not member)
        lab.check('原件失效后新成员撤用', '共享方法依赖的 A 失效，B 批查询与建议也应撤回',
                  f'新成员检索到 {len(newcomer)} 个版本，得到 {len(offers)} 条建议',
                  not valid and not newcomer and not offers, EXTENDED)
        for name, operation in [('推理', t.reason), ('导出', t.export)]:
            for label, version in [('当前', None), ('历史', 1)]:
                lab.reject(f'原件失效后禁止{label}版本{name}', '普通材料已失效，不得继续出链',
                           '原件与登记版本不一致', lambda: operation(version), EXTENDED)
    finally:
        source.write_bytes(content)
    t.orig.read('A')
    lab.check('原件恢复后共享可用', '还原登记原件后，同一共享方法可用', f'新成员版本为 {visible(n)}',
              visible(n) == [3] and advice() == ['apply'])
    revised = dict(TEMPLATES['speed'], condition='仅用于复核过入口剖面的对比分析。')
    t.revise(mid, 3, revised, '缩小适用范围')
    history = t.history(mid)['versions']
    lab.check('修订自动撤销旧授权', 'v4 待复核且不可见，v3 共享记录保留，旧建议消失',
              f"最新版本 v{history[0]['rev']} {history[0]['status']}，新成员检索到 {len(visible(n))} 个版本",
              history[0]['rev'] == 4 and history[0]['status'] == '待复核' and not history[0]['shared']
              and history[1]['rev'] == 3 and history[1]['shared'] and not visible(n) and not advice())
    lab.reject('旧版方法审批过期', '修订后不能按 v3 继续审批', '经验版本已变化',
               lambda: t.decide(mid, 3, '通过', checked=True))
    projected = next(x for x in t.describe(1)['nodes'] if x['id'] == mid)
    lab.check('本体版本与方法版本分开', '查询本体 v1 不会回滚方法，方法旧版从 history 单独读取',
              f"本体 v1 投影方法 v{projected['methodVersion']}，方法历史有 {len(history)} 版",
              projected['methodVersion'] == 4 and [x['rev'] for x in history] == [4, 3, 2, 1])


def boundaries(lab):
    """观察产品语义未要求的能力，不做通过计分。"""
    t = lab.team
    rel = lab.change('relations', label='并行复审', left='Collection', right='Collection', policy='symmetric')
    a = lab.node('Collection', '专题甲', 'A')
    b = lab.node('Collection', '专题乙', 'A')
    lab.link(rel, a, b)
    inferred = ['专题乙', '并行复审', '专题甲']
    before = inferred in t.reason()['facts']
    lab.change('relations', 'disable', key=rel)
    after = inferred in t.reason()['facts']

    lab.change(label='物料清单')
    candidates = t.candidates('concepts', 'BOM')['hits']
    try:
        lab.change(label='BOM')
    except ValueError as error:
        result = str(error)
    else:
        result = '允许另建 BOM'
    return [
        f"对称关系停用前{'能' if before else '不能'}推得反向边，停用后{'能' if after else '不能'}推得同一条边。",
        f"已有物料清单但未登记英文缩写时，BOM 命中 {len(candidates)} 个候选。{result}。",
    ]


def run_lab():
    cases = []
    with TemporaryDirectory(prefix='ontology-lab-') as directory:
        root = Path(directory)
        copy_sources(root)
        for scenario in (material_rules, relation_rules, method_rules):
            scenario(Lab(root, scenario.__name__, cases))
        observations = boundaries(Lab(root, 'boundaries', cases))

    def counts(rows):
        passed = sum(item['ok'] for item in rows)
        return dict(total=len(rows), passed=passed, failed=len(rows) - passed)

    return dict(
        **counts(cases), cases=cases, boundary_probes=observations,
        checks={scope: counts([c for c in cases if c['scope'] == scope]) for scope in (CURRENT, EXTENDED)},
        engines={'RDFLib': rdflib.__version__, 'OWL-RL': owlrl.__version__, 'pySHACL': pyshacl.__version__},
        source_sha256={f: sha256((BASE / "team_memory" / f).read_bytes()).hexdigest() for f in ('team.py', 'semantics.py', 'ontology.py')},
        baseline='修复前现场记录见 benchmarks/本体专项记录.md。首测仅覆盖反向关系与原件失效，未全量运行。',
        limitations=[
            '使用隔离的 SQLite 库和登记教学原件副本，关系和分类由脚本设置，未验证企业实数、自然语言抽取或检索问答。',
            'OWL RL 验证已编译规则。自定义关系限同端点类型的对称或传递，逆关系、交集和属性链由代码预置。',
            'SHACL 约束针对指定类和路径。普通文献可无批次，声明对比类型不保证已备齐两批材料。',
            '黏度读取依赖登记工况卡中的固定格式。坏值测试修改内存中的 RDF 图，不代表有通用 RDF 导入入口。',
            '查重覆盖内置词表、已登记别名和规范化字符串。未登记的行业简称仍需人工审定。',
            '本体版本回查该版本可用的术语和断言。方法内容投影使用最新版本，旧修订另查 history。',
        ] + observations,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    parser.add_argument('--strict', action='store_true', help='企业扩展检查未通过时同样返回非零退出码')
    args = parser.parse_args()
    report = run_lab()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report['checks'], ensure_ascii=False))
    for row in report['cases']:
        if not row['ok']:
            print(row['name'], row['observed'])
    return int(bool(report['failed'] if args.strict else report['checks'][CURRENT]['failed']))


if __name__ == '__main__':
    raise SystemExit(main())
