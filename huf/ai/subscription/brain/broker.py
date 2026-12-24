"""Redis broker between agent runs and connectors.

Turns are queued per user, and only that user's connector can claim them, so one person's
subscription never answers for another. A turn moves ``queued -> claimed -> done`` or ends as
``cancelled`` / ``expired``. Every transition is one Lua script, so a late, repeated or cancelled
result can never replace the outcome the run already saw.
"""

from __future__ import annotations

import json
import secrets
import time
import uuid

import frappe
import redis
from frappe.utils import cint

from huf.ai.subscription.brain.types import BrainTurnRequest

PRESENCE_TTL_SECONDS = 45
TOMBSTONE_TTL_SECONDS = 120
CLAIM_POLL_SECONDS = 0.3
MAX_CLAIM_WAIT_SECONDS = 20
# Each waiting claim holds a web worker. Sites with many workers can raise this in the site config.
MAX_WAITING_CLAIMS = 4
MAX_WAITING_CLAIMS_CONF = "huf_brain_max_waiting_claims"
WAITING_GRACE_SECONDS = 10  # a slot whose worker died is free again this long after its wait
RETAIN_SECONDS = 300

ONLINE = "online"
EXPIRED = "expired"
REPLACED = "replaced"
DISCONNECTED = "disconnected"

_CLAIM = """
while true do
  local id = redis.call('LPOP', KEYS[1])
  if not id then return false end
  local key = ARGV[1] .. id
  if redis.call('HGET', key, 'state') == 'queued'
     and tonumber(redis.call('HGET', key, 'deadline')) > tonumber(ARGV[4]) then
    local request = redis.call('HGET', key, 'request')
    redis.call('HSET', key, 'state', 'claimed', 'connector', ARGV[2], 'claim', ARGV[3], 'beat', ARGV[4])
    redis.call('HDEL', key, 'request')
    return {id, request, redis.call('HGET', key, 'deadline')}
  end
end
"""

# One sorted set for the site, scored by expiry. The user is the member, so each user waits at most once.
_START_WAITING = """
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', ARGV[1])
if redis.call('ZSCORE', KEYS[1], ARGV[2]) or redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[4]) then return 0 end
redis.call('ZADD', KEYS[1], ARGV[3], ARGV[2])
return 1
"""

_STOP_WAITING = """
if tonumber(redis.call('ZSCORE', KEYS[1], ARGV[1]) or 0) == tonumber(ARGV[2]) then
  redis.call('ZREM', KEYS[1], ARGV[1])
end
"""

_BEAT = """
if redis.call('HGET', KEYS[1], 'user') ~= ARGV[1] or redis.call('HGET', KEYS[1], 'claim') ~= ARGV[2] then
  return false
end
local state = redis.call('HGET', KEYS[1], 'state')
if state == 'claimed' then redis.call('HSET', KEYS[1], 'beat', ARGV[3]) end
return state
"""

_FINISH = """
if redis.call('HGET', KEYS[1], 'user') ~= ARGV[1] or redis.call('HGET', KEYS[1], 'claim') ~= ARGV[2] then
  return 'unknown'
end
local state = redis.call('HGET', KEYS[1], 'state')
if state == 'done' then return 'duplicate' end
if state == 'cancelled' then return 'cancelled' end
if state ~= 'claimed' or tonumber(redis.call('HGET', KEYS[1], 'deadline')) < tonumber(ARGV[4]) then
  return 'late'
end
redis.call('HSET', KEYS[1], 'state', 'done', 'result', ARGV[3])
return 'accepted'
"""

_ABORT = """
local state = redis.call('HGET', KEYS[1], 'state')
if state == 'queued' or state == 'claimed' then
  redis.call('HSET', KEYS[1], 'state', ARGV[1])
  redis.call('HDEL', KEYS[1], 'request')
  return ARGV[1]
end
return state
"""


def _text(value):
	return value.decode() if isinstance(value, bytes) else value


def _client():
	"""Plain client on frappe's cache pool: the wrapper prefixes keys inconsistently."""
	return redis.Redis(connection_pool=frappe.cache().connection_pool)


def _key(*parts: str) -> bytes:
	return frappe.cache().make_key("huf:brain:" + ":".join(parts))


# --- connectors ---------------------------------------------------------------


def connect(user: str, info: dict) -> str:
	"""Register a connector as the user's only active one, replacing any earlier connector."""
	connector_id = uuid.uuid4().hex
	record = {**info, "id": connector_id, "state": ONLINE, "connected_at": int(time.time())}
	_client().set(_key("presence", user), json.dumps(record), ex=PRESENCE_TTL_SECONDS)
	return connector_id


def presence(user: str) -> dict | None:
	raw = _client().get(_key("presence", user))
	return json.loads(raw) if raw else None


