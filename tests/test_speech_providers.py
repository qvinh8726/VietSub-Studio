"""Provider registry and the official TTS providers (ElevenLabs, Azure AI Speech), with no network.

HTTP goes through a recorded fake transport. The end-to-end cases use real FFmpeg, like
the other TTS tests, and are skipped without it.
"""
import json
import shutil
import ssl
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

from vietsub.core.providers import (
    Factory,
    ProviderFactory,
    ProviderRegistry,
    ProviderSpec,
    UnknownProvider,
)
from vietsub.editor import capcut_tts, providers, tts
from vietsub.editor import options as editor_options
from vietsub.services.tts import azure_speech, elevenlabs, http
from vietsub.services.tts import settings as tts_settings

try:
    from .test_editor_tts import wav_bytes
except ImportError:
    from test_editor_tts import wav_bytes

FFMPEG, FFPROBE = shutil.which("ffmpeg"), shutil.which("ffprobe")
KEY = "sk_test_0123456789abcdef0123456789abcdef"
VOICE_ID = "JBFqnCBsd6RMkjVDRZzb"


class FakeTransport:
    """Answers requests from a queue of responses (or exceptions) and records what was sent."""

    def __init__(self, *answers):
        self.answers, self.requests = list(answers), []

    def __call__(self, request, timeout, max_bytes):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


def reply(status=200, body=b"", headers=None):
    return http.Response(status, headers or {}, body)


