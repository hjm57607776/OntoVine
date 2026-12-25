"""虚构的授权快照。留出问法只由测评端读取，检索端不接收目标或参考答案。"""
from copy import deepcopy
import unittest
from unittest.mock import patch

from team_memory.memory_recall import retrieve, split_question


def statement(claim, source="备忘", place="正文", quote=None):
    return dict(claim=claim, refs=[{"材料编号": source, "版本": 2, "位置": place,
                                   "摘句": quote or claim}])


def row(key, question, claim, **changes):
    return dict(id=key, question=question, version=3,
                concepts=changes.get("concepts", []), limits=changes.get("limits", []),
                explanations=changes.get("explanations", []), **statement(claim, key))


TOPIC = "归档资料如何寄送？"
PUBLIC = row("P-11", TOPIC, "公开档案可用普通快递。",
             concepts=["纸本外寄"],
             limits=[statement("只收本地订单。", "寄送手册", "第 3 页 脚注", "境外件暂停揽收。")],
             explanations=[statement("保留投递凭据便于追查。", "档案指引", "第 8 页")])
SECRET = row("P-12", TOPIC, "涉密档案禁止邮寄。")
HOURS = row("P-13", "档案馆开放时间", "阅览室周一闭馆。")
OTHER = row("P-14", "周末能寄送快递吗？", "周末自助寄件只支持普通邮件。")
ALL = [SECRET, HOURS, OTHER, PUBLIC]


def ids(result):
    return [x["id"] for x in result["hits"]]


