#!/usr/bin/env python3
import ipaddress as ip
import json
import re
import time
import threading
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

AWS = "https://ip-ranges.amazonaws.com/ip-ranges.json"
REACH = "http://ec2-reachability.amazonaws.com/prefixes-ipv4.json"
GCP = "https://www.gstatic.com/ipranges/cloud.json"
GCP_REGION = "me-central1"
GCP_COUNTRY = "Qatar"
GCP_CITY = "Doha, QA"
GEO = "https://photon.komoot.io/api/"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
CACHE_FILE = Path("scripts/cache.json")
_geo_lock = threading.Lock()
_last_nominatim = 0
LOCATIONS = [
    ("United States", "Ashburn, VA", "us-east-1"),
    ("United States", "Boardman, OR", "us-west-2"),
    ("United States", "Columbus, OH", "us-east-2"),
    ("United States", "Miami, FL", "us-east-1-mia-1", "us-east-1-mia-2", "us-east-1-wl1-mia-wlz-1"),
    ("United States", "San Jose, CA", "us-west-1"),
    ("Argentina", "Buenos Aires, AR", "us-east-1-bue-1"),
    ("Brazil", "Sao Paulo, BR", "sa-east-1"),
    ("Chile", "Santiago, CL", "us-east-1-scl-1"),
    ("Germany", "Frankfurt, DE", "eu-central-1"),
    ("Greece", "Athens, GR", "eu-central-1-ath-1"),
    ("India", "Mumbai, IN", "ap-south-1"),
    ("Indonesia", "Jakarta, ID", "ap-southeast-3"),
    ("Ireland", "Dublin, IE", "eu-west-1"),
    ("Israel", "Tel Aviv, IL", "il-central-1"),
    ("Italy", "Milan, IT", "eu-south-1"),
    ("Japan", "Osaka, JP", "ap-northeast-3"),
    ("Malaysia", "Kuala Lumpur, MY", "ap-southeast-5"),
    ("Mexico", "Queretaro, MX", "mx-central-1", "us-east-1-qro-1"),
    ("Peru", "Lima, PE", "us-east-1-lim-1"),
    ("Poland", "Warsaw, PL", "eu-central-1-waw-1"),
    ("Singapore", "Singapore, SG", "ap-southeast-1"),
    ("South Africa", "Cape Town, ZA", "af-south-1"),
    ("Switzerland", "Zurich, CH", "eu-central-2"),
    ("Turkey", "Istanbul, TR", "eu-central-1-ist-1"),
]

def fetch(url, timeout=40, attempts=6):
    req = urllib.request.Request(url, headers={"User-Agent": "roblox-server-locations/1.0"})
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == attempts - 1:
                raise
        except urllib.error.URLError:
            if attempt == attempts - 1:
                raise
        time.sleep(min(2 ** attempt, 20))

def region(nbg):
    return "-".join(nbg.split("-")[:3])

def extract_entries(text):
    """Read either the legacy country/city layout or the flat sorted layout."""
    entries = []
    country = city = city_note = None
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if (line and not line.startswith((" ", "-")) and i + 1 < len(lines)
                and re.fullmatch(r"-{3,}", lines[i + 1])):
            country = line.strip()
            city = None
            city_note = None
            continue
        if line.startswith("- ") and not line.startswith("  - "):
            city_header = line[2:].strip()
            city_note_match = re.fullmatch(r"(.*?)\s+\(([^()]*)\)", city_header)
            city = city_note_match.group(1).strip() if city_note_match else city_header
            city_note = city_note_match.group(2).strip() if city_note_match else None
            continue
        if not line.startswith("  - "):
            continue

        raw = line[4:].strip()
        metadata = re.search(r"\s+\[City=(.*?); Country=(.*?)\]\s*$", raw)
        entry_city, entry_country = city, country
        if metadata:
            entry_city, entry_country = metadata.group(1).strip(), metadata.group(2).strip()
            raw = raw[:metadata.start()].rstrip()

        match = re.match(
            r"((?:\d{1,3}\.){3}\d{1,3}(?:/\d{1,2})?)(.*)$",
            raw,
        )
        if not match or not entry_city or not entry_country:
            continue
        try:
            network = ip.ip_network(match.group(1), strict=False)
        except ValueError:
            continue
        entries.append({
            "network": network,
            "address": match.group(1),
            "note": match.group(2).strip(),
            "raw": raw,
            "city": entry_city,
            "city_note": city_note,
            "country": entry_country,
        })
    return entries


