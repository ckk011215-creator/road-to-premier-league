"""指令入口：python -m safebot {run,status,stop,resume,replay}"""
import argparse
import contextlib
import datetime as dt
import glob
import json
import os
import sys
import time

from . import config, data, replay
from .bot import Bot, Store, webhook
from .broker import Alpaca, BrokerError, LocalPaper

HOME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@contextlib.contextmanager
def lock(folder):
    """同一時間只容許一個 bot 運行；程式結束或當機時系統會自動解鎖。"""
    f = open(os.path.join(folder, "lock"), "a+")
    try:
        try:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except ImportError:
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        f.close()
        raise SystemExit("另一個 SafeBot 正在運行，今次不啟動。") from None
    try:
        yield
    finally:
        f.close()


def paper_days(root):
    """模擬盤紀錄最多的一個戶口，累積了多少個交易日。"""
    days = [0]
    for p in glob.glob(os.path.join(root, "paper-*", "state.json")):
        with open(p, encoding="utf-8") as f:
            s = json.load(f)
        days.append(0 if s["halted"] else len(s["history"]))
    return max(days)


def build(cfg, root):
    keys = os.environ.get("APCA_API_KEY_ID", ""), os.environ.get("APCA_API_SECRET_KEY", "")
    if ("alpaca" in cfg["data"] or cfg["broker"] == "alpaca") and not all(keys):
        raise config.ConfigError("使用 Alpaca 需要先設定環境變數 APCA_API_KEY_ID 及 APCA_API_SECRET_KEY")
    live = cfg["mode"] == "live"
    if live and paper_days(root) < config.MIN_PAPER_DAYS:
        raise config.ConfigError(f"模擬盤紀錄只有 {paper_days(root)} 個交易日，未夠 {config.MIN_PAPER_DAYS} 日，拒絕使用真錢")
    store = Store(os.path.join(root, f"{cfg['mode']}-{cfg['broker']}"))
    alpaca = Alpaca(*keys, live=live)
    feeds = [data.Yahoo() if d == "yahoo" else data.AlpacaData(alpaca.headers, alpaca.url) for d in cfg["data"]]
    broker = alpaca if cfg["broker"] == "alpaca" else LocalPaper(os.path.join(store.folder, "account.json"), cfg["starting_cash"], cfg["costs"], cfg["dividend_tax"])
    return Bot(cfg, data.Checked(feeds), broker, store)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="safebot", description="保守、只做多的自動交易 bot。預設為模擬盤，不涉及真錢。")
    ap.add_argument("--config", default=os.path.join(HOME, "config.json"))
    ap.add_argument("--state", default=os.path.join(HOME, "state"), help="存放狀態及流水帳的資料夾")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run", help="執行一次；加 --loop 則 24 小時不停監察")
    p.add_argument("--loop", action="store_true")
    sub.add_parser("status", help="顯示現況（只看紀錄，不連網、不落單）")
    p = sub.add_parser("stop", help="停止交易；加 --sell 則在下次開市時賣出所有風險資產")
    p.add_argument("--sell", action="store_true")
    sub.add_parser("resume", help="檢查過問題之後，恢復交易")
    p = sub.add_parser("replay", help="用歷史數據由頭到尾運行同一套 bot 程式")
    p.add_argument("--data", required=True, help="research/fetch_data.py 產生的 etf.csv")
    p.add_argument("--start", default="2006-01-03")
    p.add_argument("--end", default="9999")
    p.add_argument("--out", help="把每日淨值寫成 CSV")
    a = ap.parse_args(argv)
    try:
        cfg = config.load(a.config)
        if a.cmd == "replay":
            return print(replay.summary(replay.run(cfg, a.data, a.start, a.end, a.out)))
        bot = build(cfg, a.state)
        if a.cmd == "status":
            return print(bot.report())
        with lock(bot.store.folder):
            bot.state = bot.store.load() or bot.state
            if a.cmd == "stop":
                bot.state["halted"] = bot.state["halted"] or f"{dt.date.today()} 由使用者停止"
                bot.state["liquidate"] = bot.state["liquidate"] or a.sell
                bot.save()
                return print("已停止交易。" + ("下次開市執行 run 時會賣出所有風險資產。" if a.sell else "現有持倉不變。"))
            if a.cmd == "resume":
                bot.state.update(halted="", paused="", liquidate=False, peak=bot.state["nav"], day_open=bot.state["nav"], errors=0)
                bot.save()
                return print("已恢復交易，回撤由現在的淨值重新計起。")
            while True:
                t = time.time()
                print(f"{dt.datetime.now():%Y-%m-%d %H:%M} {bot.safe_tick()}", flush=True)
                if not a.loop:
                    return print(bot.report())
                hour = dt.datetime.now(data.NY)
                busy = hour.weekday() < 5 and 9 <= hour.hour <= 16
                time.sleep(max(5, (900 if busy else 3600) - (time.time() - t)))  # 開市每 15 分鐘，其他時間每小時
    except (config.ConfigError, BrokerError) as e:
        webhook(f"[SafeBot] 未能啟動：{e}")
        return 1
    except KeyboardInterrupt:
        return print("已停止監察。持倉不變。")


if __name__ == "__main__":
    sys.exit(main())