class RecallTests(unittest.TestCase):
    def test_nested_hit_keeps_own_refs_and_all_constraints(self):
        for phrase, label in [("暂停揽收", "限制原话"), ("投递凭据", "解释"),
                              ("第3页脚注", "限制位置"), ("寄送手册", "限制材料编号")]:
            with self.subTest(phrase=phrase):
                reply = retrieve(phrase, ALL, mode="lexical")
                self.assertEqual(ids(reply), ["P-11", "P-12"])
                main, peer = reply["hits"]
                self.assertIn(label, main["match"])
                self.assertTrue(main["direct"])
                self.assertEqual({k: main[k] for k in PUBLIC}, PUBLIC)
                self.assertFalse(peer["direct"])
                self.assertFalse(peer["limits"])
                self.assertEqual(peer["match"], "同题对照")

    def test_duplicate_surface_never_merges_independent_refs(self):
        independently_observed = dict(PUBLIC, id="P-21", refs=statement("另一处记载", "丙")["refs"])
        reply = retrieve(PUBLIC["claim"], [PUBLIC, independently_observed], mode="lexical")
        self.assertEqual(ids(reply), ["P-11", "P-21"])
        self.assertEqual(reply["hits"][1]["refs"][0]["材料编号"], "丙")
        reply["hits"][0]["limits"][0]["refs"].clear()
        self.assertTrue(PUBLIC["limits"][0]["refs"])

    def test_alias_does_not_expand_beyond_snapshot(self):
        self.assertIn("概念", retrieve("纸本外寄", ALL, mode="lexical")["hits"][0]["match"])
        self.assertEqual(retrieve("纸本外寄", [SECRET], mode="lexical")["hits"], [])

    def test_exact_or_persistent_id_does_not_expand_conditions(self):
        with patch("team_memory.retrieval.dense_scores") as scorer:
            for query, mode in [("p-11", "hybrid"), ("档案指引", "exact"), ("境外件", "exact")]:
                reply = retrieve(query, ALL, mode=mode)
                self.assertEqual(reply["mode"], "exact")
                self.assertEqual(ids(reply), ["P-11"])
            self.assertFalse(ids(retrieve("P-1", ALL)))
            self.assertFalse(ids(retrieve("投递 追查", ALL, mode="exact")))
            scorer.assert_not_called()

    def test_two_targets_get_a_slot_before_alternate_branch(self):
        q = "公开档案怎么寄？阅览室周一开门吗？"
        answer = retrieve(q, ALL, limit=2, mode="lexical")
        self.assertEqual(ids(answer), ["P-11", "P-13"])
        self.assertEqual(answer["unmatched"], [])
        self.assertTrue(answer["truncated"])
        self.assertIn("未展示", answer["notice"])
        self.assertEqual(retrieve(q, ALL, limit=1, mode="lexical")["unmatched"],
                         ["阅览室周一开门吗"])

    def test_single_parent_matches_multiple_parts_once(self):
        answer = retrieve("投递凭据怎么保留，哪些境外件暂停揽收？", ALL, mode="lexical")
        self.assertEqual(len(answer["parts"]), 2)
        self.assertEqual(answer["hits"][0]["matched_parts"], answer["parts"])
        self.assertEqual(ids(answer).count("P-11"), 1)
        self.assertEqual(split_question("对于公开档案，怎样寄送？"), ["对于公开档案，怎样寄送"])

    def test_only_one_subquestion_has_an_answer(self):
        reply = retrieve("阅览室周一开门吗？外卖柜开锁码怎么重置？", ALL, mode="lexical")
        self.assertEqual(ids(reply), ["P-13"])
        self.assertEqual(reply["unmatched"], ["外卖柜开锁码怎么重置"])
        self.assertTrue(reply["notice"])

    def test_near_topic_with_unsupported_quantity_or_version(self):
        docs = [row("K1", "打包导出", "应用 3.2 版支持打包导出。")]
        for q in ("v3.1 允许打包导出吗？", "打包导出的收费标准是多少？"):
            self.assertEqual(ids(retrieve(q, docs, mode="lexical")), [])
        self.assertEqual(ids(retrieve("v3.2 允许打包导出吗？", docs, mode="lexical")), ["K1"])

    def test_event_needs_more_than_the_subject_title_and_concept(self):
        q = "快递柜会不会引发漏电？"
        doc = row("A", q, "快递柜上周换了新锁。", concepts=["漏电"])
        with patch("team_memory.retrieval.dense_scores", side_effect=lambda q, cards, c: dict.fromkeys(cards, .95)):
            self.assertFalse(ids(retrieve(q, [doc])))
            doc["limits"].append(statement("这次测试未检查漏电风险。"))
            self.assertEqual(ids(retrieve(q, [doc])), ["A"])

    def test_compare_two_versions_requires_both_in_authorized_snapshot(self):
        first = row("A", "工单分配", "系统 1.0 版支持手工分配工单。")
        second = row("B", "工单分配", "系统 2.0 版支持自动分配工单。")
        q = "v1.0 和 v2.0 工单分配有何不同？"
        self.assertEqual(set(ids(retrieve(q, [first, second], mode="lexical"))), {"A", "B"})
        self.assertFalse(ids(retrieve(q, [first], mode="lexical")))

    def test_no_match_or_empty_snapshot(self):
        with patch("team_memory.retrieval.dense_scores") as scorer:
            self.assertFalse(ids(retrieve("   ", ALL)))
            self.assertFalse(ids(retrieve("阅览室", [])))
            self.assertFalse(ids(retrieve("下周谁来修剪花坛？", ALL, mode="lexical")))
            scorer.assert_not_called()

    def test_limits_and_invalid_input(self):
        reply = retrieve(TOPIC, ALL, limit=0, mode="lexical")
        self.assertFalse(reply["hits"])
        self.assertTrue(reply["truncated"])
        for opts in (dict(limit=True), dict(limit=-1), dict(limit=1.5), dict(mode="other")):
            with self.assertRaises(ValueError):
                retrieve(TOPIC, ALL, **opts)
        with self.assertRaises(ValueError):
            retrieve(TOPIC, [SECRET, dict(SECRET, version=2)])

    def test_semantic_child_only_and_projection(self):
        doc = dict(PUBLIC, suggestion="未审推断", extra="非检索字段")
        original = deepcopy(doc)

        def score(q, cards, category):
            self.assertNotIn("未审推断", str(cards))
            self.assertNotIn("非检索字段", str(cards))
            self.assertNotIn(SECRET["claim"], str(cards))
            self.assertNotIn("寄送手册", str(cards))
            return {k: .83 if "保留投递凭据" in item["rule"] else .15
                    for k, item in cards.items()}

        with patch("team_memory.retrieval.dense_scores", side_effect=score):
            answer = retrieve("以后从哪儿查物流？", [doc, HOURS], mode="vector")
            self.assertEqual(ids(answer), ["P-11"])
            self.assertEqual(answer["hits"][0]["match"], "语义·解释")
            self.assertEqual(original, doc)
            self.assertFalse(ids(retrieve("以后从哪儿查物流？", [HOURS], mode="vector")))

    def test_weak_nearest_neighbor_is_not_an_answer(self):
        with patch("team_memory.retrieval.dense_scores", side_effect=lambda q, cards, c: dict.fromkeys(cards, .36)):
            self.assertFalse(ids(retrieve("星系演化", ALL)))

    def test_second_look_needs_gap_and_independent_sentence_similarity(self):
        q = "怎样送出去"
        scores = {"P-11": (.51, "问题与主句", .48), "P-13": (.48, "问题", .47)}
        with patch("team_memory.memory_recall._vectors", return_value={q: scores}), \
                patch("team_memory.memory_recall._similarity", return_value=.61) as check:
            rows = [PUBLIC, HOURS]
            self.assertFalse(ids(retrieve(q, rows)))
            check.assert_not_called()
            scores["P-13"] = (.40, "问题", .35)
            reply = retrieve(q, rows)
            self.assertEqual(ids(reply), ["P-11"])
            self.assertIn("补查", reply["hits"][0]["match"])
            check.assert_called_once_with(q, PUBLIC)
            check.return_value = .42
            self.assertFalse(ids(retrieve(q, rows)))
            check.side_effect = OSError("不可用")
            self.assertFalse(ids(retrieve(q, rows)))

    def test_second_look_does_not_override_an_unsupported_event(self):
        q = "如何确认纸本会不会自燃"
        scores = {"P-11": (.52, "问题", .49), "P-13": (.31, "问题", .23)}
        with patch("team_memory.memory_recall._vectors", return_value={q: scores}), \
                patch("team_memory.memory_recall._similarity", return_value=.75) as check:
            self.assertFalse(ids(retrieve(q, [PUBLIC, HOURS])))
            check.assert_not_called()

    def test_compound_query_ignores_shared_generic_terms(self):
        docs = [row("S1", "大礼堂预约冲突怎么办？", "行政部协调。"),
                row("S2", "大礼堂灯光检修", "灯泡损坏后找电工。"), HOURS]
        scores = {"大礼堂灯光坏了怎么办": {"S1": (.58, "问题", .31), "S2": (.73, "问题", .60)},
                  "阅览室周一开门吗": {"P-13": (.80, "主句", .71)}}
        with patch("team_memory.memory_recall._vectors", return_value=scores):
            result = retrieve("大礼堂灯光坏了怎么办？阅览室周一开门吗？", docs)
        self.assertEqual(ids(result), ["S2", "P-13"])
        self.assertEqual(result["unmatched"], [])

    def test_offline_fallback_discloses_no_exception_details(self):
        with patch("team_memory.retrieval.dense_scores", side_effect=OSError("机密路径")):
            mixed = retrieve("投递凭据", ALL)
            self.assertEqual(mixed["mode"], "lexical")
            self.assertIn("向量检索未就绪", mixed["notice"])
            self.assertEqual(ids(mixed), ["P-11", "P-12"])
            vector = retrieve("投递凭据", ALL, mode="vector")
            self.assertEqual(vector["mode"], "unavailable")
            self.assertFalse(vector["hits"])
            self.assertNotIn("机密路径", str([mixed, vector]))

    def test_many_irrelevant_rows_do_not_fill_result_list(self):
        noise = [row(f"X{i}", f"第{i}组客服", f"第{i}组客服暂停接听。") for i in range(100)]
        self.assertEqual(ids(retrieve("暂停揽收", noise + ALL, mode="lexical")), ["P-11", "P-12"])

    def test_local_bge_paraphrase_without_keyword(self):
        target = row("K5", "给定理想抛物线剖面，中心峰值怎样换算为截面均速？",
                     "二维平行板的理想抛物线入口，截面均速为中心峰值的 2/3。")
        q = "流道中央速度怎么折成平均流速？"
        self.assertFalse(ids(retrieve(q, ALL + [target], mode="lexical")))
        result = retrieve(q, ALL + [target])
        if result["mode"] == "lexical":
            self.skipTest("本机未配置离线 BGE，另测降级")
        self.assertEqual(ids(result), ["K5"])
        self.assertIn("语义", result["hits"][0]["match"])


