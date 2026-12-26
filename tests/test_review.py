"""Regression tests for the local checker, using generated records only."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from review import evaluate, render_html


def supported(source, text):
    return {"status": "有依据", "evidence": [{"source": source, "quote": text}]}


def example():
    quotes = {
        "buyer": "采购组牵头，由当班采购专员负责对接。",
        "need": "使用部门希望识别重复条码。",
        "fit": "试验记录显示条码校验模块能识别重复条码。",
        "budget": "本批项目经费已落实。",
        "timeline": "采购组计划第二季度下单。",
    }
    promise = "项目助理承诺本周内提交测试说明。"
    return {
        "code": "EXAMPLE-01",
        "sources": {"访谈": "\n".join([*quotes.values(), promise])},
        "checks": {key: supported("访谈", value) for key, value in quotes.items()},
        "actions": [{
            "party": "我方", "owner": "项目助理", "task": "提交测试说明",
            "due": "本周内", "evidence": [{"source": "访谈", "quote": promise}],
        }],
    }


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.packet = example()

    def replace_fact(self, key, text):
        self.packet["sources"]["补充"] = text
        self.packet["checks"][key] = supported("补充", text)
        return evaluate(self.packet)

    def test_complete_record_still_needs_human_review(self):
        result = evaluate(self.packet)
        self.assertEqual([row["status"] for row in result["checks"]], ["有依据"] * 5)
        self.assertIn("管理者复核", result["recommendation"])
        self.assertEqual(result["actions"][0]["due"], "本周内")
        self.assertEqual(result["next_visit"], "待核实")
        self.assertEqual(result["warnings"], [])

    def test_missing_fields_generate_follow_up_questions(self):
        del self.packet["checks"]["budget"]
        del self.packet["checks"]["timeline"]
        result = evaluate(self.packet)
        self.assertEqual(len(result["checks"]), 5)
        for row in result["checks"][-2:]:
            self.assertEqual(row["status"], "待核实")
            self.assertTrue(row["contact"] and row["ask"])
        self.assertIn("暂缓", result["recommendation"])

    def test_unverified_quotes_cannot_support_a_claim_or_commitment(self):
        self.packet["checks"]["need"]["evidence"] = []
        self.packet["checks"]["buyer"]["evidence"][0]["source"] = "不存在的来源"
        self.packet["checks"]["fit"]["evidence"][0]["quote"] = "已通过客户验收。"
        self.packet["actions"][0]["evidence"][0]["quote"] = "已签约。"
        result = evaluate(self.packet)
        for row in result["checks"][:3]:
            self.assertEqual(row["status"], "待核实")
            self.assertFalse(row["evidence"])
        self.assertFalse(result["actions"])
        self.assertTrue(result["warnings"])

    def test_quote_may_span_line_breaks(self):
        self.packet["sources"]["访谈"] = self.packet["sources"]["访谈"].replace(
            "重复条码", "重复\n  条码"
        )
        self.assertEqual(evaluate(self.packet)["warnings"], [])

    def test_pending_funding_is_not_available_funding(self):
        for text in ("项目预算审批中。", "项目经费尚未到位。", "本次报价已确认。"):
            with self.subTest(text=text):
                row = self.replace_fact("budget", text)["checks"][3]
                self.assertEqual(row["status"], "待核实")
                self.assertTrue(row["ask"])

    def test_test_dates_do_not_establish_purchase_dates(self):
        for text in ("下周联试。", "采购组计划下月联试后再决定是否采购。", "周三交样，招标时间未定。"):
            with self.subTest(text=text):
                row = self.replace_fact("timeline", text)["checks"][4]
                self.assertEqual(row["status"], "待核实")

    def test_conflicting_sources_remain_visible_and_block_submission(self):
        self.packet["sources"]["邮件"] = "第四季度才下单。"
        row = self.packet["checks"]["timeline"]
        row["status"] = "有冲突"
        row["evidence"].append({"source": "邮件", "quote": "第四季度才下单。"})
        result = evaluate(self.packet)
        self.assertEqual(result["checks"][4]["status"], "有冲突")
        self.assertEqual(result["checks"][4]["evidence"], row["evidence"])
        self.assertIn("暂缓", result["recommendation"])

    def test_single_quote_cannot_establish_conflict(self):
        self.packet["checks"]["budget"]["status"] = "有冲突"
        self.assertEqual(evaluate(self.packet)["checks"][3]["status"], "待核实")

    def test_missing_or_unrelated_sources_are_rejected(self):
        for sources in ({}, {"记录": "  "}, {"记录": "商网编号 EXAMPLE-02。"},
                        {"记录": {"code": "EXAMPLE-02", "text": "另一个项目。"}}):
            with self.subTest(sources=sources), self.assertRaises(ValueError):
                evaluate({**self.packet, "sources": sources})

    def test_report_treats_markup_as_plain_text(self):
        self.packet["summary"] = '<b title="备注">甲 & 乙</b>'
        self.packet["sources"]["记录"] = "需要 <测试> & 复核。"
        self.packet["checks"]["need"] = supported("记录", "需要 <测试> & 复核。")
        html = render_html(evaluate(self.packet))
        self.assertIn("&lt;b title=&quot;备注&quot;&gt;甲 &amp; 乙&lt;/b&gt;", html)
        self.assertIn("需要 &lt;测试&gt; &amp; 复核。", html)
        self.assertNotIn("<测试>", html)

    def test_command_line_accepts_utf8_and_preserves_existing_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "草稿.html"
            command = [sys.executable, "-B", "-X", "utf8", str(SCRIPTS / "review.py"),
                       "-", "--html", str(target)]
            payload = json.dumps(self.packet, ensure_ascii=False).encode("utf-8")
            result = subprocess.run(command, input=payload, capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["counts"]["有依据"], 5)
            html = target.read_text(encoding="utf-8")
            self.assertIn("提交测试说明", html)
            self.packet["summary"] = "第二次生成"
            retry = subprocess.run(command, input=json.dumps(self.packet).encode("utf-8"),
                                   capture_output=True, timeout=15)
            self.assertNotEqual(retry.returncode, 0)
            self.assertEqual(target.read_text(encoding="utf-8"), html)


if __name__ == "__main__":
    unittest.main()
