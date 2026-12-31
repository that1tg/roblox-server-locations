# Roblox Server IP Addresses, Locations, and Datacenter Reference

Find **Roblox game server IP ranges**, estimated **Roblox server locations**, and documented **game-instance IP observations** in one community-maintained reference. The project organizes known Roblox-associated IPv4 ranges by country and city, separates Roblox-registered networks from AWS- and GCP-associated ranges, and provides evidence notes to help readers judge location reliability.

> **Unofficial community project:** This repository is not affiliated with, endorsed by, or maintained by Roblox. City labels are estimates based on available evidence; they are not confirmation of a physical Roblox data center.

## Quick links: Roblox server IP lists

| File | What it contains | Use it for |
| --- | --- | --- |
| [`roblox-verified-ips.txt`](roblox-verified-ips.txt) | Game-instance IP observations, estimated locations, ICMP endpoint notes, and location confidence | Best starting point when looking for documented Roblox game-server IPs and location evidence |
| [`roblox-ips.txt`](roblox-ips.txt) | IPv4 ranges registered to Roblox, grouped by estimated location | Finding Roblox-registered server IP ranges by city or region |
| [`aws-ips.txt`](aws-ips.txt) | AWS-owned ranges associated with Roblox server use | Reviewing Roblox-associated Amazon Web Services IP ranges |
| [`gcp-ips.txt`](gcp-ips.txt) | Google Cloud IPv4 prefixes published for the Doha region (`me-central1`) | Reviewing Google Cloud's Qatar-region public IPv4 ranges |
| [`all-ips.txt`](all-ips.txt) | Combined Roblox-registered, AWS-associated, and GCP regional IP range list | Searching the broadest consolidated list of Roblox-associated and cloud-provider IPs |

**Looking for a specific city?** Open the relevant list and use your browser's Find feature (Ctrl+F) to search for a city, country, or IP prefix.

## JSON API

### Hosted API

The community-hosted Cloudflare Worker API is available at:

```text
GET https://api.rblxgeo.workers.dev/{ip}/json
```

Example:

```text
https://api.rblxgeo.workers.dev/128.116.115.33/json
```

The API checks this project's CIDR database first. If an address is not present in the local database, the Worker tries external IP-geolocation providers (IPinfo, then ipwho.is). Results are estimates, not confirmation of a physical Roblox server location.

The database can also be retrieved directly from the Worker:

```text
https://api.rblxgeo.workers.dev/database.json
```

### Use the database yourself

If you would rather not send IP lookup requests to the hosted API, download the database and perform CIDR matching in your own application:

