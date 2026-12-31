import bundledDatabase from "../database.json";

const databaseCache = bundledDatabase;
const databaseTextCache = JSON.stringify(databaseCache, null, 2);

const HEADERS = {
  "content-type": "application/json; charset=utf-8",
  "access-control-allow-origin": "*"
};

function json(data, status = 200) {
  const headers = {
    ...HEADERS,
    "cache-control": status === 200 ? "public, max-age=300" : "no-store"
  };
  if (status === 200) {
    headers["cloudflare-cdn-cache-control"] = "public, max-age=31536000";
  }
  return new Response(JSON.stringify(data, null, 2), { status, headers });
}

if (!Array.isArray(databaseCache) || !databaseCache.every(record =>
  record && typeof record.cdir === "string" &&
  typeof record.city === "string" &&
  typeof record.country === "string"
)) {
  throw new Error("Bundled IP location database is invalid");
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
        return new Response(databaseTextCache, {
          headers: {
            ...HEADERS,
            "cache-control": "public, max-age=0, must-revalidate",
            "cloudflare-cdn-cache-control": "public, max-age=31536000"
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

    try {
      const database = databaseCache;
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
