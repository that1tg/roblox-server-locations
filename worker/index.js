const DATABASE_URLS = [
  "https://raw.githubusercontent.com/that1tg/roblox-server-locations/refs/heads/main/database.json",
  "https://cdn.jsdelivr.net/gh/that1tg/roblox-server-locations@main/database.json"
];

let databaseCache;
let databaseTextCache;
let databaseEtag;
let databaseLastCheckedAt = 0;
let lastGlobalLookupAt = 0;
const lastUserLookupAt = new Map();

// Keep the parsed database in each isolate and revalidate its GitHub ETag
// periodically. The full JSON is downloaded again only when the GitHub blob changes.
const DATABASE_REVALIDATE_INTERVAL = 60_000;
const USER_LOOKUP_INTERVAL = 2_000;
const GLOBAL_LOOKUP_INTERVAL = 1_000;

const HEADERS = {
  "content-type": "application/json; charset=utf-8",
  "access-control-allow-origin": "*",
  "cache-control": "public, max-age=300"
};

function json(data, status = 200, cacheControl = status === 200
  ? "public, max-age=300, stale-while-revalidate=60"
  : "no-store") {
  return new Response(JSON.stringify(data, null, 2), {
    status,
    headers: {
      ...HEADERS,
      "cache-control": cacheControl
    }
  });
}

function parseIPv4(value) {
  const parts = value.split(".");
  if (parts.length !== 4) return null;
  let result = 0;
  for (const part of parts) {
    if (!/^\d{1,3}$/.test(part)) return null;
    const octet = Number(part);
    if (octet > 255) return null;
    result = ((result << 8) | octet) >>> 0;
  }
  return result;
}

function parseIPv6(value) {
  if (!value || value.includes("%") || (value.match(/::/g) || []).length > 1) return null;

  if (value.includes(".")) {
    const lastColon = value.lastIndexOf(":");
    if (lastColon < 0) return null;
    const ipv4 = parseIPv4(value.slice(lastColon + 1));
    if (ipv4 === null) return null;
    value = value.slice(0, lastColon + 1) +
      ((ipv4 >>> 16) & 0xffff).toString(16) + ":" +
      (ipv4 & 0xffff).toString(16);
  }

  const compressed = value.includes("::");
  const halves = value.split("::");
  const left = halves[0] ? halves[0].split(":") : [];
  const right = compressed && halves[1] ? halves[1].split(":") : [];
  const missing = 8 - left.length - right.length;

  if ((compressed && missing < 1) || (!compressed && missing !== 0)) return null;
  const groups = [...left, ...Array(compressed ? missing : 0).fill("0"), ...right];
  if (groups.length !== 8 || groups.some(group => !/^[0-9a-f]{1,4}$/i.test(group))) return null;

  return groups.reduce((result, group) => (result << 16n) | BigInt("0x" + group), 0n);
}

function matchesCIDR(ip, cidr, version) {
  const [address, prefixText] = cidr.split("/");
  const bits = version === 4 ? 32 : 128;
  const network = version === 4 ? parseIPv4(address) : parseIPv6(address);
  const prefix = prefixText === undefined ? bits : Number(prefixText);

  if (network === null || !Number.isInteger(prefix) || prefix < 0 || prefix > bits) return false;

  if (version === 4) {
    const mask = prefix === 0 ? 0 : (0xffffffff << (32 - prefix)) >>> 0;
    return ((ip & mask) >>> 0) === ((network & mask) >>> 0);
  }

  const mask = prefix === 0 ? 0n : ((1n << BigInt(prefix)) - 1n) << BigInt(bits - prefix);
  return (ip & mask) === (network & mask);
}

function parseDatabase(text) {
  const records = [];
  let start = -1;
  let depth = 0;
  let inString = false;
  let escaped = false;

  for (let i = 0; i < text.length; i++) {
    const char = text[i];

    if (inString) {
      if (escaped) escaped = false;
      else if (char === "\\") escaped = true;
      else if (char === '"') inString = false;
      continue;
    }

    if (char === '"') {
      inString = true;
    } else if (char === "{") {
      if (depth === 0) start = i;
      depth++;
    } else if (char === "}") {
      depth--;
      if (depth < 0) throw new Error("Invalid database");
      if (depth === 0 && start !== -1) {
        records.push(JSON.parse(text.slice(start, i + 1)));
        start = -1;
      }
    }
  }

  if (depth !== 0 || inString || !records.length) {
    throw new Error("Invalid database");
  }
  return records;
}

