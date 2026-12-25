import unittest

from team_memory.memory_reason_calc import calculate


def lit(text, src='q'):
    return dict(src=src, text=text)


def step(name, op, *args):
    return dict(id=name, op=op, args=list(args))


class LiteralAndConversion(unittest.TestCase):
    def test_boundary_is_strict(self):
        source = [dict(n=1, 摘句="以偏差严格小于 0.35 作为录入条件。")]
        for value, ok in [('0.35', False), ('0.34', True), ('0.36', False)]:
            rec, = calculate("差值是 " + value + "。", source,
                             [step('check', '<', lit(value), lit('0.35', 1))])
            self.assertIs(rec['value'], ok)
            self.assertEqual(rec['refs'], [1])

    def test_keep_unknown_units_and_ranges_out(self):
        for suffix in ('伏安作为', '作废', '至15', '米作为', 'kPa作为'):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                calculate("从12" + suffix, [], [step('a', 'abs', lit('12'))])

    def test_start_in_prose(self):
        rec, = calculate("从−4.8出发", [], [step('a', 'abs', lit('−4.8'))])
        self.assertEqual(rec['value'], "4.8")

    def test_explicit_pressure(self):
        q = '读数为375千帕。'
        cites = [dict(n=1, 摘句='上限为0.375兆帕。')]
        plan = [step('p', 'to_MPa', lit('375千帕')),
                step('eq', '==', 'p', lit('0.375兆帕', 1)),
                step('base', 'to_Pa', lit('0.375兆帕', 1)),
                step('k', 'to_kPa', 'base')]
        p, eq, base, k = calculate(q, cites, plan)
        self.assertEqual((p['value'], p['unit']), ('0.375', 'MPa'))
        self.assertIs(eq['value'], True)
        self.assertEqual((base['value'], k['value'], k['refs']), ('375000', '375', [1]))

    def test_explicit_ratio(self):
        for value in ('16%', '160‰'):
            a, b = calculate("倍率为" + value + "，基准为1。", [], [
                step('r', 'ratio', lit(value)), step('v', 'sub', lit('基准为1'), 'r')])
            self.assertEqual(a['unit'], '')
            self.assertEqual(b['value'].rstrip('0'), '0.84')

    def test_no_assumed_units(self):
        for op, v in [('ratio', '2'), ('ratio', '2m'), ('to_Pa', '9'),
                      ('to_MPa', '9米'), ('to_MPa', '2%'), ('to_m', '8Pa')]:
            with self.subTest(op=op, v=v), self.assertRaises(ValueError):
                calculate(v, [], [step('a', op, lit(v))])
