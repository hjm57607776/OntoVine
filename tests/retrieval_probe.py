"""固定查询集先指定目标，再在知识卡和获准方法两个现有入口上复核。"""
from pathlib import Path
from tempfile import TemporaryDirectory
from team_memory.library import Library
from team_memory.team import Team,Originals
from tests.test_continuity import approve
# Only inclusion and position of the designated target. Different lists have different cardinalities.
QUESTIONS=[
 ('原词','参考速度怎么选？','K001','speed'),
 ('原词','如何数完整周期？','K002','cycle'),
 ('原词','网格收敛怎样检查？','K003',None),
 ('原词','二维抛物线入口的平均速度','K001','speed'),
 ('原词','升力主周期与频率','K002','cycle'),
 ('原词','如何区分时间步收敛和空间收敛？','K003',None),
 ('改写','分母该取管道中间最快的流速吗？','K001','speed'),
 ('改写','七次波峰之间，究竟往复了几回？','K002','cycle'),
 ('改写','把单元划得更密，解还会不会变？','K003',None),
 ('改写','通道中心那个最大值能直接代入吗？','K001','speed'),
 ('改写','曲线上前后两个波峰相隔多久才算一轮？','K002','cycle'),
 ('改写','把每一步推进的时长减半能否排除离散误差？','K003',None)]
def run(mode='lexical'):
    with TemporaryDirectory() as tmp:
        lib=Library(Path(tmp)/'cards.sqlite3');lib.seed()
        t=Team(Path(tmp)/'team.sqlite3',Originals());approve(t)
        rows=[]
        for group,q,card,method in QUESTIONS:
            cards=[x['code'] for x in lib.search(q=q,mode=mode)['hits']]
            methods=[x['code'] for x in t.find(q,mode=mode)['hits']]
            rows.append(dict(group=group,q=q,card=card,method=method,cards=cards,methods=methods))
        return rows
if __name__=='__main__':
    for row in run():print(row)
