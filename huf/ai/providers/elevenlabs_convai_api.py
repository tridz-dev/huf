import frappe
import requests
import hmac
import hashlib
import json
import time
from datetime import datetime, timedelta
from huf.ai.conversation_manager import ConversationManager
from frappe.utils.file_manager import save_file
from frappe.rate_limiter import rate_limit
from huf.ai.voice import history as voice_history
from huf.ai.api_support import require_permission

SETTINGS_DOCTYPE = "Elevenlabs Settings"


def _get_settings():
    """
    Fetch ElevenLabs credentials from Single Settings DocType.
    """

    if not frappe.db.exists("DocType", SETTINGS_DOCTYPE):
        frappe.throw(f"{SETTINGS_DOCTYPE} DocType not found", frappe.ValidationError)

    settings = frappe.get_single(SETTINGS_DOCTYPE)
    provider = frappe.get_doc("AI Provider", settings.provider)
    api_key = provider.get_password("api_key")
    agent_id = settings.agent_id

    return agent_id, api_key


@frappe.whitelist()
def health():
    agent_id, api_key = _get_settings()

    return {
        "status": "ok",
        "settings": {
            "hasAgentId": bool(agent_id),
            "hasApiKey": bool(api_key),
        },
    }

@frappe.whitelist()
@rate_limit(limit=10, seconds=60)
def get_signed_url():
    # Mints a signed URL with the shared provider key: signed-in users only.
    require_permission(frappe.session.user != "Guest", "Login required")
    agent_id, api_key = _get_settings()

    if not agent_id or not api_key:
        frappe.throw(
            "Missing Agent ID or API Key in Elevenlabs Settings", frappe.ValidationError
        )

    url = (
        "https://api.elevenlabs.io/v1/convai/conversation/get-signed-url"
        f"?agent_id={agent_id}"
    )

    headers = {"xi-api-key": api_key}

    response = requests.get(url, headers=headers, timeout=30)

    if not response.ok:
        try:
            error_json = response.json()
            if error_json.get("detail", {}).get("status") == "missing_permissions":
                frappe.throw(
                    "ElevenLabs API key is missing convai_write permission",
                    frappe.PermissionError,
                )
        except Exception:
            pass

        frappe.throw(
            f"ElevenLabs API error ({response.status_code})", frappe.ValidationError
        )

    data = response.json()
    return {"signedUrl": data.get("signed_url")}


@frappe.whitelist()
@rate_limit(limit=10, seconds=60)
def get_agent_id():
    agent_id, _ = _get_settings()
    return {"agentId": agent_id}


