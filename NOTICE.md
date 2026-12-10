# Notices and attribution

MarCom AI was developed as a self-contained addition inside a clone of Microsoft's **mcs-labs** repository
(https://github.com/microsoft/mcs-labs). It applies architectural patterns taught in those labs
(multi-agent orchestration, human-in-the-loop approvals, knowledge grounding, a custom MCP server for
Copilot Studio). No lab content (text, code or assets) from mcs-labs is included in this project.

MarCom AI's own code and documentation are licensed under the MIT License (see `LICENSE`).
The upstream repository is also licensed under the MIT License, reproduced below for attribution:

```
MIT License

Copyright (c) Microsoft Corporation.

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE```

## Third-party services and trademarks

- Microsoft, Copilot Studio, Microsoft Teams, Outlook, Microsoft Graph, Power Automate, Azure and Azure OpenAI are
  trademarks of Microsoft Corporation. Google Gemini is a trademark of Google LLC. Wrike is a trademark of Wrike, Inc.
  Groq is a trademark of Groq, Inc. This project is not affiliated with or endorsed by any of them.
- "Zava", "Tailspin Insurance", "Woodgrove Bank", "Fabrikam", "Contoso", "Northwind" and "Litware" are fictional names.
- `knowledge/financial-promotions-policy.md` is a fictional, illustrative standard. It is not legal advice and does not
  reproduce any regulator's rules.

## Python dependencies

FastAPI (MIT), Uvicorn (BSD-3-Clause), httpx (BSD-3-Clause), python-multipart (Apache-2.0), pytest (MIT),
Playwright for Python (Apache-2.0). See each project for its full license.