def entry_sort_key(entry):
    network = entry["network"]
    return (int(network.network_address), network.prefixlen, str(network),
            entry["country"], entry["city"], entry.get("display", entry.get("raw", "")))


def combined_entry_sort_key(entry):
    """Order Roblox first, then AWS ping targets, AWS ranges, and GCP ranges."""
    display = entry.get("display", entry.get("raw", ""))
    if "(Roblox)" in display or "(Roblox, PINGABLE)" in display:
        priority = 0
    elif "(AWS, PINGABLE)" in display:
        priority = 1
    elif "(AWS)" in display:
        priority = 2
    elif "(GCP)" in display:
        priority = 3
    else:
        priority = 4
    return (priority, *entry_sort_key(entry))


def render_grouped_entries(entries, header=None, preserve_order=False,
                           provider_priority=False):
    """Render countries, cities, and IPs in their configured order."""
    grouped = {}
    for entry in entries:
        grouped.setdefault(entry["country"], {}).setdefault(entry["city"], []).append(entry)

    out = list(header or [])
    for country in sorted(grouped, key=str.casefold):
        out.extend([country, "-" * len(country)])
        for city in sorted(grouped[country], key=str.casefold):
            city_note = next(
                (entry.get("city_note") for entry in grouped[country][city]
                 if entry.get("city_note")),
                None,
            )
            suffix = f" ({city_note})" if city_note else ""
            out.append(f"- {city}{suffix}")
            sort_key = combined_entry_sort_key if provider_priority else entry_sort_key
            for entry in sorted(grouped[country][city], key=sort_key):
                out.append(f"  - {entry.get('display', entry.get('raw', ''))}")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def render_grouped_file(title, separator, today, entries, preserve_order=False,
                        provider_priority=False):
    """Render the original grouped text format with sorted IPs per city."""
    header = [title, separator, f"Last updated: {today}", ""]
    return render_grouped_entries(
        entries, header, preserve_order=preserve_order,
        provider_priority=provider_priority,
    )


def render_aws_file(title, separator, today, entries):
    """Render AWS entries grouped by alphabetical country and city."""
    header = [title, separator, f"Last updated: {today}", ""]
    return render_grouped_entries(entries, header)


def sort_existing_location_file(text):
    """Sort verified entries by country, city, then numeric IP; preserve the footer."""
    lines = text.splitlines()
    header = lines[:3]
    blocks = []
    footer = []
    country = None
    current = None
    footer_started = False

    def finish_block():
        nonlocal current
        if current is not None:
            blocks.append(current)
            current = None

    i = 3
    while i < len(lines):
        line = lines[i]
        if (not footer_started and line and not line.startswith((" ", "-"))
                and i + 1 < len(lines) and re.fullmatch(r"-{3,}", lines[i + 1])):
            finish_block()
            country = line
            i += 2
            continue
        if not footer_started and line.startswith("- ") and not line.startswith("  - "):
            finish_block()
            current = {"country": country, "city": line[2:], "rows": []}
            i += 1
            continue
        if not footer_started and line.startswith("  - ") and current is not None:
            current["rows"].append(line)
            i += 1
            continue
        if not line.strip() and not footer_started:
            i += 1
            continue
        footer_started = True
        footer.append(line)
        i += 1
    finish_block()

    blocks.sort(key=lambda block: (
        (block["country"] or "").casefold(),
        block["city"].casefold(),
        block["city"],
    ))

    out = header + [""]
    last_country = None
    for block in blocks:
        block_country = block["country"] or "Unknown"
        if block_country != last_country:
            if last_country is not None:
                out.append("")
            out.extend([block_country, "-" * len(block_country)])
            last_country = block_country
        out.append("- " + block["city"])

        def ip_key(line):
            match = re.match(r"\s*-\s*((?:\d{1,3}\.){3}\d{1,3}(?:/\d{1,2})?)", line)
            if not match:
                raise ValueError(f"Invalid IP entry: {line}")
            network = ip.ip_network(match.group(1), strict=False)
            return (int(network.network_address), network.prefixlen, line)

        out.extend(sorted(block["rows"], key=ip_key))
        out.append("")

    if footer:
        while out and not out[-1].strip():
            out.pop()
        out.extend(["", *footer])
    return "\n".join(out).rstrip() + "\n"


