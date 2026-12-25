"""One optional second reading of a document with held atoms. No access to future questions."""
FIX = """这是一次重新独立整理。上次有判断被暂缓。重新核对当前原文，不采纳上次输出作为事实。保留明示的未知项，注明适用的文档或版本。若一条规则同时包含触发事件及该事件不可分割的后果，可合成一条带条件的判断。不要把每个短语都拆成主句。独立可问的规则单列。"""
LINK = """复核直接依赖。独立事件的规则可以各为主句，并保留各自完整触发条件。不能仅因时间有先后，就把一条规则挂到另一条下面。确实存在多层条件就按真实关系提交，不可为通过检查省略条件或编造关联。"""

def repeat_prompt(instructions):
    if '分析员' in instructions or '原子记忆质检' in instructions:
        return instructions+'\n'+FIX
    if '知识关联' in instructions and '依据编号' in instructions:
        return instructions+'\n'+LINK
    return instructions

def needs_second_pass(info):
    return bool(info.get('held') or info.get('missing') or info.get('error') or not info.get('proposed'))

def select_batch(attempts):
    """Prefer a fully reviewable batch, keeping tied first results for stability."""
    valid=[(key,v) for key,v in attempts.items() if 'error' not in v and v.get('proposed',0)>0]
    if not valid:return None
    return min(valid,key=lambda e:(bool(e[1].get('missing')),int(e[1].get('held',0))))[0]
