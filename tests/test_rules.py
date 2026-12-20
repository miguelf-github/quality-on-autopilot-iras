# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Tests for the money rules and setup. No network or keys needed.

Run:  uv run tests/test_rules.py
"""
import copy
import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
import bot
import setup_wizard as wizard

TODAY = datetime.now(timezone.utc).date()
DEFAULT = {"account": "roth", **json.loads((REPO / "config.example.json").read_text(encoding="utf-8"))}
PASS = {"reviewed": TODAY.isoformat(), **dict.fromkeys(bot.REVIEW_CHECKS, True)}


def config(reviewed=True, **changes):
    cfg = {**copy.deepcopy(DEFAULT), "valuations": {}, **changes}
    if reviewed:
        for v in cfg["stocks"]["list"].values():
            v.update(PASS)
    return cfg


class FakeApi(bot.Alpaca):
    base = bot.PAPER_URL

    def __init__(self, cash="1000", is_open=True, open_orders=(), holdings=None):
        self.cash, self.is_open, self.open_orders = cash, is_open, list(open_orders)
        self.held, self.sent = holdings or {}, []

    def call(self, path, body=None, **params):
        if body:
            self.sent.append(body)
            return {"id": "x"}
        return {"/v2/account": {"cash": self.cash, "buying_power": "99999"},
                "/v2/positions": [{"symbol": s, "market_value": v} for s, v in self.held.items()],
                "/v2/orders": self.open_orders, "/v2/clock": {"is_open": self.is_open}}[path]


def go(api, cfg, execute=True, **kw):
    lines = []
    with mock.patch.object(bot, "log"):
        bot.run(cfg, api, execute, out=lambda x="": lines.append(str(x)), **kw)
    return "\n".join(lines)


def bought(api):
    return {o["symbol"]: float(o["notional"]) for o in api.sent}


class Tests(unittest.TestCase):
    def test_default_mix(self):
        bot.validate(DEFAULT)
        funds, stocks = bot.base_weights(DEFAULT)
        self.assertEqual(funds, {"SPYM": .25, "SCHD": .20, "QQQM": .10, "VIG": .15, "AVUV": .10, "ENFR": .05})
        self.assertAlmostEqual(sum(stocks.values()), .15)
        self.assertIsNone(DEFAULT["max_per_run"])
        self.assertIs(DEFAULT["drip"], True)

    def test_only_paper_orders_are_possible(self):
        self.assertNotIn("https://api.alpaca.markets", (REPO / "bot.py").read_text(encoding="utf-8"))
        self.assertEqual(bot.Alpaca({"ALPACA_API_KEY": "k", "ALPACA_SECRET_KEY": "s"}).base, bot.PAPER_URL)

    def test_first_buy_follows_targets(self):
        api = FakeApi(cash="1005")
        go(api, config())
        got = bought(api)
        self.assertAlmostEqual(got["SPYM"], 250, delta=.02)
        self.assertAlmostEqual(got["O"], 45, delta=.02)
        self.assertAlmostEqual(sum(got.values()), 1000, delta=.12)
        self.assertEqual({o["side"] for o in api.sent}, {"buy"})

    def test_unreviewed_or_failed_stocks_are_not_bought(self):
        api = FakeApi()
        go(api, config(reviewed=False))
        self.assertEqual(set(bought(api)), set(DEFAULT["targets"]))
        self.assertAlmostEqual(sum(bought(api).values()), 995, delta=.1)
        cfg = config()
        cfg["stocks"]["list"]["MAIN"]["dividend_covered"] = False
        cfg["stocks"]["list"]["O"]["reviewed"] = "2020-01-01"
        api = FakeApi()
        go(api, cfg)
        self.assertFalse({"MAIN", "O"} & set(bought(api)))
        self.assertAlmostEqual(bought(api)["MAA"], 995 * .03, delta=.05)  # doesn't inherit their share

    def test_cap_holds_even_when_a_stock_looks_very_cheap(self):
        v = {"yield": 12, "normal_yield": 4, "as_of": TODAY.isoformat()}
        cfg = config(valuations={"O": v, "SPYM": {"pe": 20, "normal_pe": 20, "as_of": TODAY.isoformat()}})
        api = FakeApi(cash="1005")
        go(api, cfg)
        self.assertLessEqual(bought(api)["O"], 50.01)
        self.assertGreater(bought(api)["O"], 45)

    def test_old_or_future_valuations(self):
        old = {"SPYM": {"pe": 1, "normal_pe": 2, "as_of": "2020-01-01"}}
        self.assertEqual(bot.cheapness(old, ["SPYM"], 45, TODAY)[0], {})
        with self.assertRaises(bot.BotError):
            bot.cheapness({"SPYM": {"pe": 1, "normal_pe": 2, "as_of": "2999-01-01"}}, ["SPYM"], 45, TODAY)

    def test_bad_weights_are_refused(self):
        for change in ({"SPYM": .5}, {"SPYM": -.1}):
            cfg = config()
            cfg["targets"].update(change)
            with self.assertRaises(bot.BotError):
                go(FakeApi(), cfg)
        cfg = config()
        cfg["stocks"]["target"], cfg["targets"]["SPYM"] = .20, .20  # O would be 6%
        with self.assertRaisesRegex(bot.BotError, "more than 5%"):
            go(FakeApi(), cfg)

    def test_rebalance_sells_only_what_is_far_above_target(self):
        base = {s: w * 10000 for s, w in {**bot.base_weights(DEFAULT)[0], **bot.base_weights(DEFAULT)[1]}.items()}
        slightly = {**base, "QQQM": base["QQQM"] * 1.1}
        far = {**base, "QQQM": base["QQQM"] * 2}
        for holdings, rebalance, sells in ((slightly, True, False), (far, False, False), (far, True, True)):
            api = FakeApi(cash="5", holdings=holdings)
            go(api, config(), rebalance=rebalance)
            self.assertEqual([o["symbol"] for o in api.sent if o["side"] == "sell"], ["QQQM"] if sells else [])
            if sells:  # back to target, and no buys until the sells fill
                self.assertAlmostEqual(2000 - float(api.sent[0]["notional"]), 11000 * .10, delta=.02)
                self.assertEqual(len(api.sent), 1)

    def test_safety_stops(self):
        for api in (FakeApi(is_open=False), FakeApi(open_orders=[{"symbol": "SPYM"}])):
            with self.assertRaises(bot.BotError):
                go(api, config())
            self.assertEqual(api.sent, [])
        for cash in ("-50", "0", "5"):  # never borrows
            api = FakeApi(cash=cash)
            go(api, config())
            self.assertEqual(api.sent, [])
        api = FakeApi()
        go(api, config(), execute=False)
        go(api, config(), execute=False, simulate=500)
        self.assertEqual(api.sent, [])

    def test_universe_matches_the_default_picks(self):
        universe = bot.load_universe()
        symbols = [s for t in universe["types"].values() for s in t["candidates"]]
        self.assertEqual(len(symbols), len(set(symbols)))
        for s, pick in DEFAULT["stocks"]["list"].items():
            kind = universe["types"][pick["type"]]
            self.assertIn(s, kind["candidates"])
            self.assertEqual(kind["kind"], pick["kind"])
        for t in universe["types"].values():
            for c in t["candidates"].values():
                self.assertTrue(c["facts"] and c["source"].startswith("https://"))
                self.assertTrue(all(c[n] in (True, False, None) for n in bot.REVIEW_CHECKS))

    def test_being_in_the_universe_is_not_a_review(self):
        cfg = config(reviewed=False)
        api = FakeApi()
        go(api, cfg)
        self.assertNotIn("O", bought(api))

    def swapped(self):
        cfg = config()
        cfg["stocks"]["list"]["NNN"] = cfg["stocks"]["list"].pop("O")
        return cfg

    def test_old_pick_fills_the_new_picks_slot(self):
        base = {s: w * 10000 for group in bot.base_weights(DEFAULT) for s, w in group.items()}
        api = FakeApi(cash="1005", holdings=base)
        text = go(api, self.swapped())
        self.assertAlmostEqual(bought(api)["NNN"], 45, delta=.05)  # not a second full position
        self.assertNotIn("O", bought(api))
        self.assertIn("O: your $450.00 counts toward NNN", text)

    def test_rebalance_never_sells_the_old_pick_or_more_than_owned(self):
        base = {s: w * 10000 for group in bot.base_weights(DEFAULT) for s, w in group.items()}
        for nnn, sells in ((0, []), (30, ["NNN"])):
            api = FakeApi(cash="5", holdings={**base, "O": 2000, **({"NNN": nnn} if nnn else {})})
            go(api, self.swapped(), rebalance=True)
            sold = {o["symbol"]: float(o["notional"]) for o in api.sent if o["side"] == "sell"}
            self.assertEqual(list(sold), sells)
            self.assertLessEqual(sold.get("NNN", 0), 30)

    def test_failed_pick_names_only_alternatives_that_passed(self):
        cfg = config()
        cfg["stocks"]["list"]["MAIN"]["growing"] = False
        text = go(FakeApi(), cfg)
        self.assertRegex(text, r"NOT BUYING MAIN: failed growing\n  Same type.*: HTGC \(")

    def test_ignored_holdings_are_reported(self):
        cfg = config()
        cfg["stocks"]["list"]["MAA"]["growing"] = False
        self.assertNotIn("Ignoring", go(FakeApi(holdings={"SPYM": 100, "NNN": 30}), cfg))  # NNN counts as O
        text = go(FakeApi(holdings={"SPYM": 100, "NNN": 30, "MAA": 20, "OLD": 50}), cfg)
        self.assertIn("Ignoring $70.00 outside this plan, which NOW% leaves out: OLD $50.00, MAA $20.00", text)

    def test_unpriced_outside_holding_does_not_stop_the_run(self):
        def prices(symbols):
            if "NLCP" in symbols:
                raise bot.BotError("no price")
            return {s: 10.0 for s in symbols}
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "h.csv"
            path.write_text("symbol,quantity\nCASH,9\nSPYM,1\nOLD,2\nNLCP,3\n")
            text = go(bot.HoldingsFile(path, mock.Mock(prices=prices)), config(), execute=False, simulate=100)
        self.assertIn("Ignoring $20.00 outside this plan, which NOW% leaves out: OLD $20.00, NLCP (no price)", text)

    def test_environment_variables_work_without_a_line_in_env(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.dict("os.environ", {"ALPACA_API_KEY": "real", "UNRELATED": "x"}):
            path = Path(d) / ".env"
            self.assertEqual(bot.load_env(path)["ALPACA_API_KEY"], "real")
            path.write_text("ALPACA_API_KEY=file\nMODE=ticket\n")
            env = bot.load_env(path)
            self.assertEqual((env["ALPACA_API_KEY"], env["MODE"]), ("real", "ticket"))
            self.assertNotIn("UNRELATED", env)

    def test_example_has_no_valuations_to_copy(self):
        example = json.loads((REPO / "config.example.json").read_text(encoding="utf-8"))
        self.assertEqual(set(example["valuations"].values()), {None})

    def test_mixed_pe_sources_are_flagged(self):
        day = TODAY.isoformat()
        def warned(a, b):
            v = {"SPYM": {"pe": 17, "normal_pe": 19, "as_of": day, "source": a},
                 "QQQM": {"pe": 17, "normal_pe": 23, "as_of": day, "source": b},
                 "SCHD": {"yield": 3, "normal_yield": 3, "as_of": day, "source": "other"}}
            return "CHECK VALUATIONS" in go(FakeApi(), config(valuations=v))
        self.assertFalse(warned("FactSet", "factset "))
        self.assertTrue(warned("FactSet", "Nasdaq"))
        self.assertTrue(warned("FactSet", ""))

    def test_optional_limit(self):
        api = FakeApi(cash="2005")
        self.assertIn("$1,500.00 is waiting", go(api, config(max_per_run=500)))
        self.assertAlmostEqual(sum(bought(api).values()), 500, delta=.12)

    def test_contribution_tracker(self):
        def lines(made, day, limit=7500):
            c = {"limit": limit, "made": made}
            return " ".join(bot.contribution_lines({"contributions": {"2026": c, "2027": c}}, day))
        self.assertIn("$500 left", lines(7000, date(2026, 12, 1)))
        self.assertIn("$100 OVER", lines(7600, date(2026, 12, 1)))
        self.assertIn("not entered", lines(None, date(2026, 12, 1)))
        self.assertIn("2026", lines(0, date(2027, 4, 15)))
        self.assertNotIn("2026", lines(0, date(2027, 4, 16)))

    def test_ticket_mode(self):
        prices = mock.Mock()
        prices.prices.side_effect = lambda symbols: {s: 10.0 for s in symbols}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(bot, "DATA", Path(d)):
            path = Path(d) / "roth_holdings.csv"
            path.write_text("symbol,quantity\nCASH,105\nQQQM,100\nSPYM,10\nNVDA,5\n")
            api = bot.HoldingsFile(path, prices)
            with self.assertRaises(bot.BotError):
                go(api, config(), execute=True)
            go(api, config(), execute=False, rebalance=True)
            rows = next(Path(d).glob("orders/roth_ticket_*.csv")).read_text().splitlines()
            self.assertTrue(rows[1].startswith("1,sell,QQQM,"))
            self.assertTrue(all(r.startswith("2,buy,") for r in rows[2:]) and len(rows) > 2)
            self.assertNotIn("NVDA", "".join(rows))
            sells = float(rows[1].split(",")[3])
            self.assertAlmostEqual(sum(float(r.split(",")[3]) for r in rows[2:]), 100 + sells, delta=.15)
            old = datetime.now(timezone.utc).timestamp() - 90000
            os.utime(path, (old, old))
            with self.assertRaisesRegex(bot.BotError, "hours ago"):
                go(api, config(), execute=False)

    def test_wizard_saves_each_account_separately(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name in (".env.example", "config.example.json", "universe.json"):
                (root / name).write_text((REPO / name).read_text(encoding="utf-8"), encoding="utf-8")
            with mock.patch.object(bot, "ROOT", root), mock.patch.object(wizard, "ROOT", root), \
                    mock.patch("builtins.print"), mock.patch("builtins.input") as answers:
                def answer(*replies):
                    answers.side_effect = replies
                with mock.patch.object(wizard, "ACCOUNT", "roth"):
                    wizard.create_files()
                    years = [str(y) for y in bot.tax_years(TODAY)]
                    answer(*[x for _ in years for x in ("", "7000")])
                    wizard.step_contributions()
                    answer(*["y"] * 3, "y", "n", "y", *[""] * 3)
                    wizard.step_reviews()
                    answer("nope", "nnn", "", "", "psa")  # keep the BDC and apartments
                    wizard.step_picks()
                    answer("off", "")
                    wizard.step_drip()
                with mock.patch.object(wizard, "ACCOUNT", "traditional"):
                    wizard.create_files()
                    self.assertEqual(wizard.load(), {**DEFAULT, "account": "traditional"})
                    answer("n", *"50 0 0 0 0 0 10".split(), *"40 30 10 5 0 0 15".split())
                    wizard.step_weights()
                roth, trad = bot.load_config("roth"), bot.load_config("traditional")
            self.assertEqual(roth["contributions"][years[0]]["made"], 7000)
            picks = roth["stocks"]["list"]
            self.assertEqual(list(picks), ["NNN", "MAIN", "MAA", "VICI", "PSA"])
            self.assertEqual((picks["NNN"]["share"], picks["NNN"]["type"]), (.3, "Net lease"))
            self.assertEqual(bot.review_problem(picks["NNN"], 130, TODAY), "not reviewed yet")
            self.assertIn("dividend_covered", bot.review_problem(roth["stocks"]["list"]["MAIN"], 130, TODAY))
            self.assertIs(roth["drip"], False)
            self.assertEqual(roth["targets"]["SPYM"], .25)
            self.assertEqual((trad["targets"]["SPYM"], trad["targets"]["AVUV"], trad["drip"]), (.4, None, True))

    def test_wash_sale_window(self):
        def blocks(days_from_sale, symbol="schd"):
            sold = (TODAY - timedelta(days=days_from_sale)).isoformat()
            return bot.wash_sale_blocks([{"symbol": symbol, "sold": sold}], ["SPYM", "SCHD"], TODAY)
        for days in (-30, -1, 0, 10, 30):  # 30 days before (a planned sale) to 30 days after
            self.assertIn("SCHD", blocks(days), days)
        for days in (-31, 31):
            self.assertEqual(blocks(days), {}, days)
        self.assertEqual(blocks(10)["SCHD"], TODAY + timedelta(days=20))
        self.assertEqual(blocks(10, symbol="VOO"), {})  # not in the plan

    def test_wash_sale_blocks_buys_but_not_the_rest_of_the_plan(self):
        sold = (TODAY - timedelta(days=10)).isoformat()
        cfg = config(wash_sales=[{"symbol": "SCHD", "sold": sold}])
        api = FakeApi(cash="1005", holdings={"SCHD": 100})
        text = go(api, cfg)
        self.assertNotIn("SCHD", bought(api))
        self.assertAlmostEqual(sum(bought(api).values()), 1000, delta=.12)  # its share goes elsewhere
        self.assertIn(f"NOT BUYING SCHD until {TODAY + timedelta(days=21)}", text)
        self.assertIn("turn it off", text)
        self.assertRegex(text, r"SCHD\s+100\.0\s+20\.0")  # still counted and still has its target
        old = (TODAY - timedelta(days=31)).isoformat()
        api = FakeApi(cash="1005")
        self.assertNotIn("wash sale", go(api, config(wash_sales=[{"symbol": "SCHD", "sold": old}])))
        self.assertIn("SCHD", bought(api))

    def test_wash_sale_entries_are_checked(self):
        for bad in ({"symbol": "SCHD"}, {"symbol": "SCHD", "sold": "12/01/2026"}, {"symbol": "", "sold": "2026-12-01"}):
            with self.assertRaisesRegex(bot.BotError, "wash_sales"):
                bot.validate(config(wash_sales=[bad]))
        bot.validate({k: v for k, v in config().items() if k != "wash_sales"})  # older configs still work

    def test_wizard_wash_sales_step(self):
        old, recent = (TODAY - timedelta(days=40)).isoformat(), (TODAY - timedelta(days=5)).isoformat()
        cfg = config(wash_sales=[{"symbol": "QQQM", "sold": old}, {"symbol": "SCHD", "sold": recent}])
        planned = (TODAY + timedelta(days=10)).isoformat()
        answers = ["voo", "avuv", "soon", "avuv", planned, ""]  # VOO isn't in the plan; one bad date
        with mock.patch.object(wizard, "load", return_value=cfg), mock.patch.object(wizard, "save_config"), \
                mock.patch("builtins.print"), mock.patch("builtins.input", side_effect=answers):
            wizard.step_wash_sales()
        self.assertEqual(cfg["wash_sales"], [{"symbol": "SCHD", "sold": recent}, {"symbol": "AVUV", "sold": planned}])

    def test_allocate_with_everything_skipped_or_above_target(self):
        self.assertEqual(bot.allocate(100, {}, {"A": .5, "B": .5}, skip={"A", "B"}), {})
        got = bot.allocate(100, {"A": 0, "B": 1000}, {"A": .9, "B": .1}, skip={"A"})
        self.assertEqual(got, {"B": 100})

    def test_wizard_adds_missing_years_from_the_last_limit(self):
        add = wizard.add_tax_years
        years, added = add({"2026": {"limit": 7500, "made": 7000}}, date(2028, 2, 1))
        self.assertEqual(list(years), ["2026", "2027", "2028"])
        self.assertEqual((years["2028"], added), ({"limit": 7500, "made": None}, {2027: 2026, 2028: 2027}))
        years, added = add({"2026": {"limit": 8600, "made": 0}, "2027": {"limit": 8600, "made": 0}}, date(2028, 5, 1))
        self.assertEqual((list(years), added), (["2026", "2027", "2028"], {2028: 2027}))
        self.assertEqual(add({}, date(2028, 5, 1))[0], {"2028": {"limit": None, "made": None}})
        cfg = config()
        with mock.patch.object(wizard, "today", return_value=date(2028, 2, 1)), \
                mock.patch.object(wizard, "load", return_value=cfg), mock.patch.object(wizard, "save_config"), \
                mock.patch("builtins.print"), mock.patch("builtins.input", side_effect=["", "6000", "8000", "250"]):
            wizard.step_contributions()
        self.assertEqual(cfg["contributions"]["2027"], {"limit": 7500, "made": 6000})
        self.assertEqual(cfg["contributions"]["2028"], {"limit": 8000, "made": 250})
        text = " ".join(bot.contribution_lines(cfg, date(2028, 2, 1)))
        self.assertNotIn("not entered", text)
        self.assertIn("$7,750 left", text)

    def test_review_window_spans_the_year_end_report(self):
        self.assertEqual(DEFAULT["stocks"]["review_max_age_days"], 130)
        q3 = {"reviewed": "2026-11-01", **dict.fromkeys(bot.REVIEW_CHECKS, True)}
        self.assertIsNone(bot.review_problem(q3, 130, date(2027, 3, 5)))  # 10-K filed late Feb
        self.assertEqual(bot.review_problem(q3, 130, date(2027, 3, 12)), "review is 131 days old")


if __name__ == "__main__":
    unittest.main()
