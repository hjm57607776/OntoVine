"""离线教学对照。只生成判定记录，不创建本体类、运行仿真或发布规则。"""
from collections import Counter

YES, NO, HOLD = '适用', '不适用', '待核'
BASE = '推进物理时间的非稳态算例'
ADAPT = '自适应物理步长算例'
DUAL = '物理时间与伪时间并用的算例'
ANGLE = '攻角为5°'
AXES = (BASE, ADAPT, DUAL, ANGLE)
CHECKS = {
    '比较振荡周期前先核对物理时间单位与范围': BASE,
    '估计频率时检查原始输出时间列': BASE,
    '核对每步物理时间增量记录': ADAPT,
    '核实没有把伪时间迭代序号当作物理时间': DUAL,
}
PHYSICAL = ('仅物理时间', '物理时间与伪时间并用')
STEADY = ('无时间推进', '仅伪时间')

# 最后四列是事先逐例标注的预期。顺序为父类、自适应、双时间、5°分组。
# “步长配置”只记录固定或自适应，不能单凭此字段知道推进的是哪种时间。
CASES = (
    ('常规稳态', '稳态', '无时间推进', '不适用', 5, NO, NO, NO, YES),
    ('稳态加速', '稳态', '仅伪时间', '自适应', 5, NO, NO, NO, YES),
    ('固定步长', '非稳态', '仅物理时间', '固定', 5, YES, NO, NO, YES),
    ('自适应步长', '非稳态', '仅物理时间', '自适应', 5, YES, YES, NO, YES),
    ('换攻角', '非稳态', '仅物理时间', '固定', 8, YES, NO, NO, NO),
    ('双时间推进', '非稳态', '物理时间与伪时间并用', '自适应', 2, YES, YES, YES, NO),
    ('物理步长配置缺失', '非稳态', '仅物理时间', None, 5, YES, HOLD, NO, YES),
    ('旧表只留下步长', None, None, '固定', 5, HOLD, HOLD, HOLD, YES),
    ('旧表未注明时间轴', '非稳态', None, None, None, HOLD, HOLD, HOLD, HOLD),
    ('目标与推进记录冲突', '非稳态', '仅伪时间', '固定', 5, HOLD, HOLD, HOLD, YES),
)


def _base(record):
    goal, clock = record.get('任务目标'), record.get('推进方式')
    if goal == '非稳态' and clock in PHYSICAL:
        return YES, '目标与物理时间推进记录吻合。'
    if goal == '稳态' and clock in STEADY:
        return NO, '目标为稳态，未推进物理时间。'
    if goal in ('稳态', '非稳态') and clock in PHYSICAL + STEADY:
        return HOLD, '按这次团队约定，任务目标与推进记录不一致，先核实配置。'
    return HOLD, '缺少可识别的任务目标或推进方式，保留未知。'


def _angles(value):
    if type(value) not in (float, int):
        return HOLD
    return YES if value == 5 else NO


def filter_fields(record):
    """精确字段筛选只返回范围，不执行检查。未匹配的未知项单列。"""
    base, _ = _base(record)
    step = record.get('步长配置')
    return {
        BASE: base,
        ADAPT: { '自适应': YES, '固定': NO }.get(step, HOLD) if base == YES else base,
        DUAL: (YES if record.get('推进方式') == PHYSICAL[1] else NO) if base == YES else base,
        ANGLE: _angles(record.get('攻角（度）')),
    }


def direct_rules(record):
    """所有规则直接读字段，不创建类型。范围不清时不执行依赖它的检查。"""
    scope = filter_fields(record)
    return {check: scope[axis] for check, axis in CHECKS.items()}


def inheritance(record):
    """局部模拟父类检查随成员资格继承。两条子类分支允许同时成立。"""
    parent, _ = _base(record)
    members = {BASE: parent, ADAPT: parent, DUAL: parent}
    if parent == YES:
        step = record.get('步长配置')
        members[ADAPT] = YES if step == '自适应' else NO if step == '固定' else HOLD
        members[DUAL] = YES if record.get('推进方式') == '物理时间与伪时间并用' else NO
    # 每个检查只挂一次。双重成员不会重复执行父类的两条检查。
    actions = {check: members[owner] for check, owner in CHECKS.items()}
    return members, actions


def _score(pairs):
    counts = Counter(pairs)
    return {
        '判定数': sum(counts.values()),
        '一致': sum(counts[x, x] for x in (YES, NO, HOLD)),
        '错纳': counts[NO, YES],
        '漏纳': counts[YES, NO],
        '已知误挂起': counts[YES, HOLD] + counts[NO, HOLD],
        '未知误纳': counts[HOLD, YES],
        '未知误排': counts[HOLD, NO],
        '正确保留待核': counts[HOLD, HOLD],
    }


