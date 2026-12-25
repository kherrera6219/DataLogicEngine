import json

from pydantic import BaseModel, Field, field_validator, model_validator, ConfigDict
from typing import Any, Dict, Generic, List, Literal, Optional, TypeVar, Union


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "system", "assistant"]
    content: Union[str, List[Dict[str, Any]]] = Field(...)

    @field_validator("content")
    @classmethod
    def validate_content(cls, value):
        if isinstance(value, str):
            if not value.strip():
                raise ValueError("content must not be empty")
            if len(value.encode("utf-8")) > 200_000:
                raise ValueError("message content exceeds 200000 bytes")
            return value
        if isinstance(value, list):
            if len(value) == 0:
                raise ValueError("content must not be empty")
            if len(value) > 20:
                raise ValueError("multimodal content exceeds 20 parts")
            if len(json.dumps(value, ensure_ascii=False).encode("utf-8")) > 200_000:
                raise ValueError("multimodal content exceeds 200000 bytes")
            return value
        raise ValueError("content must be a string or multimodal content array")


MessageT = TypeVar("MessageT", bound=BaseModel)


class _GatewayChatRequestFields(BaseModel, Generic[MessageT]):
    """Fields shared by the public and installed-owner chat requests.

    Generic over the message model so each request narrows ``messages``
    without contradicting a base class.
    """

    model_config = ConfigDict(extra="forbid")

    messages: List[MessageT] = Field(..., min_length=1)
    request_id: Optional[str] = Field(None, min_length=8, max_length=128)
    idempotency_key: Optional[str] = Field(None, min_length=8, max_length=128)
    provider: Optional[str] = None
    model: Optional[str] = Field(None, min_length=1)
    virtual_model: Optional[
        Literal[
            "dle-standard",
            "dle-enhanced",
            "dle-local-review",
        ]
    ] = None
    mode: Optional[
        Literal[
            "chat",
            "trace",
            "explain",
            "quad",
            "standard",
            "enhanced",
            "local_review",
            "simulation",
        ]
    ] = None
    constraints: Dict[str, Any] = Field(default_factory=dict)
    run_ukg_pipeline: bool = True
    temperature: float = Field(0.7, ge=0.0, le=2.0)
    max_tokens: Optional[int] = Field(None, ge=1)
    session_id: Optional[str] = Field(None, min_length=1, max_length=128)

    # Metadata for 17-axis resolution
    meta: Dict[str, Any] = Field(default_factory=dict)

    @field_validator("constraints", "meta")
    @classmethod
    def validate_bounded_object(cls, value):
        if len(json.dumps(value, ensure_ascii=False).encode("utf-8")) > 32_768:
            raise ValueError("object exceeds 32768 bytes")
        return value


class GatewayChatRequest(_GatewayChatRequestFields[Message]):
    messages: List[Message] = Field(..., min_length=1, max_length=64)


class DesktopMessage(BaseModel):
    """Desktop chat message constrained by the model and request-size guard."""

    model_config = ConfigDict(extra="forbid")
    role: Literal["user", "system", "assistant"]
    content: Union[str, List[Dict[str, Any]]]

    @field_validator("content")
    @classmethod
    def validate_content(cls, value):
        if isinstance(value, str) and value.strip():
            return value
        if isinstance(value, list) and value:
            return value
        raise ValueError("content must not be empty")


class DesktopGatewayChatRequest(_GatewayChatRequestFields[DesktopMessage]):
    """Installed-owner request without public-client transcript truncation."""

    messages: List[DesktopMessage] = Field(..., min_length=1)


class GatewaySessionCreateRequest(BaseModel):
    """Desktop-internal idempotent chat-session create/ensure request."""

    model_config = ConfigDict(extra="forbid")

    session_id: Optional[str] = Field(None, min_length=36, max_length=36)
    mode: Literal["chat", "quad", "standard", "enhanced", "local_review"] = "chat"


class GatewayAsyncRunCreate(GatewayChatRequest):
    """A durable job must have an explicit retry identity."""

    idempotency_key: str = Field(..., min_length=8, max_length=128)


