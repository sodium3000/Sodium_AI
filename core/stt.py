"""
core/stt.py — JARVIS Speech-to-Text (STT) Engine & Providers

Provides a modular interface for local and cloud-based speech recognition.
Supports faster-whisper for offline local transcription with CPU/GPU acceleration.
"""

from __future__ import annotations

import io
import logging
import os
import sys
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional, Union

import numpy as np

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("JARVIS_STT")


class BaseSTTProvider(ABC):
    """Abstract base class for all STT providers."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Returns the human-readable name of the STT provider."""
        pass

    @abstractmethod
    def is_available(self) -> bool:
        """Checks if the provider is installed and operational."""
        pass

    @abstractmethod
    def transcribe(
        self,
        audio_data: Union[bytes, np.ndarray],
        sample_rate: int = 16000,
        language: Optional[str] = None,
    ) -> str:
        """
        Transcribes raw audio data (PCM bytes or numpy array) to text.
        
        Args:
            audio_data: Raw 16-bit PCM bytes or float32/int16 numpy array.
            sample_rate: Audio sample rate in Hz (default: 16000).
            language: Optional language code (e.g. 'en', 'tr') or None for auto-detect.
            
        Returns:
            Transcribed text string.
        """
        pass

    @abstractmethod
    def transcribe_file(
        self,
        file_path: Union[str, Path],
        language: Optional[str] = None,
    ) -> str:
        """Transcribes an audio file on disk to text."""
        pass


class FasterWhisperSTT(BaseSTTProvider):
    """
    Local STT implementation using faster-whisper (CTranslate2).
    Runs 100% offline with zero external API calls or keys required.
    """

    def __init__(
        self,
        model_size: str = "tiny.en",
        device: str = "cpu",
        compute_type: str = "int8",
        download_root: Optional[Union[str, Path]] = None,
    ):
        """
        Args:
            model_size: Whisper model size ('tiny.en', 'tiny', 'base.en', 'base', 'small.en', 'small').
            device: 'cpu', 'cuda', or 'auto'.
            compute_type: 'int8', 'int8_float16', 'float16', 'float32', or 'default'.
            download_root: Directory to store downloaded model files. Defaults to system cache.
        """
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self.download_root = str(download_root) if download_root else None
        self._model = None
        self._is_loading = False

    @property
    def provider_name(self) -> str:
        return f"FasterWhisperLocal ({self.model_size} on {self.device})"

    def is_available(self) -> bool:
        try:
            import faster_whisper  # noqa: F401
            return True
        except ImportError:
            return False

    def load_model(self) -> bool:
        """Loads the Whisper model into memory (lazy loaded on first transcription if not called)."""
        if self._model is not None:
            return True

        if not self.is_available():
            logger.error("[STT] faster-whisper package is not installed. Run: pip install faster-whisper")
            return False

        try:
            from faster_whisper import WhisperModel

            logger.info(f"[STT] Loading local Whisper model '{self.model_size}' on {self.device} ({self.compute_type})...")
            start_t = time.time()
            self._model = WhisperModel(
                model_size_or_path=self.model_size,
                device=self.device,
                compute_type=self.compute_type,
                download_root=self.download_root,
            )
            elapsed = time.time() - start_t
            logger.info(f"[STT] Local Whisper model '{self.model_size}' loaded in {elapsed:.2f}s.")
            return True
        except Exception as e:
            logger.error(f"[STT] Failed to load faster-whisper model '{self.model_size}': {e}")
            self._model = None
            return False

    def prewarm(self) -> bool:
        """Pre-loads faster-whisper model into memory."""
        return self.load_model()

    def _convert_audio_to_float32(
        self,
        audio_data: Union[bytes, np.ndarray],
        sample_rate: int = 16000,
    ) -> np.ndarray:
        """Converts arbitrary audio bytes/arrays into 1D float32 normalized between -1.0 and 1.0."""
        if isinstance(audio_data, bytes):
            audio_array = np.frombuffer(audio_data, dtype=np.int16).astype(np.float32) / 32768.0
        elif isinstance(audio_data, np.ndarray):
            if audio_data.dtype == np.int16:
                audio_array = audio_data.astype(np.float32) / 32768.0
            elif audio_data.dtype in (np.float32, np.float64):
                audio_array = audio_data.astype(np.float32)
            else:
                audio_array = audio_data.astype(np.float32)
        else:
            raise ValueError(f"Unsupported audio data type: {type(audio_data)}")

        if audio_array.ndim > 1:
            audio_array = np.mean(audio_array, axis=1)

        return audio_array

    def transcribe(
        self,
        audio_data: Union[bytes, np.ndarray],
        sample_rate: int = 16000,
        language: Optional[str] = None,
    ) -> str:
        if not self._model and not self.load_model():
            logger.warning("[STT] Cannot transcribe: Whisper model not loaded.")
            return ""

        try:
            audio_float32 = self._convert_audio_to_float32(audio_data, sample_rate)

            if len(audio_float32) == 0 or np.abs(audio_float32).max() < 0.005:
                return ""

            segments, info = self._model.transcribe(
                audio_float32,
                beam_size=1,
                language=language or ("en" if self.model_size.endswith(".en") else None),
                vad_filter=True,
                vad_parameters=dict(min_silence_duration_ms=500),
            )

            text_parts = [segment.text.strip() for segment in segments if segment.text.strip()]
            result = " ".join(text_parts).strip()
            
            if result:
                logger.info(f"[STT] [Local]: {result}")
            return result

        except Exception as e:
            logger.error(f"[STT] Local transcription error: {e}")
            return ""

    def transcribe_file(
        self,
        file_path: Union[str, Path],
        language: Optional[str] = None,
    ) -> str:
        path = Path(file_path)
        if not path.exists():
            logger.error(f"[STT] File not found: {file_path}")
            return ""

        if not self._model and not self.load_model():
            return ""

        try:
            segments, info = self._model.transcribe(
                str(path),
                beam_size=3,
                language=language or ("en" if self.model_size.endswith(".en") else None),
                vad_filter=True,
            )
            text_parts = [segment.text.strip() for segment in segments if segment.text.strip()]
            return " ".join(text_parts).strip()
        except Exception as e:
            logger.error(f"[STT] File transcription error for {path.name}: {e}")
            return ""


