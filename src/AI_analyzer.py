import httpx
import json
import os
from getpass import getpass
from tools import output_path, strip_control_chars, write_new_file

MAX_TOKENS = 16000 #Claude counts its thinking in this limit too


AI_INFOS = {
    "CHATGPT": {
        "url": "https://api.openai.com/v1/chat/completions",
        "model": "gpt-6-luna",
    },
    "CLAUDE": {
        "url": "https://api.anthropic.com/v1/messages",
        "model": "claude-haiku-5-5",
    },
    "GEMINI": {
        "url": "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent",
        "model": "gemini-3.8-flash",
    },
    "MISTRAL": {
        "url": "https://api.mistral.ai/v1/chat/completions",
        "model": "mistral-small-latest",
    },
    "DEEPSEEK": {
        "url": "https://api.deepseek.com/chat/completions",
        "model": "deepseek-flash",
    },
    "GROQ": {
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "model": "openai/gpt-oss-20b",
    },
    "QWEN": {
        "url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1/chat/completions",
        "model": "qwen3.8-flash",
    },
    "GROK": {
        "url": "https://api.x.ai/v1/chat/completions",
        "model": "grok-4.20-0309-non-reasoning",
    },
    "OLLAMA": {
        "url": "http://localhost:11434/v1/chat/completions",
        "model": "llama3:8b",
    }
}

def ask_ai_choice():
    """Invite the user to make his choice between multiple AI models"""
    print("\n[?] Here are all available AI models: ")
    for provider, config in AI_INFOS.items():
        print(f"-{provider} -- {config['model']}") #print all the different providers and the models

    while True:
        provider = input("\n[?] Enter the model you want to use: ").strip().upper()
        if provider in AI_INFOS: #check if the provider really is in the list
            return provider
        print("\n[-] No valid input entered")


def build_request(provider, model, api_key, content):
    """Returns the headers and the body expected by the provider"""
    messages = [{"role": "user", "content": content}]

    if provider == "CLAUDE":
        headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
        return headers, {"model": model, "max_tokens": MAX_TOKENS, "messages": messages}

    if provider == "GEMINI":
        headers = {"x-goog-api-key": api_key} #in a header, so the key never shows up in an URL
        return headers, {"contents": [{"parts": [{"text": content}]}]}

    #the others are OpenAI compatible, and Ollama doesn't need any key
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    return headers, {"model": model, "messages": messages}


def read_answer(provider, body):
    """Extracts the text from the provider's answer"""
    if provider == "CLAUDE":
        #the first blocks can be "thinking" ones, only keep the text
        text = "".join(block["text"] for block in body["content"] if block["type"] == "text")
        truncated = body.get("stop_reason") == "max_tokens"
    elif provider == "GEMINI":
        candidate = body["candidates"][0]
        parts = candidate["content"]["parts"]
        text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
        truncated = candidate.get("finishReason") == "MAX_TOKENS"
    else:
        choice = body["choices"][0]
        text = choice["message"]["content"]
        truncated = choice.get("finish_reason") == "length"

    if not text:
        raise ValueError("the answer contains no text")
    if truncated:
        print("\n[-] Warning: the answer was cut off by the length limit of the model")
        text += "\n\n[Truncated: the model reached its length limit]\n"
    return text


async def send_ai(data, provider):
    """Sending the request to the AI with the API, returns None if it failed"""
    provider = provider.upper()
    config = AI_INFOS[provider]
    api_key = "" if provider == "OLLAMA" else getpass("\n[?] Enter your API key: ").strip()

    prompt = (
        "You are an OSINT expert and a cybersecurity analyst. " #a prompt so send to an AI
        "The following JSON file is the result of a scraping operation with argos.py. "
        "Highlight the site's structure, potential security vulnerabilities, server configurations, "
        "forms, and key insights. Base you result with the JSON file and internet informations. Provide a clean, structured report in English."
    )
    data_str = json.dumps(data, indent=2, ensure_ascii=False)
    full_content = f"{prompt}\nHere is the target you have to analyze\n{data_str}"

    headers, payload = build_request(provider, config["model"], api_key, full_content)

    try:
        async with httpx.AsyncClient(timeout=300) as client: #a report takes much longer than the 5s default
            response = await client.post(config["url"], json=payload, headers=headers)
        print("\n[+] Request sent")

        if response.is_error:
            print(f"\n[-] The API answered {response.status_code}: {response.text[:300]}")
            return None
        return read_answer(provider, response.json())

    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as e:
        print(f"\n[-] Error during sending the request: {type(e).__name__}: {e}")
        return None


def content_saver(content, default_name):
    """Saves the AI's answer without overwriting anything, returns False if nothing was saved"""
    if not content:
        print("\n[-] Nothing to save")
        return False

    answer = input(f"\n[?] Enter the name of the file you save the AI content in (default: {default_name}): ")
    name = os.path.basename(answer.strip())
    if name in ("", ".", ".."):
        name = default_name

    #the answer was paid for: if the chosen name can't be written, fall back to the default one
    for candidate in dict.fromkeys((name, default_name)):
        try:
            path = write_new_file(output_path(candidate), content)
        except (OSError, ValueError) as e:
            print(f"\n[-] Could not save in {candidate!r}: {e}")
            continue
        print(f"\n[+] Content successfully saved in: {path}")
        return True

    print(f"\n[-] Here is the answer so it isn't lost:\n{strip_control_chars(content)}")
    return False
