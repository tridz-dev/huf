/**
 * Huf DeskAI build-time activity: realtime client, phase reducer, stall detection,
 * tool timeline model and DOM renderers (sticky status bar + timeline).
 *
 * window.hufDeskaiActivity = {
 *   create(opts) -> controller, humanizeTool, toolLabel, reducePhase, initialPhase,
 *   groupCalls, detectStall, formatDuration, pollIntervalMs, createTracker,
 *   connectRealtime, renderStatusBar, renderTimeline
 * }
 * Realtime events mirror the main chat (event `conversation:{id}`): tool_call_started /
 * tool_call_completed / tool_call_failed / agent_run_status / new_agent_message.
 */
(function () {
  'use strict';
  if (window.hufDeskaiActivity) return;

  var STALL_MS = 20000;
  var POLL_FAST_MS = 700;
  var POLL_LIVE_MS = 2000;
  var FOLD_AFTER = 3;
  var PHASE_NAMES = { understanding: 'Understanding request…', planning: 'Planning next step…', running_tool: 'Running tool…', calling_api: 'Calling API…', writing: 'Writing response…' };
  var VERBS = { create: 'Creating', add: 'Adding', insert: 'Adding', update: 'Updating', edit: 'Updating', set: 'Setting', delete: 'Deleting', remove: 'Removing', get: 'Reading', read: 'Reading', fetch: 'Fetching', list: 'Listing', search: 'Searching', find: 'Searching', run: 'Running', apply: 'Applying', publish: 'Publishing', validate: 'Validating', describe: 'Inspecting', generate: 'Generating', install: 'Installing', migrate: 'Migrating' };
  var WORDS = { doctype: 'DocType', docfield: 'DocField', api: 'API', json: 'JSON', html: 'HTML', css: 'CSS', js: 'JS', id: 'ID', ui: 'UI', url: 'URL', sql: 'SQL' };
  var API_RE = /(^|[_\s-])(api|http|https|request|webhook|fetch_url|web|rest)([_\s-]|$)/i;
  var TARGET_KEYS = ['name', 'doctype', 'docname', 'title', 'label', 'fieldname', 'app', 'path'];

  function now() { return Date.now(); }

  function words(name) {
    return String(name || '').replace(/([a-z])([A-Z])/g, '$1 $2').split(/[_\s\-.]+/).filter(Boolean);
  }
  function titleWord(w) {
    var l = w.toLowerCase();
    return WORDS[l] || l.charAt(0).toUpperCase() + l.slice(1);
  }
  /** "create_doctype" -> "Create DocType". */
  function humanizeTool(name) {
    var w = words(name);
    return w.length ? w.map(titleWord).join(' ') : 'Tool';
  }
  function targetOf(args) {
    if (!args || typeof args !== 'object') return '';
    for (var i = 0; i < TARGET_KEYS.length; i++) {
      var v = args[TARGET_KEYS[i]];
      if (typeof v === 'string' && v && v.length <= 60) return v;
    }
    return '';
  }
  /** "create_doctype" + {name:"Student"} -> "Creating DocType Student…". */
  function toolLabel(name, args) {
    var w = words(name);
    var verb = w.length && VERBS[w[0].toLowerCase()];
    var rest = (verb ? w.slice(1) : w).map(titleWord).join(' ');
    var text = verb ? (verb + (rest ? ' ' + rest : '')) : 'Running ' + (rest || 'tool');
    var target = targetOf(args);
    if (target && text.toLowerCase().indexOf(target.toLowerCase()) < 0) text += ' ' + target;
    return text + '…';
  }
  function isApiTool(name) { return API_RE.test(String(name || '')); }

  function initialPhase(t) {
    return { phase: 'understanding', label: PHASE_NAMES.understanding, toolName: '', startedAt: t == null ? now() : t, done: false };
  }

  /** Pure reducer: (state, event, t) -> new state. Unknown events return state unchanged. */
  function reducePhase(state, ev, t) {
    state = state || initialPhase(t);
    if (!ev || state.done) return state;
    t = t == null ? now() : t;
    var type = ev.type;
    if (type === 'agent_run_status') {
      var s = ev.status;
      if (s === 'Success' || s === 'Failed') return { phase: state.phase, label: s === 'Success' ? 'Done' : 'Failed', toolName: '', startedAt: state.startedAt, done: true, outcome: s };
      return state;
    }
    if (type === 'tool_call_started') {
      var api = isApiTool(ev.tool_name);
      return { phase: api ? 'calling_api' : 'running_tool', label: toolLabel(ev.tool_name, ev.tool_args), toolName: ev.tool_name || '', startedAt: t, done: false };
    }
    if (type === 'tool_call_completed' || type === 'tool_call_failed') {
      if (state.toolName && ev.tool_name && state.toolName !== ev.tool_name && (state.phase === 'running_tool' || state.phase === 'calling_api')) return state;
      return { phase: 'planning', label: PHASE_NAMES.planning, toolName: '', startedAt: t, done: false };
    }
    if (type === 'new_agent_message') {
      if (ev.kind && /tool|system/i.test(ev.kind)) return state;
      if (ev.content || ev.kind) return { phase: 'writing', label: PHASE_NAMES.writing, toolName: '', startedAt: t, done: false };
    }
    return state;
  }

  /** Stall: no event for threshold ms -> never silent. */
  function detectStall(lastEventAt, t, thresholdMs) {
    var limit = thresholdMs == null ? STALL_MS : thresholdMs;
    var idle = Math.max(0, (t == null ? now() : t) - lastEventAt);
    if (lastEventAt == null || idle < limit) return { stalled: false, seconds: Math.floor(idle / 1000), label: '' };
    var secs = Math.floor(idle / 1000);
    return { stalled: true, seconds: secs, label: 'Still working — no new activity for ' + secs + 's' };
  }

  function formatDuration(ms) {
    if (ms == null || ms < 0 || isNaN(ms)) return '';
    if (ms < 1000) return '<1s';
    var s = ms / 1000;
    if (s < 60) return (s < 10 ? s.toFixed(1) : Math.round(s)) + 's';
    var m = Math.floor(s / 60);
    return m + 'm ' + Math.round(s - m * 60) + 's';
  }

  function groupStatus(calls) {
    var failed = false, running = false;
    calls.forEach(function (c) { if (c.status === 'failed') failed = true; else if (c.status === 'running') running = true; });
    return failed ? 'failed' : running ? 'running' : 'done';
  }

  /**
   * Consecutive same-name calls form a group. A group with more than FOLD_AFTER calls is folded
   * (collapsible). Defaults: failed groups open, running groups open, done groups collapsed.
   */
  function groupCalls(calls) {
    var groups = [];
    (calls || []).forEach(function (c) {
      var last = groups[groups.length - 1];
      if (last && last.name === c.name) last.calls.push(c);
      else groups.push({ key: c.id, name: c.name, calls: [c] });
    });
    groups.forEach(function (g) {
      g.status = groupStatus(g.calls);
      g.folded = g.calls.length > FOLD_AFTER;
      g.defaultOpen = g.status !== 'done';
      g.failedCount = g.calls.filter(function (c) { return c.status === 'failed'; }).length;
    });
    return groups;
  }

  function pollIntervalMs(live) { return live ? POLL_LIVE_MS : POLL_FAST_MS; }

  function parseMaybe(v) {
    if (typeof v !== 'string') return v;
    try { return JSON.parse(v); } catch (e) { return v; }
  }
  function polledStatus(s) {
    if (s === 'Failed') return 'failed';
    if (s === 'Completed' || s === 'Awaiting Approval') return 'done';
    return 'running';
  }

  /**
   * Tracker: merges realtime events and polled rows into one deduped call list + phase + last-event clock.
   * opts: {now, stallMs, onChange}
   */
  function createTracker(opts) {
    opts = opts || {};
    var clock = opts.now || now;
    var stallMs = opts.stallMs == null ? STALL_MS : opts.stallMs;
    var startedAt = clock();
    var calls = [];
    var byId = {};       // realtime tool_call_id or polled doc name -> call
    var seenRuns = {};
    var phase = initialPhase(startedAt);
    var lastEventAt = startedAt;
    var listeners = [];
    if (opts.onChange) listeners.push(opts.onChange);

    // Once any tool has started the status can no longer say "Understanding": the work is past that.
    function settlePhase() {
      if (calls.length && phase.phase === 'understanding' && !phase.done) {
        phase = { phase: 'planning', label: PHASE_NAMES.planning, toolName: '', startedAt: clock(), done: false };
      }
    }
    function changed() { listeners.forEach(function (fn) { try { fn(api); } catch (e) { /* listener errors never break the stream */ } }); }
    function touch() { lastEventAt = clock(); }

    function adopt(name, polledId) {
      // A polled row for a call already seen via realtime (different id): match by tool name in order.
      for (var i = 0; i < calls.length; i++) {
        var c = calls[i];
        if (!c.polledId && c.fromRealtime && c.name === name) return c;
      }
      return null;
    }

    function settle(call, status, t) {
      var was = call.status;
      call.status = status;
      if (status !== 'running' && was === 'running') call.endedAt = t;
      return was !== status;
    }

    function applyEvent(ev) {
      if (!ev || !ev.type) return false;
      var t = clock();
      var dirty = false;
      if (ev.type === 'tool_call_started' || ev.type === 'tool_call_completed' || ev.type === 'tool_call_failed') {
        var id = ev.tool_call_id || ev.call_id || ev.message_id;
        var call = id && byId[id];
        if (!call && ev.type !== 'tool_call_started') {
          // Late/out-of-order completion: adopt a polled-created running call of the same tool.
          for (var i = 0; i < calls.length; i++) if (!calls[i].fromRealtime && calls[i].name === ev.tool_name && calls[i].status === 'running') { call = calls[i]; break; }
        }
        if (!call) {
          call = { id: id || ('c' + calls.length), name: ev.tool_name || 'tool', status: 'running', startedAt: t, endedAt: null, args: null, result: null, error: null, fromRealtime: true, polledId: null };
          calls.push(call); dirty = true;
        }
        if (id) byId[id] = call;
        call.fromRealtime = true;
        if (ev.tool_args && !call.args) { call.args = ev.tool_args; dirty = true; }
        if (ev.type !== 'tool_call_started') {
          var failed = ev.type === 'tool_call_failed' || ev.tool_status === 'Failed';
          if (settle(call, failed ? 'failed' : 'done', t)) dirty = true;
          if (ev.tool_result != null && call.result == null) { call.result = ev.tool_result; dirty = true; }
          if (ev.error && !call.error) { call.error = ev.error; dirty = true; }
        }
      } else if (ev.type === 'agent_run_status' || ev.type === 'new_agent_message') {
        dirty = true;
      } else {
        return false;
      }
      var next = reducePhase(phase, ev, t);
      if (next !== phase) { phase = next; dirty = true; }
      settlePhase();
      touch();
      if (dirty) changed();
      return dirty;
    }

    function applyPolled(rows, run) {
      var t = clock();
      var dirty = false;
      (rows || []).forEach(function (row) {
        var name = row.tool || row.tool_name || row.name;
        var status = polledStatus(row.status);
        var call = byId[row.name];
        if (!call) {
          call = adopt(name, row.name);
          if (!call) {
            call = { id: row.name, name: name, status: 'running', startedAt: t, endedAt: null, args: null, result: null, error: null, fromRealtime: false, polledId: row.name };
            calls.push(call); dirty = true;
            if (status === 'running') phase = reducePhase(phase, { type: 'tool_call_started', tool_name: name }, t);
          }
          call.polledId = row.name;
          byId[row.name] = call;
        }
        if (settle(call, status, t)) {
          dirty = true;
          phase = reducePhase(phase, { type: status === 'failed' ? 'tool_call_failed' : 'tool_call_completed', tool_name: name }, t);
        }
        if (row.tool_result != null && call.result == null && row.tool_result !== '') { call.result = parseMaybe(row.tool_result); dirty = true; }
      });
      if (run && (run.status === 'Success' || run.status === 'Failed') && !seenRuns[run.name + run.status]) {
        seenRuns[run.name + run.status] = true;
        phase = reducePhase(phase, { type: 'agent_run_status', status: run.status }, t);
        dirty = true;
      }
      settlePhase();
      if (dirty) { touch(); changed(); }
      return dirty;
    }

    var api = {
      applyEvent: applyEvent,
      applyPolled: applyPolled,
      subscribe: function (fn) { listeners.push(fn); return function () { listeners = listeners.filter(function (f) { return f !== fn; }); }; },
      phase: function () { return phase; },
      calls: function () { return calls.slice(); },
      groups: function () { return groupCalls(calls); },
      startedAt: function () { return startedAt; },
      lastEventAt: function () { return lastEventAt; },
      stall: function () { return phase.done ? { stalled: false, seconds: 0, label: '' } : detectStall(lastEventAt, clock(), stallMs); },
      elapsedMs: function () { return clock() - startedAt; },
      isDone: function () { return !!phase.done; }
    };
    return api;
  }

  /**
   * Realtime subscription. Returns {stop, isLive}. `realtime` defaults to frappe.realtime.
   * Polling stays the fallback: isLive() tells the poller it may back off to 2s.
   */
  function connectRealtime(opts) {
    var rt = opts.realtime || (window.frappe && window.frappe.realtime);
    var eventName = 'conversation:' + opts.conversationId;
    var live = false, stopped = false;
    if (!rt || typeof rt.on !== 'function' || !opts.conversationId) return { stop: function () {}, isLive: function () { return false; } };
    function handler(data) {
      var ev = typeof data === 'string' ? parseMaybe(data) : data;
      if (!ev || typeof ev !== 'object') return;
      if (opts.runId && ev.agent_run_id && ev.agent_run_id !== opts.runId) return;
      live = true;
      if (opts.onEvent) opts.onEvent(ev);
    }
    try { rt.on(eventName, handler); } catch (e) { return { stop: function () {}, isLive: function () { return false; } }; }
    return {
      stop: function () { try { if (rt.off) rt.off(eventName, handler); } catch (e) { /* already detached */ } live = false; stopped = true; },
      isLive: function () {
        var sock = rt.socket;
        if (stopped) return false;
        var connected = !sock || sock.connected !== false;
        return connected && (live || !!(sock && sock.connected));
      }
    };
  }

  // ---------------------------------------------------------------- DOM

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }
  function jsonText(v) {
    if (typeof v === 'string') return v;
    try { return JSON.stringify(v, null, 2); } catch (e) { return String(v); }
  }
  function statusIcon(status) {
    var i = el('span', 'huf-dsa-icon is-' + status);
    i.setAttribute('aria-hidden', 'true');
    i.textContent = status === 'done' ? '✓' : status === 'failed' ? '✕' : '';
    return i;
  }
  var STATUS_TEXT = { done: 'completed', failed: 'failed', running: 'running' };

  function jsonBlock(title, value) {
    var d = el('details', 'huf-dsa-json');
    d.append(el('summary', '', title));
    d.append(el('pre', '', jsonText(value)));
    return d;
  }

  function callRow(c, t) {
    var row = el('li', 'huf-dsa-call is-' + c.status);
    var head = el('div', 'huf-dsa-call-head');
    head.append(statusIcon(c.status), el('span', 'huf-dsa-call-name', toolLabel(c.name, c.args).replace(/…$/, '')));
    var dur = formatDuration((c.endedAt || t) - c.startedAt);
    if (dur) head.append(el('span', 'huf-dsa-dur', dur));
    var sr = el('span', 'huf-dsa-sr', STATUS_TEXT[c.status]);
    head.append(sr);
    row.append(head);
    if (c.error) row.append(el('p', 'huf-dsa-error', String(c.error)));
    if (c.args != null) row.append(jsonBlock('Arguments', c.args));
    if (c.result != null) row.append(jsonBlock('Result', c.result));
    return row;
  }

  /**
   * Timeline list. `container` is re-rendered in place; `openState` (object) remembers user toggles per group key.
   */
  function renderTimeline(container, groups, opts) {
    opts = opts || {};
    var t = opts.now == null ? now() : opts.now;
    var openState = opts.openState || {};
    container.textContent = '';
    container.classList.add('huf-dsa-timeline');
    var list = el('ul', 'huf-dsa-list');
    groups.forEach(function (g) {
      if (!g.folded) { g.calls.forEach(function (c) { list.append(callRow(c, t)); }); return; }
      var li = el('li', 'huf-dsa-group is-' + g.status);
      var d = el('details', 'huf-dsa-group-details');
      var userOpen = openState[g.key];
      d.open = userOpen == null ? g.defaultOpen : userOpen;
      d.addEventListener('toggle', function () { openState[g.key] = d.open; });
      var sum = el('summary', 'huf-dsa-group-sum');
      sum.append(statusIcon(g.status), el('span', 'huf-dsa-call-name', humanizeTool(g.name) + ' ×' + g.calls.length));
      if (g.failedCount) sum.append(el('span', 'huf-dsa-fail-count', g.failedCount + ' failed'));
      var total = g.calls.reduce(function (a, c) { return a + ((c.endedAt || t) - c.startedAt); }, 0);
      sum.append(el('span', 'huf-dsa-dur', formatDuration(total)));
      d.append(sum);
      var inner = el('ul', 'huf-dsa-list');
      g.calls.forEach(function (c) { inner.append(callRow(c, t)); });
      d.append(inner);
      li.append(d);
      list.append(li);
    });
    container.append(list);
    return container;
  }

  /**
   * Sticky status bar. aria-live announces phase label changes only; the clock and the stall
   * text sit in aria-hidden / separate nodes so screen readers are not read a ticking counter.
   * The announcer is a visually-hidden node updated only when the phase label changes.
   */
  function renderStatusBar(tracker, opts) {
    opts = opts || {};
    var clock = opts.now || now;
    var bar = el('div', 'huf-dsa-bar');
    var dot = el('span', 'huf-dsa-dot');
    dot.setAttribute('aria-hidden', 'true');
    var label = el('span', 'huf-dsa-label');
    label.setAttribute('aria-hidden', 'true');
    var stall = el('span', 'huf-dsa-stall');
    stall.hidden = true;
    var clockEl = el('span', 'huf-dsa-clock', '0s');
    clockEl.setAttribute('aria-hidden', 'true');
    var announcer = el('span', 'huf-dsa-sr');
    announcer.setAttribute('role', 'status');
    announcer.setAttribute('aria-live', 'polite');
    bar.append(dot, label, stall, clockEl, announcer);
    var lastLabel = null;
    var lastAnnounced = null;
    var timer = null;

    function update() {
      var p = tracker.phase();
      bar.dataset.phase = p.phase;
      bar.classList.toggle('is-done', !!p.done);
      bar.classList.toggle('is-failed', p.outcome === 'Failed');
      // The timeline row already names the running tool, so the bar only says which step is in flight.
      var shown = p.label;
      if (!p.done && (p.phase === 'running_tool' || p.phase === 'calling_api') && opts.dedupe !== false) {
        var all = tracker.calls();
        var running = all.filter(function (c) { return c.status === 'running'; });
        if (running.length) shown = (p.phase === 'calling_api' ? 'Calling API' : 'Working') + ' · step ' + (all.indexOf(running[running.length - 1]) + 1) + '…';
      }
      if (shown !== lastLabel) { lastLabel = shown; label.textContent = shown; }
      if (p.label !== lastAnnounced) { lastAnnounced = p.label; announcer.textContent = p.label; }
      var s = tracker.stall();
      bar.classList.toggle('is-stalled', s.stalled);
      stall.hidden = !s.stalled;
      if (s.stalled) stall.textContent = s.label;
      clockEl.textContent = formatDuration(Math.floor(tracker.elapsedMs() / 1000) * 1000) || '0s';
    }
    update();
    var unsub = tracker.subscribe(update);
    if (opts.tick !== false) {
      timer = setInterval(function () {
        if (!bar.isConnected && opts.requireConnected !== false) { destroy(); return; }
        update();
        if (tracker.isDone()) { clearInterval(timer); timer = null; }
      }, 1000);
    }
    function destroy() { if (timer) clearInterval(timer); timer = null; unsub(); }
    return { el: bar, update: update, destroy: destroy };
  }

  /**
   * Controller wiring tracker + realtime + DOM. Integrator usage:
   *   const act = hufDeskaiActivity.create({conversationId, runId});
   *   container.append(act.statusEl, act.timelineEl);
   *   // each poll: act.applyPolled(toolCallRows, runRow); wait act.pollMs();
   *   // when finished: act.stop();
   */
  function create(opts) {
    opts = opts || {};
    var tracker = createTracker(opts);
    var rtc = connectRealtime({ conversationId: opts.conversationId, runId: opts.runId, realtime: opts.realtime, onEvent: function (ev) { tracker.applyEvent(ev); } });
    var bar = renderStatusBar(tracker, opts);
    var timelineEl = el('div', 'huf-dsa-timeline');
    var openState = {};
    var scheduled = false;
    function paint() {
      scheduled = false;
      renderTimeline(timelineEl, tracker.groups(), { openState: openState, now: (opts.now || now)() });
    }
    tracker.subscribe(function () {
      if (scheduled) return;
      scheduled = true;
      if (typeof requestAnimationFrame === 'function') requestAnimationFrame(paint); else setTimeout(paint, 0);
    });
    var tick = setInterval(function () { if (!tracker.isDone() && tracker.calls().some(function (c) { return c.status === 'running'; })) paint(); }, 1000);
    return {
      tracker: tracker,
      statusEl: bar.el,
      timelineEl: timelineEl,
      applyPolled: function (rows, run) { return tracker.applyPolled(rows, run); },
      applyEvent: function (ev) { return tracker.applyEvent(ev); },
      isLive: function () { return rtc.isLive(); },
      pollMs: function () { return pollIntervalMs(rtc.isLive()); },
      isDone: function () { return tracker.isDone(); },
      stop: function () { rtc.stop(); bar.destroy(); clearInterval(tick); paint(); }
    };
  }

  window.hufDeskaiActivity = {
    create: create, createTracker: createTracker, connectRealtime: connectRealtime,
    reducePhase: reducePhase, initialPhase: initialPhase, detectStall: detectStall,
    groupCalls: groupCalls, humanizeTool: humanizeTool, toolLabel: toolLabel,
    formatDuration: formatDuration, pollIntervalMs: pollIntervalMs,
    renderStatusBar: renderStatusBar, renderTimeline: renderTimeline,
    STALL_MS: STALL_MS, FOLD_AFTER: FOLD_AFTER
  };
})();
