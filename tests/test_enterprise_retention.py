"""针对复审删减的隔离故障注入，统计程序行为，不统计自然语言模型能力。"""
import unittest
from formation.analyzer import analyze,from_document
from formation.atom_structure import build_atom_candidates
from formation.lead_workflow import run_compact_workflow
from tests.test_analyzer_offline import batch,candidate


def run(text,after,first=None):
    src=from_document("资料",1,{"正文":text})
    def model(_,p):
        rows=after if "初稿" in p else [first or text]
        return batch(*(candidate(c,("D1",text)) for c in rows))
    return build_atom_candidates(analyze("方法及限制是什么？",src,model=model))


class RetentionGate(unittest.TestCase):
    def test_source_heading_not_a_parameter_in_compact_workflow(self):
        body="研究组比较的是周期信号的傅里叶截断近似。"
        for heading in ("研究笔记 T08 初稿。","文献编号：R-103。","材料编号 37。","Report ABC_008 draft. "):
            with self.subTest(heading=heading):
                text=heading+body
                src=from_document("资料",1,{"正文":text})
                def model(_,p):
                    part=body if '初稿' in p else text
                    return batch(candidate(part,("D1",part)))
                result=run_compact_workflow("研究对象是什么？",{"资料":src},analyzer_model=model)
                packet=result["分析批次"][0]
                self.assertFalse(packet["需补证"] or packet["挂起"],packet)
                self.assertFalse(result["简报"]["分析缺口"])
                ref=packet["候选"][0]["原话依据"][0]
                self.assertEqual((ref["起"],ref["摘句"]),(len(heading),body))

    def test_identifier_mask_is_limited_to_source_heading(self):
        for source,short,marker in [
            ("文档 V2.2。支持导出记录。","支持导出记录。","2.2"),
            ("资料 T08 初稿。要求Re2300条件下测试。","要求测试。","2300"),
            ("研究笔记 T08 初稿。入口压力为8 kPa。","入口压力恒定。","8kPa"),
            ("仅限材料 T08。此法用于工况对照。","此法用于工况对照。","08"),
            ("工况 T08。此法用于工况对照。","此法用于工况对照。","08"),
            ("记录仅限本地使用，程序版本为V3。","记录仅限本地使用。","3")]:
            with self.subTest(source=source):
                packed=run(source,[short])
                self.assertTrue(packed["需补证"],packed)
                self.assertIn(marker,[t["原值"] for t in packed["需补证"][0]["核对项"]])
                self.assertFalse(packed["候选"])

    def test_compact_scope(self):
        text="离线导出仅限本地记录。"
        src=from_document("资料",1,{"正文":text})
        def model(_,p):
            return batch(candidate("允许离线导出。" if "初稿" in p else text,("D1",text)))
        result=run_compact_workflow("允许离线导出吗？",{"资料":src},analyzer_model=model)
        packet=result["分析批次"][0]
        self.assertEqual([],packet["候选"])
        self.assertEqual([1],packet["需补证"][0]["暂缓序号"])
        self.assertEqual(1,result["简报"]["分析缺口"]["资料"]["挂起"])
        self.assertIsNone(result["复合草稿"])
        self.assertFalse(result["允许直接写入"])

    def test_conditions_values_steps_items(self):
        for text,new,marker in [
            ('圆管换算仅对充分发展层流适用。','圆管换算适用。','层流'),
            ('必须在边界稳定后才可积分。','可以积分。','边界稳定'),
            ('入口每小时复测三次。','入口需要复测。','三次'),
            ('出口压力上界为12 kPa。','出口压力上界为12。','12kPa'),
            ('记录流量、压差和入口温度。','记录流量和入口温度。','压差'),
            ('先校准探头，再稳定流量，最后启动记录。','先校准探头，最后启动记录。','稳定流量'),
            ('仅限西北地区使用专用算法。','使用专用算法。','西北'),
            ('Include options: pressure, temperature, and flow.','Include pressure and flow.','temperature')]:
            with self.subTest(text=text):
                packed=run(text,[new])
                self.assertTrue(packed['需补证'],packed)
                self.assertIn(marker,[t['原值'] for t in packed['需补证'][0]['核对项']])
                self.assertFalse(packed['候选'])

    def test_no_resurrection(self):
        text="脱落频率需每周复查。"
        self.assertFalse(run(text,[text],"脱落频率需每周复查99次。")['需补证'])
        changed=run('原为3次，现更正为2次。',['现执行2次。'],'原为3次。')
        self.assertEqual('现执行2次。',changed['候选'][0]['完整陈述'])
        self.assertFalse(changed['挂起'])

    def test_steps_reversed(self):
        x=run('先校准探头，再采集数据。',['先采集数据，再校准探头。'])
        self.assertEqual('步骤顺序',x['需补证'][0]['核对项'][0]['类型'])

    def test_good_split_synonyms(self):
        x=run('离线导出仅限本机记录，每日复查两次。',['离线导出仅限本地记录。','每天复查两次。'])
        self.assertEqual(2,len(x['候选']))
        self.assertFalse(x['需补证'])

    def test_removed_and_personal(self):
        lost=run('管道每周清洗2次。',[])
        self.assertTrue(lost['需补证'])
        self.assertFalse(lost['候选'] or lost['挂起'])
        private=run('我喜欢每月提醒两次。',[])
        self.assertFalse(private['需补证'] or private['候选'])

    def test_long_document_only_bad_item_held(self):
        src=from_document("资料",1,{str(i):s for i,s in enumerate(
            ['流量计读数须每月核实。','参考温度维持不变。','出口采用恒压边界。','长度采用国际单位。','取样位置参照附件。'])})
        def model(_,p):
            rows=[]
            for m in p['本轮消息']:
                text=m['原话']
                claim=text.replace('每月','') if '初稿' in p else text
                rows.append(candidate(claim,(m['消息号'],text)))
            return batch(*rows)
        raw=analyze('怎样核实仪器？',src,model=model,document_policy=dict(chars=90,rows=3))
        self.assertIn('分段',raw)
        x=build_atom_candidates(raw)
        self.assertEqual(1,len(x['挂起']))
        self.assertEqual(4,len(x['候选']))
        self.assertEqual('D1',x['需补证'][0]['消息号'])