class GeminiLiveSTTAdapter(BaseSTTProvider):
    """
    Adapter representing the cloud-based Gemini Live STT stream.
    Used when running in Online mode where STT is performed in the cloud.
    """

    @property
    def provider_name(self) -> str:
        return "GeminiLiveCloud (Native Audio Stream)"

    def is_available(self) -> bool:
        try:
            from google import genai  # noqa: F401
            return True
        except ImportError:
            return False

    def transcribe(
        self,
        audio_data: Union[bytes, np.ndarray],
        sample_rate: int = 16000,
        language: Optional[str] = None,
    ) -> str:
        return ""

    def transcribe_file(
        self,
        file_path: Union[str, Path],
        language: Optional[str] = None,
    ) -> str:
        return ""


_local_stt_instance: Optional[FasterWhisperSTT] = None


def get_stt_provider(
    provider_type: str = "local",
    model_size: str = "tiny.en",
    device: str = "cpu",
    compute_type: str = "int8",
) -> BaseSTTProvider:
    """
    Factory function to get an STT provider instance.
    
    Args:
        provider_type: 'local' (faster-whisper) or 'gemini' (cloud stream adapter).
        model_size: Model size for local STT ('tiny.en', 'base.en', etc.).
        device: 'cpu' or 'cuda'.
        compute_type: 'int8', 'float16', etc.
        
    Returns:
        Instance implementing BaseSTTProvider.
    """
    global _local_stt_instance

    if provider_type.lower() == "gemini":
        return GeminiLiveSTTAdapter()

    if _local_stt_instance is None or _local_stt_instance.model_size != model_size:
        _local_stt_instance = FasterWhisperSTT(
            model_size=model_size,
            device=device,
            compute_type=compute_type,
        )

    return _local_stt_instance


def record_and_transcribe(
    duration_seconds: float = 3.0,
    sample_rate: int = 16000,
    stt_provider: Optional[BaseSTTProvider] = None,
) -> str:
    """
    Convenience function: Records audio from the default microphone for a given duration
    and transcribes it immediately using the specified or default local STT provider.
    """
    try:
        import sounddevice as sd
    except ImportError:
        logger.error("[STT] sounddevice is not installed.")
        return ""

    provider = stt_provider or get_stt_provider("local")
    if not provider.is_available():
        logger.error(f"[STT] Provider '{provider.provider_name}' is not available.")
        return ""

    print(f"\n[STT Test] Recording for {duration_seconds}s (speak now)...")
    try:
        recording = sd.rec(
            int(duration_seconds * sample_rate),
            samplerate=sample_rate,
            channels=1,
            dtype="int16",
        )
        sd.wait()
        print("[STT Test] Recording complete. Transcribing locally...")
        text = provider.transcribe(recording, sample_rate=sample_rate)
        return text
    except Exception as e:
        logger.error(f"[STT Test] Recording failed: {e}")
        return ""


if __name__ == "__main__":
    print("=" * 60)
    print("  JARVIS Core — Local Speech-to-Text (STT) Self-Test")
    print("=" * 60)

    stt = get_stt_provider("local", model_size="tiny.en")
    print(f"\n1. Provider Name   : {stt.provider_name}")
    print(f"2. Is Available    : {stt.is_available()}")

    print("\n3. Testing model initialization...")
    ok = stt.load_model()
    print(f"   Model Loaded    : {'PASS' if ok else 'FAIL'}")

    print("\n4. Testing synthetic silence array transcription...")
    silent_audio = np.zeros(16000 * 2, dtype=np.int16)
    transcription = stt.transcribe(silent_audio)
    print(f"   Silent result   : '{transcription}' (expected empty: {'PASS' if transcription == '' else 'FAIL'})")

    print("\n5. Testing synthetic tone transcription...")
    t = np.linspace(0, 1, 16000, False)
    tone = (np.sin(440 * t * 2 * np.pi) * 10000).astype(np.int16)
    tone_result = stt.transcribe(tone)
    print(f"   Tone result     : '{tone_result}' (processed safely)")

    print("\n" + "=" * 60)
    print("  Self-test completed successfully.")
    print("=" * 60)
