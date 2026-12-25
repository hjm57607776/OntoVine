"""Read-only, evidence-bound reasoning for an authorized MemoryHub snapshot."""
from copy import deepcopy
import re
from team_memory.memory_answer import _render
from team_memory.memory_reason_calc import calculate
from team_memory.memory_proof import verify as verify_algebra
from team_memory.memory_reason_scope import check_scope,build_scope
from team_memory.memory_planning import propose,compose

_MARK=re.compile(r"\[(\d+)\]")
def _remap(t,numbers):
    return _MARK.sub(lambda m:f"[{numbers[int(m[1])]}]",t)
def _approved(rows,cites,plan,values,draft,proofs=()):
    """Only return referenced memory groups. Preserve all limits and their local numbering."""
    ids={c['id'] for c in cites if c['n'] in plan['refs']}
    kept=[row for row in rows if row['id'] in ids]
    numbers={c['n']:i for i,c in enumerate((c for c in cites if c['id'] in ids),1)}
    raw,refs=_render(kept,[])
    if not refs or len(numbers)!=len(refs):raise ValueError('引用组不完整')
    trail=dict(mode=plan['mode'],inputs=deepcopy(plan["conditions"]),bindings=deepcopy(plan["bindings"]),results=deepcopy(values))
    if plan.get('route'):
        trail.update(route=deepcopy(plan['route']),goals=deepcopy(plan['goals']))
        for step in trail['route']:
            step['refs']=[numbers[n] for n in step['refs']]
    if proofs:
        def remap_source(expr):
            if isinstance(expr,list):
                for operand in expr[1:]:remap_source(operand)
            elif isinstance(expr,dict) and expr['src']!='q':
                expr['src']=numbers[expr['src']]
        trail['proofs']=deepcopy(list(proofs))
        for proof in trail['proofs']:
            proof['refs']=[numbers[n] for n in proof['refs']]
            remap_source(proof['left'])
            remap_source(proof['right'])
    for c in trail['inputs']+trail['bindings']:c['ref']=numbers[c['ref']]
    for s in trail['results']:
        s['refs']=[numbers[n] for n in s['refs']]
        for a in s['args']:
            if isinstance(a,dict) and a['src']!='q':a['src']=numbers[a['src']]
    result=dict(answer=raw,citations=refs,used_ids=[r['id'] for r in kept],model_status='applied',
                status='answered' if plan['mode'] in ('apply','explain') else 'clarify',
                interpretation=dict(state='shown',text=_remap(draft['text'],numbers),
                                    details=_remap(draft.get('details',''),numbers)),reasoning=trail)
    if plan['mode']=='contrast':result['boundary']=True
    return result


def _recoverable_partial(rows,cites,plan,confirmed):
    """Only show the independently re-verified subset, with its source groups."""
    numbers={int(x) for x in _MARK.findall(confirmed['text'])}
    if not numbers or not numbers<=set(plan['refs']):
        raise ValueError('已核部分的引用缺失')
    selected=dict(plan,mode='clarify',refs=sorted(numbers),conditions=[],bindings=[],route=[],proofs=[])
    out=_approved(rows,cites,selected,[],dict(text=confirmed['text']))
    out['reasoning']['partial']=True
    return out