# 独立留出题。跨主题混放，刻意保留共享名词和问法，没有特定词到答案的映射。
HELD_OUT = [
    row("A", "如何归还图书？", "闭馆后可将借阅的书籍投入门口的还书箱。"),
    row("B", "怎样办理借阅延期？", "无其他读者预约的馆藏到期前允许在线续借一次。"),
    row("C", "停车场月卡如何续期？", "车主可以通过自助终端办理月卡延期。"),
    row("D", "自行车棚的门禁授权怎么申请？", "持员工证到后勤窗口登记自行车编号。"),
    row("E", "雨天如何使用快递柜？", "暴雨时请到室内服务台凭短信领取包裹。"),
    row("F", "怎样重置自助柜的取件密码？", "使用收件手机号重新获取验证码。"),
    row("G", "访客哪里办理通行手续？", "外来人员需到前台出示身份证件并登记。"),
    row("H", "工作餐如何取消预订？", "用餐当日上午九点前在订餐页面撤单。"),
    row("I", "会议室预约冲突怎么办？", "两个团队预订同一时间的会场时由行政协调。"),
    row("J", "会议室设备怎样报修？", "投影机无信号需向设备组提交维修工单。"),
]
PROBES = [
    ("图书馆关门了，还能把书还回去吗？", "A"),
    ("书没看完，借的日子能再往后延一次吗？", "B"),
    ("车位的包月资格快过期了，去哪里接着交？", "C"),
    ("骑单车上班，去哪儿办进棚的权限？", "D"),
    ("下大雨了，到哪儿领快件？", "E"),
    ("取包裹的那串数字找不到了怎么补？", "F"),
    ("客户来公司进门要带什么？", "G"),
    ("今天中午不吃食堂，几点以前能退餐？", "H"),
    ("两个组都想用同一间会议室，找谁解决？", "I"),
    ("开会时投影仪黑屏该找谁处理？", "J"),
    ("快递柜的采购单价是多少？", ""),
    ("图书馆馆长是谁？", ""),
    ("上月团建去了哪里？", ""),
    ("员工体检预约哪天开始？", ""),
    ("月卡怎么续期？工作餐能否撤单？", "CH"),
    ("闭馆后去哪还书？另外会议室投影设备坏了怎么办？", "AJ"),
    ("访客需要登记吗？快递柜取件密码忘了怎么处理？", "GF"),
]


