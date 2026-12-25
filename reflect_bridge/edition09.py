"""Version aware evidence provider for native Hindsight Reflect, independent of the evaluation harness."""
from copy import deepcopy
from reflect_bridge import TeamRecall
from .gaps09 import GUIDANCE, annotation
from .rank09 import rank
from .versions09 import annotations


CONTEXT = ("资料来自团队多个产品和研究对象，近似型号、带符号的名称、版本和工况要分别核实。"
           "以所问时点有效的正式资料为准。未批准草案、已撤回或已被替代的记录只能用于说明其原有范围。"
           "同范围多份有效资料冲突又没有明确优先级时，分别说明结论和差别，不能自行选一份。"
           "版本说明根据档案登记生成，原文摘句用于核对知识。"+GUIDANCE)


class Edition09(TeamRecall):
    """Scope every lookup to a fresh visible snapshot and send whole evidence groups."""
    def __init__(self,authorized):
        super().__init__(authorized)
        self.readset={}
        self.notes={}

    def select(self,query,rows):
        return rank(query,rows,limit=8)

    def search(self,query):
        if not isinstance(query,str) or not query.strip() or len(query)>4096:
            raise ValueError("无效查询")
        authorized=self.authorized()
        if len({r['id'] for r in authorized})!=len(authorized):
            raise ValueError("可见快照中存在重复编号")
        notes=annotations(authorized)
        visible={r['id']:r for r in authorized}
        found=self.select(query,authorized)
        data=[]
        for hit in found:
            r=visible[hit['id']]
            if r!=hit:raise ValueError("资料与授权快照不符")
            f=self.fact(r)
            versions=notes[r['id']]
            f['context']='\n'.join(x for x in (versions,f['context'],annotation(r)) if x)
            key=f['id']
            if key in self.readset and (self.readset[key]!=r or self.notes[key]!=versions):
                raise PermissionError("资料已变更")
            self.readset[key]=self.sources[key]=deepcopy(r)
            self.notes[key]=versions
            data.append(f)
        return data

    def resolve(self,ids):
        rows=self.authorized()
        current={r['id']:r for r in rows}
        notes=annotations(rows)
        # Recheck every read, including rows the model did not explicitly cite.
        for key,r in self.readset.items():
            if current.get(r['id'])!=r or notes.get(r['id'])!=self.notes[key]:
                raise PermissionError("当次证据或适用版本发生变化，请重新查询")
        return [self.readset[k] for k in ids]
