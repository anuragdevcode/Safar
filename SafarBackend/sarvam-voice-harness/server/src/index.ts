import cors from 'cors';
import express from 'express';
import { existsSync } from 'node:fs';
import { createServer } from 'node:http';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { WebSocket, WebSocketServer } from 'ws';
import type { ClientMessage, ServerMessage } from '../../shared/protocol.js';
import { config } from './sarvam/config.js';
import { VoiceSession } from './session/VoiceSession.js';

const app = express();
app.use(cors({ origin: config.clientOrigin, credentials: true }));
app.use(express.json());

app.get('/health', (_req, res) => {
  res.json({
    status: 'ok',
    mockMode: config.mockMode,
    models: config.models,
    wsPath: '/ws/voice',
  });
});

// Serve built client when present (works under both `tsx src/index.ts` and compiled `dist/server/src/index.js`).
const currentDir = dirname(fileURLToPath(import.meta.url));
const clientDist = [
  // `tsx src/index.ts` -> server/src
  resolve(currentDir, '../../client/dist'),
  // compiled `dist/server/src/index.js` -> server/dist/server/src
  resolve(currentDir, '../../../../client/dist'),
].find((dir) => existsSync(resolve(dir, 'index.html')));
if (clientDist) {
  app.use(express.static(clientDist));
}

const server = createServer(app);
const wss = new WebSocketServer({ server, path: '/ws/voice', maxPayload: 512 * 1024 });

wss.on('connection', (ws: WebSocket) => {
  const send = (msg: ServerMessage) => {
    if (ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(msg));
    }
  };

  const session = new VoiceSession(send);
  session.init();

  ws.on('message', (data, isBinary) => {
    if (isBinary) {
      const buf = Buffer.isBuffer(data) ? data : Buffer.from(data as ArrayBuffer);
      session.handleBinaryAudio(buf);
      return;
    }
    try {
      const parsed = JSON.parse(data.toString()) as ClientMessage;
      session.handleClientMessage(parsed);
    } catch {
      send({ type: 'error', message: 'Invalid JSON frame received.', scope: 'ws' });
    }
  });

  ws.on('close', () => {
    session.close();
  });

  ws.on('error', () => {
    session.close();
  });
});

server.listen(config.port, '127.0.0.1', () => {
  console.log(
    `[sarvam-voice-harness] listening on http://127.0.0.1:${config.port} (ws://127.0.0.1:${config.port}/ws/voice) | mockMode=${config.mockMode}`,
  );
});
