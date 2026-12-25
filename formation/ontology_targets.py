"""05 对每条肯定说法核对主语继承的关系目标。只报告结构线索，不推断存在或归类。

子类链参考 https://www.w3.org/TR/rdf-schema/#ch_subclassof
逐个目标、多个限制须同时满足，参考 https://www.w3.org/TR/shacl/#ClassConstraintComponent
全称限制不保证关系存在，参考 https://www.w3.org/TR/owl2-primer/#Property_Restrictions
"""
from collections import defaultdict

from team_memory.ontology import Vocabulary, norm


def _index(items):
    """编号、名称和显式别名只用来发现需要核对的规则，不作合并依据。"""
    index = defaultdict(set)
    for key, item in items.items():
        for label in (key, item["label"], *item["aliases"]):
            if norm(label):
                index[norm(label)].add(key)
    return index


class TargetReview:
    def __init__(self, sc, expanded):
        self.sc = sc
        self.classes = _index(sc["concepts"])
        self.relations = _index(sc["relations"])
        self.rules = {}
        for key, (fields, origins) in expanded.items():
            self.rules[key] = [(origins[f], f.split("·", 1)[1], target)
                               for f, target in fields.items() if f.startswith("关系·")]
        self.results = []

    def _rules_for(self, subject, concepts, lineage):
        # 草案可以省略中间父类。两条链上能定位的声明都要核对，重复路径不重复计数。
        subjects = self.classes.get(norm(subject), set())
        ancestors = set()
        for key in subjects:
            ancestors.update(Vocabulary.lineage(self.sc, key))
        rules = {}
        for name in sorted(lineage):
            in_draft = name in lineage[subject]
            declared = concepts[name].get("要素", {}).get("关系", {})
            if not in_draft and not declared:
                continue
            keys = self.classes.get(norm(name), set())
            if not in_draft and not keys.intersection(ancestors):
                continue
            uncertain = len(subjects) > 1 or len(keys) > 1
            for predicate, target in declared.items():
                rules["本轮要素", name, predicate, target] = uncertain
            if in_draft:
                for key in sorted(keys):
                    for owner, predicate, target in self.rules[key]:
                        rule = ("已有类", owner, predicate, target)
                        rules[rule] = rules.get(rule, False) or uncertain
        return rules

    def _endpoints(self, row, key):
        """已登记的关系有独立的起点、终点限制，即使类上没有额外声明也须检查。"""
        relation = self.sc["relations"][key]
        issues = []
        for term, side, label in (("主语", "left", "起点"), ("宾语", "right", "终点")):
            found = self.classes.get(norm(row[term]), set())
            if len(found) != 1:
                issues.append(f"{term}「{row[term]}」与已有类别未唯一对齐。")
            elif relation[side] not in Vocabulary.lineage(self.sc, next(iter(found))):
                required = self.sc["concepts"][relation[side]]["label"]
                issues.append(f"{term}「{row[term]}」的已有上位链不含{label}「{required}」。")
        return "".join(issues)

    def check(self, number, row, concepts, lineage):
        # 仅约束实际提出的正向连接。没有连接或明确否定都不能据此补一条事实。
        if row.get("极性") == "否定":
            return ""
        actual = row["宾语"]
        predicate = norm(row["关系"])
        relations = self.relations.get(predicate, set())
        issues = []
        if len(relations) > 1:
            issues.append(f"关系「{row['关系']}」与已有关系未唯一对齐，需核实。")
        elif relations:
            reason = self._endpoints(row, next(iter(relations)))
            if reason:
                issues.append(reason)
        objects = self.classes.get(norm(actual), set())
        rules = self._rules_for(row["主语"], concepts, lineage)
        for (source, owner, declared, target), ambiguous in rules.items():
            matches = self.relations.get(norm(declared), set())
            if norm(declared) != predicate and not relations.intersection(matches):
                continue
            uncertain = ambiguous or len(matches) > 1 or len(relations) > 1
            allowed = self.classes.get(norm(target), set())
            # 已有类只查获准的链。本轮要素需先满足草案，涉及已有类别时另查已有链。
            draft_rule = source == "本轮要素"
            owner_name = owner if draft_rule else self.sc["concepts"][owner]["label"]
            if draft_rule:
                uncertain |= target not in lineage
            fits = not draft_rule or target in lineage[actual]
            chain = "本轮"
            if not draft_rule or allowed or objects:
                uncertain |= len(allowed) != 1 or len(objects) != 1
                if fits and not uncertain:
                    chain = "已有"
                    fits = allowed <= Vocabulary.lineage(self.sc, next(iter(objects)))
            reason = ""
            if uncertain or not fits:
                detail = "类别或关系未唯一对齐" if uncertain else f"在{chain}上位链上未找到所需类别"
                reason = (f"{source}「{owner_name}」的「{declared}」要求目标属于「{target}」或其子类，"
                          f"宾语「{actual}」{detail}，需核实。")
                issues.append(reason)
            self.results.append(dict(原序号=number, 依据=list(row["依据"]), 主语=row["主语"],
                                     关系=row["关系"], 宾语=actual, 来源=source, 声明于=owner,
                                     要求目标=target, 状态="待核" if reason else "目标在上位链",
                                     原因=reason, 仅供复核=True))
        return "".join(issues)
