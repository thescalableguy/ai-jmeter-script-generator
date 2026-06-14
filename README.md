# ⚡ JMeter Scripting Automator

> AI-powered JMeter load test script generation from HAR or mobile proxy recordings — driven by **LangGraph**, **LangChain**, and a local **Ollama** LLM.

---

## 📋 Table of Contents

- [Overview](#overview)
- [Features](#features)
- [Architecture](#architecture)
- [Project Structure](#project-structure)
- [Prerequisites](#prerequisites)
- [Installation](#installation)
- [Usage](#usage)
  - [Web UI Mode](#web-ui-mode)
  - [CLI Mode](#cli-mode)
- [Supported Input Formats](#supported-input-formats)
- [What Gets Generated](#what-gets-generated)
- [Configuration](#configuration)

---

## Overview

**JMeter Scripting Automator** eliminates the manual effort of creating JMeter load test scripts. Upload a browser HAR file or a Charles Proxy mobile recording session, and the tool will automatically:

1. Parse and filter relevant API traffic
2. Group requests into logical user transactions (via Ollama LLM)
3. Detect and inject correlation extractors for dynamic variables (e.g. session tokens, CSRF tokens)
4. Parameterize user inputs (e.g. credentials, search terms) via CSV Data Set Config
5. Generate a ready-to-run JMeter `.jmx` script with all managers and listeners pre-configured

---

## Features

| Feature | Description |
|---|---|
| 🗂 **HAR Parsing** | Supports standard browser `.har` files (Chrome DevTools, Firefox, etc.) |
| 📱 **Mobile Recording Support** | Parses Charles Proxy session exports (`.chlsj` / `.json`) |
| 🤖 **AI Transaction Grouping** | Ollama LLM groups requests into named `TransactionController` blocks |
| 🔗 **Auto Correlation** | Hybrid scanner + LLM detects dynamic tokens and injects `JSONPostProcessor` / `RegexExtractor` |
| 📝 **Auto Parameterization** | LLM identifies user-input fields and replaces them with `${variable}` references + CSV config |
| 🍪 **Cookie Manager** | Global `CookieManager` (clear each iteration) added automatically |
| 📦 **Header Manager** | Global + per-sampler `HeaderManager` for request-specific headers |
| 📊 **Listeners** | `View Results Tree` and `Summary Report` added to every script |
| 🌐 **Web UI** | FastAPI server with drag-and-drop upload and real-time SSE progress streaming |
| 💻 **CLI Mode** | Run headlessly in pipelines or as a standalone command |

---

## Architecture

```
HAR / Mobile Recording
        │
        ▼
┌─────────────────────────────────────────────────────┐
│                  LangGraph Pipeline                 │
│                                                     │
│  [1] Parse & Normalize  →  Unified HTTP model       │
│  [2] Group Transactions →  Ollama LLM               │
│  [3] Detect Correlations → Scanner + Ollama LLM    │
│  [4] Parameterize Inputs → Ollama LLM               │
│  [5] Build JMX XML      →  Python XML Builder       │
└─────────────────────────────────────────────────────┘
        │
        ▼
   output.jmx  ←→  JMeter 5.5+
```

Progress at every stage is streamed to the Web UI via **Server-Sent Events (SSE)**.

---

## Project Structure

```
ai-scripting-jmeter/
├── main.py                        # CLI & Web server entry point
├── requirements.txt               # Python dependencies
├── mock_session.har               # Sample HAR for testing
│
├── jmeter_generator/
│   ├── __init__.py
│   ├── har_parser.py              # Parses HAR & Charles JSON → unified model
│   ├── correlator.py              # Heuristic scanner for correlation candidates
│   ├── agents.py                  # Ollama LLM prompts (grouping, correlation, params)
│   ├── graph.py                   # LangGraph state machine definition
│   ├── jmx_builder.py             # JMeter JMX XML generator
│   └── web_server.py              # FastAPI routes + SSE streaming
│
└── static/
    ├── index.html                 # Web UI layout
    ├── styles.css                 # Dark glassmorphic styling
    └── app.js                     # SSE client & upload controller
```

---

## Prerequisites

| Requirement | Version | Notes |
|---|---|---|
| Python | 3.10+ | 3.14 recommended |
| Ollama | Latest | Must be running at `http://localhost:11434` |
| Ollama Model | `llama3:latest` or `gemma4:latest` | Pull with `ollama pull llama3` |
| JMeter | 5.5+ | To open generated `.jmx` files |

---

## Installation

```bash
# 1. Clone / navigate to the project
cd ai-scripting-jmeter

# 2. Create and activate virtual environment
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Ensure Ollama is running with a model pulled
ollama pull llama3
```

---

## Usage

### Web UI Mode

Start the FastAPI server and open the browser interface:

```bash
python main.py --web
```

Then open **http://localhost:8000** in your browser.

**Options:**

| Flag | Default | Description |
|---|---|---|
| `--host` | `127.0.0.1` | FastAPI bind address |
| `--port` | `8000` | FastAPI port |

**Workflow in the UI:**
1. Set Ollama endpoint and select LLM model
2. Drag & drop your `.har`, `.json`, or `.chlsj` recording file
3. Click **Generate JMeter Script**
4. Watch real-time pipeline progress and logs
5. Download the generated `.jmx` when complete

---

### CLI Mode

Run directly from the command line:

```bash
python main.py <recording_file> -o <output.jmx> [options]
```

**Examples:**

```bash
# Using a browser HAR file
python main.py session.har -o my_test.jmx

# Using a Charles Proxy JSON export
python main.py charles_session.json -o my_test.jmx

# Using a different Ollama model
python main.py session.har -o my_test.jmx --model gemma4:latest

# Custom Ollama endpoint
python main.py session.har -o my_test.jmx --url http://192.168.1.100:11434
```

**All CLI Flags:**

| Flag | Default | Description |
|---|---|---|
| `recording_file` | *(required)* | Path to `.har`, `.json`, or `.chlsj` file |
| `-o / --output` | `output.jmx` | Output path for the generated JMX |
| `-m / --model` | `llama3:latest` | Ollama model to use |
| `-u / --url` | `http://localhost:11434` | Ollama base URL |
| `--web` | — | Start web server instead of CLI run |

---

## Supported Input Formats

| Format | Extension | Captured From |
|---|---|---|
| Browser HAR | `.har` | Chrome DevTools → Network → Export HAR |
| Charles Proxy Session | `.chlsj` or `.json` | Charles → File → Export Session → JSON |
| Proxyman / Other Proxies | `.json` | Any proxy tool exporting Charles-compatible JSON |

> **Tip for mobile recording:** Configure your Android/iOS device to route traffic through Charles Proxy or Proxyman. Export the session after your user flow is complete.

---

## What Gets Generated

The output `.jmx` follows this JMeter structure:

```
TestPlan
└── ThreadGroup (1 user, 1s ramp-up, 1 loop)
    ├── HTTP Cookie Manager        ← auto-enabled, clears each iteration
    ├── HTTP Header Manager        ← global User-Agent + Accept headers
    ├── CSV Data Set Config        ← only if parameterized fields are found
    ├── TransactionController: 01_Homepage
    │   └── HTTPSamplerProxy: GET /
    │       └── HTTP Header Manager (request-specific)
    ├── TransactionController: 02_Login
    │   └── HTTPSamplerProxy: POST /api/login
    │       ├── HTTP Header Manager
    │       └── JSONPostProcessor: sessionToken   ← auto-correlated
    ├── TransactionController: 03_Profile_View
    │   └── HTTPSamplerProxy: GET /api/user/profile?userId=${userId}
    │       └── HTTP Header Manager (Authorization: Bearer ${sessionToken})
    ├── View Results Tree          ← listener
    └── Summary Report             ← listener
```

---

## Configuration

The tool requires **no config files**. All settings are passed as CLI flags or selected in the Web UI.

To change the default model or Ollama URL permanently, edit the defaults in [main.py](./main.py):

```python
parser.add_argument("-m", "--model", default="llama3:latest", ...)
parser.add_argument("-u", "--url",   default="http://localhost:11434", ...)
```

---

## License

MIT License — free to use, modify, and distribute.
