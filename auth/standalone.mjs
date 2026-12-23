// Standalone mode for a private HTTPS reverse proxy. Only bind on loopback.
import { createServer } from "node:http";
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { isIP } from "node:net";
import { handle, Sessions, failure } from "./service.mjs";

export function memoryStorage() {
    const db = new DatabaseSync(":memory:");
    return {
        sql: { exec: (query, ...args) => db.prepare(query).all(...args) },
        transactionSync(action) {
            db.exec("BEGIN");
            try {
                const result = action();
                db.exec("COMMIT");
                return result;
            } catch (err) {
                db.exec("ROLLBACK");
                throw err;
            }
        },
    };
}

export function createAuthServer(env, send = fetch) {
    const sessions = new Sessions(memoryStorage());
    const cleanup = setInterval(() => sessions.cleanup(Date.now()), 60000);
    cleanup.unref();
    const server = createServer({ requestTimeout: 15000, headersTimeout: 10000, maxHeaderSize: 8192 }, async (req, res) => {
        let result;
        try {
            if (!["/health", "/v1/begin", "/v1/exchange"].includes(req.url)) result = failure(404);
            else if (!["GET", "POST"].includes(req.method)) result = failure(405);
            else {
                const headers = new Headers();
                for (const key of ["origin", "sec-fetch-site", "content-type", "content-length"])
                    if (req.headers[key] !== undefined) headers.set(key, req.headers[key]);
                const request = new Request("http://127.0.0.1" + req.url, {
                    method: req.method, headers, body: req.method === "POST" ? req : undefined, duplex: "half",
                });
                // Tailscale overwrites X-Forwarded-For. Accept only a single numeric IP.
                const address = req.headers["x-forwarded-for"];
                result = await handle(request, env, sessions, isIP(address) ? address : req.socket.remoteAddress, send);
            }
        } catch {
            result = failure(503);
        }
        res.writeHead(result.status, Object.fromEntries(result.headers));
        res.end(Buffer.from(await result.arrayBuffer()));
    });
    server.on("close", () => clearInterval(cleanup));
    return server;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
    try {
        const env = JSON.parse(readFileSync(0, "utf8"));
        if (!/^[1-9][0-9]{0,9}$/.test(env.OSU_CLIENT_ID) || !env.OSU_CLIENT_SECRET) throw Error();
        const server = createAuthServer(env);
        server.on("error", () => {
            console.error("本机 43845 端口不可用，请检查是否已经运行授权服务。");
            process.exitCode = 1;
        });
        server.listen(43845, "127.0.0.1", () => console.log("Private Duel 授权服务已在 127.0.0.1:43845 就绪。按 Ctrl+C 停止。"));
    } catch {
        console.error("请通过项目中的授权服务启动工具提供应用配置。");
        process.exitCode = 1;
    }
}
