- **`-u, --url`**: URL to scrape (required).
- **`-d, --depth`**: Maximum number of new URLs queued from each page and from its sitemap, on the same site only (default: 10).
- **`--ai_model`**: LLM model that'll analyze the JSON file (choices: `chatgpt`, `claude`, `gemini`, `mistral`, `deepseek`, `groq`, `grok`, `qwen`, `ollama`; no default, Argos asks).
- **`--tor`**: Enable tor proxy and tor circuit rotation.
- **`--proxy`**: Use your own custom proxy configuration for anonymity and a stealthier fingerprint.
- **`-j, --json`**: Filename to save the JSON output (default: `argos_report.json`); the next pages go to `argos_report_2.json`, etc.
- **`-i, --images`**: Directory name to save the images found on the page, created inside `output/` (e.g. `-i images` → `output/images/`).

All generated files (JSON report, `robots.txt`, images) are saved in the `output/` folder, which is ignored by Git.