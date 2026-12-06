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
LOOKBACK_DAYS = 3   # vis kryds fra de seneste N handelsdage (inkl. i dag)

BENCH = "^OMXC25"   # C25-indekset på Yahoo Finance
REL_DAYS = 63       # ca. 3 måneders handelsdage (21 = 1 md, 126 = 6 md)

EMAIL = "mgl@godtfredlarsen.com"
TO_EMAIL = "mgl@godtfredlarsen.com"
SMTP_HOST = "send.one.com"
SMTP_PORT = 587

EMPTY_GOLDEN = f"Ingen aktier har lukket op over EMA{SLOW} de seneste {LOOKBACK_DAYS} handelsdage"
EMPTY_BULL = f"Ingen aktier lukker over EMA{SLOW}"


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


# ---------- Selve scanningen ----------

def scan():
    golden_today = []
    bullish = []      # Lukkekurs over EMA50 lige nu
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

            fast_today = float(ema_fast.iloc[-1])
            slow_today = float(ema_slow.iloc[-1])

            last_close = float(close.iloc[-1])

            # Signal: lukkekurs over EMA50
            is_bull = last_close > slow_today

            # Antal handelsdage i træk med nuværende tilstand (lukker over/under EMA50)
            state = (close > ema_slow).values[::-1]
            days_in_state = 0
            for s in state:
                if s == is_bull:
                    days_in_state += 1
                else:
                    break

            # Relativ performance vs. C25 (procentpoint)
            stock_ret = period_return(close)
            rel = (
                stock_ret - bench_ret
                if (stock_ret is not None and bench_ret is not None)
                else None
            )

            row = {
                "Aktie": company,
                "Ticker": ticker,
                "Kurs": last_close,
                "EMA20": fast_today,
                "EMA50": slow_today,
                "Forskel %": (last_close / slow_today - 1) * 100,   # kurs vs. EMA50
                "Dage": days_in_state,
                "Siden kryds": days_in_state - 1,   # 0 = i dag
                "vs C25": rel,
            }

            ok_count += 1
            last_dates.append(pd.Timestamp(close.index[-1]).date())

            if is_bull:
                bullish.append(row)
            # Lukket op over EMA50 inden for de seneste LOOKBACK_DAYS dage og stadig over
            if is_bull and days_in_state <= LOOKBACK_DAYS:
                golden_today.append(row)

        except Exception as e:
            errors.append(f"{company} ({ticker}): {e}")

    return {
        "golden": golden_today,
        "bullish": bullish,
        "errors": errors,
        "last_dates": last_dates,
        "ok_count": ok_count,
    }


# ---------- Formatering ----------

def sort_rows(rows, days_key="Dage"):
    """Signal-listen: nyeste først. Øvrige: størst afstand mellem kurs og EMA50 øverst."""
    if days_key == "Siden kryds":
        return sorted(rows, key=lambda r: (r["Siden kryds"], -r["Forskel %"]))
    return sorted(rows, key=lambda r: r["Forskel %"], reverse=True)


def text_table(rows, empty_msg, days_label="Dage", days_key="Dage"):
    if not rows:
        return empty_msg

    header = (
        f"{'Aktie':<28}{'Ticker':<14}"
        f"{'Kurs':>10}{'EMA20':>10}{'EMA50':>10}{'Kurs/EMA50':>11}"
        f"{'vs C25':>10}{days_label:>12}"
    )
    out = [header, "-" * len(header)]
    for r in sort_rows(rows, days_key):
        out.append(
            f"{r['Aktie']:<28}{r['Ticker']:<14}"
            f"{r['Kurs']:>10.2f}{r['EMA20']:>10.2f}{r['EMA50']:>10.2f}"
            f"{r['Forskel %']:>10.2f}%{fmt_rel(r['vs C25']):>10}{r[days_key]:>12d}"
        )
    return "\n".join(out)