async function loadDatabase(etag) {
  const failures = [];

  for (let index = 0; index < DATABASE_URLS.length; index++) {
    const url = DATABASE_URLS[index];
    try {
      const headers = index === 0 && etag ? { "If-None-Match": etag } : {};
      const response = await fetch(url, {
        headers,
        // GitHub is the source of truth. Do not let an intermediary cache hide
        // a newly committed database version from the ETag revalidation.
        cf: { cacheTtl: 0 }
      });

      if (response.status === 304 && databaseCache) {
        return { notModified: true, etag };
      }
      if (!response.ok) throw new Error(`HTTP ${response.status}`);

      const text = await response.text();
      const records = parseDatabase(text);
      if (!records.every(record =>
        record && typeof record.cdir === "string" &&
        typeof record.city === "string" &&
        typeof record.country === "string"
      )) {
        throw new Error("Database contains an invalid record");
      }

      return {
        text,
        records,
        etag: index === 0 ? response.headers.get("ETag") || undefined : undefined
      };
    } catch (error) {
      const reason = error instanceof Error ? error.message : "Unknown error";
      failures.push(`${new URL(url).hostname}: ${reason}`);
      console.error("IP location database source failed:", url, reason);
    }
  }

  throw new Error(`All IP location database sources failed: ${failures.join("; ")}`);
}

async function getDatabase() {
  const now = Date.now();
  if (databaseCache && now - databaseLastCheckedAt < DATABASE_REVALIDATE_INTERVAL) {
    return databaseCache;
  }

  // Do not share an in-flight Promise between Worker requests. Cloudflare
  // binds pending Promises to the request that created them, so a later
  // request must not await a Promise left over from an earlier request.
  try {
    const snapshot = await loadDatabase(databaseEtag);
    if (!snapshot.notModified) {
      databaseCache = snapshot.records;
      databaseTextCache = snapshot.text;
      databaseEtag = snapshot.etag;
    }
    databaseLastCheckedAt = Date.now();
  } catch (error) {
    // Keep serving the last known-good snapshot if GitHub is temporarily down.
    // Retry after the normal interval instead of failing every API request.
    databaseLastCheckedAt = Date.now();
    if (!databaseCache) throw error;
    console.error("Using cached IP location database after revalidation failure:",
      error instanceof Error ? error.message : "Unknown error");
  }

  return databaseCache;
}

async function getDatabaseText() {
  await getDatabase();
  return databaseTextCache;
}

