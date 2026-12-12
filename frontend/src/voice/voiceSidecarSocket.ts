export interface SidecarSession {
  sidecar_ws_path: string;
  sidecar_ws_base_path?: string;
  sidecar_token?: string;
}

/**
 * Open the realtime sidecar socket. The one-time token goes in Sec-WebSocket-Protocol so it stays
 * out of URLs and proxy access logs; the query-string form is the fallback for older servers.
 */
export function openSidecarSocket(
  wsProtocol: string,
  host: string,
  result: SidecarSession,
  jsonFrames = false
): WebSocket {
  const { sidecar_ws_base_path: base, sidecar_token: token } = result;
  // `frames=json` asks the sidecar to relay audio as JSON events (with item ids, needed for barge-in)
  // instead of the default binary PCM16 frames the Desk voice panel plays.
  const withFrames = (path: string) =>
    jsonFrames ? `${path}${path.includes('?') ? '&' : '?'}frames=json` : path;
  if (base && token) {
    return new WebSocket(`${wsProtocol}//${host}${withFrames(base)}`, ['huf-voice', token]);
  }
  return new WebSocket(`${wsProtocol}//${host}${withFrames(result.sidecar_ws_path)}`);
}
