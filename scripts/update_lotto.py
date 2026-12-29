import json
import os
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

START_DATE = "2018-01-01"
TWO_ROUND_CUTOFF = "2026-06-10"
MAX_BREAKDOWN_ATTEMPTS = 5
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/xml,text/xml,text/html,*/*;q=0.8",
}


def parse_date(raw_date):
    raw_date = (raw_date or "").strip()
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%B-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(raw_date, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def fetch_rolldown_info(date_str, prev_attempts=0):
    attempts = prev_attempts + 1
    dt_obj = datetime.strptime(date_str, "%Y-%m-%d")
    url = f"https://www.lottery.co.uk/lotto/results-{dt_obj.strftime('%d-%m-%Y')}"
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            status = getattr(resp, "status", resp.getcode())
            html = resp.read().decode("utf-8", errors="ignore")
    except Exception as e:
        print(f"Warning: could not fetch lottery.co.uk breakdown for {date_str} (attempt {attempts}): {e}")
        return {
            "pendingBreakdown": attempts < MAX_BREAKDOWN_ATTEMPTS,
            "breakdownAttempts": attempts,
        }

    overrides = {}
    for tier, pattern in [
        ("2", r"Match\s*2\s*</td>\s*<td[^>]*>\s*£([\d,]+)"),
        ("3", r"Match\s*3\s*</td>\s*<td[^>]*>\s*£([\d,]+)"),
    ]:
        m = re.search(pattern, html, re.I | re.S)
        if m:
            overrides[tier] = int(m.group(1).replace(",", ""))

    if not overrides:
        title_m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
        title = re.sub(r"\s+", " ", title_m.group(1)).strip() if title_m else "(no title)"
        has_match3 = "match 3" in html.lower()
        has_pound = ("£" in html) or ("&pound;" in html.lower())
        print(
            f"Diag {date_str}: status={status}, len={len(html)}, "
            f"title={title!r}, has_match3={has_match3}, has_pound={has_pound}"
        )
        return {
            "pendingBreakdown": attempts < MAX_BREAKDOWN_ATTEMPTS,
            "breakdownAttempts": attempts,
        }

    if date_str >= TWO_ROUND_CUTOFF:
        is_rolldown = (overrides.get("2", 1) > 1) or (overrides.get("3", 10) > 10)
    else:
        is_rolldown = (overrides.get("3", 30) > 30) or ("2" in overrides and overrides["2"] > 5)

    return {
        "isRolldown": is_rolldown,
        "type": "must_be_won" if is_rolldown else "standard",
        "pendingBreakdown": False,
        "breakdownAttempts": attempts,
        "tierOverrides": overrides if is_rolldown else None,
    }


def main():
    draws_by_date = {}
    if os.path.exists("results.json"):
        try:
            with open("results.json", "r", encoding="utf-8") as f:
                existing = json.load(f)
            for d in existing.get("draws", []):
                dt = parse_date(d.get("date"))
                if dt and dt >= START_DATE:
                    draws_by_date[dt] = d
            print(f"Loaded {len(draws_by_date)} existing draws >= {START_DATE}.")
        except Exception as e:
            print(f"Warning: could not read existing results.json: {e}")

    xml_url = "https://www.national-lottery.co.uk/results/lotto/draw-history/xml"
    req = urllib.request.Request(xml_url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=25) as resp:
        root = ET.fromstring(resp.read())

    updated_dates = set()
    for game in root.findall(".//game"):
        draw_el = game.find("./draw")
        if draw_el is None:
            continue
        draw_num_raw = (draw_el.findtext("draw-number") or "").strip()
        dt = parse_date(draw_el.findtext("draw-date") or "")
        if not dt or dt < START_DATE:
            continue

        rounds = []
        for idx, balls_el in enumerate(game.findall("./balls"), start=1):
            main = [int(b.text.strip()) for b in balls_el.findall("./ball") if (b.text or "").strip().isdigit()]
            bonus_el = balls_el.find("./bonus-ball")
            bonus_txt = (bonus_el.text or "").strip() if bonus_el is not None else ""
            bonus = int(bonus_txt) if bonus_txt.isdigit() else None
            if len(main) == 6:
                rounds.append({"round": idx, "main": main, "bonus": bonus})

        if rounds:
            existing_draw = draws_by_date.get(dt, {})
            draws_by_date[dt] = {
                "drawNumber": int(draw_num_raw) if draw_num_raw.isdigit() else existing_draw.get("drawNumber"),
                "date": dt,
                "rounds": rounds,
                **({"rolldown": existing_draw["rolldown"]} if "rolldown" in existing_draw else {}),
            }
            updated_dates.add(dt)
            print(f"Parsed draw {draw_num_raw} ({dt}) with {len(rounds)} round(s).")

    for dt, draw in draws_by_date.items():
        rd = draw.get("rolldown", {})
        attempts = rd.get("breakdownAttempts", 0)
        needs_check = (
            (dt in updated_dates and "rolldown" not in draw)
            or (rd.get("pendingBreakdown") and attempts < MAX_BREAKDOWN_ATTEMPTS)
        )
        if needs_check:
            info = fetch_rolldown_info(dt, attempts)
            if info:
                draw["rolldown"] = info
                print(f"Rolldown check for {dt} (#{draw.get('drawNumber')}): {info}")

    if not draws_by_date:
        raise RuntimeError(f"No draws found from XML >= {START_DATE}.")

    sorted_draws = [draws_by_date[k] for k in sorted(draws_by_date.keys(), reverse=True)]
    out = {
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "draws": sorted_draws,
    }
    with open("results.json", "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    print(f"Saved {len(sorted_draws)} total draws (newest: {sorted_draws[0]['date']}, oldest: {sorted_draws[-1]['date']}).")


if __name__ == "__main__":
    main()
