import { io, Socket } from "socket.io-client";

type CreateFrappeSocketProps = {
  siteName: string;
  port?: string;
  protocol?: string;
  host?: string;
}

/** Frappe's default socketio_port: a dev server without an explicit port still reaches the bench's socket.io. */
export const DEV_SOCKETIO_PORT = "9000";

function isDev(): boolean {
  return Boolean((window as unknown as { dev_server?: boolean }).dev_server) || Boolean(import.meta.env?.DEV);
}

/** Same rule as Frappe core's socketio_client.get_host: the port is only added in dev (default 9000). */
export function buildSocketUrl({ siteName, port, protocol, host }: CreateFrappeSocketProps): string {
  protocol = protocol || window.location.protocol.replace(":", "");
  host = host || window.location.hostname;
  const sameHost = host === window.location.hostname;
  const withPort = isDev() ? `:${port || DEV_SOCKETIO_PORT}` : sameHost && window.location.port ? `:${window.location.port}` : "";
  return `${protocol}://${host}${withPort}/${siteName}`;
}

export function createFrappeSocket(props: CreateFrappeSocketProps): Socket {
  const url = buildSocketUrl(props);
  const protocol = url.split(":")[0];

  console.log(`Connecting to socket.io at: ${url}`);

  const socket = io(url, {
    path: "/socket.io",
    withCredentials: true,
    secure: protocol === "https",
    transports: ["websocket", "polling"], // Try websocket first, fallback to polling
    reconnection: true,
    reconnectionDelay: 1000,
    reconnectionDelayMax: 5000,
    reconnectionAttempts: 1,
  });

  // Disable reconnection permanently after all retries are exhausted
  socket.on("reconnect_failed", () => {
    console.warn("Socket reconnection failed after 1 retries. Stopping further reconnection attempts.");
    socket.io.opts.reconnection = false;
  });

  return socket;
}