#!/usr/bin/env python3
"""官方數據包擴充：個股成交資料（上市＋上櫃），ETF 與股票成交值各前 10 大（川陣 2026/12/17 決定）。

來源（只認官方）：
  上市  TWSE OpenAPI STOCK_DAY_ALL
        https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL
  上櫃  TPEx OpenAPI 上櫃股票每日收盤行情
        https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes
        OpenAPI 失敗或日期不符時，改走櫃買官網同一份報表的 JSON 入口（v3 第五條 1.「換官方另一條路」）：
        https://www.tpex.org.tw/web/stock/aftertrading/daily_close_quotes/stk_quote_result.php?l=zh-tw&d=民國年/MM/DD&o=json

欄位：市場、代號、名稱、類別、收盤價、漲跌價差、成交股數、成交金額（元，另附億供閱讀）。
規則：
  - 資料日期（Date 欄，民國年換算）必須等於目標交易日，否則該市場標「不能」並寫原因。
  - 舊快照一律不用；不推估、不補值。
  - 每次請求記錄網址、抓取時間（Asia/Taipei）、HTTP 狀態碼、重試次數；取不到狀態碼寫「未取得」。

用法：
  python3 tools/fetch_stock_trades.py                 # 目標日＝今天（台北時間）
  python3 tools/fetch_stock_trades.py --date 2026-12-16
  python3 tools/fetch_stock_trades.py --date 2026-12-16 --out 02_data/xxx.txt --csv-dir 02_data
只用 Python 標準函式庫。
"""
import argparse
import csv
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

TPE = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (three-ai-common official data fetcher)"
HOLIDAY_URL = "https://openapi.twse.com.tw/v1/holidaySchedule/holidaySchedule"
TWSE_URL = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"
TPEX_URL = "https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes"
TWSE_ALT_URL = "https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date={y}{m:02d}{d:02d}&type=ALLBUT0999&response=json"
# 舊入口 stk_quote_result.php 會忽略 d 參數、一律回最新一日，改用新官網可指定日期的入口
TPEX_ALT_URL = "https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes?date={y}/{m:02d}/{d:02d}&response=json"
RETRIES = 3
TIMEOUT = 90


def now_tpe():
    return datetime.now(TPE)


def ts(dt=None):
    return (dt or now_tpe()).strftime("%Y-%m-%d %H:%M:%S")


def roc_to_date(s):
    """'1151216' -> date(2026,12,16)；'115/12/16' 亦可。失敗回 None。"""
    s = (s or "").strip().replace("/", "")
    if not s.isdigit() or len(s) < 6:
        return None
    try:
        return date(int(s[:-4]) + 1911, int(s[-4:-2]), int(s[-2:]))
    except ValueError:
        return None


def to_int(s):
    s = (s or "").replace(",", "").strip()
    if not s or not s.lstrip("-").isdigit():
        return None
    return int(s)


def fetch(url, log):
    """回傳 (bytes 或 None, 最後狀態碼或 None, 錯誤字串)。每次嘗試都寫進 log。"""
    last_err, last_code = "", None
    for i in range(1, RETRIES + 1):
        t = now_tpe()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                body = r.read()
                code = r.status
                final = r.geturl()
            log.append(f"{ts(t)}｜第{i}次｜{url}｜HTTP {code}｜{len(body)} bytes" + (f"｜轉址至 {final}" if final != url else ""))
            if final != url and "/errors" in final:
                return None, code, f"抓錯入口：被轉址到錯誤頁 {final}"  # 重試無益
            else:
                return body, code, ""
        except urllib.error.HTTPError as e:
            last_code, last_err = e.code, f"HTTP {e.code}"
            log.append(f"{ts(t)}｜第{i}次｜{url}｜HTTP {e.code}")
        except Exception as e:  # 逾時、連線中斷等：狀態碼未取得
            last_err = f"{type(e).__name__}: {e}"
            log.append(f"{ts(t)}｜第{i}次｜{url}｜HTTP 狀態碼未取得｜{last_err}")
        if i < RETRIES:
            wait = 10 * i if last_code in (403, 429) else 3 * i  # 被擋就降頻
            time.sleep(wait)
    return None, last_code, last_err


