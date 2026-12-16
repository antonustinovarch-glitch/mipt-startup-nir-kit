import json
import os
import unittest
import urllib.parse
from unittest import mock

import helpers  # noqa: F401  (путь к пакету)

from nirkit import llm

MSGS = [{"role": "system", "content": "s"}, {"role": "user", "content": "u"}]


class FakeResp:
    def __init__(self, payload):
        self.payload = payload

    def read(self):
        return json.dumps(self.payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def answer(text="<think>черновик</think>Ответ"):
    return FakeResp({"choices": [{"message": {"content": text}}]})


class LlmTest(unittest.TestCase):
    def setUp(self):
        llm._giga_token.update(value=None, until=0)
        self.calls = []

    def _urlopen(self, responses):
        it = iter(responses)

        def fake(req, context=None, timeout=None):
            self.calls.append(req)
            return next(it)
        return mock.patch("nirkit.llm.urllib.request.urlopen", side_effect=fake)

    def test_yandex(self):
        env = {"YANDEX_API_KEY": "AQVN-fake", "YANDEX_FOLDER_ID": "b1gfolder"}
        with mock.patch.dict(os.environ, env, clear=True), self._urlopen([answer()]):
            out = llm.chat(MSGS, provider="yandex")
        self.assertEqual(out, "Ответ")
        req = self.calls[0]
        self.assertEqual(req.full_url, "https://ai.api.cloud.yandex.net/v1/chat/completions")
        self.assertEqual(req.get_header("Authorization"), "Api-Key AQVN-fake")
        self.assertEqual(req.get_header("Openai-project"), "b1gfolder")
        body = json.loads(req.data)
        self.assertEqual(body["model"], "gpt://b1gfolder/aliceai-llm-flash")
        self.assertEqual(body["messages"], MSGS)

    def test_yandex_full_model_uri_kept(self):
        env = {"YANDEX_API_KEY": "k", "YANDEX_FOLDER_ID": "f"}
        with mock.patch.dict(os.environ, env, clear=True), self._urlopen([answer("ok")]):
            llm.chat(MSGS, provider="yandex", model="gpt://f/yandexgpt/latest")
        self.assertEqual(json.loads(self.calls[0].data)["model"], "gpt://f/yandexgpt/latest")

    def test_cloudru(self):
        with mock.patch.dict(os.environ, {"CLOUDRU_API_KEY": "ck"}, clear=True), self._urlopen([answer("ok")]):
            llm.chat(MSGS, provider="cloudru")
        req = self.calls[0]
        self.assertTrue(req.full_url.startswith("https://foundation-models.api.cloud.ru/v1/"))
        self.assertEqual(req.get_header("Authorization"), "Bearer ck")
        self.assertEqual(json.loads(req.data)["model"], llm.PROVIDERS["cloudru"]["model"])

    def test_gigachat_oauth_then_bearer(self):
        env = {"GIGACHAT_AUTH_KEY": "basic64"}
        with mock.patch.dict(os.environ, env, clear=True), \
                self._urlopen([FakeResp({"access_token": "tok1"}), answer("ok"), answer("ok2")]):
            self.assertEqual(llm.chat(MSGS, provider="gigachat"), "ok")
            self.assertEqual(llm.chat(MSGS, provider="gigachat"), "ok2")  # токен из кэша
        self.assertEqual(len(self.calls), 3)
        oauth, chat, chat2 = self.calls
        self.assertEqual(oauth.full_url, llm.PROVIDERS["gigachat"]["oauth"])
        self.assertEqual(oauth.get_method(), "POST")
        self.assertEqual(oauth.get_header("Authorization"), "Basic basic64")
        self.assertTrue(oauth.get_header("Rquid"))
        self.assertEqual(urllib.parse.parse_qs(oauth.data.decode()), {"scope": ["GIGACHAT_API_PERS"]})
        self.assertEqual(chat.get_header("Authorization"), "Bearer tok1")
        self.assertEqual(chat2.get_header("Authorization"), "Bearer tok1")
        self.assertTrue(chat.full_url.endswith("/chat/completions"))

    def test_openai_compatible_respects_model_arg(self):
        env = {"NIRKIT_BASE_URL": "http://localhost:11434/v1/", "NIRKIT_MODEL": "qwen3"}
        with mock.patch.dict(os.environ, env, clear=True), self._urlopen([answer("ok"), answer("ok")]):
            llm.chat(MSGS, provider="openai")
            llm.chat(MSGS, provider="openai", model="other")
        self.assertEqual(self.calls[0].full_url, "http://localhost:11434/v1/chat/completions")
        self.assertIsNone(self.calls[0].get_header("Authorization"))
        self.assertEqual(json.loads(self.calls[0].data)["model"], "qwen3")
        self.assertEqual(json.loads(self.calls[1].data)["model"], "other")

    def test_not_configured_and_unknown(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(llm.LLMError):
                llm.chat(MSGS, provider="yandex")
            with self.assertRaises(llm.LLMError):
                llm.chat(MSGS, provider="nope")

    def test_bad_response(self):
        with mock.patch.dict(os.environ, {"CLOUDRU_API_KEY": "ck"}, clear=True), \
                self._urlopen([FakeResp({"error": "x"})]):
            with self.assertRaises(llm.LLMError):
                llm.chat(MSGS, provider="cloudru")


if __name__ == "__main__":
    unittest.main()


class KeychainTest(unittest.TestCase):
    def test_keychain_fills_only_missing(self):
        from unittest import mock
        from nirkit import llm
        fake = mock.Mock(returncode=0, stdout="secret-x\n")
        with mock.patch.dict(os.environ, {"YANDEX_FOLDER_ID": "keep"}, clear=False), \
             mock.patch.object(llm.sys, "platform", "darwin"), \
             mock.patch.object(llm.subprocess, "run", return_value=fake) as run:
            os.environ.pop("YANDEX_API_KEY", None)
            llm.load_keychain(["YANDEX_API_KEY", "YANDEX_FOLDER_ID"])
            self.assertEqual(os.environ["YANDEX_API_KEY"], "secret-x")
            self.assertEqual(os.environ["YANDEX_FOLDER_ID"], "keep")
            self.assertEqual(run.call_count, 1)
