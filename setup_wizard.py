# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Guided setup for Quality on Autopilot IRAs. Safe to run again at any time.

  uv run setup_wizard.py                          walk through everything
  uv run setup_wizard.py --account traditional    set up the other IRA
  uv run setup_wizard.py --step contributions     just one step (see --help)
  uv run setup_wizard.py --check                  show what still needs attention
"""
import argparse
import shutil
import sys
from datetime import datetime, timezone
from getpass import getpass
from pathlib import Path
import json

import bot

ROOT = Path(__file__).resolve().parent
ACCOUNT = "roth"  # set by main()
REVIEW_DAYS = 130  # the default in config.example.json
QUESTIONS = {
    "reit": {
        "growing": "Is cash flow per share (FFO or AFFO) growing?",
        "dividend_covered": "Does that cash flow comfortably cover the dividend?",
        "balance_sheet_ok": "Is debt under control?",
    },
    "bdc": {
        "growing": "Is book value per share (NAV) steady or rising?",
        "dividend_covered": "Does net investment income cover the regular dividend?",
        "balance_sheet_ok": "Are bad loans (non-accruals) low, and debt under control?",
    },
}


# ---------- helpers ----------

def ask(prompt, default=""):
    return input(f"  {prompt}{f' [{default}]' if default else ''}: ").strip() or default


def ask_number(prompt, default=""):
    while True:
        text = ask(prompt, default)
        if not text:
            return None
        try:
            value = float(text.replace("%", "").replace("$", "").replace(",", ""))
            if 0 <= value < float("inf"):
                return value
        except ValueError:
            pass
        print("  Please enter a number, 0 or higher.")


def today():
    return datetime.now(timezone.utc).date()


def load():
    return bot.load_config(ACCOUNT)


def save_config(cfg):
    bot.config_path(ACCOUNT).write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")


def save_env(name, value):
    path = ROOT / ".env"
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    new = f"{name}={value}"
    kept = [new if line.split("=")[0].strip() == name else line for line in lines]
    path.write_text("\n".join(kept if new in kept else kept + [new]) + "\n", encoding="utf-8")


def create_files():
    if not (ROOT / ".env").exists():
        shutil.copy(ROOT / ".env.example", ROOT / ".env")
        print("  Created .env")
    if not bot.config_path(ACCOUNT).exists():
        # Both IRA types start from the same mix.
        cfg = json.loads((ROOT / "config.example.json").read_text(encoding="utf-8"))
        save_config({"account": ACCOUNT, **cfg})
        print(f"  Created {bot.config_path(ACCOUNT).name}")


# ---------- steps ----------

def step_mode():
    print("  paper: practice money in an Alpaca paper account. The bot places the orders.")
    print("  ticket: your real IRA at any broker. The bot writes a ticket and you place the orders.")
    while (mode := ask("Mode", bot.load_env(ROOT / ".env").get("MODE") or "paper").lower()) \
            not in ("paper", "ticket"):
        print("  Type paper or ticket.")
    save_env("MODE", mode)


def step_keys():
    print("  Create PAPER keys at https://app.alpaca.markets (switch to the paper account first).")
    print("  Both modes need them: ticket mode uses Alpaca's free prices.")
    print("  Already run another bot? Make a separate paper account for this one.")
    print("  Typing stays hidden. Press Enter to keep what you have.")
    for name, label in (("ALPACA_API_KEY", "Paper API key"), ("ALPACA_SECRET_KEY", "Paper secret key")):
        if value := getpass(f"  {label}: ").strip():
            save_env(name, value)


def step_holdings():
    path = bot.DATA / f"{ACCOUNT}_holdings.csv"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / "examples" / "holdings.example.csv", path)
    print(f"  Put your real share counts and CASH in {path}")
    print("  The numbers there now are examples. Update the file before each run.")
    ask("Press Enter when it's saved")


def step_drip():
    cfg = load()
    print("  on (default): each holding's dividends buy more of it, even if you never run the bot.")
    print("  off (power users): dividends arrive as cash, and the bot sends them to what's light or")
    print("  cheap. Only choose off if you'll run the bot regularly; otherwise the cash sits idle.")
    while (choice := ask("DRIP", "on" if cfg["drip"] else "off").lower()) not in ("on", "off"):
        print("  Type on or off.")
    cfg["drip"] = choice == "on"
    save_config(cfg)
    if (bot.load_env(ROOT / ".env").get("MODE") or "paper").lower() == "paper":
        print("  Paper accounts don't simulate dividends, so there is nothing to switch.")
    else:
        print(f"  This setting can't change your broker. Turn DRIP {choice} there too, in this IRA's")
        print("  dividend reinvestment settings (Robinhood app: Account > Menu > Investing).")
        if cfg["drip"]:
            print("  Check again after your first purchases, in case new holdings aren't included.")
    ask("Press Enter when done")


def show_weights(cfg):
    for s, w in cfg["targets"].items():
        print(f"    {s:<7}{100 * (w or 0):5.1f}%")
    group = cfg["stocks"]
    print(f"    Stocks {100 * (group['target'] or 0):5.1f}%  split like this:")
    for s, v in group["list"].items():
        print(f"      {s:<5}{100 * v['share']:3.0f}%  {v['type']}")


def step_weights():
    cfg = load()
    show_weights(cfg)
    try:
        bot.validate(cfg)
        if ask("Keep these weights? y/n", "y").lower().startswith("y"):
            return
    except bot.BotError as e:
        print(f"  These need fixing: {e}.")
    while True:
        print("  Enter percentages that add up to 100. Use 0 to leave something out.")
        for s, w in list(cfg["targets"].items()):
            cfg["targets"][s] = (ask_number(s, f"{100 * (w or 0):g}") or 0) / 100 or None
        group = cfg["stocks"]
        group["target"] = (ask_number("REITs and BDC, together", f"{100 * (group['target'] or 0):g}") or 0) / 100 or None
        try:
            bot.validate(cfg)
            break
        except bot.BotError as e:
            print(f"  Not saved: {e}. Try again.")
    save_config(cfg)


def add_tax_years(contributions, day):
    """Add each year you can still contribute for, starting from the latest limit entered."""
    added = []
    for year in bot.tax_years(day):
        if str(year) not in contributions:
            known = [int(y) for y in contributions]
            earlier = [y for y in known if y < year] or known
            source = max(earlier) if earlier else None
            limit = contributions[str(source)]["limit"] if source else None
            contributions[str(year)] = {"limit": limit, "made": None}
            added.append((year, source))
    return dict(sorted(contributions.items())), dict(added)


def step_contributions():
    cfg = load()
    print("  The yearly limit covers ALL your traditional and Roth IRAs together, at every broker.")
    print("  Rollovers don't count. For a Roth, your income must also be under the IRS limit.")
    print("  The limit can change each year, so check irs.gov. For 2026 and 2027 it is $7,500,")
    print("  or $8,600 if you're 50 or older by the end of the year.")
    cfg["contributions"], added = add_tax_years(cfg["contributions"], today())
    for year in bot.tax_years(today()):
        c = cfg["contributions"][str(year)]
        note = f"copied from {added[year]}, so check irs.gov" if added.get(year) else "check irs.gov"
        while (limit := ask_number(f"{year} limit in dollars ({note})",
                                   "" if c["limit"] is None else f"{c['limit']:g}")) is None:
            print("  The limit is needed to track what's left.")
        c["limit"] = limit
        c["made"] = ask_number(f"Contributed so far for {year}, all IRAs (Enter if unsure)",
                               "" if c["made"] is None else f"{c['made']:g}")
    save_config(cfg)


def plan_symbols(cfg):
    return [*cfg["targets"], *cfg["stocks"]["list"]]


def step_wash_sales():
    cfg = load()
    print("  If you sell something at a loss in a taxable account and buy it in any account, this IRA")
    print("  included, within 30 days before or after, you can lose that tax loss for good.")
    print("  Dividends reinvested by DRIP count as buying, in the taxable account too.")
    print("  List each holding of this plan you sold, or plan to sell, at a loss outside your IRAs.")
    print("  If what you sold tracks the same index as one of these holdings (VOO and SPYM, say),")
    print("  list that holding too, to be safe. The bot won't buy them while the 30 days last.")
    sales = cfg.get("wash_sales", [])
    kept = [x for x in sales if (today() - bot.date.fromisoformat(x["sold"])).days <= bot.WASH_SALE_DAYS]
    if len(kept) < len(sales):
        print(f"  Removed {len(sales) - len(kept)} that ended more than 30 days ago.")
    for x in kept:
        print(f"    {x['symbol']}  loss sale {x['sold']}")
    while symbol := ask("Symbol to add (Enter when done)").upper():
        if symbol not in plan_symbols(cfg):
            print(f"  {symbol} isn't in this plan, so the bot never buys it anyway.")
            continue
        sold = ask("Date of the loss sale, YYYY-MM-DD (a future date for a planned sale)", today().isoformat())
        try:
            bot.date.fromisoformat(sold)
        except ValueError:
            print("  Use a date like 2026-12-01.")
            continue
        kept.append({"symbol": symbol, "sold": sold})
    cfg["wash_sales"] = kept
    save_config(cfg)


def step_amount():
    cfg = load()
    print("  By default each run invests all the cash in the account except a small buffer")
    print(f"  (${cfg['cash_buffer']:g}). Set a limit to spread large deposits over several runs. 0 means no limit.")
    amount = ask_number("Limit per run in dollars", f"{cfg['max_per_run'] or 0:g}")
    cfg["max_per_run"] = amount or None
    save_config(cfg)


def step_valuations():
    cfg = load()
    print("  For each holding, compare today's figure with its own 5- or 10-year average.")
    print("  Take every P/E from ONE source, all the same kind (such as forward 12-month). Sources can")
    print("  differ by 20% on the same day, which makes a fund look cheap when it isn't.")
    source = ""
    print("  Use pe for broad funds, yield for dividend funds, REITs and BDCs. Enter skips a holding.")
    for s in [*cfg["targets"], *cfg["stocks"]["list"]]:
        v = cfg["valuations"].get(s)
        now = "nothing entered"
        if v:
            kind = "pe" if "pe" in v else "yield"
            now = f"{kind} {v[kind]} vs normal {v['normal_' + kind]}, dated {v['as_of']}"
        kind = ask(f"{s} ({now}) - pe, yield or Enter to skip").lower()
        if kind not in ("pe", "yield"):
            continue
        current, normal = ask_number(f"{s} {kind} today"), ask_number(f"{s} average {kind}")
        if not current or not normal:
            print("  Skipped: both numbers are needed.")
            continue
        source = ask("Source", source)
        cfg["valuations"][s] = {kind: current, f"normal_{kind}": normal,
                                "as_of": today().isoformat(), "source": source}
        save_config(cfg)


def step_picks():
    cfg, universe = load(), bot.load_universe()
    picks = cfg["stocks"]["list"]
    age = (today() - bot.date.fromisoformat(universe["screened"])).days
    print(f"  One company per type. These were screened with {universe['quarter']} reports, {age} days ago.")
    if age > cfg["stocks"]["review_max_age_days"]:
        print("  That screen is OLD. Check the latest reports before choosing.")
    print("  Passing the screen isn't a recommendation, and you still review your pick yourself.")
    for symbol, pick in list(picks.items()):
        candidates = universe["types"].get(pick["type"], {"candidates": {}})["candidates"]
        print(f"\n  {pick['type']} (now {symbol})")
        for s, c in candidates.items():
            failed = [n for n in bot.REVIEW_CHECKS if c[n] is False]
            result = "FAILED" if failed else "passed" if bot.passed_screen(c) else "incomplete"
            print(f"    {s:<5}{result:<11}{c['name']}: {c['facts']}")
        if not set(candidates) - {symbol}:
            print("    No alternative screened yet.")
            continue
        while (choice := ask("Your pick", symbol).upper()) not in (symbol, *candidates):
            print(f"  Choose from {', '.join(candidates)}.")
        if choice != symbol:
            # A new company needs its own review, so nothing carries over.
            new = {**pick, **dict.fromkeys(("reviewed", *bot.REVIEW_CHECKS))}
            picks = {choice if s == symbol else s: new if s == symbol else v for s, v in picks.items()}
            cfg["stocks"]["list"] = picks
            save_config(cfg)
            print(f"  Switched to {choice}. Any {symbol} you own isn't sold; it counts toward this slot.")


def step_reviews():
    cfg = load()
    universe = bot.load_universe()
    print("  Single stocks are only bought after you check their latest quarterly report.")
    print("  Answer y or n. Press Enter to skip a company; it won't be bought until reviewed.")
    for s, review in cfg["stocks"]["list"].items():
        print(f"  {s} ({review['type']})")
        screened = universe["types"].get(review["type"], {"candidates": {}})["candidates"].get(s)
        if screened:
            print(f"    {universe['quarter']}: {screened['facts']}\n    {screened['source']}")
        answers = {}
        for name, question in QUESTIONS[review["kind"]].items():
            answer = ask(question + " y/n").lower()
            if answer not in ("y", "yes", "n", "no"):
                break
            answers[name] = answer.startswith("y")
        if len(answers) == len(bot.REVIEW_CHECKS):
            review.update(answers, reviewed=today().isoformat())
            save_config(cfg)
        else:
            print(f"  Skipped {s}.")


# ---------- check ----------

def check():
    """Print what's ready and what isn't. Returns the number of blocking problems."""
    problems = 0

    def line(passed, label, fix=""):
        nonlocal problems
        problems += not passed
        print(f"  [{'ok' if passed else 'fix'}]  {label}" + (f"\n         -> {fix}" if not passed and fix else ""))

    try:
        cfg = load()
        bot.validate(cfg)
        line(True, "weights add up to 100%")
    except (bot.BotError, ValueError, KeyError) as e:
        line(False, str(e), "uv run setup_wizard.py --step weights")
        return problems
    env = bot.load_env(ROOT / ".env")
    funds, stocks = bot.base_weights(cfg)
    try:
        api = bot.connect(env, ACCOUNT)
        alpaca = api.alpaca if isinstance(api, bot.HoldingsFile) else api
        alpaca.prices(list({**funds, **stocks}))
        line(True, "Alpaca keys and prices work")
        if alpaca is api:
            others = set(api.snapshot([])["holdings"]) - set(funds) - set(cfg["stocks"]["list"]) - {
                s for t in bot.load_universe()["types"].values() for s in t["candidates"]}
            if others:
                print(f"  [note] this paper account also holds {', '.join(sorted(others))}. If another bot\n"
                      "         uses it, give this one its own paper account: they would share cash.")
        else:
            api.snapshot([*funds, *stocks])
            line(True, "holdings file is readable and fresh")
    except (bot.BotError, ValueError, KeyError) as e:
        line(False, str(e), "uv run setup_wizard.py --step keys (or --step holdings)")
    cheap, skipped = bot.cheapness(cfg["valuations"], [*funds, *stocks], cfg["valuation_max_age_days"], today())
    for s, why in skipped.items():
        print(f"  [note] {s}: {why}, so no valuation lean")
    if bot.mixed_sources(cfg["valuations"], cheap):
        print("  [note] P/E figures come from different sources, so the lean may be misleading")
    group = cfg["stocks"]
    for s in stocks:
        if why := bot.review_problem(group["list"][s], group["review_max_age_days"], today()):
            print(f"  [note] {s} won't be bought: {why}")
    if group["review_max_age_days"] < REVIEW_DAYS:
        print(f"  [note] reviews expire after {group['review_max_age_days']} days. The year-end report can come more\n"
              f"         than that after the third-quarter one; {REVIEW_DAYS} is the new default (review_max_age_days)")
    for s, until in bot.wash_sale_blocks(cfg.get("wash_sales", []), [*funds, *stocks], today()).items():
        print(f"  [note] {s} won't be bought through {until}: wash sale window. Turn off DRIP for it until then.")
    for text in bot.contribution_lines(cfg, today()):
        print(f"  [note] {text}")
    print(f"\n  {'Ready.' if not problems else f'{problems} to fix.'}")
    return problems


STEPS = {"mode": ("Practice or real", step_mode), "keys": ("Alpaca paper keys", step_keys),
         "holdings": ("Your IRA's holdings", step_holdings),
         "weights": ("Target weights", step_weights),
         "contributions": ("Contribution limit", step_contributions),
         "wash_sales": ("Losses in a taxable account (wash sales)", step_wash_sales),
         "drip": ("Dividend reinvestment (DRIP)", step_drip),
         "amount": ("Limit per run (optional)", step_amount), "valuations": ("Valuations (monthly)", step_valuations),
         "picks": ("REIT and BDC picks", step_picks),
         "reviews": ("REIT and BDC reviews (quarterly)", step_reviews)}


def main():
    global ACCOUNT
    p = argparse.ArgumentParser(description="Guided setup for Quality on Autopilot IRAs")
    p.add_argument("--account", choices=bot.ACCOUNTS, help="which IRA (default: ACCOUNT in .env)")
    p.add_argument("--step", choices=STEPS, help="run one step only")
    p.add_argument("--check", action="store_true", help="show what still needs attention")
    args = p.parse_args()
    ACCOUNT = bot.pick_account(bot.load_env(ROOT / ".env"), args.account)
    if args.check:
        return 1 if check() else 0
    if not args.step and not args.account:
        print("\nWhich IRA are you setting up? You can add the other one later.")
        while (ACCOUNT := ask("roth or traditional", ACCOUNT).lower()) not in bot.ACCOUNTS:
            print("  Type roth or traditional.")
    create_files()
    if args.step:
        STEPS[args.step][1]()
        return 0
    save_env("ACCOUNT", ACCOUNT)
    print(f"\n{ACCOUNT.title()} IRA setup. Nothing here places an order. Ctrl+C stops; finished steps are saved.")
    for name, (title, step) in STEPS.items():
        if name == "holdings" and bot.load_env(ROOT / ".env").get("MODE") != "ticket":
            continue
        print(f"\n== {title} ==")
        step()
    print("\nSetup check")
    if check():
        return 1
    print("\nSample plan for a pretend $500 contribution")
    result = bot.main(["--account", ACCOUNT, "--simulate", "500"])
    print("\nNext: uv run bot.py shows your real plan. See docs/SCHEDULE.md for how often to run it.")
    return result


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nStopped. Finished steps are saved; run it again to continue.")
    except bot.BotError as e:
        sys.exit(f"STOPPED: {e}")
