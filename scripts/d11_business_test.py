"""Isolated D11 business-cabin test: four fixed routes, at most four SerpApi requests.

This script never writes the public price database, sends Telegram messages, or retries
429 responses. Airline selection is applied to returned itineraries because the current
Google Flights/SerpApi adapter does not enforce a carrier filter in the request.
"""
import json
import os
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import monitor

ROUTES = [
    {"destination": "LHR", "name": "London"},
    {"destination": "CDG", "name": "Paris"},
    {"destination": "YYZ", "name": "Toronto"},
    {"destination": "MXP", "name": "Milan"},
]
TARGET_AIRLINES = ("Emirates", "Qatar Airways")
MAX_SEARCH_REQUESTS = 4
TZ = ZoneInfo("Asia/Kuala_Lumpur")


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def valid_date_pair():
    departure_raw = os.environ.get("D11_DEPARTURE_DATE", "").strip()
    return_raw = os.environ.get("D11_RETURN_DATE", "").strip()
    try:
        departure = date.fromisoformat(departure_raw)
        returning = date.fromisoformat(return_raw)
    except ValueError as error:
        raise SystemExit("Provide valid dates in YYYY-MM-DD format.") from error

    today = datetime.now(TZ).date()
    require(departure > today, "Departure date must be in the future.")
    require(returning > departure, "Return date must be after departure.")
    return departure.isoformat(), returning.isoformat()


def airline_matches(item):
    names = item.get("airlines") or [item.get("airline", "")]
    haystack = " ".join(str(name) for name in names).casefold()
    return any(target.casefold() in haystack for target in TARGET_AIRLINES)


def main():
    require(os.environ.get("D11_APPROVED", "").lower() == "true",
            "D11 manual approval is required; no searches were sent.")
    departure, returning = valid_date_pair()

    # This safety preflight must pass before any SerpApi request.
    monitor.preflight_serpapi()
    api_key = os.getenv("SERPAPI_API_KEY")
    require(bool(api_key), "SERPAPI_API_KEY secret is missing.")

    # Isolate this run from the production route list and force Business cabin.
    monitor.CONFIG = {
        "origin": "KUL",
        "currency": "MYR",
        "travel_class": "BUSINESS",
        "adults": 1,
        "language": "en",
        "country": "my",
    }
    # A 429 must stop that route; retrying could exceed the strict request budget.
    monitor.MAX_429_RETRIES = 0

    output = {
        "test": "D11 Business cabin",
        "origin": "KUL",
        "travel_class": "BUSINESS",
        "dates": {"departure": departure, "return": returning},
        "target_airlines": list(TARGET_AIRLINES),
        "maximum_requests": MAX_SEARCH_REQUESTS,
        "requests_started": 0,
        "results": [],
        "notes": [
            "One SerpApi request maximum per destination.",
            "No 429 retry; no scheduled trigger; no production data writes.",
            "Airline filtering is applied to returned itineraries, not guaranteed by the search request.",
            "Baggage inclusion is unverified unless independently confirmed."
        ],
    }
    now = datetime.now(TZ).isoformat()

    for route in ROUTES:
        require(output["requests_started"] < MAX_SEARCH_REQUESTS,
                "Hard request cap reached; stopping.")
        output["requests_started"] += 1
        try:
            fares = monitor.search_fares(
                route, api_key, now, departure, returning
            )
            selected = [fare for fare in fares if airline_matches(fare)]
            output["results"].append({
                "destination": route["destination"],
                "city": route["name"],
                "status": "success" if selected else "no_matching_target_airline",
                "matching_fares": selected,
            })
            print(f'{route["destination"]}: {len(selected)} target-airline fare(s).')
        except monitor.SerpApiRateLimitError as error:
            # A 429 pauses this test immediately; never spend the remaining request budget.
            output["results"].append({
                "destination": route["destination"],
                "city": route["name"],
                "status": "rate_limited_stop",
                "error_type": type(error).__name__,
            })
            print("SerpApi rate limit encountered; stopping D11 immediately.")
            break
        except Exception as error:
            # Do not print request URLs, query strings, or credentials.
            output["results"].append({
                "destination": route["destination"],
                "city": route["name"],
                "status": "search_error",
                "error_type": type(error).__name__,
            })
            print(f'{route["destination"]}: search failed ({type(error).__name__}).')

    require(output["requests_started"] <= MAX_SEARCH_REQUESTS,
            "Internal safety check failed: request cap exceeded.")
    output_dir = Path("d11-results")
    output_dir.mkdir(exist_ok=True)
    stamp = datetime.now(TZ).strftime("%Y%m%d-%H%M%S")
    output_path = output_dir / f"d11-business-{stamp}.json"
    output_path.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(f"D11 completed: {output['requests_started']} request(s) started.")
    print(f"Results saved locally to {output_path} for workflow artifact upload.")


if __name__ == "__main__":
    main()