def parse_list(text, org):
    records = []
    for entry in extract_entries(text):
        network = entry["network"]
        records.append({
            "cdir": str(network),
            "city": entry["city"].split(",")[0].strip(),
            "geo_city": entry["city"],
            "country": entry["country"],
            "org": org,
        })
    return records


def geocode(key):
    global _last_nominatim
    city, country = key
    url = GEO + "?" + urllib.parse.urlencode({"q": f"{city}, {country}", "limit": 1})
    try:
        feature = fetch(url, timeout=8, attempts=1).get("features", [])
        if feature:
            p = feature[0].get("properties", {})
            state = p.get("state") or p.get("state_district") or p.get("county") or p.get("city") or p.get("district") or ""
            if state:
                lon, lat = feature[0]["geometry"]["coordinates"]
                return key, (state, f"{lat:.5f},{lon:.5f}")
    except urllib.error.URLError:
        pass

    # Use Nominatim when Photon is unavailable or has no region.
    with _geo_lock:
        delay = 1.1 - (time.monotonic() - _last_nominatim)
        if delay > 0:
            time.sleep(delay)
        fallback = NOMINATIM + "?" + urllib.parse.urlencode({
            "q": f"{city}, {country}", "format": "jsonv2", "limit": 1
        })
        result = fetch(fallback, timeout=12, attempts=1)
        _last_nominatim = time.monotonic()
    if not result:
        raise RuntimeError(f"Could not geocode {city}, {country} with Photon or Nominatim")
    item = result[0]
    address = item.get("address", {})
    state = (address.get("state") or address.get("state_district") or address.get("county")
             or address.get("municipality") or address.get("city") or address.get("town")
             or address.get("village") or address.get("city_district") or city.split(",")[0])
    return key, (state.strip(), f"{float(item['lat']):.5f},{float(item['lon']):.5f}")
