"""
Provider detection and token extraction across LLM SDKs.

Fake clients set __module__ to the real SDK's module so no SDK installs or
network calls are needed.
"""

import types
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from stacksense.core.client import StackSense
from stacksense.utils.helpers import ClientProxy, extract_usage, model_from_kwargs


@pytest.fixture
def ss():
    return StackSense(api_key="test_key", project_id="test")


def fake_client(module, name="Client", **attrs):
    """An instance of a class that claims to live in `module`."""
    cls = type(name, (), {"__module__": module})
    client = cls()
    for key, value in attrs.items():
        setattr(client, key, value)
    return client


@pytest.mark.parametrize(
    "module, expected",
    [
        ("openai", "openai"),
        ("openai._client", "openai"),
        ("openai.lib.azure", "azure"),
        ("anthropic._client", "anthropic"),
        ("google.genai.client", "google"),
        ("google.generativeai.generative_models", "google"),
        ("vertexai.generative_models", "google"),
        ("mistralai.sdk", "mistral"),
        ("cohere.client_v2", "cohere"),
        ("groq._client", "groq"),
        ("together.client", "together"),
        ("fireworks.client", "fireworks"),
        ("cerebras.cloud.sdk._client", "cerebras"),
        ("sambanova._client", "sambanova"),
        ("ollama._client", "ollama"),
        ("huggingface_hub.inference._client", "huggingface"),
        ("voyageai.client", "voyage"),
        ("xai_sdk.sync.client", "xai"),
        ("zhipuai._client", "zhipu"),
        ("zai._client", "zhipu"),
        ("dashscope.aigc.generation", "qwen"),
        ("writerai._client", "writer"),
        ("replicate.client", "replicate"),
        ("elevenlabs.client", "elevenlabs"),
        ("pinecone.control", "pinecone"),
        # Must not match "openai" just because the name contains it.
        ("langchain_openai.chat_models.base", "unknown"),
        ("my_openai_wrapper", "unknown"),
        ("some_unknown_library", "unknown"),
    ],
)
def test_detects_native_sdks(ss, module, expected):
    assert ss._detect_provider(fake_client(module)) == expected


def test_detects_modules_and_classes_passed_directly(ss):
    litellm = types.ModuleType("litellm")
    assert ss._detect_provider(litellm) == "litellm"

    generation = type("Generation", (), {"__module__": "dashscope.aigc.generation"})
    assert ss._detect_provider(generation) == "qwen"


@pytest.mark.parametrize(
    "service, expected",
    [("bedrock-runtime", "bedrock"), ("s3", "unknown")],
)
def test_detects_bedrock_from_boto3_service(ss, service, expected):
    meta = SimpleNamespace(service_model=SimpleNamespace(service_name=service))
    client = fake_client("botocore.client", name="BedrockRuntime", meta=meta)
    assert ss._detect_provider(client) == expected


