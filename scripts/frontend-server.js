const { createReadStream } = require("node:fs");
const fs = require("node:fs/promises");
const https = require("node:https");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "..");
const PUBLIC_DIRECTORIES = new Set(["assets", "components", "css", "js"]);
const PUBLIC_EXTENSIONS = new Set([
  ".css",
  ".html",
  ".ico",
  ".jpeg",
  ".jpg",
  ".js",
  ".png",
  ".svg",
  ".webp",
  ".woff",
  ".woff2",
]);
const CONTENT_TYPES = {
  ".css": "text/css; charset=utf-8",
  ".html": "text/html; charset=utf-8",
  ".ico": "image/x-icon",
  ".jpeg": "image/jpeg",
  ".jpg": "image/jpeg",
  ".js": "text/javascript; charset=utf-8",
  ".png": "image/png",
  ".svg": "image/svg+xml",
  ".webp": "image/webp",
  ".woff": "font/woff",
  ".woff2": "font/woff2",
};

function isWithin(parent, child) {
  const relative = path.relative(parent, child);
  return (
    relative === "" ||
    (!relative.startsWith(`..${path.sep}`) &&
      relative !== ".." &&
      !path.isAbsolute(relative))
  );
}

async function findPublicFile(requestUrl) {
  let pathname;
  try {
    pathname = decodeURIComponent(new URL(requestUrl, "https://127.0.0.1").pathname);
  } catch {
    return null;
  }

  if (pathname.includes("\\") || pathname.includes("\0")) {
    return null;
  }

  const segments = pathname.split("/").filter(Boolean);
  if (segments.some((segment) => segment.startsWith(".") || segment === "..")) {
    return null;
  }

  let candidate;
  let publicRoot;
  if (segments.length === 0 || (segments.length === 1 && segments[0] === "index.html")) {
    candidate = path.join(PROJECT_ROOT, "index.html");
    publicRoot = PROJECT_ROOT;
  } else if (PUBLIC_DIRECTORIES.has(segments[0])) {
    publicRoot = path.join(PROJECT_ROOT, segments[0]);
    candidate = path.resolve(publicRoot, ...segments.slice(1));
  } else {
    return null;
  }

  if (!PUBLIC_EXTENSIONS.has(path.extname(candidate).toLowerCase())) {
    return null;
  }

  try {
    const [realRoot, realFile] = await Promise.all([
      fs.realpath(publicRoot),
      fs.realpath(candidate),
    ]);
    if (!isWithin(realRoot, realFile)) {
      return null;
    }

    const fileInfo = await fs.stat(realFile);
    return fileInfo.isFile() ? { path: realFile, size: fileInfo.size } : null;
  } catch (error) {
    if (error.code === "ENOENT" || error.code === "ENOTDIR" || error.code === "EACCES") {
      return null;
    }
    throw error;
  }
}

async function handleRequest(request, response) {
  if (request.method !== "GET" && request.method !== "HEAD") {
    response.writeHead(405, { Allow: "GET, HEAD" });
    response.end();
    return;
  }

  const publicFile = await findPublicFile(request.url || "/");
  if (!publicFile) {
    response.writeHead(404, { "Content-Length": "0" });
    response.end();
    return;
  }

  const extension = path.extname(publicFile.path).toLowerCase();
  response.writeHead(200, {
    "Cache-Control": "no-cache",
    "Content-Length": publicFile.size,
    "Content-Type": CONTENT_TYPES[extension],
    "X-Content-Type-Options": "nosniff",
  });

  if (request.method === "HEAD") {
    response.end();
    return;
  }

  const stream = createReadStream(publicFile.path);
  stream.on("error", () => {
    if (!response.headersSent) {
      response.writeHead(500, { "Content-Length": "0" });
    }
    response.end();
  });
  stream.pipe(response);
}

async function startServer() {
  const certificatePath = process.env.FRONTEND_TLS_CERT
    ? path.resolve(process.env.FRONTEND_TLS_CERT)
    : path.join(PROJECT_ROOT, "certs", "localhost.pem");
  const privateKeyPath = process.env.FRONTEND_TLS_KEY
    ? path.resolve(process.env.FRONTEND_TLS_KEY)
    : path.join(PROJECT_ROOT, "certs", "localhost-key.pem");

  const [cert, key] = await Promise.all([
    fs.readFile(certificatePath),
    fs.readFile(privateKeyPath),
  ]);
  const server = https.createServer({ cert, key }, (request, response) => {
    handleRequest(request, response).catch(() => {
      if (!response.headersSent) {
        response.writeHead(500, { "Content-Length": "0" });
      }
      response.end();
    });
  });
  const port = Number(process.env.FRONTEND_PORT || 5500);
  const host = process.env.FRONTEND_HOST || "127.0.0.1";

  server.listen(port, host, () => {
    console.log(`Secure frontend available at https://${host}:${port}`);
  });
}

startServer().catch((error) => {
  console.error(`Could not start the secure frontend server: ${error.message}`);
  process.exitCode = 1;
});
