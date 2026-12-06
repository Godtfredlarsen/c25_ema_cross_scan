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
#Midt Cap
    "Gubra A/S": "GUBRA.CO",
    "NTG A/S": "NTG.CO",
    "InstallatørGruppen": "IG.CO",
    "Matas A/S": "MATAS.CO",
    "SJF Bank A/S": "SJF.CO",
    "Skjern Bank A/S": "SKJE.CO",
    "Better Collective": "BETCO-DKK.CO",
    "SP Group A/S": "SPG.CO",
    "Boozt AB": "BOOZT-DKK.CO",
    "Solar A/S": "SOLAR-B.CO",
    "cBrain A/S": "CBRAIN.CO",
    "Trifork Group AG": "TRIFOR.CO",
    "Brdr. A&O Johansen A/S B": "AOJ-B.CO",
    "MT Højgaard Holding A/S": "MTHH.CO",
    "Bang & Olufsen A/S": "BO.CO",
    "Columbus A/S": "COLUM.CO",
    "Lån og Spar Bank A/S": "LASP.CO",
    "NNIT A/S": "NNIT.CO",
    "Djursland Bank A/S": "DJUR.CO",
    "H+H International A/S": "HH.CO",
    "Danske Andelskassers Bank A/S": "DAB.CO",
}

MIN_DAYS = 60
FAST = 20
SLOW = 50

# Signal: EMA20 > EMA50, og kursen har lukket over EMA20 N dage i træk.
# Signaldagen er den dag, hvor kursen lukker over EMA20 for N. gang i træk.
CONFIRM_DAYS = 3
LOOKBACK_DAYS = 3   # vis signaler fra de seneste N handelsdage (inkl. i dag)

BENCH = "^OMXC25"   # C25-indekset på Yahoo Finance
REL_DAYS = 63       # ca. 3 måneders handelsdage (21 = 1 md, 126 = 6 md)

EMAIL = "mgl@godtfredlarsen.com"
TO_EMAIL = "mgl@godtfredlarsen.com"
SMTP_HOST = "send.one.com"
SMTP_PORT = 587

EMPTY_SIGNAL = (
    f"Ingen aktier har fået signal de seneste {LOOKBACK_DAYS} handelsdage "
    f"(EMA{FAST} over EMA{SLOW} og {CONFIRM_DAYS}. lukning over EMA{FAST})"
)
EMPTY_BULL = f"Ingen aktier har EMA{FAST} over EMA{SLOW} og kurs over EMA{FAST}"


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
    signals = []      # signal inden for de seneste LOOKBACK_DAYS dage
    bullish = []      # EMA20 over EMA50 og kurs over EMA20 lige nu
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
            # Antal handelsdage i træk med EMA20 over EMA50
            days_fast_over_slow = trailing_true(ema_fast > ema_slow)

            ema_ok = days_fast_over_slow > 0

            # Relativ performance vs. C25 (procentpoint)
            stock_ret = period_return(close)
            rel = (
                stock_ret - bench_ret
                if (stock_ret is not None and bench_ret is not None)
                else None
            )

            # Dage siden signal: 0 = signalet kom i dag (3. lukning over EMA20)
            since_signal = days_above_fast - CONFIRM_DAYS

            row = {
                "Aktie": company,
                "Ticker": ticker,
                "Kurs": last_close,
                "EMA20": fast_today,
                "EMA50": slow_today,
                "Afst %": (last_close / fast_today - 1) * 100,   # kurs vs. EMA20
                "vs C25": rel,
                "Siden signal": since_signal,
                "Dage over EMA20": days_above_fast,
                "Dage EMA20>50": days_fast_over_slow,
            }

            ok_count += 1
            last_dates.append(pd.Timestamp(close.index[-1]).date())

            if ema_ok and days_above_fast >= 1:
                bullish.append(row)
            if ema_ok and 0 <= since_signal < LOOKBACK_DAYS:
                signals.append(row)

        except Exception as e:
            errors.append(f"{company} ({ticker}): {e}")

    return {
        "signals": signals,
        "bullish": bullish,
        "errors": errors,
        "last_dates": last_dates,
        "ok_count": ok_count,
    }


