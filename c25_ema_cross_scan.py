import os
import smtplib
import sys
import time
import traceback
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from html import escape

import pandas as pd
import yfinance as yf

TICKERS = {
#C25 Aktier
    "A.P. Møller - Mærsk A": "MAERSK-A.CO",
    "A.P. Møller - Mærsk B": "MAERSK-B.CO",
    "Sydbank": "ALSYDB.CO",
    "Ambu B": "AMBU-B.CO",
    "Carlsberg B": "CARL-B.CO",
    "Carlsberg A": "CARL-A.CO",
    "Coloplast B": "COLO-B.CO",
    "Danske Bank": "DANSKE.CO",
    "Demant": "DEMANT.CO",
    "DSV": "DSV.CO",
    "FLSmidth": "FLS.CO",
    "Genmab": "GMAB.CO",
    "GN Store Nord": "GN.CO",
    "ISS": "ISS.CO",
    "Jyske Bank": "JYSK.CO",
    "NKT": "NKT.CO",
    "Novo Nordisk B": "NOVO-B.CO",
    "Novonesis B": "NSIS-B.CO",
    "Pandora": "PNDORA.CO",
    "Rockwool B": "ROCK-B.CO",
    "Rockwool A": "ROCK-A.CO",
    "Royal Unibrew": "RBREW.CO",
    "Torm plc A": "TRMD-A.CO",
    "Tryg": "TRYG.CO",
    "Vestas Wind Systems": "VWS.CO",
    "Zealand Pharma": "ZEAL.CO",
    "Ørsted": "ORSTED.CO",
#Large Cap
    "ALK-Abelló B": "ALK-B.CO",
    "Alm. Brand": "ALMB.CO",
    "Bavarian Nordic": "BAVA.CO",
    "Biomar Group A/S": "BIOMAR.CO",
    "ChemoMetec": "CHEMM.CO",
    "D/S Norden": "DNORD.CO",
    "DFDS A/S": "DFDS.CO",
    "Embla Medical hf": "EMBLA.CO",
    "H. Lundbeck B": "HLUN-B.CO",
    "H. Lundbeck A": "HLUN-A.CO",
    "Jeudan A/S": "JDAN.CO",
    "Københavns Lufthavne A/S": "KBHL.CO",
    "Netcompany Group A/S": "NETC.CO",
    "Nordea Bank (DK)": "NDA-DK.CO",
    "Per Aarsleff Holding A/S B": "PAAL-B.CO",
    "Ringkjøbing Landbobank": "RILBA.CO",
    "Sampo Plc A": "SAMPO-DKK.CO",
    "Scandinavian Tobacco Group": "STG.CO",
    "Schouw & Co.": "SCHO.CO",
    "UIE Plc": "UIE.CO",
}

MIN_DAYS = 60
FAST = 20
SLOW = 50

# Aktien kommer på listen, når kursen lukker over EMA20 for N. dag i træk,
# og forbliver på listen, så længe kursen bliver ved med at lukke over EMA20.
CONFIRM_DAYS = 3

BENCH = "^OMXC25"   # C25-indekset på Yahoo Finance
REL_DAYS = 63       # ca. 3 måneders handelsdage (21 = 1 md, 126 = 6 md)

EMAIL = "mgl@godtfredlarsen.com"
TO_EMAIL = "mgl@godtfredlarsen.com"
SMTP_HOST = "send.one.com"
SMTP_PORT = 587

EMPTY_BULL = (
    f"Ingen aktier har EMA{FAST} over EMA{SLOW} og mindst {CONFIRM_DAYS} "
    f"lukninger i træk over EMA{FAST}"
)


# ---------- Datahentning ----------

def download_all():
    """Hent alle tickers (inkl. C25-indekset) i ét kald (undgår rate limiting)."""
    try:
        return yf.download(
            list(TICKERS.values()) + [BENCH],
            period="1y",
            interval="1d",
            auto_adjust=True,
            progress=False,
            group_by="ticker",
            threads=False,
        )
    except Exception as e:
        print(f"Samlet download fejlede: {e}")
        return None


def prices_from_batch(data, ticker):
    """Træk Close for én ticker ud af den samlede download."""
    if data is None or data.empty:
        return None
    try:
        s = data[ticker]["Close"]
    except (KeyError, TypeError):
        return None
    s = s.dropna()
    return s if not s.empty else None


def prices_individual(ticker):
    """Fallback: hent én ticker alene."""
    try:
        hist = yf.Ticker(ticker).history(period="1y", interval="1d", auto_adjust=True)
        if hist is None or hist.empty:
            return None
        s = hist["Close"].dropna()
        return s if not s.empty else None
    except Exception as e:
        print(f"Fallback fejlede for {ticker}: {e}")
        return None


def period_return(close, days=REL_DAYS):
    """Afkast i % over de seneste N handelsdage, eller None hvis for få data."""
    if close is None or len(close) <= days:
        return None
    return (float(close.iloc[-1]) / float(close.iloc[-1 - days]) - 1) * 100


def fmt_rel(value):
    return "-" if value is None else f"{value:+.2f}%"


def trailing_true(bool_series):
    """Antal sidste handelsdage i træk, hvor betingelsen er sand."""
    count = 0
    for v in bool_series.values[::-1]:
        if v:
            count += 1
        else:
            break
    return count


# ---------- Selve scanningen ----------

