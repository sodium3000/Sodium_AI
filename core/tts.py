"""
core/tts.py — Modular Local Text-to-Speech (TTS) Engine for JARVIS

Provides:
- BaseTTSProvider (Abstract Base Class)
- PiperTTS (Primary neural offline TTS using Piper voice models)
- Pyttsx3TTS (Fallback system TTS using Windows SAPI5)
- LocalTTSDispatcher (Auto-selecting provider with voice config management)
- Non-blocking audio playback with thread-safe speaking state management
"""

from __future__ import annotations

import json
import logging
import queue
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

import numpy as np

logger = logging.getLogger("JARVIS_TTS")


@dataclass
class VoiceConfig:
    """Voice configuration settings for local speech synthesis."""
    enabled: bool = True
    provider: str = "auto"  # 'auto', 'piper', 'pyttsx3'
    model_name: str = "en_GB-alan-medium"
    model_path: str = "models/tts/en_GB-alan-medium.onnx"
    config_path: str = "models/tts/en_GB-alan-medium.onnx.json"
    rate: float = 1.0       # Speed multiplier (1.0 = normal)
    volume: float = 1.0     # Volume level (0.0 to 1.0)
    sapi_voice_id: Optional[str] = None

    @classmethod
    def load(cls, config_path: Optional[Union[str, Path]] = None) -> VoiceConfig:
        """Loads voice config from disk or returns default configuration."""
        if config_path is None:
            base_dir = Path(__file__).resolve().parent.parent
            config_path = base_dir / "config" / "voice_config.json"
        path = Path(config_path)
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})
            except Exception as e:
                logger.warning(f"[TTS] Failed to read voice config from {path}: {e}")
        return cls()

    def save(self, config_path: Optional[Union[str, Path]] = None) -> None:
        """Saves current voice configuration to disk."""
        if config_path is None:
            base_dir = Path(__file__).resolve().parent.parent
            config_path = base_dir / "config" / "voice_config.json"
        path = Path(config_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.write_text(json.dumps(self.__dict__, indent=2), encoding="utf-8")
        except Exception as e:
            logger.warning(f"[TTS] Failed to write voice config to {path}: {e}")


class BaseTTSProvider(ABC):
    """Abstract base class for all TTS providers."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Human-readable provider name."""
        pass

    @abstractmethod
    def is_available(self) -> bool:
        """Checks if the provider and its dependencies/models are available."""
        pass

    @abstractmethod
    def synthesize(self, text: str) -> Optional[Tuple[np.ndarray, int]]:
        """
        Synthesizes text to audio array.
        Returns: (audio_array_int16, sample_rate) or None if synthesis failed.
        """
        pass

    @abstractmethod
    def speak(
        self,
        text: str,
        on_start: Optional[Callable[[], None]] = None,
        on_done: Optional[Callable[[], None]] = None,
        blocking: bool = False,
    ) -> bool:
        """
        Synthesizes and speaks text out loud through system speakers.
        """
        pass

    @abstractmethod
    def stop(self) -> None:
        """Stops any ongoing speech immediately."""
        pass


class PiperTTS(BaseTTSProvider):
    """
    High-quality local neural TTS provider using Piper (ONNX-based).
    100% offline, low latency, natural human voice.
    """

    def __init__(self, config: Optional[VoiceConfig] = None):
        self.config = config or VoiceConfig.load()
        self._voice = None
        self._lock = threading.Lock()
        self._playback_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._is_speaking = False
        self._base_dir = Path(__file__).resolve().parent.parent

    @property
    def provider_name(self) -> str:
        return f"PiperTTS ({self.config.model_name})"

    def _resolve_paths(self) -> Tuple[Path, Path]:
        """Resolves absolute paths for onnx model and config."""
        model_p = Path(self.config.model_path)
        if not model_p.is_absolute():
            model_p = self._base_dir / model_p

        config_p = Path(self.config.config_path)
        if not config_p.is_absolute():
            config_p = self._base_dir / config_p

        return model_p, config_p

    def is_available(self) -> bool:
        """Checks if piper package is installed and model files exist."""
        try:
            import piper  # noqa: F401
        except ImportError:
            return False

        model_p, config_p = self._resolve_paths()
        return model_p.exists() and config_p.exists()

    def load_model(self) -> bool:
        """Loads the Piper ONNX voice model into memory."""
        if self._voice is not None:
            return True

        if not self.is_available():
            logger.warning("[TTS] Piper package or model files are missing.")
            return False

        try:
            from piper.voice import PiperVoice
            model_p, config_p = self._resolve_paths()
            logger.info(f"[TTS] Loading Piper model from {model_p.name}...")
            start_t = time.time()
            self._voice = PiperVoice.load(str(model_p), config_path=str(config_p))
            logger.info(f"[TTS] Piper model loaded in {time.time() - start_t:.2f}s.")
            return True
        except Exception as e:
            logger.error(f"[TTS] Failed to load Piper voice model: {e}")
            self._voice = None
            return False

    def prewarm(self) -> bool:
        """Pre-loads Piper voice model into memory."""
        return self.load_model()

    def synthesize(self, text: str) -> Optional[Tuple[np.ndarray, int]]:
        """Synthesizes text into a normalized int16 numpy audio array."""
        if not text or not text.strip():
            return None

        with self._lock:
            if self._voice is None and not self.load_model():
                return None

            try:
                # Piper synthesize yields AudioChunks
                chunks = list(self._voice.synthesize(text.strip()))
                if not chunks:
                    return None

                audio_bytes = b"".join([c.audio_int16_bytes for c in chunks if c.audio_int16_bytes])
                if not audio_bytes:
                    return None

                audio_array = np.frombuffer(audio_bytes, dtype=np.int16)

                # Apply volume scaling
                if self.config.volume != 1.0:
                    scaled = audio_array.astype(np.float32) * max(0.0, min(1.0, self.config.volume))
                    audio_array = np.clip(scaled, -32768, 32767).astype(np.int16)

                sample_rate = self._voice.config.sample_rate
                return audio_array, sample_rate

            except Exception as e:
                logger.error(f"[TTS] Piper synthesis failed: {e}")
                return None

    def speak(
        self,
        text: str,
        on_start: Optional[Callable[[], None]] = None,
        on_done: Optional[Callable[[], None]] = None,
        blocking: bool = False,
    ) -> bool:
        """Plays speech through system audio output via sounddevice."""
        if not self.config.enabled:
            logger.debug("[TTS] Speech is disabled in VoiceConfig.")
            return False

        synth_result = self.synthesize(text)
        if synth_result is None:
            return False

        audio_array, sample_rate = synth_result

        def _play_worker():
            import sounddevice as sd
            self._stop_event.clear()
            self._is_speaking = True

            if on_start:
                try:
                    on_start()
                except Exception as ex:
                    logger.debug(f"[TTS] on_start callback error: {ex}")

            try:
                sd.play(audio_array, samplerate=sample_rate)
                # Poll playback while checking for stop event
                while sd.get_stream() and sd.get_stream().active:
                    if self._stop_event.is_set():
                        sd.stop()
                        break
                    time.sleep(0.05)
            except Exception as e:
                logger.error(f"[TTS] Audio playback error: {e}")
            finally:
                self._is_speaking = False
                if on_done:
                    try:
                        on_done()
                    except Exception as ex:
                        logger.debug(f"[TTS] on_done callback error: {ex}")

        # Stop any ongoing playback before starting new
        self.stop()

        if blocking:
            _play_worker()
            return True
        else:
            self._playback_thread = threading.Thread(target=_play_worker, daemon=True)
            self._playback_thread.start()
            return True

    def stop(self) -> None:
        """Interrupts ongoing speech immediately."""
        self._stop_event.set()
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:
            pass
        self._is_speaking = False

    @property
    def is_speaking(self) -> bool:
        return self._is_speaking


class Pyttsx3TTS(BaseTTSProvider):
    """
    Fallback local TTS provider using pyttsx3 / Windows SAPI5.
    100% offline, works with all native Windows voices.
    """

    def __init__(self, config: Optional[VoiceConfig] = None):
        self.config = config or VoiceConfig.load()
        self._lock = threading.Lock()
        self._is_speaking = False
        self._stop_requested = False

    @property
    def provider_name(self) -> str:
        return "Pyttsx3 (SAPI5 Local)"

    def is_available(self) -> bool:
        try:
            import pyttsx3  # noqa: F401
            return True
        except ImportError:
            return False

    def synthesize(self, text: str) -> Optional[Tuple[np.ndarray, int]]:
        """pyttsx3 does direct audio playback; synthesize returns None."""
        return None

    def speak(
        self,
        text: str,
        on_start: Optional[Callable[[], None]] = None,
        on_done: Optional[Callable[[], None]] = None,
        blocking: bool = False,
    ) -> bool:
        if not self.is_available() or not self.config.enabled:
            return False

        def _worker():
            import pyttsx3
            with self._lock:
                self._is_speaking = True
                self._stop_requested = False

                if on_start:
                    try:
                        on_start()
                    except Exception:
                        pass

                try:
                    engine = pyttsx3.init()
                    # Configure rate: 200 is default, scale by config.rate
                    engine.setProperty("rate", int(190 * self.config.rate))
                    engine.setProperty("volume", max(0.0, min(1.0, self.config.volume)))

                    if self.config.sapi_voice_id:
                        engine.setProperty("voice", self.config.sapi_voice_id)

                    engine.say(text)
                    engine.runAndWait()
                    engine.stop()
                except Exception as e:
                    logger.error(f"[TTS] pyttsx3 speech error: {e}")
                finally:
                    self._is_speaking = False
                    if on_done:
                        try:
                            on_done()
                        except Exception:
                            pass

        if blocking:
            _worker()
            return True
        else:
            t = threading.Thread(target=_worker, daemon=True)
            t.start()
            return True

    def stop(self) -> None:
        self._stop_requested = True
        self._is_speaking = False

    @property
    def is_speaking(self) -> bool:
        return self._is_speaking


class LocalTTSDispatcher(BaseTTSProvider):
    """
    Intelligent dispatcher that selects the best available local TTS provider
    (Piper neural voice primary -> SAPI5 pyttsx3 fallback).
    """

    def __init__(self, config: Optional[VoiceConfig] = None):
        self.config = config or VoiceConfig.load()
        self.piper = PiperTTS(self.config)
        self.pyttsx3 = Pyttsx3TTS(self.config)

    @property
    def provider_name(self) -> str:
        active = self.get_active_provider()
        return active.provider_name if active else "No Local TTS Available"

    def get_active_provider(self) -> Optional[BaseTTSProvider]:
        """Returns the primary available TTS provider."""
        pref = self.config.provider.lower()
        if pref == "piper" and self.piper.is_available():
            return self.piper
        elif pref == "pyttsx3" and self.pyttsx3.is_available():
            return self.pyttsx3

        # AUTO selection
        if self.piper.is_available():
            return self.piper
        elif self.pyttsx3.is_available():
            return self.pyttsx3
        return None

    def is_available(self) -> bool:
        return self.get_active_provider() is not None

    def synthesize(self, text: str) -> Optional[Tuple[np.ndarray, int]]:
        prov = self.get_active_provider()
        return prov.synthesize(text) if prov else None

    def speak(
        self,
        text: str,
        on_start: Optional[Callable[[], None]] = None,
        on_done: Optional[Callable[[], None]] = None,
        blocking: bool = False,
    ) -> bool:
        prov = self.get_active_provider()
        if prov is None:
            logger.warning("[TTS] Cannot speak: No local TTS provider is available.")
            return False
        return prov.speak(text, on_start=on_start, on_done=on_done, blocking=blocking)

    def prewarm(self) -> None:
        """Pre-warms the active local TTS provider."""
        if self.piper and self.piper.is_available():
            self.piper.prewarm()

    def stop(self) -> None:
        if self.piper:
            self.piper.stop()
        if self.pyttsx3:
            self.pyttsx3.stop()

    @property
    def is_speaking(self) -> bool:
        prov = self.get_active_provider()
        return getattr(prov, "is_speaking", False) if prov else False


# Global default TTS instance
_default_tts_instance: Optional[LocalTTSDispatcher] = None


def get_tts_provider(config: Optional[VoiceConfig] = None) -> LocalTTSDispatcher:
    """Returns the singleton LocalTTSDispatcher instance."""
    global _default_tts_instance
    if _default_tts_instance is None or config is not None:
        _default_tts_instance = LocalTTSDispatcher(config=config)
    return _default_tts_instance