# ---------- Formatering ----------

def sort_rows(rows, top):
    """Signal-listen: nyeste først. Øvrige: størst afstand mellem kurs og EMA20 øverst."""
    if top:
        return sorted(rows, key=lambda r: (r["Siden signal"], -r["Afst %"]))
    return sorted(rows, key=lambda r: r["Afst %"], reverse=True)


def columns(top):
    """(overskrift, nøgle, type): l=tekst, n=tal, p=procent, r=relativ, i=heltal."""
    cols = [
        ("Aktie", "Aktie", "l"),
        ("Ticker", "Ticker", "l"),
        ("Kurs", "Kurs", "n"),
        (f"EMA{FAST}", "EMA20", "n"),
        (f"EMA{SLOW}", "EMA50", "n"),
        (f"Kurs vs EMA{FAST}", "Afst %", "p"),
        (f"vs C25 ({REL_DAYS}d)", "vs C25", "r"),
    ]
    if top:
        cols.append(("Dage siden signal", "Siden signal", "i"))
    cols.append((f"Dage over EMA{FAST}", "Dage over EMA20", "i"))
    cols.append((f"Dage EMA{FAST}>{SLOW}", "Dage EMA20>50", "i"))
    return cols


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


def text_table(rows, empty_msg, top):
    if not rows:
        return empty_msg

    cols = columns(top)
    widths = []
    for label, key, kind in cols:
        if key == "Aktie":
            widths.append(28)
        elif key == "Ticker":
            widths.append(14)
        else:
            widths.append(max(len(label) + 2, 10))

    def line(values):
        parts = []
        for (label, key, kind), w, v in zip(cols, widths, values):
            parts.append(f"{v:<{w}}" if kind == "l" else f"{v:>{w}}")
        return "".join(parts)

    header = line([c[0] for c in cols])
    out = [header, "-" * len(header)]
    for r in sort_rows(rows, top):
        out.append(line([fmt_val(kind, r[key]) for _, key, kind in cols]))
    return "\n".join(out)


