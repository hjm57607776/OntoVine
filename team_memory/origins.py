"""Compare the described event, never the generic method. A hit asks for review only."""
from datetime import date
from decimal import Decimal
import re,json,unicodedata
from team_memory.library import field,terms
from team_memory.ontology import norm

TITLES={'batch':'批次','day':'原复核日期','group':'复核小组','window':'统计窗口'}
def context(values):
    if values is None:return {}
    if not isinstance(values,dict) or values.keys()-TITLES.keys():raise ValueError('请核对来源线索。')
    out={k:field(v,45) for k,v in values.items() if v!=''}
    if 'day' in out:
        try:out['day']=date.fromisoformat(out['day']).isoformat()
        except ValueError:raise ValueError('原复核日期请填写年、月、日。') from None
    return out

def metadata(body,keys):
    data=dict(body.get('context',{}))
    batch={s.split(' v')[0].removesuffix('-CL') for s in body['refs']} & set(keys)
    if len(batch)==1:
        fixed=batch.pop()
        if 'batch' in data and norm(data['batch']).removesuffix('批')!=norm(fixed):
            raise ValueError('登记批次与已核实原件的批次冲突。')
        data['batch']=fixed
    return data

def words(text):
    t=unicodedata.normalize('NFKC',text).casefold()
    for pattern,term in [
        (r'斯特[劳罗]哈[尔]?数|斯特劳哈尔数|(?<![a-z])st(?![a-z])',' 无量纲频率 '),
        (r'(入口|中心|入口中心)?(最大流速|最大速度|速度最大值|速度峰值|峰值速度|峰值|最高流速|最大值|中心线速度|中心速度)|umax',' 峰速 '),
        (r'(入口|截面|入口截面|断面|通道)?(平均流速|平均速度|平均值|均速|均值|截面平均)|umean',' 均速 '),
        (r'完整周期数|峰间隔数|整周期数',' 周期数 '),
        (r'输出时间间隔|导出间隔|采样间隔',' 输出间隔 '),
        (r'求解步长|时间积分步长',' 积分步长 ')]:
        t=re.sub(pattern,term,t)
    return t

def similarity(x,y):
    a,b=[set(terms(re.sub(r'\d+(?:\.\d+)?',' ',v))) for v in (x,y)]
    return len(a&b)>=3 and 2*len(a&b)>=.60*(len(a)+len(b))

def transition(parts):
    result=[]
    for t in parts:
        values=re.findall(r'无量纲频率\s*(?:从|改为|为|变为|=|≈|取|约为)?\s*(\d+(?:\.\d+)?)',t)
        if len(values)!=1:return None
        result.append(Decimal(values[0]))
    return result if result[0]!=result[1] else None

def clues(body,prior,keys):
    common=sorted(set(body['refs']) & set(prior['refs']))
    x,y=metadata(body,keys),metadata(prior,keys)
    matches=[];conflicts=[]
    for k,title in TITLES.items():
        if k not in x or k not in y:continue
        a,b=norm(x[k]),norm(y[k])
        if k=='batch':a,b=a.removesuffix('批'),b.removesuffix('批')
        if a and a==b:matches.append(title+'一致')
        elif k in ('batch','day','window'):conflicts.append(title+'不同')
    if body.get('topic') and prior.get('topic') and norm(body['topic'])!=norm(prior['topic']):
        if not common and not matches:return None
    anchors=len(matches)
    a,b=[[words(r[k]) for k in ('before','after')] for r in (body,prior)]
    pair,old=transition(a),transition(b)
    if pair and old:
        if pair==old:matches.append('St 改判前后的两个值一致')
        else:conflicts.append('St 改判值不同')
    changes=[('峰速','均速'),('积分步长','输出间隔'),('峰数','周期数')]
    same_change=False
    for start,end in changes:
        if all(start in r[0] and end in r[1] for r in (a,b)):
            matches.append('同样从'+start+'改为'+end)
            same_change=True
        if any(start in r[0] and end in r[1] and end in q[0] and start in q[1] for r,q in [(a,b),(b,a)]):
            conflicts.append('改判方向相反')
    if similarity(words(body['issue']),words(prior['issue'])):matches.append('问题表述接近')
    if similarity(a[0],b[0]):matches.append('原判断相近')
    if similarity(a[1],b[1]):matches.append('修正结果相近')
    if similarity(words(body['reason']),words(prior['reason'])):matches.append('改判理由相近')
    # A topic or method alone is insufficient. Different reports can still describe one episode.
    if not common and not (same_change or (pair and old and pair==old) or
            len(matches)>=3 or (len(matches)>=2 and anchors>0) or
            ('原判断相近' in matches and '修正结果相近' in matches)):return None
    return dict(refs=common,signals=matches,conflicts=conflicts,mergeable=not conflicts)

def waiting(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='origin_queue'").fetchone():
        return db.execute('SELECT * FROM origin_queue ORDER BY rowid').fetchall()
    return []

def restore(payload):
    item=json.loads(payload)
    body=item['body']
    return dict(event=item['event'],method=item['method'],source=body['refs'][0].rsplit(' v',1)[0],
                **{k:v for k,v in body.items() if k!='refs'})
