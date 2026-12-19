"""Standalone regression check: python -m unittest tests.test_gpt5_requests."""

import unittest
from unittest.mock import patch

import httpx

from app.services.ai_service import AIService


class TestModelRequestParameters(unittest.IsolatedAsyncioTestCase):
    async def test_text_and_vision_use_model_compatible_parameters(self):
        for model in ("gpt-5.6-luna", "gpt-6-luna", "gpt-4.1-mini"):
            for path in ("text", "vision"):
                with self.subTest(model=model, path=path):
                    service = AIService(
                        endpoints=[
                            {
                                "url": "https://provider.invalid/v1",
                                "text_model": model,
                                "vision_model": model,
                            }
                        ]
                    )
                    response = httpx.Response(
                        200,
                        request=httpx.Request(
                            "POST", "https://provider.invalid/v1/chat/completions"
                        ),
                        json={"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]},
                    )
                    with patch("httpx.AsyncClient.post", return_value=response) as post:
                        if path == "text":
                            self.assertEqual(await service.generate_text("test"), "OK")
                        else:
                            text, error, _ = await service._call_with_fallback(
                                [{"role": "user", "content": "test"}], "test"
                            )
                            self.assertIsNone(error)
                            self.assertEqual(text, "OK")
                    body = post.call_args.kwargs["json"]
                    if model.startswith(("gpt-5", "gpt-6")):
                        self.assertEqual(
                            body.get("max_completion_tokens"), service.settings.ai_max_tokens
                        )
                        self.assertNotIn("max_tokens", body)
                        self.assertNotIn("temperature", body)
                    else:
                        self.assertEqual(body.get("max_tokens"), service.settings.ai_max_tokens)
                        if path == "text":
                            self.assertEqual(body.get("temperature"), 0.4)


if __name__ == "__main__":
    unittest.main()


class TestReasoningModelDetection(unittest.TestCase):
    def test_names(self):
        from app.services.ai_service import uses_reasoning_parameters

        for model in (
            "gpt-5",
            "GPT-5-mini",
            "openai/gpt-5",
            "openrouter/openai/gpt-5.1",
            "gpt-6-luna",
            "o1",
            "o3",
            "o4-mini",
            "azure/O3-mini",
        ):
            with self.subTest(model=model):
                self.assertTrue(uses_reasoning_parameters(model))
        for model in ("gpt-4.1-mini", "gpt-4o", "openai/gpt-4o", "llava", "olmo2", "gpt-oss:20b"):
            with self.subTest(model=model):
                self.assertFalse(uses_reasoning_parameters(model))

    def test_prefixed_model_gets_max_completion_tokens(self):
        import asyncio

        service = AIService(
            endpoints=[{"url": "https://provider.invalid/v1", "text_model": "openai/O3"}]
        )
        response = httpx.Response(
            200,
            request=httpx.Request("POST", "https://provider.invalid/v1/chat/completions"),
            json={"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]},
        )
        with patch("httpx.AsyncClient.post", return_value=response) as post:
            asyncio.run(service.generate_text("test"))
        body = post.call_args.kwargs["json"]
        self.assertIn("max_completion_tokens", body)
        self.assertNotIn("max_tokens", body)
        self.assertNotIn("temperature", body)