def holiday_status(target, log):
    """查 TWSE 官方休市日程。回傳 ("休市", 名稱)／("交易日", 說明)／("未知", 原因)。
    日程只涵蓋單一年度；不涵蓋目標年度時回「未知」，照常抓取。"""
    body, code, err = fetch(HOLIDAY_URL, log)
    if body is None:
        return "未知", f"休市日程讀取失敗（{err}）"
    try:
        items = json.loads(body.decode("utf-8"))
        days = {roc_to_date(x.get("Date", "")): x.get("Name", "") for x in items}
    except Exception as e:
        return "未知", f"休市日程解析錯誤（{e}）"
    years = {d.year for d in days if d}
    if target.year not in years:
        return "未知", f"官方休市日程目前只涵蓋 {sorted(years)} 年，不含 {target.year}"
    name = days.get(target)
    if name and "開始交易" not in name and "最後交易" not in name:
        return "休市", name
    return "交易日", name or "不在休市日程內"


def parse_twse(body):
    data = json.loads(body.decode("utf-8"))
    rows = []
    for x in data:
        rows.append({
            "date_raw": x.get("Date", ""),
            "code": x.get("Code", "").strip(),
            "name": x.get("Name", "").strip(),
            "close": x.get("ClosingPrice", "").strip(),
            "change": x.get("Change", "").strip(),
            "shares": to_int(x.get("TradeVolume")),
            "value": to_int(x.get("TradeValue")),
        })
    return rows


def parse_twse_mi(body):
    """TWSE 官網 每日收盤行情（MI_INDEX type=ALLBUT0999），可指定日期。"""
    data = json.loads(body.decode("utf-8"))
    if str(data.get("stat", "")).upper() != "OK":
        raise ValueError(f"stat={data.get('stat')}（可能尚未公布或非交易日）")
    ad = str(data.get("date", ""))
    roc = f"{int(ad[:4]) - 1911}{ad[4:]}" if len(ad) == 8 and ad.isdigit() else ad
    t = next((t for t in data.get("tables") or [] if "每日收盤行情" in (t.get("title") or "")), None)
    if not t:
        raise ValueError("找不到「每日收盤行情」表")
    f = t.get("fields") or []
    ic, iname, ish, ival = f.index("證券代號"), f.index("證券名稱"), f.index("成交股數"), f.index("成交金額")
    iclose, isign, idiff = f.index("收盤價"), f.index("漲跌(+/-)"), f.index("漲跌價差")
    rows = []
    for r in t.get("data") or []:
        sign = "-" if "-" in r[isign] else ""
        diff = r[idiff].strip()
        rows.append({
            "date_raw": roc, "code": r[ic].strip(), "name": r[iname].strip(),
            "close": r[iclose].strip(), "change": (sign + diff) if diff else "",
            "shares": to_int(r[ish]), "value": to_int(r[ival]),
        })
    return rows


def parse_tpex_openapi(body):
    data = json.loads(body.decode("utf-8"))
    rows = []
    for x in data:
        rows.append({
            "date_raw": x.get("Date", ""),
            "code": x.get("SecuritiesCompanyCode", "").strip(),
            "name": x.get("CompanyName", "").strip(),
            "close": x.get("Close", "").strip(),
            "change": x.get("Change", "").strip(),
            "shares": to_int(x.get("TradingShares")),
            "value": to_int(x.get("TransactionAmount")),
        })
    return rows


def parse_tpex_alt(body):
    data = json.loads(body.decode("utf-8"))
    tables = data.get("tables") or []
    if not tables:
        raise ValueError("回應沒有 tables（可能尚未公布或非交易日）")
    rows = []
    for t in tables:  # 上櫃股票行情、管理股票
        f = t.get("fields") or []
        try:
            ic, iname, iclose = f.index("代號"), f.index("名稱"), f.index("收盤")
            ichg = f.index("漲跌")
            ish = f.index("成交股數")
            ival = next(i for i, n in enumerate(f) if n.startswith("成交金額"))
        except (ValueError, StopIteration):
            continue
        d = t.get("date", "")
        for r in t.get("data") or []:
            rows.append({
                "date_raw": d,
                "code": r[ic].strip(), "name": r[iname].strip(), "close": r[iclose].strip(),
                "change": r[ichg].strip(), "shares": to_int(r[ish]), "value": to_int(r[ival]),
            })
    if not rows:
        raise ValueError("tables 內找不到代號／名稱／收盤／成交股數／成交金額欄位")
    return rows