async function getExternalLocation(ip) {
  const failures = [];

  try {
    const response = await fetch(`https://ipinfo.io/${encodeURIComponent(ip)}/json`, {
      cf: { cacheTtl: 3600, cacheEverything: true }
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    if (!data.ip || data.error) throw new Error("IPinfo returned no result");

    return {
      api: "ipinfo",
      ip,
      city: data.city || "",
      region: data.region || "",
      country: data.country || "",
      ...(data.loc ? { loc: data.loc } : {}),
      ...(data.org ? { org: data.org } : {})
    };
  } catch (error) {
    const reason = error instanceof Error ? error.message : "Unknown error";
    failures.push(`IPinfo: ${reason}`);
    console.error("IPinfo lookup failed:", reason);
  }

  try {
    const response = await fetch(`https://ipwho.is/${encodeURIComponent(ip)}`, {
      cf: { cacheTtl: 3600, cacheEverything: true }
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    if (data.success !== true || !data.ip) {
      throw new Error(data.message || "ipwho.is returned no result");
    }

    const hasCoordinates =
      Number.isFinite(data.latitude) && Number.isFinite(data.longitude);

    return {
      api: "ipwho.is",
      ip,
      city: data.city || "",
      region: data.region || "",
      country: data.country || "",
      ...(hasCoordinates ? { loc: `${data.latitude},${data.longitude}` } : {}),
      ...(data.connection && data.connection.isp
        ? { org: data.connection.isp }
        : {})
    };
  } catch (error) {
    const reason = error instanceof Error ? error.message : "Unknown error";
    failures.push(`ipwho.is: ${reason}`);
    console.error("ipwho.is lookup failed:", reason);
  }

  throw new Error(`All external IP geolocation providers failed: ${failures.join("; ")}`);
}

export default {
  async fetch(request) {
    const url = new URL(request.url);

    if (request.method === "OPTIONS") {
      return new Response(null, {
        headers: {
          "access-control-allow-origin": "*",
          "access-control-allow-methods": "GET, OPTIONS",
          "access-control-allow-headers": "Content-Type",
          "access-control-max-age": "86400"
        }
      });
    }

    if (request.method !== "GET") return json({ error: "Method not allowed" }, 405);

    if (url.pathname === "/") {
      return Response.redirect(new URL("/database.json", url), 302);
    }

    if (url.pathname === "/database.json") {
      try {
        return new Response(await getDatabaseText(), {
          headers: {
            ...HEADERS,
            "cache-control": "public, max-age=300, stale-while-revalidate=60"
          }
        });
      } catch (error) {
        const detail = error instanceof Error ? error.message : "Unknown error";
        console.error("Database endpoint failed:", detail);
        return json({ error: "Could not load database", detail }, 502);
      }
    }

    const match = url.pathname.match(/^\/([^/]+)\/json\/?$/);
    if (!match) return json({ error: "Use /{ip}/json" }, 400);

    let requestedIP;
    try {
      requestedIP = decodeURIComponent(match[1]);
    } catch {
      return json({ error: "Invalid IP address" }, 400);
    }

    const ipv4 = parseIPv4(requestedIP);
    const ipv6 = ipv4 === null ? parseIPv6(requestedIP) : null;
    const version = ipv4 !== null ? 4 : ipv6 !== null ? 6 : 0;
    const ip = version === 4 ? ipv4 : ipv6;
    if (!version) return json({ error: "Invalid IP address" }, 400);

    const now = Date.now();
    const userIP = request.headers.get("CF-Connecting-IP") || "unknown";
    const lastUserLookup = lastUserLookupAt.get(userIP) || 0;

    if (
      now - lastUserLookup < USER_LOOKUP_INTERVAL ||
      now - lastGlobalLookupAt < GLOBAL_LOOKUP_INTERVAL
    ) {
      return new Response(
        '<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Error 429</title><style>body{font-family:Arial,sans-serif;background:Canvas;color:CanvasText;margin:0;padding:40px}h1{font-size:24px;font-weight:500}p{color:GrayText;font-size:14px}</style><script>setTimeout(() => location.reload(), 2000)</script></head><body><h1>Error 429</h1><p>Too many requests. Please wait a moment.</p></body></html>',
        {
          status: 429,
          headers: {
            "content-type": "text/html; charset=utf-8",
            "cache-control": "no-store"
          }
        }
      );
    }

    lastUserLookupAt.set(userIP, now);
    lastGlobalLookupAt = now;

    for (const [ip, timestamp] of lastUserLookupAt) {
      if (now - timestamp >= USER_LOOKUP_INTERVAL) lastUserLookupAt.delete(ip);
    }

    try {
      const database = await getDatabase();
      const entry = database.find(item =>
        typeof item.cdir === "string" && matchesCIDR(ip, item.cdir, version)
      );

      if (entry) {
        return json({
          api: "local",
          ip: requestedIP,
          city: entry.city || "",
          region: entry.region || "",
          country: entry.country || "",
          loc: entry.loc || "",
          org: entry.org || ""
        });
      }

      return json(await getExternalLocation(requestedIP));
    } catch (error) {
      const detail = error instanceof Error ? error.message : "Unknown error";
      console.error("IP location lookup failed:", detail);
      return json({ error: "Could not load IP location data", detail }, 502);
    }
  }
};