def main():
    with ThreadPoolExecutor(3) as pool:
        aws_future = pool.submit(fetch, AWS)
        reach_future = pool.submit(fetch, REACH)
        gcp_future = pool.submit(fetch, GCP)
        aws, reach, gcp = aws_future.result(), reach_future.result(), gcp_future.result()
    if (not aws.get("syncToken") or not isinstance(aws.get("prefixes"), list)
            or not isinstance(reach, list)
            or not gcp.get("syncToken") or not isinstance(gcp.get("prefixes"), list)):
        raise RuntimeError("Invalid AWS or GCP feeds")

    ping = {}
    for item in reach:
        if isinstance(item, dict):
            for r, values in item.items():
                if r not in ping and isinstance(values, dict):
                    for value in values.values():
                        try:
                            ping[r] = str(ip.IPv4Address(value))
                            break
                        except (ValueError, TypeError):
                            pass

    wanted = {(region(n), n) for row in LOCATIONS for n in row[2:]}
    groups = {key: set() for key in wanted}
    for p in aws["prefixes"]:
        key = (p.get("region"), p.get("network_border_group"))
        if key in groups:
            try:
                groups[key].add(ip.IPv4Network(p["ip_prefix"], strict=False))
            except (KeyError, ValueError, TypeError):
                pass

    # Google's feed includes IPv4 and IPv6 prefixes by region. The current
    # text format and database parser are IPv4-only, so use only IPv4 prefixes
    # explicitly scoped to Doha (me-central1).
    gcp_networks = set()
    for prefix in gcp["prefixes"]:
        if prefix.get("service") != "Google Cloud" or prefix.get("scope") != GCP_REGION:
            continue
        try:
            cidr = prefix.get("ipv4Prefix")
            if cidr:
                gcp_networks.add(ip.IPv4Network(cidr, strict=False))
        except (ValueError, TypeError):
            pass
    if not gcp_networks:
        raise RuntimeError(f"GCP validation failed: no IPv4 prefixes found for {GCP_REGION}")

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    # Build globally sorted AWS, GCP, and combined lists. Location metadata
    # stays on each row so sorting is independent of country/city grouping.
    all_entries = []
    aws_entries = []
    gcp_entries = []

    def add_entry(country, city, address, label, sort_address=None, city_note=None):
        network = ip.ip_network(sort_address or address, strict=False)
        entry = {
            "network": network,
            "display": f"{address} ({label})",
            "city": city,
            "city_note": city_note,
            "country": country,
        }
        all_entries.append(entry)
        if label.startswith("AWS"):
            aws_entries.append(entry)
        elif label.startswith("GCP"):
            gcp_entries.append(entry)

    aws_count = ping_count = 0
    for country, city, *nbgs in LOCATIONS:
        for n in nbgs:
            r = region(n)
            if r == n and r in ping:
                add_entry(country, city, f"{ping[r]}/32", "AWS, PINGABLE")
                ping_count += 1
                break
        nets = set()
        for n in nbgs:
            nets.update(ip.collapse_addresses(groups[(region(n), n)]))
        for net in nets:
            add_entry(country, city, str(net), "AWS")
            aws_count += 1
    if not aws_count or not ping_count:
        raise RuntimeError(f"AWS validation failed: {aws_count} CIDRs, {ping_count} pingable IPs")

    gcp_count = 0
    for network in sorted(gcp_networks, key=lambda net: (int(net.network_address), net.prefixlen)):
        add_entry(GCP_COUNTRY, GCP_CITY, str(network), "GCP")
        gcp_count += 1

    roblox_source_text = Path("roblox-ips.txt").read_text(encoding="utf-8")
    roblox_date_match = re.search(r"^Last updated:\s*(.+)$", roblox_source_text, re.MULTILINE)
    roblox_date = roblox_date_match.group(1).strip() if roblox_date_match else today
    roblox_entries = extract_entries(roblox_source_text)
    roblox_output_entries = []
    roblox_count = 0
    for entry in roblox_entries:
        network = entry["network"]
        note = entry["note"]
        label = "Roblox, PINGABLE" if "PINGABLE" in note.upper() else "Roblox"
        display = f"{network}{(' ' + note) if note else ''}"
        add_entry(
            entry["country"], entry["city"], display, label, str(network),
            city_note=entry.get("city_note"),
        )
        roblox_output_entries.append({
            "network": network,
            "raw": entry["raw"],
            "city": entry["city"],
            "city_note": entry.get("city_note"),
            "country": entry["country"],
        })
        roblox_count += 1

    all_title = "Combined Roblox, AWS, and GCP Server IP Addresses"
    all_text = render_grouped_file(
        all_title,
        "=" * len(all_title),
        today,
        all_entries,
        provider_priority=True,
    )
    aws_title = "AWS IP Ranges Associated with Roblox Servers"
    aws_text = render_aws_file(
        aws_title,
        "=" * len(aws_title),
        today,
        aws_entries,
    )
    gcp_title = "GCP IP Ranges Associated with Roblox Servers"
    gcp_text = render_grouped_file(
        gcp_title,
        "=" * len(gcp_title),
        today,
        gcp_entries,
    )
    roblox_text = render_grouped_file(
        "Roblox Roblox Server IP Addresses",
        "============================================",
        roblox_date,
        roblox_output_entries,
    )

    records = (parse_list(aws_text, "AWS") + parse_list(gcp_text, "GCP")
               + parse_list(roblox_text, "Roblox"))
    keys = {(x["geo_city"], x["country"]) for x in records}
    cache = {"version": 1, "locations": {}}
    if CACHE_FILE.exists():
        try:
            loaded = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("locations"), dict):
                cache = loaded
        except (OSError, json.JSONDecodeError):
            print("Geocode cache unreadable; rebuilding it.")

    locations = {}
    for city, country in keys:
        candidates = (
            cache["locations"].get(f"{city}|{country}"),
            cache["locations"].get(f"{city.split(',')[0].strip()}|{country}"),
        )
        value = next((
            item for item in candidates
            if isinstance(item, dict)
            and isinstance(item.get("region"), str) and item["region"].strip()
            and isinstance(item.get("loc"), str) and item["loc"]
        ), None)
        if value:
            locations[(city, country)] = (value["region"].strip(), value["loc"])

    missing = keys - locations.keys()
    if missing:
        print(f"Geocoding {len(missing)} uncached locations; {len(locations)} loaded from cache.")
        with ThreadPoolExecutor(2) as pool:
            jobs = [pool.submit(geocode, key) for key in sorted(missing)]
            fresh = {}
            for done, future in enumerate(as_completed(jobs), 1):
                key, value = future.result()
                fresh[key] = value
                city, country = key
                state, coords = value
                cache["locations"][f"{city}|{country}"] = {"region": state, "loc": coords}
                CACHE_FILE.write_text(
                    json.dumps(cache, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
                )
                print(f"Geocoded {done}/{len(jobs)}: {city}, {country}", flush=True)
        locations.update(fresh)
    else:
        print(f"Loaded all {len(locations)} geocoding results from cache.")

    for item in records:
        item["region"], coords = locations[(item["geo_city"], item["country"])]
        lat, lon = map(float, coords.split(","))
        item["loc"] = f"{lat:.4f},{lon:.4f}"
        del item["geo_city"]
        item["region"] = item["region"]
    records = [{
        "cdir": x["cdir"], "city": x["city"], "region": x["region"],
        "country": x["country"], "loc": x["loc"], "org": x["org"]
    } for x in records]
    records.sort(key=lambda x: (
        x["country"].casefold(),
        x["city"].casefold(),
        int(ip.ip_network(x["cdir"]).network_address),
        ip.ip_network(x["cdir"]).prefixlen,
        x["org"],
    ))
    if len(records) < 10:
        raise RuntimeError(f"Database validation failed: only {len(records)} records")

    Path("aws-ips.txt").write_text(aws_text, encoding="utf-8")
    Path("gcp-ips.txt").write_text(gcp_text, encoding="utf-8")
    Path("all-ips.txt").write_text(all_text, encoding="utf-8")
    Path("roblox-ips.txt").write_text(roblox_text, encoding="utf-8")
    verified_text = sort_existing_location_file(Path("roblox-verified-ips.txt").read_text(encoding="utf-8"))
    Path("roblox-verified-ips.txt").write_text(verified_text, encoding="utf-8")
    database = json.dumps(records, indent=2, ensure_ascii=False) + "\n"
    Path("database.json").write_text(database, encoding="utf-8")
    print(f"Built {aws_count} AWS ranges, {ping_count} pingable IPs, {gcp_count} GCP ranges, and {len(records)} database records; AWS syncToken={aws['syncToken']}; GCP syncToken={gcp['syncToken']}")

if __name__ == "__main__":
    main()
