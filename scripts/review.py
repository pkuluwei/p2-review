"""Verify a Codex-extracted P1/P2 record against its sources, then render a draft."""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from report import render_html

PENDING, OK, CONFLICT = "待核实", "有依据", "有冲突"
FIELDS = {
    "buyer": ("采购牵头部门及对接人", "客户采购负责人", "本次由哪个部门牵头采购，具体由谁对接？"),
    "need": ("客户需求", "使用部门", "这次采购具体要解决什么问题，如何验收？"),
    "fit": ("匹配的产品或服务", "售前顾问", "哪项产品或服务符合要求，有哪些验证依据？"),
    "budget": ("预算或购买能力", "客户采购负责人", "本批采购是否已有可用预算或其他已落实的资金？"),
    "timeline": ("采购时间表", "客户采购负责人", "预计何时启动采购，何时招标或下单？"),
}
DATE_MARK = re.compile(
    r"(?:\d{1,4}|[一二三四五六七八九十两]+)(?:年|[./-]\d|月份?|日|号|季度|周|天|月底|月初)"
    r"|[本今明下当这前后隔](?:个|一|下)?(?:年|月|周|季度|星期|天)|[周礼拜星期]+[一二三四五六日天]"
    r"|[上中下][半旬]|[年季月周]底|[年季月周][初末]|[Qq][1-4]|[春夏秋冬]季|[今明后]日"
)
BUY_MARK = re.compile(r"采购(?!部|科|处|中心|负责人|经理|员|代表|专员|对接|联系人|预算|资金|方案|建议|意向|计划书|申请|文件)|招标(?!文件|方案)|发标|招采|下单|签(?:订|署)?(?:采购)?合同|订货|询价|发出订单|发起招投标|挂网|定标|开标|招投标|下达订单")
BUDGET_OK = re.compile(r"获批|落实|已批|已核准|可用|已拨|可覆盖|可以覆盖|可支付|到位|已下达|已通过|已批准|已安排|已到[账帐]|审批通过|批复同意|充足|具备|足以|已确认|已锁定|已纳入|批复金额|已列入|资金已备齐|已解决")
BUDGET_OPEN = re.compile(r"是否|审批[流当过]|申请中|报批中|拟申请|将申请|正在申请|计划申请|争取|预计|估计|申报中|估算|仍需审批|仅为报价|还没|尚在|正在审批|在走审批|没有落实|意向|还需|待审|未审|未落实|未到位|未获|未批|暂无|待批|不具备|无可用|尚未|未通过|未能|未确认|未下达|还未|暂未")
BUDGET_MARK = re.compile(r"预算|资金|经费|款项|拨款|专项款|采购款|支付能力|购买能力|授信|资金来源|财务批复|款已到位")
UNRESOLVED = re.compile(r"未(?:获|经|予|能|明确|定|落|批|确认|决定|通过|知|下达|敲定|安排|批准|落实|到位|解决|有|给出|说明|提及)|尚无|不详|没(?:有|批|定|确定)|待(?:定|批|核|落实|确认|审批|申请|安排|明确)|不确定|未能|审批中|申请中|暂缓|暂不|取消|尚在|另行通知|还在走|暂无|尚未|未拨|无预算|无资金|没有预算|不具备|[?？]")


def clean(value, fallback=PENDING):
    if value is None:
        return fallback
    if not isinstance(value, str):
        raise ValueError("文本字段必须为字符串")
    return value.strip() or fallback


def compact(value):
    return re.sub(r"\s+", "", value)


def read_sources(packet):
    src = packet.get("sources")
    if not isinstance(src, dict) or not src:
        raise ValueError("缺少原始纪要。请将原文按来源填写在 sources 中。")
    record_id = clean(packet.get("code"))
    codes = {} if record_id == PENDING else {record_id: "当前商机"}
    texts = {}
    for name, data in src.items():
        if not name.strip():
            raise ValueError("原始材料需要来源名")
        body = data.get("text") if isinstance(data, dict) else data
        text = clean(body, "")
        if not text:
            raise ValueError(f"来源 {name} 没有可读的正文")
        texts[name] = compact(text)
        tag = clean(data.get("code")) if isinstance(data, dict) else PENDING
        if tag != PENDING:
            codes[tag] = name
        for ref in re.findall(r"商网编号\s*[：:=为]?\s*([A-Za-z0-9][A-Za-z0-9._/-]{1,})", text):
            codes[ref.rstrip("./")] = name
    if len(codes) > 1:
        raise ValueError("材料涉及不同商网编号。请拆开处理，确认归属后再复查。")
    return texts, next(iter(codes), PENDING)


def verify(row, sources, label, warnings):
    entries = row.get("evidence") or []
    if not isinstance(entries, list):
        raise ValueError(f"{label}的 evidence 应为数组")
    accepted = []
    for item in entries:
        key, quote = clean(item.get("source"), ""), clean(item.get("quote"), "")
        if not quote or key not in sources or compact(quote) not in sources[key]:
            warnings.append(f"{label}有引文无法在原始材料中定位，已排除该引文。")
            continue
        ref = {"source": key, "quote": quote}
        if ref not in accepted:
            accepted.append(ref)
    return accepted, len(accepted) == len(entries)


