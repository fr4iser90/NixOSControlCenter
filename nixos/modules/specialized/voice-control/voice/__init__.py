"""NCC voice-control — wake word / push-to-talk → STT → intent → allowlisted action → TTS.

The pure-logic modules (config, duration, intents, allowlist, stt/tts builders,
actions) are stdlib-only so they stay unit-testable without audio hardware or
network. Audio capture and the wake-word engines import their third-party
dependencies lazily inside functions.
"""