def check_rows(rows, target, early=False):
    """回傳 (ok, 原因, Date 原值集合)。"""
    if not rows:
        return False, "解析錯誤：0 筆資料", set()
    raw = sorted({r["date_raw"] for r in rows})
    dates = {roc_to_date(r["date_raw"]) for r in rows}
    if None in dates:
        return False, f"解析錯誤：Date 欄無法換算（原值 {raw[:3]}）", set(raw)
    if dates != {target}:
        got = "、".join(sorted(d.isoformat() for d in dates))
        why = "資料日期不符"
        if max(dates) < target:
            why = "尚未公布（未到 22:35，官方仍是前一交易日）" if early else "舊快照"
        return False, f"{why}：Date 原值 {','.join(raw)}→{got}，不等於目標交易日 {target.isoformat()}", set(raw)
    return True, "", set(raw)


def get_market(name, attempts, target, log, early=False):
    """attempts: [(標籤, url, parser)]。依序試，第一條日期正確者採用。"""
    reasons = []
    for label, url, parser in attempts:
        body, code, err = fetch(url, log)
        if body is None:
            cls = "抓錯入口" if err.startswith("抓錯入口") else "被限流封鎖" if code in (403, 429) else ("站方回 4xx，原因待判" if code and 400 <= code < 500 else "連線失敗")
            reasons.append(f"{label}：{cls}（{err}；狀態碼{'：' + str(code) if code else '未取得'}）")
            continue
        try:
            rows = parser(body)
        except Exception as e:
            reasons.append(f"{label}：解析錯誤（{type(e).__name__}: {e}）")
            continue
        ok, why, raw = check_rows(rows, target, early)
        if ok:
            return {"ok": True, "source": label, "url": url, "rows": rows, "date_raw": ",".join(sorted(raw)),
                    "http": code, "notes": reasons}
        reasons.append(f"{label}：{why}")
    return {"ok": False, "reasons": reasons}


TOPN = 10


def category(code):
    """類別依代號規則判定（非官方欄位）：00 開頭＝ETF；4 碼數字且首碼 1–9＝股票；其他＝其他。"""
    if code.startswith("00"):
        return "ETF"
    if len(code) == 4 and code.isdigit() and code[0] != "0":
        return "股票"
    return "其他"


def ranking(rows, cat):
    return sorted([r for r in rows if r["value"] is not None and category(r["code"]) == cat],
                  key=lambda r: r["value"], reverse=True)[:TOPN]


