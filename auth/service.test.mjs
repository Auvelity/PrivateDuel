import assert from "node:assert/strict";
import test from "node:test";
import { once } from "node:events";
import { challengeFor, handle, Sessions } from "./service.mjs";
import { createAuthServer, memoryStorage } from "./standalone.mjs";

const env = { OSU_CLIENT_ID: "101", OSU_CLIENT_SECRET: "stub" };
const address = "192.0.2.1";
const base = "https://duel.example";
const verifier = "a".repeat(64);
const challenge = await challengeFor(verifier);
const code = "example-authorization-code";
const token = "hdr." + Buffer.from(JSON.stringify({ scopes: ["public", "identify"] })).toString("base64url") + ".sig";
const grant = { access_token: token, refresh_token: "omit", expires_in: 95000, unrelated: "omit" };
function post(path, body, headers = {}) {
    return new Request(base + path, { method: "POST", headers: { "Content-Type": "application/json", ...headers },
        body: JSON.stringify(body) });
}
function setup(send) {
    const sessions = new Sessions(memoryStorage());
    let now = 600000;
    const run = req => handle(req, env, sessions, address, send || (() => { throw Error(); }), () => now);
    const begin = async () => (await (await run(post("/v1/begin", { challenge }))).json()).ticket;
    const redeem = (ticket, overrides) => run(post("/v1/exchange", { ticket, code, verifier, ...overrides }));
    return { run, begin, redeem, sessions, advance: n => now += n };
}

test("one ticket, one upstream exchange even under concurrency, public-only response", async () => {
    const outbound = [];
    const { begin, redeem, sessions } = setup(async (url, init) => {
        outbound.push([url, init]);
        return Response.json(grant);
    });
    const ticket = await begin();
    assert.match(ticket, /^[a-f0-9]{64}$/);
    assert.equal((await redeem(ticket, { verifier: "b".repeat(64) })).status, 410);
    const results = await Promise.all([redeem(ticket), redeem(ticket)]);
    assert.deepEqual(results.map(r => r.status).sort(), [200, 410]);
    const good = results.find(r => r.ok);
    assert.equal(good.headers.get("cache-control"), "private, no-store");
    assert.deepEqual(await good.json(), { access_token: token, expires_in: 86400 });
    assert.equal(outbound.length, 1);
    const [url, request] = outbound[0];
    assert.equal(url, "https://osu.ppy.sh/oauth/token");
    assert.equal(request.redirect, "manual");
    assert.deepEqual(Object.fromEntries(request.body), { client_id: env.OSU_CLIENT_ID, client_secret: env.OSU_CLIENT_SECRET,
        code, grant_type: "authorization_code", code_verifier: verifier,
        redirect_uri: "http://127.0.0.1:43841/oauth/callback" });
    assert.equal(sessions.sql.exec("SELECT * FROM tickets").length, 0);
    assert.ok(!JSON.stringify(sessions.sql.exec("SELECT * FROM attempts")).includes(address));
});

test("ticket expires at five minutes, no upstream calls", async () => {
    const { begin, redeem, advance } = setup();
    const ticket = await begin();
    advance(300000);
    assert.equal((await redeem(ticket)).status, 410);
});

test("reject browser traffic, arbitrary redirects, oversized data, queries and missing secrets", async () => {
    const { run, begin, redeem } = setup();
    assert.equal((await run(post("/v1/begin?debug=1", { challenge }))).status, 404);
    assert.equal((await run(post("/v1/begin", { challenge }, { Origin: base }))).status, 403);
    assert.equal((await run(post("/v1/begin", { challenge }, { "Content-Type": "text/plain" }))).status, 415);
    assert.equal((await run(post("/v1/begin", { challenge: "a".repeat(20000) }))).status, 400);
    assert.equal((await run(post("/v1/begin", { challenge, client_id: "102" }))).status, 400);
    assert.equal((await redeem(await begin(), { redirect_uri: "https://example.org/" })).status, 400);
    assert.equal((await handle(new Request(base + "/health"), {})).status, 503);
    assert.deepEqual(await (await run(new Request(base + "/health"))).json(),
        { service: "private-duel", version: 1, client: "101" });
});

test("rate limit resets and provider failures never expose the body", async () => {
    const { run, advance } = setup();
    for (let i = 0; i < 30; i++) assert.equal((await run(post("/v1/begin", { challenge }))).status, 200);
    assert.equal((await run(post("/v1/begin", { challenge }))).status, 429);
    advance(60000);
    assert.equal((await run(post("/v1/begin", { challenge }))).status, 200);
    for (const [status, expected] of [[400, 400], [401, 503], [429, 429], [503, 502], [302, 502]]) {
        const { begin, redeem } = setup(() => new Response("private details", { status }));
        const failed = await redeem(await begin());
        assert.equal(failed.status, expected);
        assert.deepEqual(await failed.json(), { error: expected });
    }
});

test("never forward incomplete, expired or overprivileged grants", async () => {
    for (const data of [{}, { ...grant, expires_in: 1 }, { access_token: "opaque", expires_in: 60*60, scope: "public chat.write" }]) {
        const { begin, redeem } = setup(() => Response.json(data));
        assert.equal((await redeem(await begin())).status, 502);
    }
});

test("standalone listener works on local HTTP without an osu! connection", async t => {
    const server = createAuthServer(env, () => Response.json(grant));
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    t.after(() => server.close());
    const local = "http://127.0.0.1:" + server.address().port;
    const send = (path, body) => fetch(local + path, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body) });
    assert.equal((await fetch(local + "/health")).status, 200);
    const { ticket } = await (await send("/v1/begin", { challenge })).json();
    const result = await send("/v1/exchange", { ticket, code, verifier });
    assert.deepEqual(await result.json(), { access_token: token, expires_in: 86400 });
});
