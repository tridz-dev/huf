"""Image/audio tool seeding (moved verbatim from install.py)."""

import frappe

logger = frappe.logger("huf")


def create_image_generation_tool():
    """Create the image generation tool in Agent Tool Function DocType."""
    tool_name = "generate_image"
    # Check if tool already exists
    if frappe.db.exists("Agent Tool Function", {"tool_name": tool_name}):
        return
    if not frappe.db.exists("Agent Tool Type","Generation"):
        tool_type_doc=frappe.new_doc("Agent Tool Type")
        tool_type_doc.name1="Generation"
        tool_type_doc.insert()
    # Define tool parameters (child table entries)
    parameters = [
        {
            "label": "Prompt",
            "fieldname": "prompt",
            "type": "string",
            "required": 1,
            "description": "A detailed text description of the image to generate. Be specific about style, colors, composition, and subject matter."
        },
        {
            "label": "Size",
            "fieldname": "size",
            "type": "string",
            "required": 0,
            "description": "Image dimensions. Default: 'auto'. Options vary by model. <a href='https://docs.litellm.ai/docs/image_generation#optional-litellm-fields'>Documentation</a>",
            "options": "auto"
        },
        {
            "label": "Quality",
            "fieldname": "quality",
            "type": "string",
            "required": 0,
            "description": "Image quality. Default 'auto'. Options vary by model. <a href='https://docs.litellm.ai/docs/image_generation#optional-litellm-fields'>Documentation</a>",
            "options": "auto"
        },
        {
            "label": "Number of Images",
            "fieldname": "n",
            "type": "integer",
            "required": 0,
            "description": "Number of images to generate. Default: 1. Some models only support n=1."
        },
        {
            "label": "Response Format",
            "fieldname": "response_format",
            "type": "string",
            "required": 0,
            "description": "Response format. Default 'url'",
            "options": "url\nb64_json."
        }
    ]
    
    # Create tool document
    tool_doc = frappe.get_doc({
        "doctype": "Agent Tool Function",
        "tool_name": tool_name,
        "description": "Generate an image from a text description using AI. Use this when the user asks for image creation, visualization, or artwork generation. Do not show the image URL in the output message.",
        "types": "Custom Function",
        "function_path": "huf.ai.sdk_tools.handle_generate_image",
        "pass_parameters_as_json": 1,
        "parameters": parameters,
        "tool_type": "Generation"
    })
    try:
        tool_doc.insert()
    except Exception as e:
        logger.warning(f"Error creating image generation tool: {e!s}")


def create_generate_audio_tool():
    """Create or update the generate_audio tool in Agent Tool Function DocType."""
    tool_name = "generate_audio"

    parameters = [
        {
            "label": "Input Text",
            "fieldname": "input",
            "type": "string",
            "required": 1,
            "description": "The text to convert to speech. Maximum length varies by provider."
        },
        {
            "label": "Voice",
            "fieldname": "voice",
            "type": "string",
            "required": 0,
            "description": (
                "Voice identifier for the TTS provider. "
                "IMPORTANT: Leave this blank - the voice is automatically determined by the agent's TTS configuration (tts_voice field). Only set this if the user has explicitly asked for a specific voice AND provided the exact voice ID for the active TTS provider."
            )
        },
        {
            "label": "Model",
            "fieldname": "model",
            "type": "string",
            "required": 0,
            "description": (
                "TTS model override."
                "IMPORTANT: Leave this blank — the model is automatically determined by the agent's TTS configuration (tts_model field). Only set this if the user has explicitly asked to use a specific TTS model."
            )
        },
        {
            "label": "Speed",
            "fieldname": "speed",
            "type": "number",
            "required": 0,
            "description": "Speech speed from 0.25 to 4.0. Default: 1.0."
        },
        {
            "label": "Response Format",
            "fieldname": "response_format",
            "type": "string",
            "required": 0,
            "description": "Audio format. Default: 'mp3'. Options: mp3, opus, aac, flac, wav, pcm.",
            "options": "mp3\nopus\naac\nflac\nwav\npcm"
        }
    ]

    # Ensure Audio Generation tool type exists
    if not frappe.db.exists("Agent Tool Type", "Audio Generation"):
        tool_type_doc = frappe.new_doc("Agent Tool Type")
        tool_type_doc.name1 = "Audio Generation"
        tool_type_doc.insert()

    # Check if tool already exists
    tool_exists = frappe.db.exists("Agent Tool Function", {"tool_name": tool_name})


    if tool_exists:
        # Update existing tool - add missing parameters if needed
        tool_doc = frappe.get_doc("Agent Tool Function", tool_name)
        tool_doc.description = "Generate audio (speech) from text using AI text-to-speech. Use this when the user asks to convert text to speech, create voice narration, or generate audio. Supports multiple providers via LiteLLM (OpenAI, Gemini, ElevenLabs, etc.)."
        tool_doc.function_path = "huf.ai.sdk_tools.handle_generate_audio"
        tool_doc.tool_type = "Audio Generation"
        tool_doc.set("parameters", [])
        for p in parameters:
            tool_doc.append("parameters", p)
        try:
            tool_doc.save()
        except Exception as e:
            logger.warning(f"Error updating generate_audio tool: {e!s}")
    else:
        # Create new tool
        tool_doc = frappe.get_doc({
            "doctype": "Agent Tool Function",
            "tool_name": tool_name,
            "description": "Generate audio (speech) from text using AI text-to-speech. Use this when the user asks to convert text to speech, create voice narration, or generate audio. Supports multiple providers via LiteLLM (OpenAI, Gemini, ElevenLabs, etc.).",
            "types": "Custom Function",
            "function_path": "huf.ai.sdk_tools.handle_generate_audio",
            "pass_parameters_as_json": 1,
            "parameters": parameters,
            "tool_type": "Audio Generation"
        })
        
        try:
            tool_doc.insert()
        except Exception as e:
            logger.warning(f"Error creating generate_audio tool: {e!s}")

