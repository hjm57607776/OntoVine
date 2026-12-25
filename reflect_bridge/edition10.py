"""A separately reviewed re-read can supersede an incomplete index view, never the source document."""
from .edition09 import Edition09,CONTEXT
from .formation09 import repeat_prompt

def coverage_prompt(system):
    instructions=repeat_prompt(system)
    if '分析员' in system or '原子记忆质检' in system:
        instructions+='\n核对每条陈述的原话依据是否覆盖正文里所有数值和文件版次。凡从标题获得对象、日期、版本并在陈述中写出时，同时逐字引用标题和对应正文。原文没有的内容不要补。用同段的完整条件和后果，不必为了拆句而遗漏条件。'
    return instructions

def replace_index(primary,supplement,released):
    """All rows must come from the same reader's live scope. No row can grant extra source access."""
    allowed=set(released)
    current={row['metadata']['doc']:row['metadata'] for row in primary}
    seen=set()
    for row in supplement:
        m=row['metadata']
        if m['doc'] not in allowed or current.get(m['doc'])!=m:
            raise PermissionError('校正来源已变更或不可见')
        seen.add(m['doc'])
    if seen!=allowed:raise PermissionError('校正版本不完整')
    rows=[row for row in primary if row['metadata']['doc'] not in allowed]+list(supplement)
    if len(rows)!=len({row['id'] for row in rows}):raise ValueError('校正记录重复')
    return rows

class Edition10(Edition09):
    """Keep the same ranker, context and model prompts for the paired comparison."""
    pass
