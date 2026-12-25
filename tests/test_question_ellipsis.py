import unittest
from team_memory.memory_recall import split_question


class SharedQuestionContext(unittest.TestCase):
    def test_shared_context(self):
        for q in ['某项目的参数判据，适用什么条件，具体按什么顺序处理？',
                  '某材料有例外。可以直接通过吗？下一步怎么办？',
                  '某组试验分别采用了多少个分段，整体误差和跳跃附近各观察到什么？']:
            self.assertEqual(split_question(q),[q[:-1].replace('。','，').replace('？','，')])

    def test_topics_unknowns_and_scopes_still_split(self):
        for q in ['公开档案怎么寄？阅览室周一开门吗？',
                  '投递凭据怎么保留，哪些境外件暂停揽收？',
                  '设备是否会引发漏电？下一步怎么办？',
                  '材料可以导出吗？另外下一步怎么办？',
                  '系统1.0版和2.0版有何不同？下一步怎么办？',
                  '资料准备好了吗？如果没有签字，可以通过吗？',
                  '材料有两种情形。可以直接通过吗？',
                  '能否直接通过？\n下一步怎么办？',
                  '怎样处理？下一步怎么办？',
                  '文献怎么查？改用新版本可以直接通过吗？']:
            with self.subTest(q=q):
                self.assertEqual(len(split_question(q)),2)

    def test_join_only_to_immediate_subject(self):
        self.assertEqual(split_question('热损耗是多少？此处工况有例外。可以直接通过吗？'),
                         ['热损耗是多少','此处工况有例外，可以直接通过吗'])