def is_online(user: str) -> bool:
	record = presence(user)
	return bool(record and record.get("state") == ONLINE)


def touch(user: str, connector_id: str) -> str:
	"""Refresh presence. Returns ``online``, ``expired``, ``replaced`` or ``disconnected``."""
	record = presence(user)
	if record is None:
		return EXPIRED
	if record.get("id") != connector_id:
		return REPLACED
	if record.get("state") != ONLINE:
		return DISCONNECTED
	_client().expire(_key("presence", user), PRESENCE_TTL_SECONDS)
	return ONLINE


def disconnect(user: str, connector_id: str | None = None) -> bool:
	"""End the user's connector (any of them when no id is given); it stops at its next poll."""
	record = presence(user)
	if not record or record.get("state") != ONLINE or (connector_id and record.get("id") != connector_id):
		return False
	record["state"] = DISCONNECTED
	_client().set(_key("presence", user), json.dumps(record), ex=TOMBSTONE_TTL_SECONDS)
	return True


# --- turns --------------------------------------------------------------------


def enqueue(user: str, request: BrainTurnRequest, deadline: float) -> str:
	"""Queue a turn. An earlier turn of the same run (a recovered worker) is cancelled first."""
	r = _client()
	turn_id = uuid.uuid4().hex
	ttl = max(1, int(deadline - time.time())) + RETAIN_SECONDS
	previous = r.set(_key("run", request.run_id), turn_id, ex=ttl, get=True)
	if previous:
		abort(_text(previous), "cancelled")
	pipe = r.pipeline(transaction=True)
	pipe.hset(
		_key("turn", turn_id),
		mapping={"state": "queued", "user": user, "deadline": deadline, "request": json.dumps(request.to_dict())},
	)
	pipe.expire(_key("turn", turn_id), ttl)
	pipe.rpush(_key("queue", user), turn_id)
	pipe.expire(_key("queue", user), ttl)
	pipe.execute()
	return turn_id


def _claim_now(r, user: str, connector_id: str) -> dict | None:
	token, now = secrets.token_urlsafe(24), time.time()
	found = r.eval(_CLAIM, 1, _key("queue", user), _key("turn", ""), connector_id, token, now)
	if not found:
		return None
	turn = json.loads(found[1])
	remaining = max(1, int(float(found[2]) - now))
	turn["timeout_seconds"] = min(turn["timeout_seconds"], remaining)
	return {**turn, "turn_id": _text(found[0]), "claim": token}


def claim(user: str, connector_id: str, wait: float = 0) -> dict | None:
	"""Take the user's oldest live turn, waiting up to ``wait`` seconds for one.

	Does not wait when the user already has a waiting claim or the site has too many of them.
	"""
	r = _client()
	turn = _claim_now(r, user, connector_id)
	wait = max(0, min(wait, MAX_CLAIM_WAIT_SECONDS))
	if turn or not wait:
		return turn
	now, stop_at = time.time(), time.monotonic() + wait
	expires = now + wait + WAITING_GRACE_SECONDS
	configured = frappe.conf.get(MAX_WAITING_CLAIMS_CONF)
	limit = MAX_WAITING_CLAIMS if configured is None else cint(configured)
	if not r.eval(_START_WAITING, 1, _key("waiting"), now, user, expires, limit):
		return None
	try:
		while time.monotonic() < stop_at and touch(user, connector_id) == ONLINE:
			time.sleep(CLAIM_POLL_SECONDS)
			turn = _claim_now(r, user, connector_id)
			if turn:
				return turn
		return None
	finally:
		r.eval(_STOP_WAITING, 1, _key("waiting"), user, expires)


def beat(user: str, turn_id: str, claim_token: str) -> str | None:
	"""Record that the connector is still working; returns the turn's state (None if not theirs)."""
	return _text(_client().eval(_BEAT, 1, _key("turn", turn_id), user, claim_token, time.time()))


def finish(user: str, turn_id: str, claim_token: str, result: dict) -> str:
	"""Store a result once. Returns accepted, duplicate, cancelled, late or unknown."""
	return _text(
		_client().eval(_FINISH, 1, _key("turn", turn_id), user, claim_token, json.dumps(result), time.time())
	)


def abort(turn_id: str, state: str) -> str | None:
	"""End a live turn as ``cancelled`` or ``expired``; returns the state it is in afterwards."""
	return _text(_client().eval(_ABORT, 1, _key("turn", turn_id), state))


def read(turn_id: str) -> dict:
	"""State, last heartbeat and (when done) the result of a turn."""
	state, last_beat, result = _client().hmget(_key("turn", turn_id), "state", "beat", "result")
	return {
		"state": _text(state),
		"beat": float(last_beat) if last_beat else None,
		"result": json.loads(result) if result else None,
	}
