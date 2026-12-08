"""Language services (Agent 2 steps 1-2 and the spoken reply) with fake clients: no network.

voice_store   an upload is read back from its signed audio_url; replies stored and expired
asr           listen(): transcript, language, confidence threshold, every failure -> NotHeard
translate     Devanagari -> English for the parser, failures keep the original text
tts           speak(): stored MP3, signed URL, failures -> tts_failed
clients       the ASR_URL / TRANSLATE_URL / TTS_URL contracts, Gemini ASR, gTTS
examples      a Marathi and a Hindi request through translate -> parse
"""

from __future__ import annotations

import asyncio
import io
import json
import time
import wave
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.agents.conversation import asr, run, translate, tts
from app.clients.asr_client import GeminiASR, HttpASR, Transcript
from app.clients.llm_client import GeminiClient
from app.clients.service_errors import ServiceError
from app.clients.translate_client import HttpTranslator
from app.clients.tts_client import GTTSClient, HttpTTS, Speech, speech_format
from app.core.config import Settings
from app.data import voice_store
from app.data.gazetteer import GazetteerHit
from app.schemas.common import City
from tests.unit.test_conversation import FakeLLM, said, text_request

MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x00" * 50


def wav_bytes(seconds: float = 0.5) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b"\x00\x00" * int(16000 * seconds))
    return buffer.getvalue()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(_env_file=None, voice_enabled=True, voice_dir=str(tmp_path))


def uploaded(settings: Settings, host: str = "http://api.test") -> str:
    """A WAV stored like POST /v1/voice/upload does, and its audio_url."""
    stored = voice_store.store(wav_bytes(), settings)
    return host + voice_store.signed_path(stored, settings)


# --------------------------------------------------------------------------- fakes


class FakeASR:
    model_version = "fake:asr"

    def __init__(self, answer: Transcript | BaseException, delay_s: float = 0.0) -> None:
        self.answer = answer
        self.delay_s = delay_s
        self.calls: list[dict[str, Any]] = []

    async def transcribe(
        self, audio: bytes, *, mime_type: str, language_hint: str | None, timeout_s: float
    ) -> Transcript:
        self.calls.append({"audio": audio, "mime_type": mime_type, "hint": language_hint,
                           "timeout_s": timeout_s})  # fmt: skip
        if self.delay_s:
            await asyncio.sleep(self.delay_s)
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


class FakeTranslator:
    model_version = "fake:translate"

    def __init__(self, answer: str | BaseException) -> None:
        self.answer = answer
        self.calls: list[dict[str, Any]] = []

    async def translate(
        self, text: str, *, source_lang: str, target_lang: str, timeout_s: float
    ) -> str:
        self.calls.append({"text": text, "source": source_lang, "target": target_lang})
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


class FakeTTS:
    model_version = "fake:tts"

    def __init__(self, answer: Speech | BaseException) -> None:
        self.answer = answer
        self.calls: list[dict[str, Any]] = []

    async def synthesize(self, text: str, *, language: str, timeout_s: float) -> Speech:
        self.calls.append({"text": text, "language": language, "timeout_s": timeout_s})
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


def transcript(text: str, language: str = "mr", confidence: float = 0.92,
               english: str | None = None) -> Transcript:  # fmt: skip
    return Transcript(text, language, confidence, "fake:asr", english)


# --------------------------------------------------------------------------- voice store


def test_an_upload_is_read_back_from_its_signed_url(settings: Settings) -> None:
    url = uploaded(settings, host="http://10.0.2.2:8000")  # the app may use another host name
    data, fmt = voice_store.read_signed(url, settings)
    assert fmt == "wav" and data == wav_bytes()


@pytest.mark.parametrize(
    "mangle",
    [
        lambda u: u.replace("sig=", "sig=0"),  # forged signature
        lambda u: u.split("?")[0],  # no signature at all
        lambda u: "https://evil.example/a.wav",  # never fetched
        lambda u: u.replace("/v1/voice/files/", "/v1/voice/files/../"),
    ],
)
def test_only_our_own_signed_links_are_read(settings: Settings, mangle: Any) -> None:
    with pytest.raises(voice_store.AudioError):
        voice_store.read_signed(mangle(uploaded(settings)), settings)


def test_an_expired_link_is_refused(settings: Settings) -> None:
    url = uploaded(settings)
    with pytest.raises(voice_store.AudioError, match="expired"):
        voice_store.read_signed(url, settings, now=time.time() + 25 * 3600)