def _verify_webhook_signature(secret, sig_header, raw_body):
    """Return True only if sig_header carries a valid, unexpired HMAC for raw_body.

    Fails closed: returns False if the secret is unset, the header is missing or
    malformed, the timestamp is outside the 5-minute window, or the signature
    does not match. Never raises.
    """
    if not secret or not sig_header:
        return False
    try:
        parts = sig_header.split(",")
        t_part = parts[0].split("=")[1]
        v0_part = parts[1].split("=")[1]
    except (IndexError, AttributeError):
        return False
    try:
        if int(time.time()) - int(t_part) > 300:
            return False
    except (ValueError, TypeError):
        return False
    payload_to_sign = f"{t_part}.".encode("utf-8") + raw_body
    calculated = hmac.new(
        key=secret.encode("utf-8"),
        msg=payload_to_sign,
        digestmod=hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(v0_part, calculated)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def handle_elevenlabs_webhook(type=None, data=None, event_timestamp=None):
    """
    Handles ElevenLabs Post Call Transcription.
    Validates against 'Elevenlabs Settings' and finds the linked Huf Agent.
    """
    request = frappe.request

    el_settings = frappe.get_single("Elevenlabs Settings")

    secret = el_settings.get_password("webhook_secret")
    provider = frappe.get_doc("AI Provider", el_settings.provider)
    api_key = provider.get_password("api_key")

    if not secret:
        frappe.log_error("Webhook Secret missing in Elevenlabs Settings", "Huf Webhook")
        return {"status": "error", "message": "Configuration error"}

    raw_body = request.get_data()
    sig_header = request.headers.get("elevenlabs-signature")
    if not _verify_webhook_signature(secret, sig_header, raw_body):
        frappe.log_error("ElevenLabs webhook signature verification failed", "ElevenLabs Security")
        return {"status": "forbidden"}

    if type != "post_call_transcription" or not data:
        return {"status": "ignored"}

    incoming_agent_id = data.get("agent_id")
    conversation_id = data.get("conversation_id")
    if not conversation_id:
        return {"status": "ignored"}

    # The nonce is the only client-echoed value used, and only as a lookup key.
    nonce = (data.get("conversation_initiation_client_data") or {}).get("dynamic_variables", {}).get(
        voice_history.NONCE_VARIABLE
    )

    # NOTE: the Elevenlabs Settings singleton is not the authority here -- many
    # Agents can share this AI Provider, each with its own agent_id in its own
    # voice_config. The nonce only chooses among agents the signed payload
    # already maps to; it never adds one.
    candidates = []
    for candidate in frappe.get_all(
        "Agent",
        filters={"voice_enabled": 1, "voice_engine": "elevenlabs_convai"},
        fields=["name", "voice_config"],
        ignore_permissions=True,
    ):
        try:
            voice_config = json.loads(candidate.voice_config or "{}")
        except (TypeError, ValueError):
            continue
        if voice_config.get("agent_id") == incoming_agent_id:
            candidates.append(candidate.name)

    if not candidates:
        frappe.log_error(
            title="Huf Webhook",
            message=f"No Huf Agent found with voice_config.agent_id {incoming_agent_id}",
        )
        return {"status": "error", "message": "Internal Agent not found"}
    nonce_agent = voice_history.find_nonce_agent(nonce)
    agent_name = nonce_agent if nonce_agent in candidates else candidates[0]

    if voice_history.is_duplicate(conversation_id):
        return {"status": "duplicate"}

    agent_doc = frappe.get_doc("Agent", agent_name)
    try:
        attr = voice_history.claim_nonce(agent_doc, nonce, conversation_id) or voice_history.claim_guest(
            agent_doc, conversation_id
        )
    except voice_history.DuplicateCall:
        return {"status": "duplicate"}
    if attr is None:
        frappe.log_error(
            title="Huf Webhook",
            message=f"Agent '{agent_name}' not accessible for this call; not saved",
        )
        return {"status": "error", "message": "Agent not accessible"}

    with voice_history.acting_as(attr.writer):
        run_name = _save_call(agent_doc, attr, data, provider, api_key)
    voice_history.mark_outcome(
        attr.session_row,
        outcome="Attributed" if attr.owner_user else "Anonymous",
        agent_run=run_name,
    )
    return {"status": "success", "run_id": run_name}


def _save_call(agent_doc, attr, data, provider, api_key):
    """Write the conversation, Agent Run, recording and messages. Runs as attr.writer."""
    agent_name = agent_doc.name
    model = frappe.db.get_value("Agent", agent_name, "model")
    conversation_id = data.get("conversation_id")
    transcript = data.get("transcript", [])
    analysis = data.get("analysis", {})
    metadata = data.get("metadata", {})

    cm = ConversationManager(
        agent_name=agent_name, channel="elevenlabs_voice", external_id=conversation_id
    )
    title = f"Voice Call: {agent_doc.agent_name or agent_name}"
    try:
        conversation = cm.get_or_create_conversation(title=title, conversation_id=attr.conversation)
    except frappe.PermissionError:
        # The recorded conversation was validated at mint; if it was since deleted,
        # deactivated or reassigned, keep the call by starting a fresh conversation.
        frappe.log_error(
            title="Huf Webhook",
            message=f"Recorded conversation rejected for agent '{agent_name}'; using a fresh conversation",
        )
        conversation = cm.get_or_create_conversation(title=title)

    start_time_unix = metadata.get("start_time_unix_secs")
    start_time = (
        datetime.fromtimestamp(start_time_unix)
        if start_time_unix
        else frappe.utils.now_datetime()
    )

    run_doc = frappe.get_doc(
        {
            "doctype": "Agent Run",
            "agent": agent_name,
            "conversation": conversation.name,
            "status": (
                "Success" if analysis.get("call_successful") == "success" else "Failed"
            ),
            "start_time": start_time,
            "prompt": "Voice Call Initiated",
            "response": analysis.get("transcript_summary", "Voice call completed."),
            "provider": provider.name,
            "model": model,
            "cost": metadata.get("cost", 0),
        }
    )
    run_doc.insert()
    if api_key and conversation_id:
        try:
            audio_url = f"https://api.elevenlabs.io/v1/convai/conversations/{conversation_id}/audio"
            audio_res = requests.get(audio_url, headers={"xi-api-key": api_key})

            if audio_res.status_code == 200:
                saved_file = save_file(
                    fname=f"call_{conversation_id}.mp3",
                    content=audio_res.content,
                    dt="Agent Run",
                    dn=run_doc.name,
                )
                run_doc.db_set("call_recording", saved_file.file_url)
            else:
                frappe.log_error(title="ElevenLabs Audio", message=f"Failed to fetch audio: {audio_res.text}")
        except Exception as e:
            frappe.log_error(title="ElevenLabs Audio", message=f"Audio Download Error: {str(e)}")

    transcript.sort(key=lambda x: x.get("time_in_call_secs", 0))
    for turn in transcript:
        role = "agent" if turn.get("role") == "agent" else "user"
        msg_content = turn.get("message")
        msg_timestamp = start_time + timedelta(seconds=turn.get("time_in_call_secs", 0))
        if msg_content:
            msg_doc = cm.add_message(
                conversation=conversation,
                role=role,
                content=msg_content,
                provider=provider.name,
                model=model,
                agent=agent_name,
                run_name=run_doc.name,
            )
            msg_doc.db_set("creation", msg_timestamp)
    return run_doc.name
