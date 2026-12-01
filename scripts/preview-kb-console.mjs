// Local P1 review preview. Forward the backend to 127.0.0.1:18510 first.
import http from 'node:http';
import { readFile } from 'node:fs/promises';

const origin = 'http://127.0.0.1:18511';
const assets = new Map([
  ['/', ['index.html', 'text/html']],
  ['/index.html', ['index.html', 'text/html']],
  ['/review.js', ['review.js', 'text/javascript']],
  ['/review.css', ['review.css', 'text/css']],
]);

http.createServer(async (req, res) => {
  if (req.headers.host !== '127.0.0.1:18511' ||
      (req.headers.origin && req.headers.origin !== origin)) {
    res.writeHead(403).end();
    return;
  }
  const path = req.url.split('?')[0];
  if (path.startsWith('/api/')) {
    const headers = { ...req.headers, host: '127.0.0.1:18510' };
    const upstream = http.request({ hostname: '127.0.0.1', port: 18510,
      method: req.method, path: req.url, headers }, reply => {
      res.writeHead(reply.statusCode, reply.headers);
      reply.on('error', () => res.destroy());
      reply.pipe(res);
    });
    upstream.on('error', () => {
      if (res.headersSent) return res.destroy();
      res.writeHead(502, { 'Content-Type': 'text/plain; charset=utf-8' }).end('请检查 SSH 隧道和后端服务。');
    });
    res.on('close', () => upstream.destroy());
    req.pipe(upstream);
    return;
  }
  const asset = assets.get(path);
  if (req.method !== 'GET' || !asset) {
    res.writeHead(404).end();
    return;
  }
  try {
    const bytes = await readFile(new URL('../backend/console/' + asset[0], import.meta.url));
    res.writeHead(200, { 'Content-Type': asset[1] + '; charset=utf-8', 'Cache-Control': 'no-store' }).end(bytes);
  } catch {
    res.writeHead(500).end('Missing console asset');
  }
}).listen(18511, '127.0.0.1', () => console.log(origin));
