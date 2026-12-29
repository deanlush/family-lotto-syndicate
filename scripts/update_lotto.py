import json
import os
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

START_DATE = "2018-01-01"
ENABLE_BREAKDOWN_SCRAPE = False
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "application/xml,text/xml,*/*;q=0.8",
}


def parse_date(raw_date):
    raw_date = (raw_date or "").strip()
    for fmt in ("%Y-%m-%d", "%d-%b-%Y", "%d-%B-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(raw_date, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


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
            existing_history = existing_draw.get("history")

            if existing_history:
                history = dict(existing_history)
            elif existing_draw:
                history = {
                    "isHistorical": True,
                    "source": "legacy_import",
                    "rolldownVerified": "rolldown" in existing_draw,
                }
            else:
                history = {
                    "isHistorical": False,
                    "source": "xml_feed",
                    "rolldownVerified": False,
                }

            entry = {
                "drawNumber": int(draw_num_raw) if draw_num_raw.isdigit() else existing_draw.get("drawNumber"),
                "date": dt,
                "rounds": rounds,
                "history": history,
            }
            if "rolldown" in existing_draw:
                rd = dict(existing_draw["rolldown"])
                if not ENABLE_BREAKDOWN_SCRAPE and rd.get("pendingBreakdown"):
                    rd["pendingBreakdown"] = False
                    rd["scrapeSkipped"] = "runner_timeout"
                entry["rolldown"] = rd

            draws_by_date[dt] = entry
            print(f"Parsed draw {draw_num_raw} ({dt}) with {len(rounds)} round(s).")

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
