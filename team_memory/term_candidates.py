"""Candidate generation only. A match must never register an alias or rewrite an assertion."""
from collections import defaultdict
import re
import unicodedata

# Small local, editable *hints*. Terms here deliberately do not enter ontology.SYNONYMS.
REFERENCE=(
    ('制造','BOM','bill of materials','物料清单','材料清单'),
    ('文本编码','BOM','byte order mark','字节顺序标记','字节序标记'),
    ('仿真','CFD','computational fluid dynamics','计算流体力学'),
    ('仿真','FVM','finite volume method','有限体积法','有限容积法'),
    ('仿真','FEM','finite element method','有限元法','有限单元法'),
    ('仿真','LES','large eddy simulation','大涡模拟'),
    ('仿真','DNS','direct numerical simulation','直接数值模拟'),
    ('网络','DNS','domain name system','域名系统'),
    ('仿真','RANS','Reynolds averaged Navier Stokes','雷诺平均纳维斯托克斯方程'),
    ('理论','PDE','partial differential equation','偏微分方程'),
    ('理论','ODE','ordinary differential equation','常微分方程'),
    ('理论','POD','proper orthogonal decomposition','本征正交分解'),
    ('技术手册','API','application programming interface','应用程序编程接口'),
    ('技术手册','SOP','standard operating procedure','标准操作规程','标准作业程序'),
    ('技术手册','OTP','one time password','一次性密码','一次性口令'),
    ('技术手册','2FA','two factor authentication','双因素认证','双因子认证'),
)

def token(text):
    return re.sub(r'[\s·_.‐‑–—-]+','',unicodedata.normalize('NFKC',text).casefold())

def index():
    out=defaultdict(list)
    for domain,*words in REFERENCE:
        names=frozenset(map(token,words))
        for word in names:out[word].append((domain,names))
    return dict(out)
INDEX=index()

def initials(name):
    text=unicodedata.normalize('NFKC',name).strip()
    if not re.fullmatch(r'[a-zA-Z][a-zA-Z _\-–‐‑—]+',text):return set()
    words=re.findall('[A-Za-z]+',text.casefold())
    return {word for word in (''.join(w[0] for w in words),
            ''.join(w[0] for w in words if w not in {'of','for','in','to','and','the'})) if 2<=len(word)<=10}

def explicit(a,b,text):
    """Accept only adjacent name pairs, not co-occurrence in a paragraph."""
    def term(name):
        return (r'(?<![A-Za-z0-9_])' if name[0].isascii() else '')+re.escape(name)+(
            r'(?![A-Za-z0-9_])' if name[-1].isascii() else '')
    a,b,text=(unicodedata.normalize('NFKC',s).strip() for s in (a,b,text))
    if not a or not b or a.casefold() not in text.casefold() or b.casefold() not in text.casefold():return False
    expansion=r'(?:\s*\([A-Za-z][A-Za-z0-9 /_‐‑–—-]{1,90}\))?'
    for left,right in ((term(a),term(b)),(term(b),term(a))):
        if re.search(left+r'\s*(?:\(\s*(?:简称|缩写为|以下简称|即)?\s*'+right+r'\s*\)|'+
                     expansion+r'\s*,?\s*(?:简称为?|缩写为?|全称为?|以下简称|即为)\s*'+right+
                     r'|(?:是|为)\s*'+right+expansion+r'\s*的?(?:缩写|简称))',text,re.I):
            return True
    return False

def reason(label,names,evidence):
    q=token(label)
    alternatives=INDEX.get(q,[])
    best=None
    for name in names:
        if not name:continue
        other=token(name)
        info=None
        if other!=q:
            for domain,words in alternatives:
                if other in words:
                    info=(.94,'双语词表提示','本地参考词表 · '+domain)
                    break
            if info is None and (q in initials(name) or other in initials(label)):
                info=(.86,'英文首字母','现有名称 · '+name)
            for row in evidence:
                if explicit(label,name,row['text']):
                    info=(.97,'原文并列释名',row['source'])
                    break
        if info and (not best or best[0]<info[0]):best=info
    return best

def multiple_senses(label):
    return len(INDEX.get(token(label),[]))>1