def reason(question,found,active,*,planner,writer,reviewer,record,lookup=None):
    """One optional read, one plan correction, one draft correction, no vote shopping."""
    from team_memory.memory_planning import DraftIssue,ReviewIssue,check_partial

    reads=[]
    def empty(stage):
        msg={'missing':'现有材料没有提供所问的事实或必要依据。',
             'plan':'未能核对本次问题的分问和引用。',
             'scope':'现有证据未能确认所问对象或适用条件。',
             'calculation':'数值、单位或公式没有通过计算检查。',
             'proof':'推导中的代数关系未通过验算。',
             'review':'答案没有通过独立复核，未采用该推断。'}[stage]
        return dict(status='no_evidence' if stage=='missing' else 'clarify',answer=msg,
                    citations=[],used_ids=[],model_status='skipped' if not found['hits'] and not reads else 'applied',
                    interpretation=dict(state='skipped'),reasoning={'held':stage,'reads':reads})

    def evidence():
        _,cites=_render(found['hits'],[])
        scope=build_scope(cites,active)
        record('scope',counts={name:len(v) for name,v in scope.items()})
        return cites,scope

    if not found['hits'] and lookup is None:return empty('missing')
    cites,scope=evidence()
    correction=None
    for attempt in range(2):
        stage='plan'
        def request(system,payload):
            if reads:
                system+='\n补查已完成。只使用当前编号，不要再次请求补查。若仍缺依据，区分已知部分和缺口。'
                payload=dict(payload,lookup_result=reads[0])
            if correction:
                system+='\n上一版的格式或运算未通过。按原问题和依据修正一次，不能省去原本需要的运算或捏造证据。'
                payload=dict(payload,problem=correction)
            return planner(system,payload)
        try:
            may_lookup=bool(lookup is not None and not attempt)
            plan=propose(question,cites,scope,request,allow_lookup=may_lookup)
            if 'lookup' in plan:
                if not may_lookup:return empty('plan')
                # The host controls the search pool, budgets, versions and returned fields.
                info=lookup(plan['lookup'])
                reads.append(info)
                record('lookup',**info)
                if not found['hits']:return empty('missing')
                cites,scope=evidence()
                plan=propose(question,cites,scope,request)
            if not found['hits']:return empty('missing')
            mode=plan['mode']
            if correction and correction['stage']=='calculation' and (mode!='apply' or not plan['steps']):
                return empty('calculation')
            if correction and correction['stage']=='proof' and not plan.get('proofs'):
                return empty('proof')
            if mode=='missing':return empty('missing')
            stage='scope'
            verdict=check_scope(question,cites,active,plan)
            record('applicability',mode=mode,ok=verdict['ok'],reasons=verdict['reasons'])
            if not verdict['ok']:return empty('scope')
            stage='calculation'
            results=calculate(question,cites,plan['steps'])
            record('calculation',results=results)
            stage='proof'
            verified=verify_algebra(question,cites,plan['proofs'],results,set(plan['refs'])) if plan.get('proofs') else []
            if verified or plan.get('route'):
                record('proof',verified=verified,route=plan.get('route',[]))
            stage='review'
            def generate(write):
                return compose(question,cites,scope,plan,results,write,reviewer,allow_partial=True)
            try:
                try:
                    draft=generate(writer)
                except DraftIssue as problem:
                    # A structural error is not an independent negative verdict.
                    note=dict(code=problem.code,line=problem.line,reason=str(problem)[:110])
                    record('draft_repair',**note)
                    def rewrite(system,payload):
                        return writer(system+'\n上次草稿未通过结构检查。根据 correction 所列问题重写一次，保留原问题和引用约束。',dict(payload,correction=note))
                    draft=generate(rewrite)
                result=_approved(found['hits'],cites,plan,results,draft,verified)
            except ReviewIssue as issue:
                if not issue.partial:raise
                record('partial_review',count=len(issue.partial['sentences']))
                confirmed=check_partial(question,cites,scope,plan,results,issue.partial,reviewer)
                result=_recoverable_partial(found['hits'],cites,plan,confirmed)
            result['reasoning']['reads']=reads
            record('outcome',state='partial' if result['reasoning'].get('partial') else 'approved',mode=mode)
            return result
        except (TypeError,KeyError,IndexError,ValueError,ArithmeticError) as err:
            record('hold',stage=stage,kind=type(err).__name__)
            if attempt or stage not in ('plan','calculation','proof'):return empty(stage)
            correction=dict(stage=stage,reason=str(err)[:110] if type(err) is ValueError else '参数格式错误')
    return empty('plan')