def fmt_row(i, r):
    return (f"{i}. {r['mkt']}｜{r['code']} {r['name']}｜{category(r['code'])}｜收盤 {r['close'] or '—'}｜"
            f"漲跌 {r['change'] or '—'}｜成交股數 {r['shares']:,}｜成交金額 {r['value']:,} 元"
            f"（{r['value'] / 1e8:.2f} 億，閱讀用）")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", help="目標交易日 YYYY-MM-DD（預設今天，台北時間）")
    ap.add_argument("--out", help="報告輸出路徑（預設印到螢幕）")
    ap.add_argument("--csv-dir", help="另存完整個股 CSV 的資料夾（可省略）")
    ap.add_argument("--producer", default="寇德")
    ap.add_argument("--schedule-name", help="排程名稱；有給就在報告首頁加註「排程自動產出」")
    ap.add_argument("--skip-holiday", action="store_true",
                    help="目標日為週末或官方休市日時不產出報告，結束碼 2")
    a = ap.parse_args()

    start = now_tpe()
    target = date.fromisoformat(a.date) if a.date else start.date()
    log = []
    head_notes = []
    if target.weekday() >= 5:
        if a.skip_holiday:
            print(f"{target.isoformat()} 為週末，非交易日，不產出。")
            return 2
        head_notes.append(f"目標日 {target.isoformat()} 為週末，非交易日；兩市場都會標「不能」。")
    else:
        hs, hn = holiday_status(target, log)
        if hs == "休市":
            if a.skip_holiday:
                print(f"{target.isoformat()} 為官方休市日（{hn}），不產出。")
                return 2
            head_notes.append(f"目標日 {target.isoformat()} 為官方休市日（{hn}）；兩市場都會標「不能」。")
        elif hs == "未知":
            head_notes.append(f"休市判斷：{hn}；照常抓取，若當日休市會因日期不符標「不能」。")
    cutoff = datetime(target.year, target.month, target.day, 22, 35, tzinfo=TPE)
    early = start < cutoff
    if early:
        head_notes.append(f"抓取時間早於 {target.isoformat()} 22:35（v3 第三條），當日資料可能尚未公布或非最終版。")

    y, m, d = target.year, target.month, target.day
    twse = get_market("上市", [
        ("TWSE OpenAPI STOCK_DAY_ALL", TWSE_URL, parse_twse),
        ("TWSE 官網 每日收盤行情 JSON（MI_INDEX ALLBUT0999）", TWSE_ALT_URL.format(y=y, m=m, d=d), parse_twse_mi),
    ], target, log, early)
    tpex = get_market("上櫃", [
        ("TPEx OpenAPI tpex_mainboard_daily_close_quotes", TPEX_URL, parse_tpex_openapi),
        ("TPEx 官網 上櫃股票每日收盤行情 JSON（dailyQuotes）", TPEX_ALT_URL.format(y=y, m=m, d=d), parse_tpex_alt),
    ], target, log, early)
    end = now_tpe()

    L = []
    L.append(f"{start:%Y%m%d}_{a.producer}_ETF與股票成交值前十大_{target:%Y%m%d}")
    L.append(f"產出者：{a.producer}｜產出時間：{ts(end)} Asia/Taipei｜數據基準日：{target.isoformat()}｜"
             f"抓取時間：{ts(start)}～{ts(end)}｜"
             + (f"是否排程自動：是（排程自動產出｜排程名稱：{a.schedule_name}）" if a.schedule_name
                else "是否排程自動：否（手動執行 tools/fetch_stock_trades.py）")
             + "｜存放位置：three-ai-common/02_data")
    L.append("口徑：上市＋上櫃合併，依成交金額（元）由大到小，ETF、股票各列前 10 大。成交金額以官方原始「元」為準，「億」僅供閱讀（四捨五入至小數 2 位）。")
    L.append("類別依代號規則判定（非官方欄位）：00 開頭＝ETF；4 碼數字＝股票；其他（ETN、特別股、權證等）不列入。")
    L.append("規則：資料日期須等於數據基準日；舊快照不用；抓不到標「不能」並寫原因，不推估補值。")
    for n in head_notes:
        L.append("注意：" + n)
    L.append("")

    results = [("上市", twse), ("上櫃", tpex)]
    L.append("一、來源")
    for mkt, r in results:
        if r["ok"]:
            L.append(f"{mkt}：① 官方報表（已直接讀取）✅ {r['source']}｜{r['url']}｜HTTP {r['http']}｜"
                     f"Date 原值 {r['date_raw']}→{target.isoformat()}｜共 {len(r['rows'])} 筆")
            for note in r["notes"]:
                L.append(f"（先試未採用：{note}）")
        else:
            L.append(f"{mkt}：不能。原因：" + "；".join(r["reasons"]))
    L.append("")
    both = twse["ok"] and tpex["ok"]
    merged = ([dict(x, mkt="上市") for x in twse["rows"]] + [dict(x, mkt="上櫃") for x in tpex["rows"]]) if both else []
    for no, cat in (("二", "ETF"), ("三", "股票")):
        L.append(f"{no}、{cat}成交值前 {TOPN} 大（上市＋上櫃）")
        if both:
            for j, row in enumerate(ranking(merged, cat), 1):
                L.append(fmt_row(j, row))
        else:
            bad = "、".join(m for m, r in results if not r["ok"])
            L.append(f"不能。原因：{bad}當日資料未取得，合併排名不完整，不出，不補值。")
        L.append("")
    L.append("四、抓取紀錄（網址／抓取時間／狀態碼／重試）")
    L.extend("- " + x for x in log)

    text = "\n".join(L) + "\n"
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        sys.stdout.write(text)

    if a.csv_dir:
        os.makedirs(a.csv_dir, exist_ok=True)
        for mkt, r in results:
            if not r["ok"]:
                continue
            p = os.path.join(a.csv_dir, f"{start:%Y%m%d}_{a.producer}_{mkt}個股成交_{target:%Y%m%d}.csv")
            with open(p, "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["資料日期", "代號", "名稱", "類別", "收盤價", "漲跌價差", "成交股數", "成交金額"])
                for x in r["rows"]:
                    w.writerow([target.isoformat(), x["code"], x["name"], category(x["code"]), x["close"], x["change"],
                                "" if x["shares"] is None else x["shares"],
                                "" if x["value"] is None else x["value"]])
    return 0 if (twse["ok"] and tpex["ok"]) else 1


if __name__ == "__main__":
    sys.exit(main())