def html_table(rows, empty_msg, days_label="Dage", days_key="Dage"):
    if not rows:
        return f"<p>{escape(empty_msg)}</p>"

    th = "style='text-align:{a};padding:6px 12px;border-bottom:2px solid #333;background:#f2f2f2;'"
    td = "style='text-align:{a};padding:6px 12px;border-bottom:1px solid #ddd;'"

    out = ["<table style='border-collapse:collapse;font-family:Arial,sans-serif;font-size:14px;'>"]
    out.append(
        "<tr>"
        f"<th {th.format(a='left')}>Aktie</th>"
        f"<th {th.format(a='left')}>Ticker</th>"
        f"<th {th.format(a='right')}>Kurs</th>"
        f"<th {th.format(a='right')}>EMA20</th>"
        f"<th {th.format(a='right')}>EMA50</th>"
        f"<th {th.format(a='right')}>Kurs vs EMA50</th>"
        f"<th {th.format(a='right')}>vs C25 ({REL_DAYS}d)</th>"
        f"<th {th.format(a='right')}>{escape(days_label)}</th>"
        "</tr>"
    )
    for r in sort_rows(rows, days_key):
        rel = r["vs C25"]
        color = "#888" if rel is None else ("#0a7d2c" if rel >= 0 else "#b00020")
        out.append(
            "<tr>"
            f"<td {td.format(a='left')}>{escape(r['Aktie'])}</td>"
            f"<td {td.format(a='left')}>{escape(r['Ticker'])}</td>"
            f"<td {td.format(a='right')}>{r['Kurs']:.2f}</td>"
            f"<td {td.format(a='right')}>{r['EMA20']:.2f}</td>"
            f"<td {td.format(a='right')}>{r['EMA50']:.2f}</td>"
            f"<td {td.format(a='right')}>{r['Forskel %']:.2f}%</td>"
            f"<td style='text-align:right;padding:6px 12px;border-bottom:1px solid #ddd;"
            f"color:{color};'>{fmt_rel(rel)}</td>"
            f"<td {td.format(a='right')}>{r[days_key]}</td>"
            "</tr>"
        )
    out.append("</table>")
    return "\n".join(out)


def build_report(result, today):
    """Returnerer (emne, tekst, html, data_er_ugyldige)."""
    golden = result["golden"]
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

    title = f"EMA{SLOW} Scan - {today}"
    rel_note = (
        f"vs C25 = aktiens afkast minus C25-indeksets afkast de seneste "
        f"{REL_DAYS} handelsdage (procentpoint)"
    )

    # Tekst-version
    report = [title, status_line, rel_note]
    if warnings:
        report += [""] + warnings
    report += [
        "",
        f"LUKKET OP OVER EMA{SLOW} (SENESTE {LOOKBACK_DAYS} DAGE)",
        "=" * 44,
        text_table(golden, EMPTY_GOLDEN, "Dage siden", "Siden kryds"),
        "",
        f"AKTIER DER LUKKER OVER EMA{SLOW}",
        "=" * 34,
        text_table(bullish, EMPTY_BULL, "Dage over"),
    ]
    if errors:
        report += ["", "FEJL", "===="] + errors
    body_text = "\n".join(report)

    # HTML-version
    html_parts = [
        "<html><body>",
        f"<h2>{escape(title)}</h2>",
        f"<p>{escape(status_line)}</p>",
        f"<p style='color:#666;font-size:12px;'>{escape(rel_note)}</p>",
    ]
    for w in warnings:
        html_parts.append(f"<p style='color:#b00020;font-weight:bold;'>{escape(w)}</p>")
    html_parts += [
        f"<h3>Lukket op over EMA{SLOW} (seneste {LOOKBACK_DAYS} dage)</h3>",
        html_table(golden, EMPTY_GOLDEN, "Dage siden", "Siden kryds"),
        f"<h3>Aktier der lukker over EMA{SLOW}</h3>",
        html_table(bullish, EMPTY_BULL, "Dage over"),
    ]
    if errors:
        html_parts.append("<h3>Fejl</h3><ul>")
        html_parts.extend(f"<li>{escape(e)}</li>" for e in errors)
        html_parts.append("</ul>")
    html_parts.append("</body></html>")
    body_html = "\n".join(html_parts)

    subject = f"EMA{SLOW} Scan {today}"
    if golden:
        new_today = sum(1 for r in golden if r["Siden kryds"] == 0)
        subject += f" | {len(golden)} lukket over EMA{SLOW} ({new_today} i dag)"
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