def test_a_reply_is_stored_signed_and_deleted_after_24_h(settings: Settings) -> None:
    stored = voice_store.store_reply(MP3, "mp3", settings)
    assert stored.file_name.startswith("v_r_") and stored.file_name.endswith(".mp3")
    path = voice_store.signed_path(stored, settings)
    name, query = path.removeprefix(voice_store.FILES_PATH).split("?")
    params = dict(p.split("=") for p in query.split("&"))
    assert voice_store.verify(name, int(params["expires"]), params["sig"], settings) == "ok"
    assert voice_store.media_type_of(name) == "audio/mpeg"
    assert voice_store.delete_expired(settings, now=time.time() + 25 * 3600) == 1
    assert voice_store.path_of(name, settings) is None


# --------------------------------------------------------------------------- ASR


async def test_listen_returns_the_transcript(settings: Settings) -> None:
    fake = FakeASR(transcript("मला स्वारगेटला जायचं आहे", english="I want to go to स्वारगेट"))
    heard = await asr.listen(uploaded(settings), "mr", fake, settings, timeout_s=3.0)
    assert heard.text == "मला स्वारगेटला जायचं आहे" and heard.language == "mr"
    assert heard.english == "I want to go to स्वारगेट"
    call = fake.calls[0]
    assert call["mime_type"] == "audio/wav" and call["hint"] == "mr" and call["timeout_s"] == 3.0
    assert call["audio"] == wav_bytes()


async def test_an_unknown_spoken_language_falls_back_to_the_hint(settings: Settings) -> None:
    heard = await asr.listen(uploaded(settings), "hi", FakeASR(transcript("...", "other")),
                             settings, timeout_s=3.0)  # fmt: skip
    assert heard.language == "hi"


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (transcript("मला स्वारगेट", confidence=0.2), "confidence 0.20 < 0.40"),
        (transcript("   "), "empty transcript"),
        (ServiceError("timeout", "ASR: no answer within 3000 ms"), "ASR failed: timeout"),
        (RuntimeError("SDK bug"), "ASR failed: RuntimeError"),
    ],
)
async def test_unusable_audio_is_not_heard(settings: Settings, answer: Any, reason: str) -> None:
    with pytest.raises(asr.NotHeard) as err:
        await asr.listen(uploaded(settings), "mr", FakeASR(answer), settings, timeout_s=3.0)
    assert err.value.reason.startswith(reason.strip())


async def test_no_voice_without_the_switch_an_asr_or_a_readable_file(
    settings: Settings,
) -> None:
    url = uploaded(settings)
    off = settings.model_copy(update={"voice_enabled": False})
    for args in [(url, FakeASR(transcript("x")), off), (url, None, settings),
                 ("https://evil.example/a.wav", FakeASR(transcript("x")), settings)]:  # fmt: skip
        with pytest.raises(asr.NotHeard):
            await asr.listen(args[0], "en", args[1], args[2], timeout_s=3.0)


def test_make_asr_prefers_the_url_then_gemini() -> None:
    gemini = GeminiClient(settings=Settings(_env_file=None, llm_api_key="k"), client=object())
    with_url = Settings(_env_file=None, asr_url="http://asr.test/asr")
    assert isinstance(asr.make_asr(with_url, gemini), HttpASR)
    no_url = Settings(_env_file=None, asr_url="")  # explicit: the environment may set ASR_URL
    assert isinstance(asr.make_asr(no_url, gemini), GeminiASR)
    assert asr.make_asr(no_url, None) is None
    assert "Keep every place name exactly as written" in asr.instructions()  # rules included


# --------------------------------------------------------------------------- translation


def test_only_devanagari_text_is_translated() -> None:
    assert translate.needs_translation("मला स्वारगेटला जायचं आहे")
    assert translate.needs_translation("from हिंजवडी to COEP")
    assert not translate.needs_translation("mujhe Swargate jana hai")
    assert not translate.needs_translation("Hinjewadi to COEP")


async def test_to_english_uses_the_translator() -> None:
    fake = FakeTranslator("I want to go to स्वारगेट")
    result = await translate.to_english("मला स्वारगेटला जायचं आहे", "mr", fake, timeout_s=1.5)
    assert result.text == "I want to go to स्वारगेट" and result.translated
    assert result.warning is None
    assert fake.calls == [{"text": "मला स्वारगेटला जायचं आहे", "source": "mr", "target": "en"}]


async def test_english_text_is_not_sent() -> None:
    fake = FakeTranslator("unused")
    result = await translate.to_english("Hinjewadi to COEP", "en", fake, timeout_s=1.5)
    assert result.text == "Hinjewadi to COEP" and fake.calls == []