- **Raw GitHub database:** [database.json](https://raw.githubusercontent.com/that1tg/roblox-server-locations/refs/heads/main/database.json)
- **Repository copy:** [database.json](database.json)

The file is a JSON array of records containing a CIDR prefix (`cdir`), city, region, country, and optional location/organization metadata. Your application can download it and perform IPv4/IPv6 CIDR matching locally. A local-only implementation does not need to send the target IP to this project's Worker or to its fallback geolocation providers.

### Run your own API

The Worker source is in [`worker/index.js`](worker/index.js), with deployment settings in [`wrangler.jsonc`](wrangler.jsonc). To deploy your own copy:

1. Fork or clone this repository.
2. Install and authenticate [Cloudflare Wrangler](https://developers.cloudflare.com/workers/wrangler/).
3. Run `npx wrangler deploy` from the repository root.

The Wrangler configuration names the Worker `api`. Cloudflare's `workers.dev` hostname also includes your account's Workers subdomain. To use the exact address `api.rblxgeo.workers.dev`, the account's Workers subdomain must be `rblxgeo`; otherwise, use the hostname Cloudflare assigns to your account.

### Caching

The complete `database.json` file is bundled into the Worker when Cloudflare builds a deployment. **IP lookups do not fetch the database from GitHub at runtime**, and they do not make a database subrequest. The Worker also serves the bundled snapshot at `/database.json`.

When the repository's `database.json` changes on `main`, the connected Cloudflare Workers Build starts a new deployment. The new Worker version includes the updated database. Workers Cache uses version-isolated entries by default, so the new version does not reuse cached API responses from the previous version. The update becomes active as the deployment rolls out; it is not instantaneous at the exact Git push.

Workers Cache is enabled in `wrangler.jsonc`. Successful GET responses are cached at Cloudflare's edge for up to one year per Worker version; API responses remain browser-cacheable for five minutes, while browsers revalidate `/database.json`. A new Worker deployment automatically starts with a fresh edge cache.

The database file is a standard JSON array, so it can also be downloaded and parsed directly by self-hosted applications. External geolocation-provider requests (IPinfo, then ipwho.is) are still made only when an IP is not found in the bundled local database.


## How to identify a Roblox game-server IP

The primary evidence for an IP used by a live Roblox game instance is Roblox's in-game performance diagnostic:

1. Join a Roblox experience and wait for the game instance to connect.
2. Focus the Roblox game window and press **Ctrl+Shift+F3**.
3. Find the diagnostic line beginning with `Datacenter fetched IPV4,`.
4. Record the exact IPv4 address and keep a screenshot of the diagnostic.

Example:

```text
Datacenter fetched IPV4, 128.116.115.33
```

This is direct evidence that the address was reported by a game instance. A subnet match, registry record, geolocation result, or website connection alone does not prove that an IP hosted that game instance.

## How Roblox server locations are researched

Location labels are estimates supported by multiple types of evidence. No single lookup should be treated as definitive.

- **IP geolocation databases:** Check the exact IP with [iplocation.net](https://www.iplocation.net/) and review **Compare Results by Provider**. Record provider disagreements rather than assuming every result is correct.
- **San Mateo geolocation results:** Some providers may report San Mateo, California. Roblox does not have data centers in San Mateo; ignore that result or treat it as if the provider did not return a usable location. Do not use it as location evidence.
- **Globalping latency tests:** Use [Globalping](https://globalping.io/) to test the exact target from probes in relevant locations. Record the measurement URL, probe city, network/ASN, packet loss, and RTT statistics. Akamai Connected Cloud probes can provide useful additional vantage points, but they are optional.
- **Latency comparison:** For a candidate city, use the **average RTT of the single lowest-latency eligible probe in that city**. Do not average the RTTs of all probes in that city for the confidence threshold. Record the selected probe and its average RTT.
- **ICMP limitations:** Some IPs do not answer ping. Record `ICMP=No response` when appropriate. A timeout does not prove that an IP is invalid or unused.
- **Related endpoints:** If a nearby address is tested instead of the exact game-instance IP, label it separately. For example, an `.3` endpoint is not the same address as an instance ending in `.33`; its result is indirect evidence only.

## San Francisco Bay Area: SJC / SFO

Roblox's `game.ServerRegion` value uses a three-letter airport code for the airport nearest the data center; it does not identify a specific building or guarantee that the facility is inside the named city.

The **Roblox-registered prefixes** use **San Jose, CA (San Francisco Bay Area; exact city unconfirmed)** as a cautious display label because the available public evidence does not reliably distinguish the exact metro-area assignment or the type of Roblox infrastructure present. This applies to the Roblox prefixes only; AWS's separate **San Jose, CA (`us-west-1`)** region remains unchanged.

**The infrastructure split is unknown.** This project has not established what Roblox services or infrastructure are present in San Jose versus San Francisco, or whether either location hosts live game instances, edge/network equipment, or other services. Do not interpret the combined label as proof of a Roblox-operated physical data center in both cities, or as evidence that every listed IP belongs to both cities.

### Server-region code evidence

- **SFO** — included in a Roblox staff-posted list of current server-region codes on December 8, 2026.
- **SJC** — appeared in an earlier community-provided example, but was absent from the staff-posted list above. Treat SJC as community-reported and not independently confirmed as a current Roblox server-region code.

Sources: [Roblox announcement explaining `game.ServerRegion`](https://devforum.roblox.com/t/read-your-games-server-region-with-new-api/4996710), [community example listing SJC and SFO](https://devforum.roblox.com/t/read-your-games-server-region-with-new-api/4996710/10), and [Roblox staff's December 8 list of current codes](https://devforum.roblox.com/t/read-your-games-server-region-with-new-api/4996710/29).

The coordinates in `database.json` are an approximate Bay Area midpoint for display and matching purposes, not a measured data-center location. The Roblox prefixes are marked **Reserved** in the city heading in `roblox-ips.txt`, not individually on each IP line; they are not verified live game-instance IPs. AWS `us-west-1` ranges remain listed separately as **San Jose, CA**.

## Roblox hostname verification

Roblox hostname verification is an additional location check. The hostname pattern is:

```text
edge-term4-<identifier>.roblox.com
```

A hostname contributes the final confidence point only when all of the following are true:

1. The hostname matches the `edge-term4-<identifier>.roblox.com` pattern.
2. Its DNS A record resolves to the **exact IPv4 address being evaluated**. A different address in the same /24 is not an exact match.
3. The location represented by the identifier agrees with the city selected by the latency and other location evidence.
4. The selected city's lowest-latency probe has an average RTT of **1.5 ms or less**.

A hostname resolving to a different IP, no matching hostname being found, or an identifier that conflicts with the measured location does not qualify for 100% confidence. Do not apply a hostname match to every address in a CIDR range: verify each exact IP separately.

**Conflicting evidence example:** If `edge-term4-fra2.roblox.com` resolves to the evaluated IP but the lowest-latency eligible probe is in Amsterdam rather than Frankfurt, classify the IP in Amsterdam when the other location evidence supports Amsterdam. The Frankfurt identifier is contradictory evidence, so it does not earn the hostname bonus; the location can receive 99% confidence when its latency is 1.5 ms or less.

## Location confidence ratings

Confidence is a maintainer's assessment of the reliability of the **listed location**, not a statistical probability or guarantee. Apply the following rules using the selected city's lowest-latency eligible probe (the probe's average RTT):

| Confidence | Requirement |
| ---: | --- |
| **100%** | All existing location checks pass; the lowest-latency probe in the selected city averages **1.5 ms or less**; and a matching `edge-term4` hostname resolves to the exact evaluated IP and identifies that same city. |
| **99%** | The other location checks support the selected city and its lowest-latency probe averages **1.5 ms or less**, but the Roblox hostname check is absent, does not resolve to the exact IP, or conflicts with the measured city. |
| **95%** | The selected city's lowest-latency eligible probe averages **more than 1.5 ms but less than 2.0 ms**. |
| **90%** | The selected city's lowest-latency eligible probe averages **2.0 ms or more**. |

The latency-based 95% and 90% tiers take precedence over the 99% and 100% tiers. In particular, a matching hostname cannot restore 100% confidence when the selected city's lowest-latency probe averages more than 1.5 ms. The 90% tier is the lowest latency tier currently defined; reassess the entry if other evidence suggests the location itself is wrong.

## Understanding the verified IP list

The verified list distinguishes three separate details:

- **Instance:** The address reported by Roblox's game diagnostic.
- **ICMP:** The address used for a ping measurement. It may be a related endpoint rather than the instance address.
- **Confidence:** The maintainer's assessment of how reliable the listed **location** is, following the confidence rules above. It does not rate confidence in the ICMP endpoint or the game-instance IP observation.

A location confidence rating should reflect the consistency and quality of the available evidence. Review the linked or submitted evidence before relying on a location label.

## Network ownership and classification

- **Roblox-registered ranges** are assigned to Roblox according to public Internet registry records. Registration does not prove that every IP in a range runs a Roblox game server.
- **AWS-associated ranges** are owned by Amazon Web Services and included only where there is evidence connecting the range to Roblox server use. AWS ownership alone is not enough.
- **GCP regional ranges** in `gcp-ips.txt` are the IPv4 prefixes that Google's public feed assigns to `me-central1` (Doha). Their inclusion identifies Google's published regional allocation; it does not prove that Roblox uses every address in those prefixes. The daily IP rebuild refreshes this file from Google's feed and includes the prefixes in `all-ips.txt` and `database.json`.
- **Estimated city labels** are based on geolocation, registry information, and network measurements. They do not identify a building or physical data-center facility.

IP assignments, routing, and service usage can change. Lists may be incomplete or become outdated; use the evidence and dates when evaluating results.

## Contributing new Roblox server IP evidence

Have a game-instance IP or better location evidence? Read [CONTRIBUTING.md](CONTRIBUTING.md) before submitting. Contributions should include the exact diagnostic observation, geolocation provider results, Roblox hostname/DNS evidence where available, and Globalping measurements.

## Reference sources

- [Roblox](https://www.roblox.com/)
- [ARIN RDAP](https://www.arin.net/)
- [AWS public IP address ranges](https://ip-ranges.amazonaws.com/ip-ranges.json)
- [AWS IP address geolocation feed](https://ip-ranges.amazonaws.com/geo-ip-feed.csv)
- [Google Cloud public IP ranges](https://www.gstatic.com/ipranges/cloud.json)
- [iplocation.net](https://www.iplocation.net/)
- [Globalping](https://globalping.io/)

---

*Search topics: Roblox server IP addresses, Roblox server IP list, Roblox game server IP lookup, Roblox datacenter locations, Roblox server locations by city, Roblox game-instance IPs, Roblox IPv4 ranges, Roblox AWS server IPs, Google Cloud Qatar IP ranges, and Roblox server location research.*