class OpenAIMessage(Message):
    """OpenAI-shaped message: adds the ``developer`` role and ``name``.

    ``developer`` is OpenAI's newer name for ``system``; the facade maps it to
    ``system`` before the governed contract. ``name`` is accepted and dropped.
    """

    role: Literal["user", "system", "assistant", "developer"]  # type: ignore[assignment]
    name: Optional[str] = Field(None, min_length=1, max_length=64)


class OpenAIStreamOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_usage: bool = False


class OpenAIResponseFormat(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["text"]


# Sampling fields that clients commonly send. The governed pipeline owns
# sampling, so these are accepted, not applied, and reported back in
# ``dle.ignored_parameters`` so a client can see they had no effect.
OPENAI_ACCEPTED_NOT_APPLIED_FIELDS = (
    "top_p",
    "presence_penalty",
    "frequency_penalty",
    "seed",
    "stop",
)


class OpenAIChatCompletionRequest(BaseModel):
    """Bounded OpenAI compatibility request.

    Unknown fields (tools, functions, logit_bias, audio, ...) are still
    rejected; common sampling fields are accepted but not applied.
    """

    model_config = ConfigDict(extra="forbid")

    model: Literal[
        "dle-standard",
        "dle-enhanced",
        "dle-local-review",
    ]
    messages: List[OpenAIMessage] = Field(..., min_length=1, max_length=64)
    stream: bool = False
    stream_options: Optional[OpenAIStreamOptions] = None
    temperature: float = Field(0.7, ge=0.0, le=2.0)
    max_tokens: Optional[int] = Field(None, ge=1)
    max_completion_tokens: Optional[int] = Field(None, ge=1)
    n: Literal[1] = 1
    user: Optional[str] = Field(None, min_length=1, max_length=128)
    top_p: Optional[float] = Field(None, ge=0.0, le=1.0)
    presence_penalty: Optional[float] = Field(None, ge=-2.0, le=2.0)
    frequency_penalty: Optional[float] = Field(None, ge=-2.0, le=2.0)
    seed: Optional[int] = None
    stop: Optional[Union[str, List[str]]] = None
    logprobs: Optional[Literal[False]] = None
    response_format: Optional[OpenAIResponseFormat] = None

    @field_validator("stop")
    @classmethod
    def validate_stop(cls, value):
        if isinstance(value, list) and len(value) > 4:
            raise ValueError("stop accepts at most 4 sequences")
        return value

    @model_validator(mode="after")
    def validate_output_budget(self):
        if self.max_tokens is not None and self.max_completion_tokens is not None:
            raise ValueError("Use only one output-token limit field")
        if self.stream_options is not None and not self.stream:
            raise ValueError("stream_options requires stream=true")
        return self

    def ignored_parameters(self) -> list[str]:
        return [
            field
            for field in OPENAI_ACCEPTED_NOT_APPLIED_FIELDS
            if getattr(self, field) is not None
        ]


APIKeyScope = Literal[
    "chat",
    "stream",
    "run:create",
    "run:read",
    "run:cancel",
    "trace:read",
    "evidence:read",
    "models:read",
    "routing:override",
]


class APIKeyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=100)
    scopes: List[APIKeyScope] = Field(
        default_factory=lambda: list[APIKeyScope](["chat"])
    )
    allowed_providers: Optional[List[str]] = None
    allowed_models: Optional[List[str]] = None
    expires_in_days: Optional[int] = Field(None, ge=1)
    rate_limit_rpm: int = Field(60, ge=1)
    rate_limit_daily: Optional[int] = Field(None, ge=1)
    max_tokens_per_request: Optional[int] = Field(None, ge=1)
    max_concurrent_requests: int = Field(2, ge=1, le=100)


class APIKeyRotate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overlap_seconds: int = Field(300, ge=0, le=86400)
    name: Optional[str] = Field(None, min_length=1, max_length=100)


class APIKeyExpire(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Optional[str] = Field(None, max_length=240)


class ProviderCreate(BaseModel):
    name: str = Field(..., min_length=1)
    provider_type: Literal["openai", "google", "anthropic"]
    endpoint: Optional[str] = None
    model_id: Optional[str] = None
    api_key: Optional[str] = None
    is_active: bool = True
    is_default: bool = False
    priority: int = 100
    timeout_seconds: int = Field(120, ge=1)
