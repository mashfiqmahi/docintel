import os
from openai import OpenAI


def embed(texts):
    c = OpenAI(api_key=os.environ["LLM_API_KEY"], base_url=os.environ.get("LLM_BASE_URL") or None, timeout=60)
    r = c.embeddings.create(model=os.environ["EMBED_MODEL"], input=texts, dimensions=768)
    return [d.embedding for d in r.data]


def chunks(text, size=1200):
    return [text[i:i + size] for i in range(0, len(text), size)][:40]
