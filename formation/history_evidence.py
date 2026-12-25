"""Keep historical model statements searchable only in explicit history lookups."""
from .knowledge_history import personal

def projection(row,roles):
    """Keep attribution on the record. No approval is implied by a successful source check."""
    if not row.get("refs") or not all(r.get("摘句","").strip() for r in row["refs"]):
        return None
    if any(personal(row[k]) for k in ("claim","question","concept")):
        return None
    if not isinstance(roles,list) or len(roles)!=len(row["refs"]) or any(
        not isinstance(role,str) or not role.strip() for role in roles
    ):
        return None
    assistant=any(role.strip().casefold() in ("assistant","助手","ai") for role in roles)
    return dict(row,source_roles=list(roles),use="history_only" if assistant else "reported",
                verified=False,publishable=False)

def historical_view(item,*,purpose,visible):
    """No history fallback in a knowledge answer or in a validation of factual truth."""
    if visible is not True or purpose!="history" or not item or not item.get("refs"):
        return None
    if item.get("use") not in ("history_only","reported") or item.get("verified") is not False:
        return None
    if any(item.get(k,True) is not True for k in ("有效","可见","active")) or item.get("held"):
        return None
    if item.get("当前版本",item.get("version"))!=item.get("version"):
        return None
    if any(r.get("可读",True) is not True for r in item['refs']):
        return None
    return dict(id=item["id"],type=item["concept"],claim=item["claim"],use=item["use"],verified=False)