def scan():
    bullish = []      # EMA20 over EMA50 og mindst CONFIRM_DAYS lukninger over EMA20
    errors = []
    last_dates = []
    ok_count = 0

    print(f"Starter EMA{FAST}/{SLOW} scan...")
    batch = download_all()

    # C25-afkast over perioden
    bench_close = prices_from_batch(batch, BENCH)
    if bench_close is None:
        time.sleep(1)
        bench_close = prices_individual(BENCH)
    bench_ret = period_return(bench_close)
    if bench_ret is None:
        print("ADVARSEL: Kunne ikke hente C25, kolonnen 'vs C25' bliver tom")

    for company, ticker in TICKERS.items():
        try:
            close = prices_from_batch(batch, ticker)

            if close is None:
                print(f"Prøver fallback for {company} ({ticker})")
                time.sleep(1)
                close = prices_individual(ticker)

            if close is None:
                errors.append(f"{company} ({ticker}): Ingen data modtaget")
                continue

            if len(close) < MIN_DAYS:
                errors.append(f"{company} ({ticker}): For få kursdata ({len(close)} dage)")
                continue

            ema_fast = close.ewm(span=FAST, adjust=False).mean()
            ema_slow = close.ewm(span=SLOW, adjust=False).mean()

            last_close = float(close.iloc[-1])
            fast_today = float(ema_fast.iloc[-1])
            slow_today = float(ema_slow.iloc[-1])

            # Antal handelsdage i træk med kurs over EMA20
            days_above_fast = trailing_true(close > ema_fast)

            ema_ok = fast_today > slow_today

            # Relativ performance vs. C25 (procentpoint)
            stock_ret = period_return(close)
            rel = (
                stock_ret - bench_ret
                if (stock_ret is not None and bench_ret is not None)
                else None
            )

            row = {
                "Aktie": company,
                "Kurs": last_close,
                "EMA20": fast_today,
                "EMA50": slow_today,
                "Afst %": (last_close / fast_today - 1) * 100,   # kurs vs. EMA20
                "vs C25": rel,
                "Dage over EMA20": days_above_fast,
            }

            ok_count += 1
            last_dates.append(pd.Timestamp(close.index[-1]).date())

            if ema_ok and days_above_fast >= CONFIRM_DAYS:
                bullish.append(row)

        except Exception as e:
            errors.append(f"{company} ({ticker}): {e}")

    return {
        "bullish": bullish,
        "errors": errors,
        "last_dates": last_dates,
        "ok_count": ok_count,
    }


# ---------- Formatering ----------

def sort_rows(rows):
    """Størst afstand mellem kurs og EMA20 øverst."""
    return sorted(rows, key=lambda r: r["Afst %"], reverse=True)


def columns():
    """(overskrift, nøgle, type): l=tekst, n=tal, p=procent, r=relativ, i=heltal."""
    return [
        ("Aktie", "Aktie", "l"),
        ("Kurs", "Kurs", "n"),
        (f"EMA{FAST}", "EMA20", "n"),
        (f"EMA{SLOW}", "EMA50", "n"),
        (f"Kurs vs EMA{FAST}", "Afst %", "p"),
        (f"vs C25 ({REL_DAYS}d)", "vs C25", "r"),
        (f"Dage over EMA{FAST}", "Dage over EMA20", "i"),
    ]


def fmt_val(kind, value):
    if kind == "l":
        return str(value)
    if kind == "n":
        return f"{value:.2f}"
    if kind == "p":
        return f"{value:.2f}%"
    if kind == "r":
        return fmt_rel(value)
    return str(value)


def text_table(rows, empty_msg):
    if not rows:
        return empty_msg

    cols = columns()
    widths = []
    for label, key, kind in cols:
        if key == "Aktie":
            widths.append(28)
        else:
            widths.append(max(len(label) + 2, 10))

    def line(values):
        parts = []
        for (label, key, kind), w, v in zip(cols, widths, values):
            parts.append(f"{v:<{w}}" if kind == "l" else f"{v:>{w}}")
        return "".join(parts)

    header = line([c[0] for c in cols])
    out = [header, "-" * len(header)]
    for r in sort_rows(rows):
        out.append(line([fmt_val(kind, r[key]) for _, key, kind in cols]))
    return "\n".join(out)


def html_table(rows, empty_msg):
    if not rows:
        return f"<p>{escape(empty_msg)}</p>"

    th = "style='text-align:{a};padding:6px 12px;border-bottom:2px solid #333;background:#f2f2f2;'"
    td = "style='text-align:{a};padding:6px 12px;border-bottom:1px solid #ddd;{extra}'"

    cols = columns()
    out = ["<table style='border-collapse:collapse;font-family:Arial,sans-serif;font-size:14px;'>"]
    head = "".join(
        f"<th {th.format(a='left' if kind == 'l' else 'right')}>{escape(label)}</th>"
        for label, _, kind in cols
    )
    out.append(f"<tr>{head}</tr>")

    for r in sort_rows(rows):
        cells = []
        for _, key, kind in cols:
            align = "left" if kind == "l" else "right"
            extra = ""
            if kind == "r":
                rel = r[key]
                color = "#888" if rel is None else ("#0a7d2c" if rel >= 0 else "#b00020")
                extra = f"color:{color};"
            cells.append(
                f"<td {td.format(a=align, extra=extra)}>{escape(fmt_val(kind, r[key]))}</td>"
            )
        out.append("<tr>" + "".join(cells) + "</tr>")
    out.append("</table>")
    return "\n".join(out)


def build_report(result, today):
    """Returnerer (emne, tekst, html, data_er_ugyldige)."""
    bullish = result["bullish"]
    errors = result["errors"]
    last_dates = result["last_dates"]
