"""Configurable Gemini / OpenAI LLM integration with token tracking and deterministic fallback."""

from __future__ import annotations

from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from app.config import Settings
from app.services.audit_service import AuditService


class LLMService:
    """Provides optional LangChain ChatModels while gracefully degrading to deterministic mode."""

    def __init__(self, settings: Settings, audit: AuditService) -> None:
        self.settings = settings
        self.audit = audit

    def get_active_info(self) -> tuple[str, str]:
        return self.settings.active_llm_mode()

    def build_chat_model(self, temperature: float = 0.1) -> Any | None:
        provider, model_name = self.settings.active_llm_mode()
        if provider == "gemini" and self.settings.gemini_api_key:
            from langchain_google_genai import ChatGoogleGenerativeAI

            return ChatGoogleGenerativeAI(
                model=model_name,
                google_api_key=self.settings.gemini_api_key,
                temperature=temperature,
            )
        if provider == "openai" and self.settings.openai_api_key:
            from langchain_openai import ChatOpenAI

            return ChatOpenAI(
                model=model_name,
                api_key=self.settings.openai_api_key,
                temperature=temperature,
            )
        return None

    @staticmethod
    def extract_token_usage(ai_message: Any) -> tuple[int | None, int | None, int | None]:
        """Extract actual provider-reported token counts without ever fabricating numbers."""
        usage = getattr(ai_message, "usage_metadata", None)
        if isinstance(usage, dict) and usage:
            in_tok = usage.get("input_tokens")
            out_tok = usage.get("output_tokens")
            tot_tok = usage.get("total_tokens")
            return (
                int(in_tok) if in_tok is not None else None,
                int(out_tok) if out_tok is not None else None,
                int(tot_tok) if tot_tok is not None else None,
            )
        resp_meta = getattr(ai_message, "response_metadata", None) or {}
        token_usage = resp_meta.get("token_usage") or resp_meta.get("usage") or {}
        if isinstance(token_usage, dict) and token_usage:
            in_tok = token_usage.get("prompt_tokens") or token_usage.get("input_tokens")
            out_tok = token_usage.get("completion_tokens") or token_usage.get("output_tokens")
            tot_tok = token_usage.get("total_tokens")
            return (
                int(in_tok) if in_tok is not None else None,
                int(out_tok) if out_tok is not None else None,
                int(tot_tok) if tot_tok is not None else None,
            )
        return None, None, None

    def invoke_text(
        self,
        system_prompt: str,
        user_prompt: str,
        case_id: str | None = None,
        purpose: str = "synthesis",
    ) -> tuple[str | None, dict[str, Any]]:
        """Invoke configured LLM and record token usage; return (None, meta) if deterministic."""
        provider, model_name = self.settings.active_llm_mode()
        model = self.build_chat_model()
        if model is None:
            return None, {
                "provider": "deterministic",
                "model": "rule-scipy-engine",
                "tokens": "unavailable",
            }
        try:
            response = model.invoke(
                [
                    SystemMessage(content=system_prompt),
                    HumanMessage(content=user_prompt),
                ]
            )
            in_tok, out_tok, tot_tok = self.extract_token_usage(response)
            self.audit.usage.record_llm_call(
                provider=provider,
                model_name=model_name,
                input_tokens=in_tok,
                output_tokens=out_tok,
                total_tokens=tot_tok,
                case_id=case_id,
                purpose=purpose,
            )
            content = getattr(response, "content", str(response))
            return str(content), {
                "provider": provider,
                "model": model_name,
                "input_tokens": in_tok if in_tok is not None else "unavailable",
                "output_tokens": out_tok if out_tok is not None else "unavailable",
                "total_tokens": tot_tok if tot_tok is not None else "unavailable",
            }
        except Exception as exc:
            return None, {
                "provider": "deterministic",
                "model": "rule-scipy-engine",
                "fallback_reason": str(exc),
                "tokens": "unavailable",
            }
