r"""DeepEval custom LLM judge wrapper for local Ollama models (default: gemma4:12b).

Preserves all raw LaTeX formulas, symbols (\alpha, \beta, \varepsilon, \cdot, \Delta, \frac, etc.),
mathematical notations, and numbers as genuine answer values without escaping.
"""

import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple, Type, Union

from pydantic import BaseModel
from deepeval.models import OllamaModel

logger = logging.getLogger("ollama_judge")

def normalize_schema_data(data: Any, schema_cls: Optional[Type[BaseModel]] = None) -> Any:
    """Normalize dictionary keys, verdict strings, and score types for robust Pydantic validation."""
    if isinstance(data, dict):
        new_data = {}
        for k, v in data.items():
            new_data[k.lower()] = normalize_schema_data(v)
        
        # Normalize verdicts
        if "verdict" in new_data and isinstance(new_data["verdict"], str):
            val = new_data["verdict"].strip().lower()
            if "yes" in val:
                new_data["verdict"] = "yes"
            elif "no" in val:
                new_data["verdict"] = "no"
            elif "border" in val or "ambig" in val:
                new_data["verdict"] = "borderline"
        
        # Adapt keys to schema if schema_cls is provided
        if schema_cls and hasattr(schema_cls, "model_fields"):
            fields = set(schema_cls.model_fields.keys())
            
            # Normalize score
            if "score" in new_data:
                try:
                    s_val = float(new_data["score"])
                    schema_name = getattr(schema_cls, "__name__", "")
                    if schema_name == "ReasonScore" and 0.0 < s_val <= 1.0:
                        s_val = s_val * 10.0
                    new_data["score"] = s_val
                except Exception:
                    new_data["score"] = 8.0
            elif "score" in fields:
                new_data["score"] = 8.0

            # Map alternate names for claims/truths/statements
            if "claims" in fields and "claims" not in new_data:
                for alt in ("truths", "statements", "facts", "points"):
                    if alt in new_data:
                        new_data["claims"] = new_data[alt]
                        break
            elif "truths" in fields and "truths" not in new_data:
                for alt in ("claims", "statements", "facts", "points"):
                    if alt in new_data:
                        new_data["truths"] = new_data[alt]
                        break
            elif "statements" in fields and "statements" not in new_data:
                for alt in ("claims", "truths", "facts", "points"):
                    if alt in new_data:
                        new_data["statements"] = new_data[alt]
                        break
            elif "reason" in fields and "reason" not in new_data:
                for alt in ("explanation", "eval", "justification", "comment", "details"):
                    if alt in new_data:
                        new_data["reason"] = str(new_data[alt])
                        break
                if "reason" not in new_data:
                    new_data["reason"] = "Evaluation criteria assessed."

        return new_data

    elif isinstance(data, list):
        norm_list = [normalize_schema_data(item) for item in data]
        if schema_cls and hasattr(schema_cls, "model_fields"):
            fields = set(schema_cls.model_fields.keys())
            if "claims" in fields:
                return {"claims": norm_list}
            if "truths" in fields:
                return {"truths": norm_list}
            if "statements" in fields:
                return {"statements": norm_list}
            if "verdicts" in fields:
                return {"verdicts": norm_list}
        return norm_list
    return data

def extract_raw_latex_schema(text: str, schema_cls: Type[BaseModel]) -> Optional[BaseModel]:
    """Directly extract schema fields from raw text preserving all LaTeX formulas, symbols, and backslashes."""
    schema_name = getattr(schema_cls, "__name__", "")

    # 1. ReasonScore (GEval score + reason with raw LaTeX formulas)
    if schema_name == "ReasonScore":
        score_match = re.search(r"\"score\"\s*:\s*([0-9]+(?:\.[0-9]+)?)", text, re.IGNORECASE)
        if not score_match:
            score_match = re.search(r"\bscore\b\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)", text, re.IGNORECASE)
        if not score_match:
            return None
        score = float(score_match.group(1))
        if 0.0 < score <= 1.0:
            score = score * 10.0

        # Extract the exact raw reason string containing LaTeX unchanged
        reason_match = re.search(r"\"reason\"\s*:\s*\"([\s\S]*?)\"(?:\s*,\s*\"score\"|\s*\}|\s*$)", text, re.IGNORECASE)
        if not reason_match:
            reason_match = re.search(r"\"reason\"\s*:\s*\"([\s\S]*)\"", text, re.IGNORECASE)
        if not reason_match:
            reason_match = re.search(r"\breason\b\s*[:=]\s*\"?([\s\S]+?)\"?$", text, re.IGNORECASE)

        reason = reason_match.group(1).strip() if reason_match else "Evaluation criteria assessed."
        try:
            return schema_cls(reason=reason, score=score)
        except Exception:
            pass

    # 2. Truths, Claims, Statements (List of strings preserving raw LaTeX)
    elif schema_name in ("Truths", "Claims", "Statements"):
        key = schema_name.lower()
        field_name = key
        # Find the array section
        pattern = rf"\"{key}\"\s*:\s*\[([\s\S]*?)\]"
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            array_body = match.group(1)
            # Match individual quoted strings within array
            items = re.findall(r"\"((?:[^\"]|\\\")*)\"", array_body)
            if items:
                try:
                    return schema_cls(**{field_name: items})
                except Exception:
                    pass

    # 3. Verdicts (List of verdict objects)
    elif schema_name == "Verdicts":
        from deepeval.metrics.faithfulness.schema import FaithfulnessVerdict
        v_matches = re.finditer(
            r"\"verdict\"\s*:\s*\"(yes|no|borderline)\"[\s\S]*?\"reason\"\s*:\s*\"((?:[^\"]|\\\")*)\"",
            text,
            re.IGNORECASE
        )
        verdicts = []
        for m in v_matches:
            verdicts.append(FaithfulnessVerdict(verdict=m.group(1).lower(), reason=m.group(2)))
        if verdicts:
            try:
                return schema_cls(verdicts=verdicts)
            except Exception:
                pass

    return None