@pytest.mark.parametrize(
    "base_url, expected",
    [
        ("https://api.openai.com/v1", "openai"),
        ("https://api.x.ai/v1", "xai"),
        ("https://api.deepseek.com", "deepseek"),
        ("https://api.groq.com/openai/v1", "groq"),
        ("https://openrouter.ai/api/v1", "openrouter"),
        ("https://api.together.xyz/v1", "together"),
        ("https://api.together.ai/v1", "together"),
        ("https://api.fireworks.ai/inference/v1", "fireworks"),
        ("https://api.moonshot.ai/v1", "moonshot"),
        ("https://api.moonshot.cn/v1", "moonshot"),
        ("https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen"),
        ("https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "qwen"),
        ("https://open.bigmodel.cn/api/paas/v4", "zhipu"),
        ("https://api.z.ai/api/paas/v4", "zhipu"),
        ("https://api.cerebras.ai/v1", "cerebras"),
        ("https://api.sambanova.ai/v1", "sambanova"),
        ("https://api.mistral.ai/v1", "mistral"),
        ("https://generativelanguage.googleapis.com/v1beta/openai/", "google"),
        ("https://api.perplexity.ai", "perplexity"),
        ("https://api.deepinfra.com/v1/openai", "deepinfra"),
        ("https://api.novita.ai/v3/openai", "novita"),
        ("https://api.hyperbolic.xyz/v1", "hyperbolic"),
        ("https://api.studio.nebius.com/v1", "nebius"),
        ("https://api.tokenfactory.nebius.com/v1", "nebius"),
        ("https://api.minimax.io/v1", "minimax"),
        ("https://api.minimaxi.com/v1", "minimax"),
        ("https://api.lambda.ai/v1", "lambda"),
        ("https://integrate.api.nvidia.com/v1", "nvidia_nim"),
        ("https://inference.baseten.co/v1", "baseten"),
        ("https://api.siliconflow.cn/v1", "siliconflow"),
        ("https://api.siliconflow.com/v1", "siliconflow"),
        ("https://ai-gateway.vercel.sh/v1", "vercel_ai_gateway"),
        ("https://gateway.ai.cloudflare.com/v1/acct/gw/openai", "cloudflare"),
        ("https://api.cloudflare.com/client/v4/accounts/acct/ai/v1", "cloudflare"),
        ("https://my-resource.openai.azure.com/openai/", "azure"),
        ("http://localhost:11434/v1", "ollama"),
        ("http://127.0.0.1:11434/v1", "ollama"),
        ("http://localhost:8000/v1", "local"),
        # Unknown hosts (a company proxy, say) stay with the SDK's provider.
        ("https://llm-proxy.example.com/v1", "openai"),
    ],
)
def test_openai_base_url_maps_to_provider(ss, base_url, expected):
    client = fake_client("openai._client", name="OpenAI", base_url=base_url)
    assert ss._detect_provider(client) == expected


def test_base_url_object_is_read_as_string(ss):
    """openai stores base_url as an httpx.URL; anything with a URL str() works."""

    class URL:
        def __str__(self):
            return "https://api.groq.com/openai/v1/"

    client = fake_client("openai._client", name="OpenAI", base_url=URL())
    assert ss._detect_provider(client) == "groq"


def test_anthropic_compatible_base_url(ss):
    client = fake_client("anthropic._client", base_url="https://api.deepseek.com/anthropic")
    assert ss._detect_provider(client) == "deepseek"

    client = fake_client("anthropic._client", base_url="https://api.anthropic.com")
    assert ss._detect_provider(client) == "anthropic"


def test_mock_base_url_does_not_break_detection(ss):
    client = MagicMock()
    client.__class__.__module__ = "openai.resources"
    assert ss._detect_provider(client) == "openai"


def ns(**fields):
    return SimpleNamespace(**fields)


@pytest.mark.parametrize(
    "response, expected",
    [
        # OpenAI-compatible chat completions
        (ns(usage=ns(prompt_tokens=12, completion_tokens=34)), {"input": 12, "output": 34}),
        # Anthropic messages / OpenAI Responses API
        (ns(usage=ns(input_tokens=5, output_tokens=7)), {"input": 5, "output": 7}),
        # Gemini
        (
            ns(usage_metadata=ns(prompt_token_count=9, candidates_token_count=3)),
            {"input": 9, "output": 3},
        ),
        # Gemini with no output yet
        (
            ns(usage_metadata=ns(prompt_token_count=9, candidates_token_count=None)),
            {"input": 9, "output": 0},
        ),
        # Cohere v1
        (ns(meta=ns(tokens=ns(input_tokens=4, output_tokens=6))), {"input": 4, "output": 6}),
        (ns(meta=ns(billed_units=ns(input_tokens=2, output_tokens=8))), {"input": 2, "output": 8}),
        # Cohere v2
        (ns(usage=ns(tokens=ns(input_tokens=11, output_tokens=22))), {"input": 11, "output": 22}),
        # Replicate prediction metrics
        (
            ns(metrics=ns(input_token_count=100, output_token_count=50)),
            {"input": 100, "output": 50},
        ),
        # Ollama, as dict and as object
        ({"prompt_eval_count": 26, "eval_count": 298}, {"input": 26, "output": 298}),
        (ns(prompt_eval_count=26, eval_count=298), {"input": 26, "output": 298}),
        # Bedrock Converse (dict)
        (
            {"output": {}, "usage": {"inputTokens": 30, "outputTokens": 40, "totalTokens": 70}},
            {"input": 30, "output": 40},
        ),
        # Bedrock invoke_model: usage only in headers
        (
            {
                "body": object(),
                "ResponseMetadata": {
                    "HTTPHeaders": {
                        "x-amzn-bedrock-input-token-count": "15",
                        "x-amzn-bedrock-output-token-count": "25",
                    }
                },
            },
            {"input": 15, "output": 25},
        ),
        # OpenAI-style dict
        ({"usage": {"prompt_tokens": 1, "completion_tokens": 2}}, {"input": 1, "output": 2}),
        # Voyage embeddings: total only
        (ns(embeddings=[], total_tokens=42), {"input": 42, "output": 0}),
        # Nothing to read
        (ns(text="hi"), None),
        ({}, None),
        (None, None),
    ],
)
def test_extract_usage(response, expected):
    assert extract_usage(response) == expected


def test_extract_usage_ignores_mock_values():
    response = MagicMock()
    response.usage.input_tokens = 3
    response.usage.output_tokens = 4
    assert extract_usage(response) == {"input": 3, "output": 4}


def test_special_non_token_providers():
    proxy = ClientProxy(object(), MagicMock(), "elevenlabs")
    assert proxy._extract_tokens(ns(character_count=120), "elevenlabs") == {"characters": 120}
    assert proxy._extract_tokens(ns(matches=[]), "pinecone") == {"queries": 1}


def test_stream_last_chunk_with_usage_wins():
    proxy = ClientProxy(object(), MagicMock(), "groq")
    chunks = [
        ns(usage=None),
        ns(usage=ns(prompt_tokens=1, completion_tokens=1)),
        ns(usage=ns(prompt_tokens=8, completion_tokens=20)),
        ns(usage=None),
    ]
    assert proxy._extract_stream_tokens(chunks, "groq") == {"input": 8, "output": 20}


def test_stream_ollama_dict_chunks():
    proxy = ClientProxy(object(), MagicMock(), "ollama")
    chunks = [{"done": False}, {"done": True, "prompt_eval_count": 10, "eval_count": 5}]
    assert proxy._extract_stream_tokens(chunks, "ollama") == {"input": 10, "output": 5}


def test_stream_anthropic_events():
    proxy = ClientProxy(object(), MagicMock(), "anthropic")
    chunks = [
        ns(type="message_start", message=ns(usage=ns(input_tokens=25, output_tokens=1))),
        ns(type="content_block_delta", delta=ns(text="Hi")),
        ns(type="message_delta", usage=ns(output_tokens=15)),
        ns(type="message_stop"),
    ]
    assert proxy._extract_stream_tokens(chunks, "anthropic") == {"input": 25, "output": 15}


def test_stream_without_usage_estimates_from_chunks():
    proxy = ClientProxy(object(), MagicMock(), "openai")
    assert proxy._extract_stream_tokens([ns(), ns(), ns()], "openai") == {"input": 0, "output": 3}


def test_model_from_kwargs():
    assert model_from_kwargs({"model": "gpt-4o"}) == "gpt-4o"
    assert model_from_kwargs({"modelId": "anthropic.claude-3-haiku"}) == "anthropic.claude-3-haiku"
    assert model_from_kwargs({"model_id": "meta-llama"}) == "meta-llama"
    assert model_from_kwargs({}) == "unknown"


class FakeBedrockRuntime:
    """Stands in for boto3.client("bedrock-runtime")."""

    __module__ = "botocore.client"

    def __init__(self):
        self.meta = SimpleNamespace(service_model=SimpleNamespace(service_name="bedrock-runtime"))

    def converse(self, modelId, messages):
        return {"output": {}, "usage": {"inputTokens": 30, "outputTokens": 40}}

    def invoke_model(self, modelId, body):
        return {
            "body": b"{}",
            "ResponseMetadata": {
                "HTTPHeaders": {
                    "x-amzn-bedrock-input-token-count": "7",
                    "x-amzn-bedrock-output-token-count": "9",
                }
            },
        }


def test_bedrock_converse_is_tracked_with_model_id():
    ss = StackSense(api_key="test_key", project_id="test")
    ss.tracker.track_call = MagicMock()
    client = ss.monitor(FakeBedrockRuntime())

    client.converse(modelId="anthropic.claude-3-haiku-20240307-v1:0", messages=[])
    client.invoke_model(modelId="meta.llama3-8b-instruct-v1:0", body="{}")

    first, second = [c.kwargs for c in ss.tracker.track_call.call_args_list]
    assert first["provider"] == "bedrock"
    assert first["model"] == "anthropic.claude-3-haiku-20240307-v1:0"
    assert first["tokens"] == {"input": 30, "output": 40}
    assert first["metadata"] == {"method": "converse"}
    assert second["model"] == "meta.llama3-8b-instruct-v1:0"
    assert second["tokens"] == {"input": 7, "output": 9}


class FakeOllama:
    """Stands in for ollama.Client, whose main call is client.chat()."""

    __module__ = "ollama._client"

    def chat(self, model, messages, stream=False):
        return {"message": {"content": "hi"}, "prompt_eval_count": 12, "eval_count": 4}


def test_plain_chat_method_is_wrapped():
    ss = StackSense(api_key="test_key", project_id="test")
    ss.tracker.track_call = MagicMock()
    client = ss.monitor(FakeOllama())

    client.chat(model="llama3.2", messages=[])

    call = ss.tracker.track_call.call_args.kwargs
    assert call["provider"] == "ollama"
    assert call["model"] == "llama3.2"
    assert call["tokens"] == {"input": 12, "output": 4}


def test_openai_compatible_client_reports_real_provider():
    class Completions:
        def create(self, model, messages):
            return ns(usage=ns(prompt_tokens=10, completion_tokens=20))

    client = fake_client(
        "openai._client",
        name="OpenAI",
        base_url="https://openrouter.ai/api/v1",
        chat=ns(completions=Completions()),
    )
    ss = StackSense(api_key="test_key", project_id="test")
    ss.tracker.track_call = MagicMock()

    ss.monitor(client).chat.completions.create(model="openai/gpt-4o", messages=[])

    call = ss.tracker.track_call.call_args.kwargs
    assert call["provider"] == "openrouter"
    assert call["tokens"] == {"input": 10, "output": 20}


def test_litellm_module_completion_is_wrapped():
    litellm = types.ModuleType("litellm")
    litellm.completion = lambda model, messages: ns(usage=ns(prompt_tokens=3, completion_tokens=4))
    ss = StackSense(api_key="test_key", project_id="test")
    ss.tracker.track_call = MagicMock()

    ss.monitor(litellm).completion(model="gpt-4o-mini", messages=[])

    call = ss.tracker.track_call.call_args.kwargs
    assert call["provider"] == "litellm"
    assert call["tokens"] == {"input": 3, "output": 4}
