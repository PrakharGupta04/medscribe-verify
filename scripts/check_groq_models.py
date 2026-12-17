import httpx
from backend.app.core.config import settings

if not settings.GROQ_API_KEY:
    print("No GROQ_API_KEY configured.")
else:
    try:
        resp = httpx.get(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": f"Bearer {settings.GROQ_API_KEY}"},
            timeout=10.0,
        )
        if resp.status_code == 200:
            models = [m["id"] for m in resp.json().get("data", [])]
            qwen_models = [m for m in models if "qwen" in m.lower()]
            print("Qwen models on Groq:", qwen_models)
            print("Is qwen/qwen3.8-27b in models?", "qwen/qwen3.8-27b" in models)
            # print all model ids
            print("Total models:", len(models))
        else:
            print("Status code:", resp.status_code, resp.text)
    except Exception as e:
        print("Error:", e)
