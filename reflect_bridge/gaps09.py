"""给当前已授权的 Reflect 证据加阅读提示，不检索、不更改审核状态。"""
import re
import unicodedata


GUIDANCE = (
    "逐项核对对象、版本、条件和原文。证据薄弱时换用缺项名和同义词补查。查后仍无依据，只说本次未找到。"
    "原文明说未写或未规定，引用该句并限定到该材料和该项，不能据此推断允许、禁止、零值或从未发生。"
    "明令禁止则引明文和适用范围。缺必要条件时说清还需什么，先答有依据的部分。"
    "未列结果但适用规则与输入齐全时，列式计算并标明推算，区分实测。阅读提示本身不能作证。"
)

# 仅找明说资料缺项的分句。未检索到、未满足、未发生、不得等均不构成此信号。
_GAP = re.compile(
    r"(?:没有|没|未)(?:在[^,;。!?]{1,12}?(?:中|里|内))?"
    r"(?:明确|具体|单独|直接|专门|另行|详细|正式|予以|作出|作){0,2}"
    r"(?:写明|写出|写到|写入|写|规定|约定|定义|说明|说清|说到|声明|明确|注明|标明|列明|列出|列入|"
    r"载明|记载|提及|提到|提(?!交|供|前|高|升|价|取|示|醒|出)|给出|提供|披露|收录|"
    r"报告(?!异常|故障|事故)|记录(?!到)|登记|留存|涉及)"
    r"|(?:不作|不做|不予)(?:具体|明确|另行)?(?:规定|约定|说明)"
    r"|(?:暂无|尚无|没有|无)(?:任何|相关|对应|相应|明确|具体|直接|书面|原始|实测|可用)*"
    r"(?:记载|记录(?!到)|规定|约定|说明|数据|资料|报告|依据|结论|数值|明文|定义)"
    r"|(?:资料|材料|手册|文档|原文|日志|记录|报告|文件|清单|表格|规范|条款|附件)"
    r"(?:中|里|内)?(?:并|尚)?(?:没有|没给|没说|未列|未给|不含|不包含|缺少|缺失)"
    r"(?!找到|查到|命中|检索到|记录到|禁止|允许|通过|发生|异常|变化)"
    r"|(?:数据|记录|资料|数值|参数|字段|信息|结果|条款)(?:暂缺|缺失|留空|为空)"
)
_NON_ASSERTION = re.compile(
    r"若|如果|假如|假设|倘若|一旦|是否|有没有|并非|不是|不能说|不代表|不等于|并不意味|"
    r"可能|疑似|好像|尚不清楚|无法确认|未能确认|不得|禁止|不能|不许|不允许"
)
_GUARD = re.compile(r"(?:(?<![工小耗用])时|的|的话|情况下|者|须|需|不得|不予|应当|才可|的申请|的情形|的情况|吗|呢|么)$")
_CONSEQUENCE = re.compile(r"(?<![规准原细守])则|一律|应当|不予|不得|必须")


def explicit_gap(text: str) -> bool:
    """True 表示至少一个分句明示缺项。不能据此判整条记忆不可用。"""
    if not isinstance(text, str):
        return False
    text = unicodedata.normalize("NFKC", text)
    for sentence in re.findall(r"[^。;!?\n]+[。;!?\n]?", text):
        if sentence.endswith("?"):
            continue
        for clause in sentence.rstrip("。;!\n").split(","):
            clause = re.sub(r"\s+", "", clause)
            match = _GAP.search(clause)
            if not match or _NON_ASSERTION.search(clause[:match.start()]):
                continue
            if _GUARD.search(clause) or _CONSEQUENCE.search(clause[match.end():]):
                continue
            return True
    return False


def annotation(row: dict) -> str:
    """只读 TeamRecall 传入的本行主句、附注和摘句。提示不增添证据。"""
    for part in (row, *row.get("limits", ()), *row.get("explanations", ())):
        if explicit_gap(part.get("claim")) or any(
            explicit_gap(ref.get("摘句")) for ref in part.get("refs", ())
        ):
            return "阅读提示：本条含明示缺项。只对该项核对原文范围，其他事实和可推算部分分别处理。"
    return ""