def html_table(rows, empty_msg, top):
    if not rows:
        return f"<p>{escape(empty_msg)}</p>"

    th = "style='text-align:{a};padding:6px 12px;border-bottom:2px solid #333;background:#f2f2f2;'"
    td = "style='text-align:{a};padding:6px 12px;border-bottom:1px solid #ddd;{extra}'"

    cols = columns(top)
    out = ["<table style='border-collapse:collapse;font-family:Arial,sans-serif;font-size:14px;'>"]
    head = "".join(
        f"<th {th.format(a='left' if kind == 'l' else 'right')}>{escape(label)}</th>"
        for label, _, kind in cols
    )
    out.append(f"<tr>{head}</tr>")

    for r in sort_rows(rows, top):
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
    signals = result["signals"]
    bullish = result["bullish"]
    errors = result["errors"]
    last_dates = result["last_dates"]
    ok_count = result["ok_count"]

    total = len(TICKERS)
    latest_date = max(last_dates) if last_dates else None
    status_line = f"Data hentet for {ok_count} af {total} aktier"
    if latest_date:
        status_line += f" | Seneste kursdato: {latest_date}"

    warnings = []

    too_many_errors = ok_count < total / 2
    if too_many_errors:
        warnings.append(
            "ADVARSEL: Over halvdelen af aktierne fejlede. "
            "Resultatet er IKKE retvisende."
        )

    # Børsen har sandsynligvis været lukket (helligdag), hvis seneste kursdato ikke er i dag
    if latest_date and str(latest_date) != today:
        warnings.append(
            f"BEMÆRK: Seneste kursdato ({latest_date}) er ikke i dag ({today}). "
            "Børsen har muligvis været lukket, så tallene er ikke nye."
        )

    title = f"EMA{FAST}/{SLOW} Scan - {today}"
    rule_note = (
        f"Signal: EMA{FAST} over EMA{SLOW}, og kursen lukker over EMA{FAST} for "
        f"{CONFIRM_DAYS}. dag i træk. Dage siden signal: 0 = signalet kom i dag."
    )
    rel_note = (
        f"vs C25 = aktiens afkast minus C25-indeksets afkast de seneste "
        f"{REL_DAYS} handelsdage (procentpoint)"
    )

    sig_title = f"Signal: {CONFIRM_DAYS}. lukning over EMA{FAST} (seneste {LOOKBACK_DAYS} dage)"
    bull_title = f"Aktier med EMA{FAST} over EMA{SLOW} og kurs over EMA{FAST}"

    # Tekst-version
    report = [title, status_line, rule_note, rel_note]
    if warnings:
        report += [""] + warnings
    report += [
        "",
        sig_title.upper(),
        "=" * len(sig_title),
        text_table(signals, EMPTY_SIGNAL, top=True),
        "",
        bull_title.upper(),
        "=" * len(bull_title),
        text_table(bullish, EMPTY_BULL, top=False),
    ]
    if errors:
        report += ["", "FEJL", "===="] + errors
    body_text = "\n".join(report)

    # HTML-version
    html_parts = [
        "<html><body>",
        f"<h2>{escape(title)}</h2>",
        f"<p>{escape(status_line)}</p>",
        f"<p style='color:#666;font-size:12px;'>{escape(rule_note)}<br>{escape(rel_note)}</p>",
    ]
    for w in warnings:
        html_parts.append(f"<p style='color:#b00020;font-weight:bold;'>{escape(w)}</p>")
    html_parts += [
        f"<h3>{escape(sig_title)}</h3>",
        html_table(signals, EMPTY_SIGNAL, top=True),
        f"<h3>{escape(bull_title)}</h3>",
        html_table(bullish, EMPTY_BULL, top=False),
    ]
    if errors:
        html_parts.append("<h3>Fejl</h3><ul>")
        html_parts.extend(f"<li>{escape(e)}</li>" for e in errors)
        html_parts.append("</ul>")
    html_parts.append("</body></html>")
    body_html = "\n".join(html_parts)

    subject = f"EMA{FAST}/{SLOW} Scan {today}"
    if signals:
        new_today = sum(1 for r in signals if r["Siden signal"] == 0)
        subject += f" | {len(signals)} signal ({new_today} i dag)"
    if too_many_errors:
        subject = "[DATAFEJL] " + subject

    return subject, body_text, body_html, too_many_errors


# ---------- Send mail ----------

def send_mail(subject, body_text, body_html):
    password = os.environ.get("EMAIL_PASSWORD")
    if not password:
        raise ValueError("EMAIL_PASSWORD mangler")

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = EMAIL
    msg["To"] = TO_EMAIL

    # Den sidst tilføjede del foretrækkes af mailklienten
    msg.attach(MIMEText(body_text, "plain", "utf-8"))
    msg.attach(MIMEText(body_html, "html", "utf-8"))

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as server:
            server.starttls()
            server.login(EMAIL, password)
            server.sendmail(EMAIL, TO_EMAIL, msg.as_string())
        print("MAIL SENDT ✅")
    except Exception as e:
        print("MAIL FEJL ❌")
        print(str(e))
        raise


# ---------- Main ----------

def main():
    today = f"{datetime.now():%Y-%m-%d}"
    failed = False

    try:
        result = scan()
        subject, body_text, body_html, failed = build_report(result, today)
    except Exception:
        # Uventet fejl: send alligevel en mail, så du ved, at scanneren fejlede
        tb = traceback.format_exc()
        print(tb)
        failed = True
        subject = f"[SCRIPTFEJL] EMA{FAST}/{SLOW} Scan {today}"
        body_text = (
            f"EMA{FAST}/{SLOW} Scan - {today}\n\n"
            "Scriptet fejlede uventet. Der er INGEN resultater i dag.\n\n"
            f"{tb}"
        )
        body_html = (
            f"<html><body><h2>EMA{FAST}/{SLOW} Scan - {today}</h2>"
            "<p style='color:#b00020;font-weight:bold;'>"
            "Scriptet fejlede uventet. Der er INGEN resultater i dag.</p>"
            f"<pre>{escape(tb)}</pre></body></html>"
        )

    print(body_text)
    send_mail(subject, body_text, body_html)

    # Gør kørslen rød i GitHub, hvis dataene ikke var brugbare
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
