r"""Verify the Azure OpenAI settings in .env with ONE small request (a few dozen tokens).

Usage:  .venv\Scripts\python scripts\check_azure_openai.py
Prints the (masked) configuration, then the outcome with a fix hint on failure.
"""
from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config, llm  # noqa: E402  (loads .env)


def main() -> int:
    s = config.settings
    print("Azure OpenAI configuration (.env):")
    print(f"  AZURE_OPENAI_ENDPOINT    = {s.aoai_endpoint or '(missing)'}")
    print(f"  AZURE_OPENAI_API_KEY     = {('*' * 8 + s.aoai_key[-4:]) if s.aoai_key else '(missing)'}")
    print(f"  AZURE_OPENAI_DEPLOYMENT  = {s.aoai_deployment or '(missing)'}")
    print(f"  AZURE_OPENAI_API_VERSION = {s.aoai_api_version}")
    if not s.aoai_enabled:
        print("\nNOT CONFIGURED: fill in the three missing values in marcom-ai/.env (see .env.example).")
        return 2
    if not re.match(r"^https://[a-z0-9-]+\.(openai\.azure\.com|cognitiveservices\.azure\.com|services\.ai\.azure\.com)/?$",
                    s.aoai_endpoint, re.I):
        print("\nWARNING: endpoint usually looks like https://<resource-name>.openai.azure.com/ "
              "(no '/openai/deployments/...' path). Trying anyway.")
    result = asyncio.run(llm.chat_json('Reply with the JSON object {"ok": true}.', "ping", temperature=0))
    st = llm.status()
    if result is not None:
        extra = " (reasoning model detected: temperature omitted automatically)" if st["omit_temperature"] else ""
        print(f"\nSUCCESS: deployment answered {result}{extra}.")
        print("Restart the server; the sidebar chip will read 'Azure OpenAI live'.")
        return 0
    print(f"\nFAILED: {st['last_error']}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