class RegistryTests(unittest.TestCase):
    def test_factories_build_lazily_and_check_the_protocol(self):
        registry = ProviderRegistry()
        built = []
        spec = ProviderSpec(kind="tts", id="first_one", label="First", capabilities=frozenset({"official"}))
        registry.register(Factory(spec, lambda **options: built.append(options) or "adapter"))
        self.assertEqual(built, [], "nothing is built at registration")
        self.assertEqual(registry.ids("tts"), ("first_one",))
        self.assertEqual(registry.get("tts", "first_one", ProviderFactory).create(key="value"), "adapter")
        self.assertEqual(built, [{"key": "value"}])
        with self.assertRaises(ValueError):
            registry.register(Factory(spec, dict))
        with self.assertRaises(UnknownProvider):
            registry.get("tts", "missing", ProviderFactory)

    def test_tts_registry_is_the_one_list_of_providers(self):
        self.assertEqual(providers.tts_names(), ("capcut_internal", "edge_tts", "elevenlabs", "azure_speech"))
        official = [spec.id for spec in providers.TTS_PROVIDERS.specs("tts") if "official" in spec.capabilities]
        self.assertEqual(official, ["elevenlabs", "azure_speech"])
        for name in providers.tts_names():
            self.assertEqual(editor_options.normalize({"tts_provider": name})["tts_provider"], name)
        with self.assertRaises(ValueError):
            editor_options.normalize({"tts_provider": "openai"})
        eleven = providers.tts_spec("elevenlabs")
        self.assertEqual(providers.describe(eleven), {"name": "elevenlabs", "label": "ElevenLabs", "official": True,
                                                      "local": False, "requires_key": True, "max_workers": 10})
        self.assertEqual(providers.configured_workers(eleven, {}), 2)
        self.assertEqual(providers.configured_workers(eleven, {"editor_tts_elevenlabs_workers": 10}), 10)
        for bad in (0, 11, True, "3"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                providers.configured_workers(eleven, {"editor_tts_elevenlabs_workers": bad})


class HttpTests(unittest.TestCase):
    def test_retry_after_accepts_seconds_and_dates_and_is_bounded(self):
        self.assertEqual(http.retry_after({"retry-after": "2"}), 2.0)
        self.assertEqual(http.retry_after({"retry-after": "120"}), http.MAX_RETRY_AFTER)
        self.assertEqual(http.retry_after({"retry-after": "Wed, 21 Oct 2015 07:28:05 GMT"}, now=1445412480.0), 5.0)
        # Naive HTTP dates (e.g. -0000 or asctime format) must be interpreted as UTC, never local time.
        self.assertEqual(http.retry_after({"retry-after": "Wed, 21 Oct 2015 07:28:05 -0000"}, now=1445412480.0), 5.0)
        self.assertEqual(http.retry_after({"retry-after": "Wed Oct 21 07:28:05 2015"}, now=1445412480.0), 5.0)
        self.assertIsNone(http.retry_after({}))
        self.assertIsNone(http.retry_after({"retry-after": "soon"}))

    def test_rate_limit_is_reported_then_retried_within_the_budget(self):
        events = []
        transport = FakeTransport(reply(429, headers={"retry-after": "0"}), reply(503), reply(200, b"ok"))
        response = http.send(http.Request("GET", "https://example.invalid/"), label="Demo", provider="demo",
                             progress=events.append, transport=transport)
        self.assertEqual(response.body, b"ok")
        self.assertEqual(len(transport.requests), 3)
        self.assertEqual([event["http_status"] for event in events], [429])

    def test_network_failures_end_as_provider_unavailable_and_cancel_stops_waiting(self):
        transport = FakeTransport(OSError("reset"), urllib.error.URLError("down"), OSError("eof"))
        with patch.object(http, "pause"), self.assertRaises(capcut_tts.ProviderUnavailable):
            http.send(http.Request("GET", "https://example.invalid/"), label="Demo", provider="demo", transport=transport)
        self.assertEqual(len(transport.requests), 3)
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(capcut_tts.TTSCancelled):
            http.send(http.Request("GET", "https://example.invalid/"), label="Demo", provider="demo", cancel=cancel,
                      transport=FakeTransport())
        with self.assertRaises(capcut_tts.TTSCancelled):
            http.check_cancel(lambda: True)
        with self.assertRaises(capcut_tts.TTSTimeout):
            http.send(http.Request("GET", "https://example.invalid/"), label="Demo", provider="demo", timeout=0,
                      transport=FakeTransport())

    def test_timeouts_raise_tts_timeout_and_ssl_cert_errors_are_not_retried(self):
        for exc in (TimeoutError("read timed out"), urllib.error.URLError(TimeoutError("connect timed out"))):
            with self.subTest(exc=type(exc).__name__):
                transport = FakeTransport(exc, exc)
                with patch.object(http, "pause"), self.assertRaises(capcut_tts.TTSTimeout):
                    http.send(http.Request("GET", "https://example.invalid/"), label="Demo", provider="demo",
                              attempts=2, transport=transport)
                self.assertEqual(len(transport.requests), 2)

        cert_err = ssl.SSLCertVerificationError(1, "certificate verify failed")
        for exc in (cert_err, urllib.error.URLError(cert_err)):
            with self.subTest(ssl_exc=type(exc).__name__):
                transport = FakeTransport(exc, reply(200, b"unreachable"))
                with patch.object(http, "pause") as pause_mock, self.assertRaises(capcut_tts.ProviderUnavailable):
                    http.send(http.Request("GET", "https://example.invalid/"), label="Demo", provider="demo",
                              attempts=3, transport=transport)
                self.assertEqual(len(transport.requests), 1)
                pause_mock.assert_not_called()

    def test_statuses_become_safe_messages(self):
        cases = ((401, capcut_tts.ProviderUnavailable), (402, capcut_tts.ProviderUnavailable), (404, capcut_tts.TTSError),
                 (429, capcut_tts.ProviderUnavailable), (500, capcut_tts.ProviderUnavailable), (422, capcut_tts.TTSError))
        for status, kind in cases:
            with self.subTest(status=status), self.assertRaises(kind) as caught:
                http.raise_for_status(reply(status), label="Demo", code="bad_thing")
            self.assertIn(f"HTTP {status}, bad_thing", str(caught.exception))
        http.raise_for_status(reply(204), label="Demo")
        self.assertEqual(http.safe_code("quota_exceeded"), "quota_exceeded")
        self.assertEqual(http.safe_code("free text with spaces"), "")

    def test_default_transport_is_https_only_and_never_follows_redirects(self):
        with self.assertRaises(ValueError):
            http.urllib_transport(http.Request("GET", "http://example.invalid/"), 1, 10)
        error = urllib.error.HTTPError("https://example.invalid/", 302, "Found", {"Location": "https://elsewhere/"}, None)
        with patch.object(http._OPENER, "open", side_effect=error):
            response = http.urllib_transport(http.Request("GET", "https://example.invalid/"), 1, 10)
        self.assertEqual(response.status, 302)
        self.assertEqual(response.headers["location"], "https://elsewhere/")
        self.assertIsNone(http._NoRedirect().redirect_request(None, None, 302, "Found", None, "https://elsewhere/"))


class ElevenLabsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="elevenlabs-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def provider(self, *answers, **kwargs):
        transport = FakeTransport(*answers)
        return elevenlabs.ElevenLabsProvider(api_key=KEY, transport=transport, **kwargs), transport

    def test_synthesis_sends_model_language_and_key_and_writes_the_wav(self):
        audio = wav_bytes()
        provider, transport = self.provider(reply(200, audio), language="vi")
        output = self.root / "cue.audio"
        result = provider.synthesize(" Xin chào ", VOICE_ID, output)
        self.assertEqual(result, {"path": str(output), "provider": "elevenlabs", "voice": VOICE_ID, "warnings": []})
        self.assertEqual(output.read_bytes(), audio)
        request = transport.requests[0]
        self.assertEqual(request.url, f"https://api.elevenlabs.io/v1/text-to-speech/{VOICE_ID}?output_format=wav_24000")
        self.assertEqual(request.headers["xi-api-key"], KEY)
        self.assertEqual(json.loads(request.body), {"text": "Xin chào", "model_id": "eleven_flash_v2_5", "language_code": "vi"})

    def test_multilingual_v2_is_not_sent_a_language_code(self):
        provider, transport = self.provider(reply(200, wav_bytes()), model="eleven_multilingual_v2", language="vi")
        provider.synthesize("Xin chào", VOICE_ID, self.root / "cue.audio")
        self.assertEqual(json.loads(transport.requests[0].body), {"text": "Xin chào", "model_id": "eleven_multilingual_v2"})

    def test_errors_name_the_code_but_never_the_key_or_text(self):
        body = json.dumps({"detail": {"status": "quota_exceeded", "message": f"key {KEY} has no quota"}}).encode()
        provider, _ = self.provider(reply(401, body))
        with self.assertRaises(capcut_tts.ProviderUnavailable) as caught:
            provider.synthesize("Một câu bí mật", VOICE_ID, self.root / "cue.audio")
        message = str(caught.exception)
        self.assertIn("quota_exceeded", message)
        self.assertNotIn(KEY, message)
        self.assertNotIn("bí mật", message)
        provider, _ = self.provider(reply(200, b"ID3 not a wav"))
        with self.assertRaises(capcut_tts.TTSError):
            provider.synthesize("Xin chào", VOICE_ID, self.root / "cue.audio")

    def test_bad_voice_model_and_language_are_refused_before_any_request(self):
        provider, transport = self.provider()
        for voice in ("../../v1/user", "", "short", "a" * 65):
            with self.subTest(voice=voice), self.assertRaises(ValueError):
                provider.synthesize("Xin chào", voice, self.root / "cue.audio")
        self.assertEqual(transport.requests, [])
        for model in ("Eleven", "eleven flash", "x" * 70):
            with self.subTest(model=model), self.assertRaises(ValueError):
                elevenlabs.validate_model(model)
        with self.assertRaises(ValueError):
            elevenlabs.validate_language("vie")
        self.assertEqual(elevenlabs.validate_model(""), elevenlabs.DEFAULT_MODEL)

    def test_voices_follow_pages_and_put_verified_languages_first(self):
        first = {"voices": [{"voice_id": "AAAAAAAAAAAAAAAAAAAA", "name": "Adam", "labels": {"gender": "male"},
                             "verified_languages": [{"language": "en"}]},
                            {"voice_id": "bad id"}],
                 "has_more": True, "next_page_token": "page-2"}
        second = {"voices": [{"voice_id": "BBBBBBBBBBBBBBBBBBBB", "name": "Linh", "category": "professional",
                              "verified_languages": [{"language": "vi"}, {"language": "en"}]}], "has_more": False}
        provider, transport = self.provider(reply(200, json.dumps(first).encode()), reply(200, json.dumps(second).encode()))
        voices = provider.voices("vi-VN")
        self.assertEqual([voice["id"] for voice in voices], ["BBBBBBBBBBBBBBBBBBBB", "AAAAAAAAAAAAAAAAAAAA"])
        self.assertEqual(voices[1]["name"], "Adam · male")
        self.assertEqual(voices[0]["languages"], ["en", "vi"])
        self.assertIn("next_page_token=page-2", transport.requests[1].url)
        provider, _ = self.provider(reply(200, b'{"voices": "nope"}'))
        with self.assertRaises(capcut_tts.TTSError):
            provider.voices()

    def test_no_key_is_unavailable_and_model_changes_the_cache_identity(self):
        provider = elevenlabs.ElevenLabsProvider(api_key="")
        self.assertFalse(provider.availability()["available"])
        with self.assertRaises(capcut_tts.ProviderUnavailable):
            provider.synthesize("Xin chào", VOICE_ID, self.root / "cue.audio")
        flash = elevenlabs.ElevenLabsProvider(api_key=KEY)
        multilingual = elevenlabs.ElevenLabsProvider(api_key=KEY, model="eleven_multilingual_v2")
        self.assertNotEqual(flash.cache_identity(VOICE_ID), multilingual.cache_identity(VOICE_ID))
        fork = flash.fork(cancel=threading.Event())
        self.assertEqual((fork.api_key, fork.model), (KEY, "eleven_flash_v2_5"))
        self.assertTrue(flash.availability()["available"])


class AzureSpeechTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="azure-speech-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_ssml_is_escaped_and_the_region_endpoint_and_output_format_are_used(self):
        transport = FakeTransport(reply(200, wav_bytes()))
        provider = azure_speech.AzureSpeechProvider(api_key=KEY, region="southeastasia", transport=transport)
        provider.synthesize('Giá <b> & "rẻ"', "vi-VN-HoaiMyNeural", self.root / "cue.audio")
        request = transport.requests[0]
        self.assertEqual(request.url, "https://southeastasia.tts.speech.microsoft.com/cognitiveservices/v1")
        self.assertEqual(request.headers["X-Microsoft-OutputFormat"], "riff-24khz-16bit-mono-pcm")
        self.assertEqual(request.headers["Ocp-Apim-Subscription-Key"], KEY)
        ssml = request.body.decode("utf-8")
        self.assertIn('xml:lang="vi-VN"', ssml)
        self.assertIn('<voice name="vi-VN-HoaiMyNeural">Giá &lt;b&gt; &amp; "rẻ"</voice>', ssml)

    def test_voice_list_is_filtered_by_language(self):
        voices = [{"ShortName": "vi-VN-HoaiMyNeural", "Locale": "vi-VN", "LocalName": "Hoài My", "Gender": "Female"},
                  {"ShortName": "en-US-AvaNeural", "Locale": "en-US", "DisplayName": "Ava"},
                  {"ShortName": "not a voice", "Locale": "vi-VN"}]
        transport = FakeTransport(reply(200, json.dumps(voices).encode()))
        provider = azure_speech.AzureSpeechProvider(api_key=KEY, region="eastus", transport=transport)
        self.assertEqual(provider.voices("vi"), [{"id": "vi-VN-HoaiMyNeural", "name": "Hoài My · Female",
                                                  "language": "vi-VN", "provider": "azure_speech"}])
        self.assertTrue(transport.requests[0].url.endswith("/cognitiveservices/voices/list"))

    def test_missing_key_or_region_and_bad_names_fail_clearly(self):
        self.assertIn("region", azure_speech.AzureSpeechProvider(api_key=KEY, region="").availability()["reason"])
        with self.assertRaises(capcut_tts.ProviderUnavailable):
            azure_speech.AzureSpeechProvider(api_key="", region="eastus").synthesize("Xin chào", "vi-VN-HoaiMyNeural",
                                                                                     self.root / "cue.audio")
        for voice in ("vi-VN-Hoai My", '"><x', "HoaiMy"):
            with self.subTest(voice=voice), self.assertRaises(ValueError):
                azure_speech.voice_locale(voice)
        self.assertEqual(azure_speech.voice_locale("en-US-Ava:DragonHDLatestNeural"), "en-US")
        self.assertEqual(azure_speech.voice_locale("zh-CN-shaanxi-XiaoniNeural"), "zh-CN")
        with self.assertRaises(ValueError):
            azure_speech.validate_region("south east")
        body = json.dumps({"error": {"code": "401", "message": "Access denied"}}).encode()
        provider = azure_speech.AzureSpeechProvider(api_key=KEY, region="eastus", transport=FakeTransport(reply(401, body)))
        with self.assertRaises(capcut_tts.ProviderUnavailable) as caught:
            provider.voices()
        self.assertIn("HTTP 401, 401", str(caught.exception))


class SettingsTests(unittest.TestCase):
    def test_keys_are_protected_and_only_their_presence_is_shown(self):
        config = {}
        tts_settings.apply_update(config, {"elevenlabs_api_key": f" {KEY} ", "elevenlabs_model": "eleven_v3",
                                           "elevenlabs_language": "", "elevenlabs_voice_id": f" {VOICE_ID} ",
                                           "azure_speech_region": "EastUS", "azure_speech_voice": " vi-VN-NamMinhNeural ",
                                           "azure_speech_workers": 6}, protect=lambda secret: "enc:" + secret)
        self.assertEqual(config["tts_api_keys_protected"], {"elevenlabs": "enc:" + KEY})
        view = tts_settings.view(config)
        self.assertEqual(view["elevenlabs"]["api_key_set"], True)
        self.assertEqual((view["elevenlabs"]["model"], view["elevenlabs"]["language"], view["elevenlabs"]["voice_id"]),
                         ("eleven_v3", "", VOICE_ID))
        self.assertEqual((view["azure_speech"]["region"], view["azure_speech"]["voice"], view["azure_speech"]["workers"]),
                         ("eastus", "vi-VN-NamMinhNeural", 6))
        self.assertEqual(tts_settings.default_voice(config, "elevenlabs"), VOICE_ID)
        self.assertEqual(tts_settings.default_voice(config, "azure_speech"), "vi-VN-NamMinhNeural")
        self.assertEqual(tts_settings.default_voice(config, "edge_tts"), "")
        self.assertNotIn(KEY, json.dumps(view))
        self.assertEqual(tts_settings.credential(config, "elevenlabs", lambda value: value[4:]), KEY)
        self.assertEqual(tts_settings.credential(config, "azure_speech", lambda value: value), "")
        tts_settings.apply_update(config, {"elevenlabs_api_key": None, "elevenlabs_voice_id": "", "azure_speech_voice": ""},
                                  protect=str)
        self.assertEqual(config["tts_api_keys_protected"], {})
        self.assertEqual((tts_settings.elevenlabs_voice_id(config), tts_settings.azure_voice(config)), ("", ""))

    def test_one_bad_field_saves_nothing_and_defaults_survive_bad_saved_values(self):
        config = {"editor_tts_elevenlabs_model": "eleven_flash_v2_5"}
        for data in ({"elevenlabs_api_key": "short"}, {"elevenlabs_api_key": KEY, "elevenlabs_workers": 11},
                     {"elevenlabs_voice_id": "bad!"}, {"azure_speech_voice": "invalid"},
                     {"azure_speech_region": "bad region"}, {"elevenlabs_model": "BAD"}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                tts_settings.apply_update(config, data, protect=lambda secret: "enc:" + secret)
            self.assertEqual(config, {"editor_tts_elevenlabs_model": "eleven_flash_v2_5"})
        broken = {"editor_tts_elevenlabs_model": "BAD", "editor_tts_elevenlabs_voice_id": "!",
                  "editor_tts_azure_voice": "bad voice", "editor_tts_azure_workers": 99, "tts_api_keys_protected": "x"}
        view = tts_settings.view(broken)
        self.assertEqual((view["elevenlabs"]["model"], view["elevenlabs"]["language"], view["elevenlabs"]["voice_id"]),
                         ("eleven_flash_v2_5", "vi", ""))
        self.assertEqual((view["azure_speech"]["voice"], view["azure_speech"]["workers"]), ("", azure_speech.DEFAULT_WORKERS))
        self.assertFalse(view["elevenlabs"]["api_key_set"])


class WiringTests(unittest.TestCase):
    def test_service_builds_official_providers_with_the_task_credential_only(self):
        config = {providers.CREDENTIALS: {"elevenlabs": KEY}, "editor_tts_elevenlabs_model": "eleven_turbo_v2_5",
                  "editor_tts_azure_region": "eastus"}
        service = providers.service("ffmpeg", "ffprobe", tempfile.gettempdir(), config=config)
        eleven, azure = service.providers["elevenlabs"], service.providers["azure_speech"]
        self.assertEqual((eleven.api_key, eleven.model, eleven.language), (KEY, "eleven_turbo_v2_5", "vi"))
        self.assertEqual((azure.api_key, azure.region), ("", "eastus"))
        self.assertFalse(service.availability("azure_speech")["available"])
        self.assertTrue(service.availability("elevenlabs")["available"])

    def test_adapter_synthesize_clamps_timeout_to_deadline_for_official_and_custom_adapters(self):
        with tempfile.TemporaryDirectory(prefix="tts-deadline-") as tmp:
            root = Path(tmp)
            service = tts.TTSService("ffmpeg", "ffprobe", root / "cache")
            observed = []

            def make_transport(provider_name):
                def _transport(request, timeout, max_bytes):
                    observed.append((provider_name, timeout))
                    return reply(200, wav_bytes(duration=.1))
                return _transport

            eleven = elevenlabs.ElevenLabsProvider(api_key=KEY, timeout=60.0, transport=make_transport("elevenlabs"))
            azure = azure_speech.AzureSpeechProvider(api_key=KEY, region="eastus", timeout=60.0,
                                                     transport=make_transport("azure_speech"))

            class CustomAdapter:
                timeout = 60.0

                def voices(self, language="vi"):
                    return []

                def synthesize(self, text, voice, output):
                    observed.append(("custom", self.timeout))
                    Path(output).write_bytes(wav_bytes(duration=.1))
                    return {"path": str(output), "provider": "custom", "voice": voice, "warnings": []}

            custom = CustomAdapter()
            service._deadline = time.monotonic() + 2.5
            service._adapter_synthesize(eleven, "Xin chào", VOICE_ID, root / "e.wav")
            service._adapter_synthesize(azure, "Xin chào", "vi-VN-HoaiMyNeural", root / "a.wav")
            service._adapter_synthesize(custom, "Xin chào", "v1", root / "c.wav")

            self.assertEqual([name for name, _ in observed], ["elevenlabs", "azure_speech", "custom"])
            for name, seen_timeout in observed:
                self.assertGreater(seen_timeout, 0.0, name)
                self.assertLessEqual(seen_timeout, 2.6, name)
            self.assertEqual((eleven.timeout, azure.timeout, custom.timeout), (60.0, 60.0, 60.0))


@unittest.skipUnless(FFMPEG and FFPROBE, "FFmpeg/ffprobe required")
class OfficialSynthesisTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="official-tts-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_cache_is_reused_per_model_and_a_new_model_synthesizes_again(self):
        transport = FakeTransport(*(reply(200, wav_bytes(duration=.3)) for _ in range(2)))
        service = tts.TTSService(FFMPEG, FFPROBE, self.root / "cache")
        for model in ("eleven_flash_v2_5", "eleven_flash_v2_5", "eleven_multilingual_v2"):
            service.register("elevenlabs", elevenlabs.ElevenLabsProvider(api_key=KEY, model=model, transport=transport))
            result = service.synthesize("Xin chào các bạn", VOICE_ID, self.root / f"{model}.wav", provider="elevenlabs")
            self.assertEqual(result["provider"], "elevenlabs")
            self.assertAlmostEqual(tts._wav_info(result["path"])["duration_ms"], 300, delta=5)
        self.assertEqual([json.loads(request.body)["model_id"] for request in transport.requests],
                         ["eleven_flash_v2_5", "eleven_multilingual_v2"])

    def test_srt_track_runs_in_parallel_through_the_pipeline(self):
        source = self.root / "input.srt"
        source.write_text("".join(f"{i + 1}\n00:00:0{i},000 --> 00:00:0{i},800\nCâu số {i}\n\n" for i in range(4)),
                          encoding="utf-8")
        answers = [reply(200, wav_bytes(duration=.2, frequency=300 + 100 * i)) for i in range(4)]
        lock = threading.Lock()
        pending = list(answers)

        def transport(request, timeout, max_bytes):
            with lock:
                return pending.pop(0)
        service = providers.service(FFMPEG, FFPROBE, self.root / "cache",
                                    config={providers.CREDENTIALS: {"azure_speech": KEY}, "editor_tts_azure_region": "eastus"})
        service.providers["azure_speech"].transport = transport
        result = service.synthesize_srt(source, self.root / "track.wav", voice="vi-VN-HoaiMyNeural", provider="azure_speech")
        self.assertEqual(result["provider"], "azure_speech")
        self.assertEqual([cue["skipped"] for cue in result["cues"]], [False] * 4)
        self.assertEqual(pending, [])
        self.assertAlmostEqual(tts._wav_info(result["path"], max_seconds=None)["duration_ms"], 3800, delta=5)


if __name__ == "__main__":
    unittest.main()
