// The server accepts a single osu! application and loopback redirect, never a caller-supplied URL.
const redirect = "http://127.0.0.1:43841/oauth/callback";
const upstream = "https://osu.ppy.sh/oauth/token";
const maxBody = 12288;
const encoder = new TextEncoder();

function reply(status, payload) {
    return Response.json(payload, { status, headers: {
        "Cache-Control": "private, no-store",
        "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    } });
}

export const failure = status => reply(status, { error: status });
const digest = async value => new Uint8Array(await crypto.subtle.digest("SHA-256", encoder.encode(value)));
const hex = bytes => Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
export const challengeFor = async verifier => btoa(String.fromCharCode(...await digest(verifier)))
    .replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");

async function limitedJSON(message, limit) {
    if (!message.body || Number(message.headers.get("content-length") || 0) > limit) throw Error();
    const reader = message.body.getReader();
    const buffer = new Uint8Array(limit);
    let length = 0;
    for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        if (value.length > limit - length) {
            await reader.cancel();
            throw Error();
        }
        buffer.set(value, length);
        length += value.length;
    }
    const value = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(buffer.subarray(0, length)));
    if (!value || typeof value !== "object" || Array.isArray(value)) throw Error();
    return value;
}

// In-memory SQLite stores ticket digests, S256 challenges and short-lived abuse counters.
export class Sessions {
    constructor(storage) {
        this.storage = storage;
        this.sql = storage.sql;
        this.sql.exec("CREATE TABLE IF NOT EXISTS attempts (k TEXT PRIMARY KEY, n INTEGER, until INTEGER)");
        this.sql.exec("CREATE TABLE IF NOT EXISTS tickets (k TEXT PRIMARY KEY, proof TEXT, until INTEGER)");
        this.sql.exec("CREATE INDEX IF NOT EXISTS expiry ON tickets(until)");
    }

    cleanup(now) {
        this.sql.exec("DELETE FROM tickets WHERE until <= ?", now);
        this.sql.exec("DELETE FROM attempts WHERE until <= ?", now);
    }

    allow(route, ipKey, now) {
        const add = key => {
            const row = [...this.sql.exec("INSERT INTO attempts VALUES (?, 1, ?) ON CONFLICT(k) DO UPDATE SET n=n+1 RETURNING n",
                key, (Math.floor(now / 60000) + 1) * 60000)][0];
            return row.n;
        };
        return this.storage.transactionSync(() => {
            this.cleanup(now);
            const starting = route === "/v1/begin";
            return add(route) <= (starting ? 240 : 90) && add(route + ipKey) <= (starting ? 30 : 15);
        });
    }

    issue(key, proof, now) {
        this.sql.exec("INSERT INTO tickets VALUES (?, ?, ?)", key, proof, now + 300000);
    }

    redeem(key, proof, now) {
        return [...this.sql.exec("DELETE FROM tickets WHERE k = ? AND proof = ? AND until > ? RETURNING k",
            key, proof, now)].length === 1;
    }
}

// This response came directly from the provider over TLS. Never use a client-supplied
// token or claims as authorization. Reject unexpected scopes before forwarding a grant.
function publicGrant(data) {
    const token = data.access_token;
    if (typeof token !== "string" || !/^[!-~]{1,24576}$/.test(token) ||
        !Number.isSafeInteger(data.expires_in) || data.expires_in <= 60) return false;
    let scopes = typeof data.scope === "string" ? data.scope.split(" ") : null;
    if (token.split(".").length === 3) {
        const payload = token.split(".")[1].replaceAll("-", "+").replaceAll("_", "/");
        const claims = JSON.parse(atob(payload));
        if (Array.isArray(claims.scopes)) scopes = claims.scopes;
    }
    return Array.isArray(scopes) && scopes.includes("public") &&
        scopes.every(s => s === "identify" || s === "public");
}

async function exchange(env, input, send) {
    try {
        const result = await send(upstream, {
            method: "POST", redirect: "manual", signal: AbortSignal.timeout(18000),
            headers: { "Content-Type": "application/x-www-form-urlencoded", Accept: "application/json",
                "User-Agent": "PrivateDuel/1" },
            body: new URLSearchParams({ client_id: env.OSU_CLIENT_ID, client_secret: env.OSU_CLIENT_SECRET,
                grant_type: "authorization_code", code: input.code, code_verifier: input.verifier, redirect_uri: redirect }),
        });
        if (result.status === 429) return failure(429);
        if (result.status === 400) return failure(400);
        if (result.status === 401) return failure(503);
        if (result.status !== 200) return failure(502);
        const grant = await limitedJSON(result, 65536);
        if (!publicGrant(grant)) return failure(502);
        return reply(200, { access_token: grant.access_token, expires_in: Math.min(86400, grant.expires_in) });
    } catch {
        return failure(502);
    }
}

export async function handle(request, env, sessions, ip, send = fetch, clock = Date.now) {
    const url = new URL(request.url);
    if (url.search || url.hash || !["/health", "/v1/begin", "/v1/exchange"].includes(url.pathname)) return failure(404);
    if (!/^[1-9][0-9]{0,9}$/.test(env.OSU_CLIENT_ID) || !env.OSU_CLIENT_SECRET) return failure(503);
    if (url.pathname === "/health") {
        return request.method === "GET" ? reply(200, { service: "private-duel", version: 1, client: env.OSU_CLIENT_ID })
            : failure(405);
    }
    if (request.method !== "POST") return failure(405);
    if (request.headers.has("Origin") || request.headers.has("Sec-Fetch-Site")) return failure(403);
    if (!/^application\/json(?:\s*;.*)?$/i.test(request.headers.get("Content-Type") || "")) return failure(415);
    if (!ip || ip.length > 100) return failure(403);
    const now = clock();
    const addr = hex(await digest([env.OSU_CLIENT_SECRET, Math.floor(now / 60000), ip].join("\n")));
    if (!sessions.allow(url.pathname, addr, now)) return failure(429);
    let body;
    try {
        body = await limitedJSON(request, maxBody);
    } catch {
        return failure(400);
    }
    if (url.pathname === "/v1/begin") {
        if (Object.keys(body).length !== 1 || typeof body.challenge !== "string" ||
            !/^[a-zA-Z0-9_-]{43}$/.test(body.challenge)) return failure(400);
        const ticket = hex(crypto.getRandomValues(new Uint8Array(32)));
        sessions.issue(hex(await digest(ticket)), body.challenge, clock());
        return reply(200, { ticket, client: env.OSU_CLIENT_ID });
    }
    if (Object.keys(body).length !== 3 || typeof body.ticket !== "string" || !/^[0-9a-f]{64}$/.test(body.ticket) ||
        typeof body.verifier !== "string" || !/^[a-zA-Z0-9_-]{64}$/.test(body.verifier) ||
        typeof body.code !== "string" || !/^[!-~]{12,8192}$/.test(body.code)) return failure(400);
    if (!sessions.redeem(hex(await digest(body.ticket)), await challengeFor(body.verifier), clock())) return failure(410);
    return exchange(env, body, send);
}