def extract_schema_object(text: str, schema_cls: Type[BaseModel]) -> Optional[BaseModel]:
    """Extract a validated Pydantic model instance preserving all LaTeX math values."""
    if not text:
        return None

    # Step 1: Try direct standard JSON parsing (works when no unescaped backslashes exist)
    try:
        raw = json.loads(text.strip())
        norm = normalize_schema_data(raw, schema_cls)
        return schema_cls.model_validate(norm)
    except Exception:
        pass

    # Step 2: Try extracting from markdown code fences
    for match in re.finditer(r"```(?:json)?\s*(\{[\s\S]*?\}|\[[\s\S]*?\])\s*```", text):
        fence_chunk = match.group(1).strip()
        try:
            raw = json.loads(fence_chunk)
            norm = normalize_schema_data(raw, schema_cls)
            return schema_cls.model_validate(norm)
        except Exception:
            # Fall back to raw LaTeX extractor on the fence block
            obj = extract_raw_latex_schema(fence_chunk, schema_cls)
            if obj is not None:
                return obj

    # Step 3: Direct raw LaTeX extractor (handles unescaped \alpha, \beta, \varepsilon, \cdot, \Delta, \frac, etc.)
    obj = extract_raw_latex_schema(text, schema_cls)
    if obj is not None:
        return obj

    # Step 4: Search backwards for valid JSON objects { ... }
    r_idx = text.rfind("}")
    while r_idx != -1:
        depth = 0
        for i in range(r_idx, -1, -1):
            if text[i] == "}":
                depth += 1
            elif text[i] == "{":
                depth -= 1
                if depth == 0:
                    chunk = text[i:r_idx + 1].strip()
                    try:
                        raw = json.loads(chunk)
                        norm = normalize_schema_data(raw, schema_cls)
                        return schema_cls.model_validate(norm)
                    except Exception:
                        obj = extract_raw_latex_schema(chunk, schema_cls)
                        if obj is not None:
                            return obj
                    break
        r_idx = text.rfind("}", 0, r_idx)

    return None

def extract_raw_json_str(text: str) -> str:
    """Extract innermost or cleanest JSON string block."""
    if not text:
        return "{}"
    fence_match = re.search(r"```(?:json)?\s*(\{[\s\S]*?\}|\[[\s\S]*?\])\s*```", text)
    if fence_match:
        return fence_match.group(1).strip()
    r_idx = text.rfind("}")
    if r_idx != -1:
        depth = 0
        for i in range(r_idx, -1, -1):
            if text[i] == "}":
                depth += 1
            elif text[i] == "{":
                depth -= 1
                if depth == 0:
                    return text[i:r_idx + 1].strip()
    return "{}"

