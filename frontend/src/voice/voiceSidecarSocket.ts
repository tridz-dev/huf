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
  result: SidecarSession
): WebSocket {
  const { sidecar_ws_base_path: base, sidecar_token: token } = result;
  if (base && token) {
    return new WebSocket(`${wsProtocol}//${host}${base}`, ['huf-voice', token]);
  }
  return new WebSocket(`${wsProtocol}//${host}${result.sidecar_ws_path}`);
}