def create_transcribe_audio_tool():
    """Create or update the transcribe_audio tool in Agent Tool Function DocType."""
    tool_name = "transcribe_audio"
    
    parameters = [
        {
            "label": "File ID",
            "fieldname": "file_id",
            "type": "string",
            "required": 0,
            "description": "File document ID from Frappe (preferred). File must exist in the system."
        },
        {
            "label": "File URL",
            "fieldname": "file_url",
            "type": "string",
            "required": 0,
            "description": "File URL/path (alternative to file_id). Example: /files/audio.mp3"
        },
        {
            "label": "File Path",
            "fieldname": "file_path",
            "type": "string",
            "required": 0,
            "description": "Absolute server path inside an allowed audio import directory"
        },
        {
            "label": "Language",
            "fieldname": "language",
            "type": "string",
            "required": 0,
            "description": "Optional language code in ISO 639-1 format (e.g., 'en', 'es', 'fr', 'de'). If omitted, language is auto-detected."
        },
        {
            "label": "Model",
            "fieldname": "model",
            "type": "string",
            "required": 0,
            "description": "Optional transcription model. Defaults based on provider: OpenAI uses 'gpt-transcribe', Groq uses 'groq/whisper-large-v3-turbo', Google uses 'gemini/gemini-flash-latest', Deepgram uses 'deepgram/nova-3'."
        }
    ]

    # Ensure Transcription tool type exists
    if not frappe.db.exists("Agent Tool Type", "Transcription"):
        tool_type_doc = frappe.new_doc("Agent Tool Type")
        tool_type_doc.name1 = "Transcription"
        tool_type_doc.insert()
    
    # Check if tool already exists
    tool_exists = frappe.db.exists("Agent Tool Function", {"tool_name": tool_name})
    
    if tool_exists:
        # Update existing tool - add missing parameters if needed
        tool_doc = frappe.get_doc("Agent Tool Function", tool_name)
        # Update description and function path if needed
        tool_doc.description = "Transcribe audio files to text using AI. Use this when the user uploads an audio file or asks to transcribe audio. Supports multiple providers via LiteLLM (OpenAI, Groq, Deepgram, etc.)."
        tool_doc.function_path = "huf.ai.sdk_tools.handle_transcribe_audio"
        tool_doc.tool_type = "Transcription"
        tool_doc.set("parameters", [])
        for p in parameters:
            tool_doc.append("parameters", p)
        try:
            tool_doc.save()
        except Exception as e:
            logger.warning(f"Error updating transcribe_audio tool: {e!s}")
    else:
        # Create new tool
        tool_doc = frappe.get_doc({
            "doctype": "Agent Tool Function",
            "tool_name": tool_name,
            "description": "Transcribe audio files to text using AI. Use this when the user uploads an audio file or asks to transcribe audio. Supports multiple providers via LiteLLM (OpenAI, Groq, Deepgram, etc.).",
            "types": "Custom Function",
            "function_path": "huf.ai.sdk_tools.handle_transcribe_audio",
            "pass_parameters_as_json": 1,
            "parameters": parameters,
            "tool_type": "Transcription"
        })
        
        try:
            tool_doc.insert()
        except Exception as e:
            logger.warning(f"Error creating transcribe_audio tool: {e!s}")
