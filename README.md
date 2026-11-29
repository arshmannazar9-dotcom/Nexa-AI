# Nexa AI

### Intelligence. Simplified.

Nexa AI is an AI-powered chatbot web application built with Python and Flask. It provides a modern chat interface with local AI integration, conversation management, productivity tools, and file uploads.

> **Project status:** Active development — local application working. Public hosting and production deployment are not yet configured.

## Features

- Modern dark-themed interface with blue accents
- User registration and login
- AI-powered conversations using Ollama
- Local Qwen 2.5 model support
- Multiple AI assistant modes
- Chat history and conversation management
- Create and manage projects
- File upload and document processing
- User settings and preferences
- Admin interface
- SQLite database

## Technology Stack

| Technology | Purpose |
|---|---|
| Python | Backend programming |
| Flask | Web framework |
| HTML & CSS | User interface |
| JavaScript | Frontend interactions |
| SQLite | Local database |
| Ollama | Local AI integration |
| Qwen 2.5 | AI language model |
| Gunicorn | Web server |

## Screenshots

Screenshots will be added here as the project interface is documented.

## Installation

### Requirements

- Windows, Linux, or macOS
- Python 3.10 or newer
- Git
- Ollama

### 1. Clone the repository

```bash
git clone https://github.com/arshmannazar9-dotcom/Nexa-AI.git
cd Nexa-AI
```

### 2. Create a virtual environment

```bash
python -m venv venv
```

Activate it on Windows:

```powershell
.\venv\Scripts\Activate.ps1
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Install and start Ollama

Install Ollama from:

https://ollama.com/

Download the supported model:

```bash
ollama pull qwen2.5:1.5b
```

### 5. Start Nexa AI

```bash
python app.py
```

Open your browser:

http://127.0.0.1:5000

## Configuration

Nexa AI supports environment-based configuration, including:

- `NEXA_SECRET_KEY`
- `OLLAMA_URL`
- `NEXA_MODEL`
- `NEXA_DATABASE_PATH`
- `NEXA_UPLOADS_PATH`

Use `.env.example` as a configuration reference. Never publish real passwords, API keys, or secret values.

## Project Structure

```text
Nexa-AI/
│
├── app.py
├── requirements.txt
├── Procfile
├── README.md
├── .env.example
│
├── static/
│   ├── app.js
│   ├── style.css
│   └── nexa-logo.png
│
├── templates/
│   ├── admin.html
│   ├── auth.html
│   ├── base.html
│   ├── chat.html
│   ├── projects.html
│   ├── settings.html
│   └── tool.html
│
└── uploads/
```

## Future Development

- Cloud AI integration
- Persistent cloud database
- Secure public deployment
- Improved mobile experience
- More AI assistant tools
- Production security improvements

## Important Notes

- The current application is designed for local development.
- Ollama must be running locally for AI responses.
- Publishing this repository does not host the application.
- Public production deployment requires additional database, AI hosting, and security configuration.
- Do not store secrets or personal data in the public repository.

## License

No open-source license has been added yet. All rights remain with the project owner unless a license is added.

---

**Nexa AI — Intelligence. Simplified.**