@pytest.mark.parametrize(
    "answer",
    [ServiceError("timeout", "no answer"), RuntimeError("bug"), "स्वारगेट"],  # last: no English
)
async def test_a_failed_translation_keeps_the_original_text(answer: Any) -> None:
    text = "मला स्वारगेटला जायचं आहे"
    result = await translate.to_english(text, "mr", FakeTranslator(answer), timeout_s=1.5)
    assert result.text == text and not result.translated
    assert result.warning == translate.TRANSLATE_FAILED


async def test_no_translator_is_not_a_failure() -> None:
    result = await translate.to_english("मला स्वारगेट", "mr", None, timeout_s=1.5)
    assert result.text == "मला स्वारगेट" and result.warning is None


async def test_the_llm_translator_uses_the_translation_prompt() -> None:
    llm = FakeLLM({"text": "I want to go to स्वारगेट"})
    english = await translate.LLMTranslator(llm).translate(
        "मला स्वारगेटला जायचं आहे", source_lang="mr", target_lang="en", timeout_s=1.5
    )
    assert english == "I want to go to स्वारगेट"
    call = llm.calls[0]
    assert call["system"] == translate.translation_rules()
    assert "Source language: Marathi" in call["prompt"] and call["schema"]["required"] == ["text"]


def test_make_translator_prefers_the_url_then_the_llm() -> None:
    url = Settings(_env_file=None, translate_url="http://mt.test/translate")
    assert isinstance(translate.make_translator(url, FakeLLM()), HttpTranslator)
    no_url = Settings(_env_file=None, translate_url="")  # the environment may set TRANSLATE_URL
    assert isinstance(translate.make_translator(no_url, FakeLLM()), translate.LLMTranslator)
    assert translate.make_translator(no_url, None) is None


# --------------------------------------------------------------------------- spoken reply


async def test_speak_stores_the_reply_and_signs_it(settings: Settings) -> None:
    fake = FakeTTS(Speech(MP3, "mp3"))
    reply = await tts.speak("सर्वोत्तम पर्याय: बस 125 + रिक्षा.", "mr", fake, settings,
                            timeout_s=2.5)  # fmt: skip
    assert reply.warning is None and reply.audio_url is not None
    assert reply.audio_url.startswith("/v1/voice/files/v_r_") and ".mp3?expires=" in reply.audio_url
    assert fake.calls[0]["text"] == "सर्वोत्तम पर्याय: बस 125 आणि रिक्षा."  # not "plus"
    name = reply.audio_url.split("/")[-1].split("?")[0]
    path = voice_store.path_of(name, settings)
    assert path is not None and path.read_bytes() == MP3


@pytest.mark.parametrize(
    ("client", "timeout_s", "text"),
    [
        (FakeTTS(ServiceError("timeout", "gTTS: no answer")), 2.5, "Best: Bus 125."),
        (FakeTTS(RuntimeError("disk full")), 2.5, "Best: Bus 125."),
        (None, 2.5, "Best: Bus 125."),
        (FakeTTS(Speech(MP3, "mp3")), 0.1, "Best: Bus 125."),  # no time left
        (FakeTTS(Speech(MP3, "mp3")), 2.5, ""),
    ],
)
async def test_a_failed_reply_is_text_only(
    settings: Settings, client: Any, timeout_s: float, text: str
) -> None:
    reply = await tts.speak(text, "en", client, settings, timeout_s=timeout_s)
    assert reply.audio_url is None and reply.warning == tts.TTS_FAILED


def test_make_tts_prefers_the_url_then_gtts() -> None:
    assert isinstance(tts.make_tts(Settings(_env_file=None, tts_url="http://tts.test")), HttpTTS)
    no_url = Settings(_env_file=None, tts_url="")  # explicit: the environment may set TTS_URL
    assert isinstance(tts.make_tts(no_url), GTTSClient)


# --------------------------------------------------------------------------- HTTP clients


async def test_http_asr_sends_the_audio_and_the_hint() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        answer = {"text": "मला स्वारगेट", "language": "mr", "confidence": 0.8,
                  "model_version": "whisper-v3"}  # fmt: skip
        return httpx.Response(200, json=answer)

    client = HttpASR("http://asr.test/asr", transport=httpx.MockTransport(handler))
    result = await client.transcribe(wav_bytes(), mime_type="audio/wav", language_hint="mr",
                                     timeout_s=1.0)  # fmt: skip
    assert result == Transcript("मला स्वारगेट", "mr", 0.8, "whisper-v3", None)
    body = seen[0].content
    assert seen[0].url == "http://asr.test/asr" and b'name="language_hint"' in body
    assert b"mr" in body and b"RIFF" in body


