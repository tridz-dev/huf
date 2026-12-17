export { renderMessage, renderInto, ensureStyles, openExpand, closeExpand, version } from './deskai-render';
export type { RenderOptions, RenderHandle } from './deskai-render';
import * as api from './deskai-render';
// Global for classic scripts: the loader reads window.__hufDeskaiRenderLib after the module loads.
(globalThis as Record<string, unknown>).__hufDeskaiRenderLib = api;
