/**
 * Local development proxy for the AgentArts runtime (API Key auth).
 *
 * Browser (Vite) -> http://127.0.0.1:8099/api/* -> AgentArts runtime access gateway
 * The proxy injects `Authorization: Bearer <AGENTARTS_RUNTIME_API_KEY>` and the
 * AgentArts session header, then streams the response back (including SSE).
 */
import { createServer } from "node:http";
import http from "node:http";
import https from "node:https";
import path from "node:path";
import fs from "node:fs";
import { fileURLToPath, URL } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, "..");
for (const name of [".env", ".env.local"]) {
  const p = path.join(rootDir, name);
  if (fs.existsSync(p)) {
    try { process.loadEnvFile(p); } catch (_) {}
  }
}

const RUNTIME_BASE_URL = (process.env.AGENTARTS_RUNTIME_BASE_URL || "https://defaultgw-me2tqzjumq.cn-southwest-2.huaweicloud-agentarts.com").replace(/\/$/, "");
const RUNTIME_NAME = process.env.AGENTARTS_RUNTIME_NAME || "aa-einvoice-compliance";
const API_KEY = process.env.AGENTARTS_RUNTIME_API_KEY || "";
const SESSION_ID = process.env.AGENTARTS_RUNTIME_SESSION_ID || `local-dev-${Date.now().toString(36)}`;
const PORT = Number.parseInt(process.env.RUNTIME_PROXY_PORT || "8099", 10);

if (!API_KEY) {
  console.error("[runtime-proxy] AGENTARTS_RUNTIME_API_KEY is not configured in .env");
  process.exit(1);
}

const target = new URL(RUNTIME_BASE_URL);
const targetBasePath = `${target.pathname.replace(/\/$/, "")}/runtimes/${encodeURIComponent(RUNTIME_NAME)}/invocations`;
const client = target.protocol === "https:" ? https : http;
let seq = 0;

function cors(res, origin) {
  res.setHeader("Access-Control-Allow-Origin", origin || "*");
  res.setHeader("Access-Control-Allow-Credentials", "true");
  res.setHeader("Access-Control-Allow-Methods", "GET, POST, PUT, PATCH, DELETE, OPTIONS, HEAD");
  res.setHeader("Access-Control-Allow-Headers", "Content-Type, Authorization, X-User-Id, x-hw-agentarts-session-id, *");
  res.setHeader("Access-Control-Max-Age", "86400");
}

const server = createServer((req, res) => {
  const reqId = ++seq;
  const started = Date.now();
  const origin = req.headers.origin;
  if (req.method === "OPTIONS") {
    cors(res, origin);
    res.writeHead(204);
    res.end();
    return;
  }

  const reqUrl = req.url || "/";
  const proxyPath = `${targetBasePath}${reqUrl.startsWith("/") ? reqUrl : `/${reqUrl}`}`;
  const headers = { ...req.headers };
  headers.host = target.host;
  delete headers.origin;
  delete headers.referer;
  headers.authorization = `Bearer ${API_KEY}`;
  if (!headers["x-hw-agentarts-session-id"]) {
    headers["x-hw-agentarts-session-id"] = SESSION_ID;
  }

  console.log(`[runtime-proxy] #${reqId} ${req.method} ${reqUrl} -> ${target.origin}${proxyPath}`);

  const proxyReq = client.request({
    protocol: target.protocol,
    hostname: target.hostname,
    port: target.port || (target.protocol === "https:" ? 443 : 80),
    path: proxyPath,
    method: req.method,
    headers,
    servername: target.hostname,
  }, (proxyRes) => {
    const responseHeaders = { ...proxyRes.headers };
    responseHeaders["access-control-allow-origin"] = origin || "*";
    responseHeaders["access-control-allow-credentials"] = "true";
    res.writeHead(proxyRes.statusCode || 502, responseHeaders);
    proxyRes.pipe(res);
    proxyRes.on("end", () => {
      console.log(`[runtime-proxy] #${reqId} <- ${proxyRes.statusCode} (${Date.now() - started}ms)`);
    });
  });

  proxyReq.on("error", (err) => {
    console.error(`[runtime-proxy] #${reqId} error: ${err.message}`);
    if (!res.headersSent) {
      cors(res, origin);
      res.writeHead(502, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ error: "AgentArts runtime proxy failed", detail: err.message }));
    }
  });
  req.on("error", (err) => proxyReq.destroy(err));
  req.pipe(proxyReq);
});

server.listen(PORT, "0.0.0.0", () => {
  console.log(`[runtime-proxy] http://127.0.0.1:${PORT} -> ${target.origin}${targetBasePath}`);
});