def conservative_check(key, evidence):
    # Only veto unsupported positives. Semantic extraction belongs to the model.
    sentences = [s for item in evidence for s in
                 re.split(r"[。！!；;\n]", compact(item["quote"])) if s]
    clauses = [c for s in sentences for c in re.split(r"[，,]", s) if c]
    complete = [c for c in clauses if not UNRESOLVED.search(c) and
                not re.search(r"是否|再决定|再讨论|再确定|联试后再|再评估|有可能|内部估计|仅为|不采购|不下单", c)]
    if key == "timeline" and not any(BUY_MARK.search(c) and DATE_MARK.search(c) for c in complete):
        return "未找到同时说明采购节点及时间的明确原文。请核实采购计划。"
    if key == "budget" and not any(BUDGET_MARK.search(s) and BUDGET_OK.search(s)
                                    and not (BUDGET_OPEN.search(s) or UNRESOLVED.search(s))
                                    for s in sentences):
        return "未找到可确认本项目预算或支付能力的原文。请向客户核实。"
    return ""


def evaluate(packet):
    if not isinstance(packet, dict):
        raise ValueError("一次只能处理一个商机对象")
    sources, code = read_sources(packet)
    checks = packet.get("checks", {})
    if not isinstance(checks, dict) or set(checks) - set(FIELDS):
        raise ValueError("checks 的键应为 buyer、need、fit、budget、timeline")
    report = {k: clean(packet.get(k)) for k in ("customer", "date", "summary", "next_visit")}
    report.update(code=code, actions=[], checks=[], warnings=[])
    warnings = report["warnings"]
    if code == PENDING:
        warnings.append("请客户经理核实商网编号后再关联台账。")
    for action in packet.get("actions") or []:
        refs, valid = verify(action, sources, "跟进事项", warnings)
        if not refs or not valid:
            warnings.append("有跟进事项缺少可核对的依据，未列为已承诺事项，请核对纪要。")
            continue
        item = {key: clean(action.get(key)) for key in ("owner", "party", "task", "due")}
        if item["task"] == PENDING:
            raise ValueError("请说明每条承诺或跟进事项的内容")
        report["actions"].append(dict(item, evidence=refs))

    for key, (name, contact, question) in FIELDS.items():
        row = checks.get(key, {})
        if not isinstance(row, dict):
            raise ValueError(f"{key} 必须为对象")
        state = clean(row.get("status"))
        if state not in (OK, PENDING, CONFLICT):
            raise ValueError(f"{name}出现未定义的状态")
        reason = clean(row.get("reason"), "现有材料不足，请补充依据。")
        refs, valid = verify(row, sources, name, warnings)
        problem = ""
        if state in (OK, CONFLICT) and (not valid or not refs):
            problem = "缺少可核对的原文，请补充材料。"
        elif state == CONFLICT and len(refs) < 2:
            problem = "尚缺另一处相互矛盾的原文，请复核。"
        elif state == OK:
            problem = conservative_check(key, refs)
        if problem:
            state, reason = PENDING, problem
            warnings.append(f"{name}的原判断需复核，已标为待核实。")
        elif state == OK and not clean(row.get("reason"), ""):
            reason = "已有对应记录，提请人工复核。"
        elif state == CONFLICT and not clean(row.get("reason"), ""):
            reason = "两处记录存在差异，请确认有效版本。"
        report["checks"].append(dict(
            name=name, status=state, evidence=refs, reason=reason,
            contact=clean(row.get("contact"), contact),
            ask=question if problem else clean(row.get("ask"), question if state != OK else ""),
        ))
    gaps = [row["name"] for row in report["checks"] if row["status"] != OK]
    if gaps:
        report["recommendation"] = "建议暂缓提交立项申请，先核实" + "、".join(gaps) + "。"
    else:
        report["recommendation"] = "五项均有材料依据，建议由客户经理核对原文后送管理者复核。立项须由管理者审批。"
    report["warnings"] = list(dict.fromkeys(warnings))
    return report


def main():
    parser = argparse.ArgumentParser(description="校验单笔商机的引文并生成 P1、P2 预审草稿")
    parser.add_argument("input", help="Codex 整理的 UTF-8 JSON 路径，或 - 从标准输入读取")
    parser.add_argument("--html", type=Path, required=True, help="新建 .html 报告路径")
    args = parser.parse_args()
    try:
        data = sys.stdin.buffer.read() if args.input == "-" else Path(args.input).read_bytes()
        draft = evaluate(json.loads(data.decode("utf-8-sig")))
        if args.html.suffix.lower() != ".html":
            raise ValueError("报告名应以 .html 结尾")
        html = render_html(draft)
        args.html.parent.mkdir(parents=True, exist_ok=True)
        with args.html.open("x", encoding="utf-8") as f:
            f.write(html)
    except (OSError, ValueError, TypeError, AttributeError) as e:
        parser.error(str(e))
    counts = Counter(x["status"] for x in draft["checks"])
    print(json.dumps({"counts": {k: counts[k] for k in (OK, PENDING, CONFLICT)},
                      "recommendation": draft["recommendation"], "warnings": draft["warnings"],
                      "output": str(args.html.resolve())}, ensure_ascii=False))


if __name__ == "__main__":
    main()
