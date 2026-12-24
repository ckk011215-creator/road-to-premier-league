"""歷史回放：用同一套 bot 程式（不是另一套回測程式）逐日走一次歷史，檢查實際運行的結果。"""
import csv
import datetime as dt

from .bot import Bot, Memory
from .broker import LocalPaper
from .data import NY, History


class Clock:
    def __init__(self):
        self.t = None

    def __call__(self):
        return self.t

    def sleep(self, seconds):
        self.t += dt.timedelta(seconds=seconds)


def run(cfg, path, start="2006-01-03", end="9999", out=None, wrap=lambda broker: broker):
    """每個交易日下午 3 時 30 分（紐約時間）運行一次。傳回已完成的 Bot。"""
    st, clock = cfg["strategy"], Clock()
    feed = History(path, [*st["budgets"], st["cash_symbol"]], st["cash_symbol"])
    days = [d for d in feed.days if start <= d <= end]
    clock.t = dt.datetime.combine(dt.date.fromisoformat(days[0]), dt.time(15, 30), NY)
    bot = Bot(cfg, feed, wrap(LocalPaper(None, cfg["starting_cash"], cfg["costs"])), Memory(), notify=lambda text: None, now=clock, sleep=clock.sleep)
    for d in days:
        clock.t = dt.datetime.combine(dt.date.fromisoformat(d), dt.time(15, 30), NY)
        bot.safe_tick()
    if out:
        with open(out, "w", newline="") as f:
            csv.writer(f).writerows([("date", "equity", "nav"), *((d, *v) for d, v in bot.state["history"].items())])
    return bot


def summary(bot):
    h = bot.state["history"]
    days, nav = list(h), [v[1] for v in h.values()]
    peak = worst = 1.0
    for x in nav:
        peak = max(peak, x)
        worst = min(worst, x / peak)
    years = (dt.date.fromisoformat(days[-1]) - dt.date.fromisoformat(days[0])).days / 365.25
    fills = sum(e["event"] == "成交" for e in bot.store.events)
    grow = f"每年 {nav[-1] ** (1 / years) - 1:.2%}" if years >= 1 else f"合共 {nav[-1] - 1:+.2%}"
    return f"{days[0]} 至 {days[-1]}（{len(days)} 個交易日）\n回報：{grow}\n最大回撤：{worst - 1:.1%}\n成交：{fills} 次\n\n{bot.report()}"
