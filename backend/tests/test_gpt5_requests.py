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
