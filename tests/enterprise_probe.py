"""Synthetic employee queries. Fixed labels are never read by the search implementation."""
from pathlib import Path
from tempfile import TemporaryDirectory
from team_memory.library import Library
import json

# All additional material and approvals are local to the fixture.
DISTRACTORS=[
 ('实验采集','风洞测点采样频率怎样核对','风洞热丝 时间列 采样率 Hz','用采集卡导出的实际时刻核对热丝采样间隔，注明单位和测点位置。','风洞热丝测量','不提供仿真积分步长。'),
 ('结构研究','横梁一阶固有频率如何识别','模态 频谱 谐振 峰值','在同样约束下结合振型和频响峰确定横梁的弯曲模态。','横梁振动测量','不用于解释流场的升力峰。'),
 ('计算平台','如何查看集群作业排队时间','HPC 计算队列 等待时长','比较作业提交时间和开始运行时刻，仍在队列中时查询调度状态。','仿真计算平台','排队时间不计入物理时间。'),
 ('实验采集','热线探头测得的中心线速度如何标定','校准 探头 流速 风洞','在标定台对照参考风速和电压建立响应曲线。','热线探头','不能用单点测量直接代替整个断面。'),
 ('结构研究','试验网格变形怎么测量','结构 变形 网格 标记点','跟踪试件表面网格标记点相对初始照片的位置。','实体试件的图像测量','不处理求解器单元尺寸。'),
 ('计算平台','计算结果文件归档周期','项目存储 删除 备份 周期','按项目的归档策略查询存储期限和上次备份日期。','项目文件存储','此处没有给出任何项目的删除日期。')]
# Each column describes how the question was phrased, not what the searcher should match.
VARIATIONS={
'K001':['这个基准的参考速度用哪个？','中间那股水跑得最快，能拿它当整个截面的速度吗？','入口峰值咋换均速','Re 里的 U 取 Umax 还是 Umean？','换成三维圆管，峰值乘三分之二还适用吗？','复查报告，分母到底用断面平均还是中心线那个？'],
'K002':['脱涡频率如何换算成斯特劳哈尔数？','升力曲线来回摆，多久算一圈，怎么转成无量纲数？','升力周期求频率','St、f、D、U 什么关系？','升力信号有好几个频率，还能直接拿一个周期算吗？','同事给了一个重复时长，怎么反推绕流的快慢？'],
'K003':['时间步收敛和网格收敛要分开检查吗？','格子切得更细了，怎么证明答案不再变？','空间离散误差','CFD 里 dt 和 mesh size 要不要一起减半？','两次结果差不多就说明收敛了吗？','不动几何，一次只改步长，能排查哪类数值误差？'],
'E004':['积分步长和输出间隔能混用吗？','每走十步才存一行，后处理该拿哪个时间算？','采样时间用哪个','求解器的 dt 能直接当 CSV 两行的 Δt 吗？','不知道导出时间单位，频率能先报吗？','接手别人跑的瞬态结果，怎么核对存盘间隔？'],
'E005':['如何判断壁面效应是否改变了脱涡？','把水道加宽了就对不上，能怪两边的墙吗？','侧壁影响怎么排','两套算例的 St 不同，怎么验证 blockage 的影响？','只看通道宽度和一个频率差就能证明因果吗？','评审觉得是边界约束导致的，还有哪些竞争解释要先排查？']}
STYLES=['术语','口语','省略','中英混写','条件变化','换说法']
EXTRA=[('K006','热丝采集卡的采样间隔怎么查？'),('K007','横梁的频谱上哪个峰是一阶弯曲模态？'),('K008','HPC 作业从提交到跑起来等了多久？'),('K009','怎么标定热线探头的电压和流速？'),('K010','试件照片里的网格点挪了多少怎么量？'),('K011','项目结果多久备份一次，归档周期去哪看？')]
UNANSWERABLE=['下周三哪位同事出差？','我们有多少台空闲显卡？','给我昨天那批三维大涡模拟的真实阻力系数。','风洞探头的采购单价是多少？','公司集群下次停机维护的日期？','哪篇论文最早提出这个湍流模型？']
AMBIGUOUS=['这个周期是多少？','那个数能直接代进去吗？','这里的网格指什么？','速度用之前的就行吗？']
MULTI=[('报告里既要解释入口参考速度，又要给出 St 的定义。',['K001','K002']),('先看仿真文件输出间隔，再检查网格收敛。',['E004','K003']),('既要了解热丝采样率，又要核对探头风速标定。',['K006','K009']),('通道宽度改变后，怎么区分网格误差和壁面效应？',['K003','E005'])]
def fixture(lib):
    lib.seed()
    for key in ('E004','E005'):lib.review(key,1,'确认')
    for i,(topic,title,tags,rule,scope,limits) in enumerate(DISTRACTORS,6):
        x=lib.save(dict(kind='知识',topic=topic,title=title,tags=tags,rule=rule,scope=scope,limits=limits,source='虚构企业测试材料 '+str(i)))
        assert x['code']=='K%03d'%i
        lib.review(x['code'],1,'确认')
def questions():
    for key,items in VARIATIONS.items():
        for style,q in zip(STYLES,items):yield (style,q,[key])
    for k,q in EXTRA:yield ('相近术语',q,[k])
    for q in UNANSWERABLE:yield ('库中无答案',q,[])
    for q in AMBIGUOUS:yield ('需澄清',q,[])
    for q,keys in MULTI:yield ('多个意图',q,keys)
def run():
    with TemporaryDirectory() as d:
        lib=Library(Path(d)/'fixture.db')
        fixture(lib)
        rows=[]
        for style,q,target in questions():
            row=dict(style=style,q=q,target=target)
            for mode in ['lexical','vector','hybrid']:
                answer=lib.search(q,mode=mode)
                assert not answer.get('notice')
                row[mode]=[x['code'] for x in answer['hits']]
            rows.append(row)
        return rows
def summary(rows):
    simple=[r for r in rows if len(r['target'])==1]
    for key in ['lexical','vector','hybrid']:
        print(key,len(simple),'first',sum(x['target']==x[key][:1] for x in simple),'in3',sum(x['target'][0] in x[key][:3] for x in simple),
          'noanswer_hits',sum(bool(x[key]) for x in rows if x['style']=='库中无答案'),
          'multi3',sum(set(x['target'])<=set(x[key][:3]) for x in rows if x['style']=='多个意图'))
if __name__=='__main__':
    data=run()
    summary(data)
    for x in data:
        if x['hybrid'][:1]!=x['target']:print(x['q'],x['target'],x['hybrid'][:3])
    path=Path(__file__).resolve().parents[1]/'artifacts'/'formation'
    path.mkdir(parents=True, exist_ok=True)
    if path.exists():(path/'enterprise.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
