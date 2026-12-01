import os
import httpx
from typing import Any, Dict, List, Optional, Tuple

AI_STUDIO_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"
VERTEX_EXPRESS_BASE_URL = "https://aiplatform.googleapis.com/v1/publishers/google/models"

DEFAULT_GEMINI_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.0-flash",
]


class GeminiEndpointClient:
    """
    Unified REST client supporting both Google AI Studio keys (`AIza...`)
    and Google Cloud Vertex AI Express Mode keys (`AQ....`).
    """

    def __init__(self):
        self.last_error: Optional[str] = None
        self.last_model: Optional[str] = None

    @staticmethod
    def get_key_mode(api_key: str) -> str:
        key = (api_key or "").strip()
        if not key:
            return "none"
        if key.startswith("AQ."):
            return "vertex_express"
        return "ai_studio"

    @staticmethod
    def build_generate_url(api_key: str, model_name: str) -> str:
        mode = GeminiEndpointClient.get_key_mode(api_key)
        base = VERTEX_EXPRESS_BASE_URL if mode == "vertex_express" else AI_STUDIO_BASE_URL
        return f"{base}/{model_name}:generateContent?key={api_key}"

    @staticmethod
    def normalize_payload_for_vertex(payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        Ensures payload uses camelCase keys (`systemInstruction`, `toolConfig`, `generationConfig`)
        accepted by both Vertex AI Express v1 and Gemini AI Studio v1beta.
        """
        normalized = dict(payload)
        key_map = {
            "system_instruction": "systemInstruction",
            "tool_config": "toolConfig",
            "generation_config": "generationConfig",
        }
        for old_k, new_k in key_map.items():
            if old_k in normalized and new_k not in normalized:
                normalized[new_k] = normalized.pop(old_k)

        gen_cfg = normalized.get("generationConfig")
        if isinstance(gen_cfg, dict) and "response_mime_type" in gen_cfg and "responseMimeType" not in gen_cfg:
            gen_cfg = dict(gen_cfg)
            gen_cfg["responseMimeType"] = gen_cfg.pop("response_mime_type")
            normalized["generationConfig"] = gen_cfg

        return normalized

    async def generate_content(
        self,
        api_key: str,
        payload: Dict[str, Any],
        models: Optional[List[str]] = None,
        timeout: float = 35.0,
        client: Optional[httpx.AsyncClient] = None
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """
        Sends generateContent across candidate models, auto-routing between
        Vertex AI Express (`AQ.`) and AI Studio (`AIza`).
        Returns (response_json, model_used).
        """
        key = (api_key or "").strip()
        if not key:
            return None, None

        model_list = models or DEFAULT_GEMINI_MODELS
        clean_payload = self.normalize_payload_for_vertex(payload)
        self.last_error = None

        async def _send(http_client: httpx.AsyncClient) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
            for model_name in model_list:
                url = self.build_generate_url(key, model_name)
                try:
                    resp = await http_client.post(
                        url,
                        json=clean_payload,
                        headers={"Content-Type": "application/json"}
                    )
                    if resp.status_code == 200:
                        self.last_model = model_name
                        self.last_error = None
                        return resp.json(), model_name
                    err_snippet = (resp.text or "")[:240].replace(key, "[REDACTED]")
                    self.last_error = f"HTTP {resp.status_code} ({model_name}): {err_snippet}"
                    if resp.status_code in (404, 503):
                        continue
                    # For 400/401/403 on vertex_express, don't retry other models unless 404
                    print(f"Gemini endpoint error: {self.last_error}")
                    break
                except Exception as exc:
                    self.last_error = f"{type(exc).__name__}: {str(exc).replace(key, '[REDACTED]')}"
                    print(f"Gemini HTTP call exception: {self.last_error}")
            return None, None

        if client is not None:
            return await _send(client)

        async with httpx.AsyncClient(timeout=timeout) as owned_client:
            return await _send(owned_client)


gemini_client = GeminiEndpointClient()