def probe(mode="hybrid"):
    """按原有企业题口径分开看首位、前三、无答案与复合题，不修改库。"""
    for query, expected in PROBES:
        result = retrieve(query, HELD_OUT, mode=mode)
        yield query, expected, ids(result), result["mode"]


# 第二轮调整结束后另拟的场馆题。首轮新题结果应单列，勿与已调试的办公题相加。
VENUE = [
    row("A", "参观门票能改日期吗？", "开馆前可在原订单中变更一次到访日期。"),
    row("B", "临时闭馆如何退票？", "馆方取消开放后，票款将在三个工作日内原路返还。"),
    row("C", "婴儿车如何借用？", "带小孩的观众可以到东门问讯台免费领用童车。"),
    row("D", "轮椅通行路线", "行动不便的观众可以沿北门坡道到达无障碍电梯。"),
    row("E", "展厅里能不能拍照？", "常设展允许个人摄影，禁止使用闪光灯和三脚架。"),
    row("F", "寄存行李的规定", "大件箱包须放在入口处的人工保管室。"),
    row("G", "团队讲解如何预订？", "团体需要提前五天通过官网预约人工讲解员。"),
    row("H", "语音导览机怎么归还？", "离馆前需将租用的解说设备交还出口服务台。"),
    row("I", "特展入场条件", "特别展厅另售门票，普通参观券不含特展。"),
    row("J", "展品复制授权", "出版物使用展品图像前应向版权办公室申请书面许可。"),
]
VENUE_PROBES = [
    ("买的是周六的票，想换成周日去行不行？", "A"),
    ("展馆说今天不开了，钱什么时候能退回来？", "B"),
    ("抱着娃逛不动了，哪儿能借个推车？", "C"),
    ("坐着轮椅从哪个门走不用爬楼梯？", "D"),
    ("在里面拿相机拍几张能开闪光吗？", "E"),
    ("拖了个大旅行箱过来，放哪儿合适？", "F"),
    ("我们一队人想找个工作人员带着看，该提前多久联系？", "G"),
    ("听介绍用的那个小机器走的时候交给谁？", "H"),
    ("买普通票还能进去看特别展览吗？", "I"),
    ("想把藏品照片印进书里，需要谁点头？", "J"),
    ("场馆的建造成本是多少？", ""),
    ("附近哪条地铁线路周末检修？", ""),
    ("参观门票的设计者是谁？", ""),
    ("这个馆的藏品会不会发霉？", ""),
    ("大件行李在哪寄存？展厅允许摄影吗？", "FE"),
    ("婴儿车去哪里借？另外轮椅从哪里进馆？", "CD"),
    ("团队怎么预约讲解员？普通门票含特展吗？", "GI"),
]


def venue_probe(mode="hybrid"):
    for query, expected in VENUE_PROBES:
        result = retrieve(query, VENUE, mode=mode)
        yield query, expected, ids(result), result["mode"]


if __name__ == "__main__":
    unittest.main()
