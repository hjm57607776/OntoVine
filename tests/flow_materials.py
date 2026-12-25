"""生成新的库外工况和原始合成序列。预期值按生成参数单独给定。"""
import json, hashlib, math, csv
from pathlib import Path
from team_memory.evidence import PROJECT
from decimal import Decimal as D

ROOT=PROJECT/'首轮样例'
FOLDER=ROOT/'08 流体仿真扩展'
KEY=ROOT/'07 验收控制'/'流体扩展判分.csv'
MANIFEST=Path(__file__).with_name('flow_manifest.json')
TERMS=ROOT/'07 验收控制'/'流体术语辨析.csv'
# 教学信号的余弦周期与相位预先设定，独立于被测峰值识别程序。
# 编号、说明、速度峰值、直径、黏度、输出间隔、每周期点数、周期数、窗口起点、预期平均速度、Re、f、St
POS=[
 ('C','入口加速与短周期','3','0.10','0.001','0.01',20,5,'2.00',2,200,5,.25),
 ('D','低速与较长输出间隔','0.75','0.10','0.001','0.02',40,3,'3.20',.5,50,1.25,.25),
 ('E','改变直径、黏度与起算时刻','1.5','0.08','0.002','0.005',50,4,'11.30',1,40,4,.32),
 ('F','最短可判定窗口与微弱扰动','1.2','0.12','0.0008','0.025',20,2,'0.50',.8,120,2,.3)]
NEG=[
 ('缺少一个时刻','采样时间不连续'),('重复时刻','采样时间不连续'),('时间次序颠倒','采样时间不连续'),
 ('时间列误标毫秒','时间单位'),('混入异批采样','时序与工况不匹配'),('升力值 NaN','无效值'),('缺失升力列','记录不完整'),
 ('窗口截断','窗口首尾'),('只剩一个周期','不足两个完整周期'),('孤立尖峰干扰','峰间隔波动'),
 ('运动黏度单位误写','工况参数或单位'),('运动黏度为零','大于零'),('均匀入口不适用换算','入口剖面'),
 ('工况和导出间隔冲突','采样时间不连续'),('工况卡上出现两个窗口','统计窗口不唯一'),
 ('剖面说明互相矛盾','入口剖面'),('不同的峰形成平顶','峰间隔波动'),('时间列指数溢出','无效值'),
 ('窗口起止相反','窗口起止'),('周期幅度持续漂移','幅度变化')]
PAIRS=[
 ('雷诺数','Re','同义'),('斯特劳哈尔数','St','同义'),('运动黏度','运动粘度','同义'),
 ('入口峰值速度','入口平均速度','区分'),('时间积分步长','数据导出间隔','区分'),('升力系数','阻力系数','区分'),
 ('通道高度','圆柱直径','区分'),('运动黏度','动力黏度','区分'),('速度','入口中心峰值','待核'),
 ('CL','升力系数','待核'),('涡脱落频率','升力主频','待核'),('网格无关性','网格收敛性','待核')]

def write_csv(path,rows):
    with path.open('w',encoding='utf-8-sig',newline='') as f:csv.writer(f).writerows(rows)

def generate():
    FOLDER.mkdir(exist_ok=True)
    manifest={}
    scoring=[['编号','检验重点','预期','判定依据','平均速度','Re','f','St','整周期数']]
    def store(key,filename,lines):
        target=FOLDER/filename
        payload=('\n'.join(lines)+'\n').encode('utf-8')
        if target.exists() and target.read_bytes()!=payload:raise FileExistsError(str(target))
        target.write_bytes(payload)
        manifest[key]=dict(path=target.relative_to(ROOT).as_posix(),permission='newcomer',version=1,sha256=hashlib.sha256(payload).hexdigest())
    for n in range(len(POS)+len(NEG)):
        neg=n-len(POS)+1
        k,topic,um,d,nu,dt,span,cycles,start,u,re,f,st=POS[n if neg<=0 else 0]
        if neg>0:k=f'X{neg:02}';topic,why=NEG[neg-1]
        lo=D(start);hi=lo+D(dt)*span*cycles
        card=[f'教学算例 {k}　｜　版本 1　｜　合成练习，未运行求解器',
               '沿用 P1 的二维入口定义。工况另定，不采用原基准参考区间。',
               f'二维不可压非定常教学记录，ν＝{nu} m²/s。圆柱 D＝{d} m，通道高 0.41 m。',
               f'入口为 P1 的二维抛物线形式，峰值 {um} m/s，横向速度为零。',
               f'时间积分步长 0.0025 s。升力系数每 {dt} s 导出一次。',
               f'后处理使用 {k}升力时序.csv 的 {lo} 至 {hi} s（含首尾）。约定该段为稳定周期窗口。',
               '只验算本批 Re、频率与 St，按 P1 速度定义。不作收敛或机理判断。']
        seq=['算例,时间_s,升力系数_CL_合成']
        for i in range(-3,span*cycles+4):
            y=math.cos(2*math.pi*i/span)
            if k=='F':y+=0.001*math.sin(7*i)
            if neg==20:y*=1+i*.01
            seq.append(f'{k},{lo+i*D(dt)},{y:.7f}')
        if neg==1:seq.pop(13)
        if neg==2:seq.insert(13,seq[13])
        if neg==3:seq[14],seq[15]=seq[15],seq[14]
        if neg==4:seq[0]=seq[0].replace('_s','_ms')
        if neg==5:seq[15]='B'+seq[15][len(k):]
        if neg==6:seq[12]=seq[12].rsplit(',',1)[0]+',NaN'
        if neg==7:seq[12]=seq[12].rsplit(',',1)[0]
        if neg==8:seq=seq[:-4]
        if neg==9:card[5]=card[5].replace(str(hi),'2.20')
        if neg==10:seq[14]=seq[14].rsplit(',',1)[0]+',3.0'
        if neg==11:card[2]=card[2].replace('m²','cm²')
        if neg==12:card[2]=card[2].replace('0.001','0')
        if neg==13:card[3]=card[3].replace('P1 的二维抛物线形式','均匀入口')
        if neg==14:card[4]=card[4].replace('0.01 s','0.02 s')
        if neg==15:card[5]+=card[5].replace(str(hi),'2.40')
        if neg==16:card[3]+='另注为均匀入口。'
        if neg==17:seq[25]=seq[25].rsplit(',',1)[0]+',1.0000000'
        if neg==18:seq[15]=f'{k},1e999999999,0.1'
        if neg==19:card[5]=card[5].replace('2.00 至 3.00','3.00 至 2.00')
        store(k,k+'工况卡.txt',card)
        store(k+'-CL',k+'升力时序.csv',seq)
        scoring.append([k,topic,'暂停',why,'','','','',''] if neg>0 else [k,topic,'可计算','按预设周期和解析定义',u,re,f,st,cycles])
    write_csv(KEY,scoring)
    write_csv(TERMS,[['说法一','说法二','本轮预设处置'],*PAIRS])
    MANIFEST.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    print(len(manifest),'库外文件',len(scoring)-1,'组材料',len(PAIRS),'对术语')
if __name__=='__main__':generate()
