"""Render one validated opportunity review as a self-contained, printable HTML draft."""

from collections import Counter
from html import escape


def _text(value, fallback="待核实"):
    """Use plain text only, including for source names and verbatim excerpts."""
    return escape(str(value).strip() if value is not None else "", quote=True) or fallback


def _evidence(items):
    return "".join(
        '<div class="excerpt"><span class="source">'
        + _text(item.get("source"), "来源待核实")
        + "</span>“" + _text(item.get("quote")) + "”</div>"
        for item in items or ()
    )


def _action(row):
    return (
        '<tr><th scope="row">' + _text(row.get("party"))
        + '<span class="detail">' + _text(row.get("owner")) + "</span></th>"
        + '<td data-label="跟进事项">' + _text(row.get("task"))
        + _evidence(row.get("evidence")) + "</td>"
        + '<td data-label="约定期限">' + _text(row.get("due")) + "</td></tr>"
    )


def _check(row):
    status = row.get("status")
    tone = {"有依据": "supported", "有冲突": "conflict"}.get(status, "pending")
    return (
        '<tr><th scope="row">' + _text(row.get("name"))
        + f'<span class="state {tone}">' + _text(status) + "</span></th>"
        + '<td data-label="判断与出处">' + _text(row.get("reason"))
        + _evidence(row.get("evidence")) + "</td>"
        + '<td data-label="核实对象与追问"><strong>' + _text(row.get("contact"))
        + '</strong><span class="detail">' + _text(row.get("ask"), "暂无追问")
        + "</span></td></tr>"
    )


_CSS = """
@page { size: A4 portrait; margin: 12mm 13mm 13mm; }
* { box-sizing: border-box; }
body { margin: 0; background: #eef2f6; color: #17293e; font: 15px/1.55
       "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif; }
main { margin: 24px auto; padding: 36px 42px; background: white; max-width: 960px;
       border-top: 5px solid #14385d; overflow-wrap: anywhere; }
header { display: flex; justify-content: space-between; align-items: baseline;
         gap: 4px 16px; flex-wrap: wrap; }
h1, h2, p, dl, dd { margin: 0; }
h1, h2, th, strong { color: #14385d; }
h1 { font-size: 1.75em; line-height: 1.3; }
h2 { margin: 1.2em 0 .4em; font-size: 1.15em; break-after: avoid; }
header span, dt, footer, .excerpt { font-size: .89em; color: #4c6277; }
dl { display: grid; grid-template-columns: 2fr 1.1fr 1fr 1.1fr; gap: .5em 1em;
     padding: .8em 0; border-bottom: 1px solid #b7c9dc; }
dl div { min-width: 0; }
dd { font-weight: bold; }
dd, p, li, td, tbody th { white-space: pre-wrap; }
.summary { margin-top: .65em; }
.result { margin-top: .7em; background: #f0f6fb; border-left: 4px solid #075d92;
          padding: .55em .9em; break-inside: avoid; }
.counts { display: block; color: #075489; font-weight: bold; margin-bottom: .15em; }
table { border-collapse: collapse; width: 100%; table-layout: fixed; text-align: left; }
th, td { padding: .55em .75em; border-bottom: 1px solid #c3d2df;
         vertical-align: top; text-align: left; overflow-wrap: anywhere; }
thead { display: table-header-group; }
thead th { border-top: 2px solid #075d92; background: #edf4fa; }
tbody tr { break-inside: avoid; page-break-inside: avoid; }
.who { width: 21%; } .due { width: 20%; } .follow { width: 33%; }
.detail, .state { display: block; }
.detail { font-weight: normal; color: #17293e; }
.supported { color: #006b68; } .pending { color: #985000; } .conflict { color: #a62c32; }
.excerpt { margin-top: .25em; }
.source { font-weight: bold; margin-right: .55em; }
ul { margin: .35em 0 0; padding-left: 1.4em; }
li { break-inside: avoid; }
footer { margin-top: 1.1em; break-inside: avoid; }
footer strong { margin-right: .6em; }
@media screen and (max-width: 640px) {
  main { padding: 18px 16px; margin: 0; }
  dl { grid-template-columns: 1fr 1fr; }
  table, tbody, tr, td, th { display: block; }
  thead, colgroup { display: none; }
  tbody th { border-top: 1px solid #075d92; background: #edf4fa; }
  td::before { content: attr(data-label); color: #4c6277; display: block; font-size: .88em; }
}
@media print {
  body { font-size: 10pt; line-height: 1.4; background: white; }
  main { padding: 3mm 0 0; margin: 0; max-width: none; border-top-width: 1mm; }
  h2 { margin-top: .9em; }
  th, td { padding: .43em .55em; }
  dl { padding: .6em 0; }
  .excerpt { font-size: 9pt; }
  p, li { orphans: 2; widows: 2; }
}
"""


def render_html(report: dict) -> str:
    """Return an offline P1/P2 report. All visible business data comes from report."""
    customer = _text(report.get("customer"))
    checks = report.get("checks") or []
    counts = Counter(row.get("status") or "待核实" for row in checks)
    totals = "　".join(f"{counts[state]} 项{state}" for state in ("有依据", "待核实", "有冲突"))
    actions = "".join(_action(row) for row in report.get("actions") or ())
    if not actions:
        actions = '<tr><td colspan="3">未提取到明确的承诺或跟进事项，请客户经理核对原始记录。</td></tr>'
    rows = "".join(_check(row) for row in checks)
    if not rows:
        totals = "五要素尚未核查"
        rows = '<tr><td colspan="3">缺少预审记录，需人工核实。</td></tr>'
    notices = "".join("<li>" + _text(item) + "</li>" for item in report.get("warnings") or ())
    warnings = "<h2>需特别核实的事项</h2><ul>" + notices + "</ul>" if notices else ""
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{customer} · 商机预审报告（草稿）</title>
<style>{_CSS}</style>
</head>
<body><main>
<header><h1>商机预审报告</h1><span>内部草稿　待人工复核</span></header>
<dl>
<div><dt>客户名称</dt><dd>{customer}</dd></div>
<div><dt>商网编号</dt><dd>{_text(report.get("code"))}</dd></div>
<div><dt>拜访日期</dt><dd>{_text(report.get("date"))}</dd></div>
<div><dt>下次回访</dt><dd>{_text(report.get("next_visit"))}</dd></div>
</dl>
<p class="summary">{_text(report.get("summary"))}</p>
<div class="result"><span class="counts">{totals}</span><p>{_text(report.get("recommendation"))}</p></div>
{warnings}
<h2 id="actions">P1　双方承诺与跟进安排</h2>
<table aria-labelledby="actions">
<colgroup><col class="who"><col><col class="due"></colgroup>
<thead><tr><th scope="col">责任方及经办人</th><th scope="col">跟进事项及依据</th><th scope="col">约定期限</th></tr></thead>
<tbody>{actions}</tbody></table>
<h2 id="checks">P2　立项五要素预审</h2>
<table aria-labelledby="checks">
<colgroup><col class="who"><col><col class="follow"></colgroup>
<thead><tr><th scope="col">核查项目及状态</th><th scope="col">判断与原文出处</th><th scope="col">核实对象与追问</th></tr></thead>
<tbody>{rows}</tbody></table>
<footer><strong>人工复核</strong>客户经理核对原文后确认台账更新，售前顾问核实产品匹配情况。管理者逐项核实五要素，缺一不立项。</footer>
</main></body></html>
"""