@pytest.mark.parametrize(
    ("response", "code"),
    [(httpx.Response(500), "unavailable"), (httpx.Response(200, json={"text": 1}), "bad_output"),
     (httpx.Response(200, json=[]), "bad_output")],
)  # fmt: skip
async def test_http_asr_errors_are_service_errors(response: httpx.Response, code: str) -> None:
    client = HttpASR("http://asr.test", transport=httpx.MockTransport(lambda r: response))
    with pytest.raises(ServiceError) as err:
        await client.transcribe(b"x", mime_type="audio/wav", language_hint=None, timeout_s=1.0)
    assert err.value.code == code


async def test_a_slow_service_hits_our_own_time_limit() -> None:
    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200)

    client = HttpTranslator("http://mt.test", transport=httpx.MockTransport(slow))
    started = time.perf_counter()
    with pytest.raises(ServiceError) as err:
        await client.translate("x", source_lang="hi", target_lang="en", timeout_s=0.05)
    assert err.value.code == "timeout" and time.perf_counter() - started < 1


async def test_http_translator_contract() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"translated_text": " I want to go to Swargate "})

    client = HttpTranslator("http://mt.test/translate", transport=httpx.MockTransport(handler))
    english = await client.translate("मला स्वारगेट", source_lang="mr", target_lang="en",
                                     timeout_s=1.0)  # fmt: skip
    assert english == "I want to go to Swargate"
    assert seen == [{"text": "मला स्वारगेट", "source_lang": "mr", "target_lang": "en",
                     "keep_place_names": True}]  # fmt: skip


async def test_http_tts_contract() -> None:
    audio = httpx.MockTransport(lambda r: httpx.Response(200, content=MP3))
    client = HttpTTS("http://tts.test", transport=audio)
    speech = await client.synthesize("Best: Bus 125", language="en", timeout_s=1.0)
    assert speech == Speech(MP3, "mp3")
    html = httpx.MockTransport(lambda r: httpx.Response(200, content=b"<html>"))
    junk = HttpTTS("http://tts.test", transport=html)
    with pytest.raises(ServiceError):
        await junk.synthesize("x", language="en", timeout_s=1.0)


def test_speech_format_from_the_bytes() -> None:
    assert speech_format(wav_bytes()) == "wav"
    assert speech_format(MP3) == "mp3" and speech_format(b"\xff\xf3\x84\x00") == "mp3"
    assert speech_format(b"<html>") is None


async def test_gtts_client_runs_the_library(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str]] = []

    class FakeGTTS:
        def __init__(self, text: str, *, lang: str, timeout: float) -> None:
            calls.append((text, lang))

        def write_to_fp(self, fp: Any) -> None:
            fp.write(MP3)

    import gtts

    monkeypatch.setattr(gtts, "gTTS", FakeGTTS)
    speech = await GTTSClient().synthesize("नमस्कार", language="mr", timeout_s=1.0)
    assert speech == Speech(MP3, "mp3") and calls == [("नमस्कार", "mr")]
    with pytest.raises(ServiceError):
        await GTTSClient().synthesize("x", language="fr", timeout_s=1.0)


async def test_gemini_asr_sends_audio_and_reads_the_transcript() -> None:
    sent: list[Any] = []

    class Models:
        async def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
            sent.append((contents, config))
            answer = {"text": "मला स्वारगेट", "language": "mr", "confidence": 0.9,
                      "english": "to स्वारगेट"}  # fmt: skip
            return type("Response", (), {"text": json.dumps(answer)})()

    sdk = type("Client", (), {"aio": type("Aio", (), {"models": Models()})()})()
    gemini = GeminiClient(settings=Settings(_env_file=None, llm_model="m-1"), client=sdk)
    client = GeminiASR(gemini, instructions=asr.instructions(), schema=asr.schema())
    result = await client.transcribe(wav_bytes(), mime_type="audio/wav", language_hint="mr",
                                     timeout_s=1.0)  # fmt: skip
    assert result == Transcript("मला स्वारगेट", "mr", 0.9, "gemini:m-1:asr", "to स्वारगेट")
    contents, config = sent[0]
    assert contents[0].inline_data.mime_type == "audio/wav"
    assert contents[1] == "Language hint from the app: mr."
    assert config.response_json_schema == asr.schema()


