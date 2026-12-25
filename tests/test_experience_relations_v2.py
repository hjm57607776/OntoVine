"""既有 12 题和冻结的 6 题。仅离线回放，不发请求。"""
import json
import sys
import unittest
from pathlib import Path
from copy import deepcopy
from formation.experience_relations import review_for_reuse
from tests.test_experience_relations import CASES

HERE = Path(__file__).resolve().parent / 'formation32'
OUTPUT = HERE / 'experience_relations_v2.json'
def read(path):
    return json.loads(path.read_text('utf-8-sig'))

def inputs():
    # 冻结原始模型回答和当时的逐题认定，独立于外部实验目录。
    yield from read(HERE.parent / 'fixtures' / 'relations_replay.json')


def check(row):
    return review_for_reuse(row['旧记录'], row['新记录'], row['认定'], proposal=row['模型建议'])

def replay():
    rows=[dict(row,结果=check(row)) for row in inputs()]
    return {'范围':'已有人工认定与模型建议的离线对照。只给复用建议，不改库，不取代模型独立计分。',
            '实测':rows, '统计':dict(总数=len(rows),结构化关系符合=sum(x['结果']['关系']==x['预期'] for x in rows),
                             模型与核对不一致=sum(x['结果']['模型与核对一致'] is False for x in rows))}

class TestReuse(unittest.TestCase):
    def test_replay(self):
        rows=read(OUTPUT)['实测']
        self.assertEqual(len(rows),18)
        for row in rows:
            before=deepcopy(row)
            result=check(row)
            self.assertEqual(before,row)
            self.assertEqual(result,row['结果'])
            self.assertEqual(result['关系'],row['预期'])
            self.assertEqual(result['旧错已证实'],row['预期']=='明确纠错')
            self.assertEqual(result['关系可判'],row['预期'] is not None)
            self.assertTrue(result['仅建议'])
            if result['模型与核对一致'] is False:
                self.assertTrue(result['待核'])
                self.assertIn('暂停合并',result['复用建议'])

    def test_same_statement_different_source_context(self):
        group=[check(x) for x in read(OUTPUT)['实测'] if x['旧记录']['版本']=='记录甲@1']
        self.assertEqual({(r['关系'],r['旧错已证实'],r['待核']) for r in group},
                         {('结论冲突',False,True),(None,False,True),('明确纠错',True,False)})

    def test_same_source_different_explanation(self):
        group=[check(x) for x in read(OUTPUT)['实测'] if x['认定'].get('依据关系')=='已核实同源']
        self.assertEqual({(r['关系'],r['独立依据增量']) for r in group},{('补充知识',0),('重复转述',0)})

if __name__=='__main__':
    if sys.argv[1:]==['--report']:
        report=replay()
        if OUTPUT.exists():
            assert read(OUTPUT)==report
        else:
            with OUTPUT.open('x',encoding='utf8',newline='\n') as fp:
                fp.write(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
        print(report['统计'])
    else:
        unittest.main()
