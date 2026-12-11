"""Retire the OpenAI-listed gpt-oss models (not served by api.openai.com).

Repoints agents and settings to gpt-5-mini via the shared retirement helper;
rows with run history are left in place. Safe to re-run."""

from huf.ai.model_catalogue_retire import retire_models


def execute():
	retire_models()
