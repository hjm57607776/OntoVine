"""Provider for native Hindsight Reflect. Never pass an unrestricted store to the model."""
import uuid
from team_memory.memory_recall import retrieve


class TeamRecall:
    def __init__(self, authorized):
        # The caller supplies a fresh read subject to role, team, version, and revision status.
        self.authorized=authorized
        self.sources={}

    @staticmethod
    def fact(r):
        parts=[r,*r["limits"],*r["explanations"]]
        text=r["claim"]+"".join(" 适用条件或限制："+x["claim"] for x in r["limits"])
        text+="".join(" 解释："+x["claim"] for x in r["explanations"])
        quotes=list(dict.fromkeys(ref["摘句"] for part in parts for ref in part["refs"]))
        return dict(id=str(uuid.uuid5(uuid.NAMESPACE_URL,r["id"]+'/'+str(r["version"]))),
                    text=text,context="原文摘句　"+"　".join(quotes),fact_type="world")

    def search(self,query):
        if not isinstance(query,str) or not query.strip() or len(query)>4096:raise ValueError("无效查询")
        authorized=self.authorized()
        found=retrieve(query,authorized,mode="hybrid",limit=8)
        visible={x["id"]:x for x in authorized}
        data=[]
        for hit in found["hits"]:
            r=visible[hit["id"]]
            if hit["version"]!=r["version"]:raise ValueError("版本变化")
            f=self.fact(r)
            self.sources[f["id"]]=r
            data.append(f)
        return data

    def resolve(self,ids):
        current={r["id"]:r for r in self.authorized()}
        rows=[]
        for key in ids:
            r=self.sources[key]
            if current.get(r["id"])!=r:raise PermissionError("可见范围或资料已变更，请重新查询")
            rows.append(r)
        return rows