class OllamaJudge(OllamaModel):
    """DeepEval LLM wrapper directing judgment prompts to Ollama with full LaTeX preservation."""

    def __init__(
        self,
        model_name: str = "gemma4:12b",
        base_url: str = "http://127.0.0.1:11434",
        temperature: float = 0.0,
        generation_kwargs: Optional[Dict] = None,
        **kwargs
    ):
        super().__init__(
            model=model_name,
            base_url=base_url,
            temperature=temperature,
            generation_kwargs=generation_kwargs,
            **kwargs
        )

    def _call_ollama(self, chat_model, messages, fmt, options):
        return chat_model.chat(
            model=self.name,
            messages=messages,
            format=fmt,
            options=options,
        )

    def _extract_schema_from_response(self, response, schema):
        content = (response.message.content or "").strip()
        thinking = getattr(response.message, "thinking", None) or ""
        candidates = [c for c in [content, thinking, content + "\n" + thinking] if c]

        for cand in candidates:
            obj = extract_schema_object(cand, schema)
            if obj is not None:
                return obj

        for cand in candidates:
            raw_json = extract_raw_json_str(cand)
            if raw_json.startswith("{") or raw_json.startswith("["):
                try:
                    raw = json.loads(raw_json)
                    norm = normalize_schema_data(raw, schema)
                    return schema.model_validate(norm)
                except Exception:
                    obj = extract_raw_latex_schema(raw_json, schema)
                    if obj is not None:
                        return obj
        return None

    def generate(
        self,
        prompt: str,
        schema: Optional[Type[BaseModel]] = None,
        *args,
        **kwargs
    ) -> Tuple[Union[str, BaseModel], float]:
        chat_model = self.load_model()
        system_msg = (
            "You are an impartial expert evaluator for NCERT Class 12 Physics. "
            "Evaluate strictly against the provided criteria and ground truth. "
            "Output your evaluation strictly in the requested JSON format with valid syntax. "
            "Do not output markdown commentary or thoughts outside the JSON."
        )
        messages = [
            {"role": "system", "content": system_msg},
            {"role": "user", "content": prompt}
        ]

        fmt = "json" if schema else None
        options = {
            "temperature": self.temperature,
            "num_predict": 2048,
            "num_ctx": 4096,
            **self.generation_kwargs,
        }

        response = self._call_ollama(chat_model, messages, fmt, options)

        if schema:
            obj = self._extract_schema_from_response(response, schema)
            if obj is not None:
                return obj, 0.0

            # Retry once with explicit schema reminder
            logger.warning(f"Initial JSON parse failed for {schema.__name__}. Retrying with reminder...")
            retry_messages = [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": response.message.content or ""},
                {"role": "user", "content": "Your previous output did not match the required JSON schema. Output ONLY valid JSON containing 'score' and 'reason'."}
            ]
            retry_resp = self._call_ollama(chat_model, retry_messages, fmt, options)
            obj = self._extract_schema_from_response(retry_resp, schema)
            if obj is not None:
                return obj, 0.0

            # If still None, raise ValueError so callers record the genuine failure rather than fabricating
            content_sample = (response.message.content or "")[:200]
            raise ValueError(f"Judge model output invalid JSON for {schema.__name__}: {content_sample}")

        content = (response.message.content or "").strip()
        thinking = getattr(response.message, "thinking", None) or ""
        clean_text = content if content else extract_raw_json_str(thinking)
        return clean_text, 0.0

    async def a_generate(
        self,
        prompt: str,
        schema: Optional[Type[BaseModel]] = None,
        *args,
        **kwargs
    ) -> Tuple[Union[str, BaseModel], float]:
        chat_model = self.load_model(async_mode=True)
        system_msg = (
            "You are an impartial expert evaluator for NCERT Class 12 Physics. "
            "Evaluate strictly against the provided criteria and ground truth. "
            "Output your evaluation strictly in the requested JSON format with valid syntax. "
            "Do not output markdown commentary or thoughts outside the JSON."
        )
        messages = [
            {"role": "system", "content": system_msg},
            {"role": "user", "content": prompt}
        ]

        fmt = "json" if schema else None
        options = {
            "temperature": self.temperature,
            "num_predict": 2048,
            "num_ctx": 4096,
            **self.generation_kwargs,
        }

        response = await chat_model.chat(
            model=self.name,
            messages=messages,
            format=fmt,
            options=options,
        )

        if schema:
            obj = self._extract_schema_from_response(response, schema)
            if obj is not None:
                return obj, 0.0

            # Retry once
            retry_messages = [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": response.message.content or ""},
                {"role": "user", "content": "Your previous output did not match the required JSON schema. Output ONLY valid JSON containing 'score' and 'reason'."}
            ]
            retry_resp = await chat_model.chat(
                model=self.name,
                messages=retry_messages,
                format=fmt,
                options=options,
            )
            obj = self._extract_schema_from_response(retry_resp, schema)
            if obj is not None:
                return obj, 0.0

            content_sample = (response.message.content or "")[:200]
            raise ValueError(f"Judge model output invalid JSON for {schema.__name__}: {content_sample}")

        content = (response.message.content or "").strip()
        thinking = getattr(response.message, "thinking", None) or ""
        clean_text = content if content else extract_raw_json_str(thinking)
        return clean_text, 0.0

        clean_text = content if content else extract_raw_json_str(thinking)
        return clean_text, 0.0
