"""NCC voice — wake word / push-to-talk → STT → ncc-assistant agent → TTS.

Voice is a feature of the assistant, not a standalone module: the agent
runtime (harness native/qwen/dsh) is the brain — there is no separate intent
engine. This package is the audio front-end (mic/VAD/wake-word), the gateway
STT/TTS clients and the agent bridge. Pure-logic modules stay stdlib-only so
they remain unit-testable without audio hardware or network.
"""