# --------------------------------------------------------------------------- translate -> parse


class DevanagariGazetteer:
    """The real gazetteer matches name_mr / name_hi; these are the seed rows for two places."""

    ROWS = {"हिंजवडी": ("Hinjewadi Phase 1", 18.5913, 73.7389),
            "स्वारगेट": ("Swargate", 18.5018, 73.8636)}  # fmt: skip

    async def __call__(
        self, query: str, city: City | None, lat: float | None, lon: float | None
    ) -> list[GazetteerHit]:
        row = self.ROWS.get(query)
        if row is None:
            return []
        name, la, lo = row
        return [GazetteerHit(1, "pune", name, query, query, "place", la, lo, True, 1.0, None)]


async def translate_then_parse(text: str, lang: str, english: str, parse_answer: Any) -> Any:
    translated = await translate.to_english(text, lang, FakeTranslator(english), timeout_s=1.5)
    llm = FakeLLM(parse_answer)
    result = await run(
        text_request(translated.text, language_hint=lang),
        settings=Settings(_env_file=None),
        llm=llm,
        search=DevanagariGazetteer(),
    )
    return result, llm


@pytest.mark.parametrize(
    ("lang", "text", "english"),
    [
        ("mr", "मला हिंजवडीहून स्वारगेटला नऊ वाजेपर्यंत पोहोचायचं आहे, शंभर रुपयांच्या आत",
         "I want to reach स्वारगेट from हिंजवडी by 9 o'clock, within Rs 100"),
        ("hi", "मुझे हिंजवडी से स्वारगेट नौ बजे तक पहुँचना है, सौ रुपये के अंदर",
         "I need to reach स्वारगेट from हिंजवडी by 9 o'clock, within Rs 100"),
    ],
)  # fmt: skip
async def test_marathi_and_hindi_requests_through_translate_and_parse(
    lang: str, text: str, english: str
) -> None:
    answer = said("हिंजवडी", "स्वारगेट", arrive_by="09:00", max_cost=100)
    result, llm = await translate_then_parse(text, lang, english, answer)

    assert llm.calls[0]["prompt"] == f"User: {english}"  # the parser reads the English
    parsed = result.parsed
    assert not parsed.needs_clarification and parsed.language == lang
    assert parsed.origin is not None and parsed.destination is not None
    assert (parsed.origin.lat, parsed.destination.lat) == (18.5913, 18.5018)  # Devanagari names
    assert parsed.origin.name == "हिंजवडी"  # shown in the user's script
    assert parsed.constraints.max_cost_inr == 100  # "Rs 100" is in the English: kept
    assert parsed.constraints.arrive_by is not None and parsed.constraints.arrive_by.hour == 9


async def test_without_translation_a_budget_in_words_is_dropped() -> None:
    """Why translate: "शंभर रुपये" is not a number the evidence check can read."""
    text = "मला हिंजवडीहून स्वारगेटला जायचं आहे, शंभर रुपयांच्या आत"
    result = await run(
        text_request(text, language_hint="mr"),
        settings=Settings(_env_file=None),
        llm=FakeLLM(said("हिंजवडी", "स्वारगेट", max_cost=100)),
        search=DevanagariGazetteer(),
    )
    assert result.parsed.constraints.max_cost_inr is None
    assert "max_cost_inr" in result.dropped


def test_the_api_puts_its_own_address_on_the_reply_url() -> None:
    from app.api.routes_chat import public_url

    path = "/v1/voice/files/v_r_ab.mp3?expires=1&sig=x"
    assert public_url("http://10.0.2.2:8000/", path) == "http://10.0.2.2:8000" + path
    assert public_url("http://api.test/", None) is None
    assert public_url("http://api.test/", "https://cdn.test/a.mp3") == "https://cdn.test/a.mp3"


async def test_the_api_deletes_old_voice_files_by_itself(settings: Settings) -> None:
    import os

    old = voice_store.store_reply(MP3, "mp3", settings)
    fresh = voice_store.store(wav_bytes(), settings)
    day_ago = time.time() - 25 * 3600
    os.utime(Path(settings.voice_dir) / old.file_name, (day_ago, day_ago))
    task = asyncio.create_task(voice_store.cleanup_forever(settings, every_s=0.01))
    await asyncio.sleep(0.2)
    task.cancel()
    assert voice_store.path_of(old.file_name, settings) is None
    assert voice_store.path_of(fresh.file_name, settings) is not None
