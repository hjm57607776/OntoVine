"""Build a desktop evidence report by rerunning the isolated cases."""
from pathlib import Path
from html import escape
from tests.flow_team import simulate, inspect_batches
from team_memory.evidence import PROJECT

def render():
    results=inspect_batches()
    run=simulate()
    if not all(r['passed'] for r in results):
        raise RuntimeError('存在不符合预期的案例，未覆盖上次报告。')
    rows=[]
    for i,r in enumerate(results):
        k=r['code']
        href='首轮样例/08 流体仿真扩展/'+k
        expected='应暂停　'+r['reason'] if i>=4 else f"应算出 St = {float(r['truth'][3]):.4f}"
        rows.append(f"""<tr data-kind="{'stop' if i>=4 else 'ok'}"><th>{k}</th>
        <td>{escape(r['title'])}<small>{escape(expected)}</small></td><td>{escape(r['actual'])}</td>
        <td><a href="{href}工况卡.txt">工况</a>　<a href="{href}升力时序.csv">时序</a></td></tr>""")
    revs=''.join('<tr><th>v'+str(v['rev'])+'</th><td>'+escape(v['title'])+'</td><td>'+v['status']+'</td><td>'+('可见' if v['shared'] else '不可见')+'</td></tr>' for v in run['history'][::-1])
    terms=''.join('<tr>'+''.join('<td>'+escape(k)+'</td>' for k in row)+'</tr>' for row in run['terms'])
    baseline,assisted=run['arms']
    ref=assisted['ref']
    values={'rows':''.join(rows),'revs':revs,'terms':terms,'before':run['before'],'after':run['after'],
            'help1':assisted['notes'][0],'help2':assisted['notes'][1],'count':str(len(assisted['notes'])),
            'none':str(len(baseline['notes'])),'control':str(len(results)-4),'cases':str(len(results)),
            'span':str(ref['duration']),'u':str(ref['speed']),'periods':str(ref['periods']),
            'st':format(ref['st'],'.4f'),'freq':format(ref['frequency'],'.6f'),
            'missing':run['pause'][1],'total':str(sum(r['passed'] for r in results))}
    template=Path(__file__).with_name('flow_report.in').read_text('utf-8-sig')
    for k,v in values.items():template=template.replace('@@'+k+'@@',v)
    assert '@@' not in template
    out=PROJECT/'第三阶段·流体仿真团队演练.html'
    out.write_text(template,encoding='utf-8')
    return out

if __name__=='__main__':print(render())
