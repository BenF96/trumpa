"""
Offline Text-to-Speech subsystem for TRUMPA.

Nothing in this package performs any network access. Speech is synthesised
entirely by locally installed engines (Piper TTS, eSpeak NG, Pico TTS) and
voice models stored under the project `voices/` directory.
"""

from app.tts.engine import (
    TTSGenerationError,
    available_engines,
    build_output_filename,
    engine_status,
    generate_speech,
    sanitize_text,
)
from app.tts.voices import VoiceRegistry, voice_registry

__all__ = [
    'TTSGenerationError',
    'VoiceRegistry',
    'available_engines',
    'build_output_filename',
    'engine_status',
    'generate_speech',
    'sanitize_text',
    'voice_registry',
]