def run_trial():
    results, filters, direct, inherited, shortcut = [], [], [], [], []
    for name, goal, clock, step, angle, *labels in CASES:
        record = {'任务目标': goal, '推进方式': clock, '步长配置': step, '攻角（度）': angle}
        expected = dict(zip(AXES, labels, strict=True))
        checks = {key: expected[scope] for key, scope in CHECKS.items()}
        selected = filter_fields(record)
        by_rule = direct_rules(record)
        members, by_class = inheritance(record)
        # 反例故意采用错误的二值简化，不参与前三种方法的正式判分。
        naive = YES if step in ('固定', '自适应') else NO
        filters.extend((expected[k], selected[k]) for k in AXES)
        direct.extend((checks[k], by_rule[k]) for k in checks)
        inherited.extend((checks[k], by_class[k]) for k in checks)
        shortcut.append((expected[BASE], naive))
        why = _base(record)[1]
        if expected[BASE] == YES and step is None:
            why += '步长配置待补，只挂起自适应专属检查。'
        results.append({
            '算例': name, '输入': record, '预期范围': expected, '预期检查': checks,
            '字段筛选': selected, '直接规则': by_rule, '子类成员': members,
            '继承检查': by_class, '判定依据': why, '反例_只看有无步长': naive,
            '符合预期': (selected == expected and by_rule == by_class == checks
                        and all(members[k] == expected[k] for k in members)),
        })

    def group(axis):
        return {state: [r['算例'] for r in results if r['字段筛选'][axis] == state]
                for state in (YES, NO, HOLD)}

    return {
        '目的': '比较同一适用范围下，字段筛选、直接条件规则、定义子类并继承检查的结果。',
        '边界': '10 条人工构造的仿真记录，使用同一份模拟团队约定。没有运行求解器或本体推理器，没有创建或发布类别。不能据此推断物理定律或通用准确率。',
        '读法': '输入的空值表示未知。范围的适用与不适用分别表示纳入和排除。检查的适用表示应提醒，待核表示先补证据。未实际执行检查。',
        '判定准则': {
            BASE: '目标为非稳态，且推进物理时间，可同时有伪时间。目标为稳态且无时间推进或仅用伪时间时排除。未知或冲突先待核。',
            ADAPT: '父类适用且步长配置为自适应。仅有伪时间步长不算。配置缺失时保留父类结论。',
            DUAL: '父类适用且明确同时使用两种时间。可与自适应分支重叠。',
            ANGLE: '只按本次记录中以度为单位的攻角分组。空值待核，不触发额外义务。',
        },
        '检查归属': CHECKS.copy(),
        '比较口径': '四项范围逐条比对人工预期。筛选到此结束。直接规则与继承检查逐条比对同一组预期动作，各有四项。反例只对照父类一项，分母不同。',
        '统计': {
            '算例数': len(results), '全部符合预期的算例数': sum(r['符合预期'] for r in results),
            '字段筛选': _score(filters), '直接规则': _score(direct), '继承检查': _score(inherited),
            '两套检查有差异的算例数': sum(r['直接规则'] != r['继承检查'] for r in results),
            '反例_只看有无步长': _score(shortcut),
        },
        '字段分组': {axis: group(axis) for axis in AXES},
        '建类建议': [
            {'区别': ANGLE, '建议': '只筛选', '理由': '相同攻角同时出现在稳态、非稳态与未知记录中。换攻角后检查不变。'},
            {'区别': ADAPT, '建议': '先直接写条件规则', '理由': '父类适用且步长自适应时只多检查一项。临时拆出子类并未改变结果，暂无单独维护的需要。'},
            {'区别': BASE, '建议': '可提议建类', '理由': '判断范围可复核。比较振荡周期和估计频率都要核实物理时间，固定步长与自适应步长可以复用这两项经验。'},
            {'区别': DUAL, '建议': '允许单独提案，暂保留直接规则', '理由': '本例虽只出现一次，误用伪时间会使频率计算失去依据。若单独标识此情形有助于复用这条教训，可提案。一次提醒也能直接按条件给出。'},
        ],
        '反例': '有步长就纳入、没有就排除，会把稳态伪时间算例纳入，也会漏掉步长配置缺失但已知推进物理时间的记录，还会把未知或冲突强制二分。',
        '结论': '先确认能否稳定判断成员和是否有共同用途。一个字段条件能准确触发一条规则时，可以直接保留规则。跨环节反复使用同一边界，或需要独立管理关键风险时，可提出建类建议。出现次数和规则数都不作为硬门槛。',
        '算例': results,
    }
