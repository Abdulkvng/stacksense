// Mirrors the provider table in the repository README.
export const PROVIDERS = [
  { name: "OpenAI", models: "GPT-4o · o1 · o3 · Embeddings" },
  { name: "Anthropic", models: "Opus 4 · Sonnet 4 · Haiku" },
  { name: "Google", models: "Gemini 2.0 Flash · 1.5 Pro" },
  { name: "Mistral", models: "Large · Small · Codestral" },
  { name: "Cohere", models: "Command R/R+ · Embed v4" },
  { name: "DeepSeek", models: "Chat · Reasoner" },
  { name: "AI21 Labs", models: "Jamba 1.5 Large/Mini" },
  { name: "Together AI", models: "Llama 3.1 · Mixtral" },
  { name: "Groq", models: "Llama 3.3 · Mixtral · Gemma2" },
  { name: "Perplexity", models: "Sonar Pro · Reasoning" },
  { name: "Replicate", models: "Llama · SDXL · any model" },
  { name: "ElevenLabs", models: "Voice models · per-character" },
  { name: "Pinecone", models: "Vector ops · per-query" },
];

// Distinct on a paper background without competing with the coral warning color.
export const PROVIDER_COLORS: Record<string, string> = {
  openai: "#111215",
  anthropic: "#c4733f",
  google: "#d9a400",
  gemini: "#d9a400",
  mistral: "#e8862a",
  cohere: "#7b5cc4",
  deepseek: "#4a63e0",
  ai21: "#c2507e",
  together: "#1f9fb3",
  groq: "#b8487a",
  perplexity: "#1d9e80",
  replicate: "#6b6e75",
  elevenlabs: "#8a8d93",
  pinecone: "#4e9a2e",
};

export const providerColor = (provider: string) =>
  PROVIDER_COLORS[provider?.toLowerCase()] ?? "#7c7c77";

const PROVIDER_NAMES: Record<string, string> = {
  openai: "OpenAI",
  anthropic: "Anthropic",
  google: "Google",
  gemini: "Gemini",
  mistral: "Mistral",
  cohere: "Cohere",
  deepseek: "DeepSeek",
  ai21: "AI21 Labs",
  together: "Together AI",
  groq: "Groq",
  perplexity: "Perplexity",
  replicate: "Replicate",
  elevenlabs: "ElevenLabs",
  pinecone: "Pinecone",
};

export const providerName = (provider: string) => PROVIDER_NAMES[provider?.toLowerCase()] ?? provider;
