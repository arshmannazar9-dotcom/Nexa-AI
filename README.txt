# Nexa AI — Complete Project Package

## Included
- Flask web app with local SQLite storage
- Account registration/login and password hashing
- Chat history, search, rename, pin, archive and delete
- Ollama streaming chat and model list
- Assistant modes: General, Writing, Coding, Study, Math, English Tutor, Translator, Research, Creative, Summarizer and Quiz Maker
- Upload and text extraction for PDF, DOCX, TXT, CSV, XLSX and PPTX; image files can be attached but visual analysis needs a vision-capable model
- Projects, settings, custom instructions, export and account deletion
- Basic study, coding and research workspaces
- Voice input using browser speech recognition when supported
- Admin dashboard (first registered account is a normal user; promote an account manually in SQLite if needed)

## Windows setup
1. Install Python 3.11 or newer and Ollama.
2. In Ollama, download a model such as `qwen2.5:1.5b`.
3. Open this folder in VS Code.
4. Open Terminal and run: `py -m pip install -r requirements.txt`
5. Run: `py app.py`
6. Open `http://127.0.0.1:5000`
7. Create an account and start chatting.

Keep Ollama running. Default endpoint is http://127.0.0.1:11434.

## Important honest limitations
This is a complete local-first application foundation, not a turnkey public SaaS. Google OAuth, email verification, password-reset email, live web search, image generation, cloud AI providers, team billing, notifications, production monitoring and production deployment require provider accounts/credentials, secure configuration and additional integration/testing. The Research page explains that live web search is not connected by default. Image files upload, but visual understanding requires a vision model integration. Voice input depends on browser support. Do not expose this development server to the public internet.

## Before online launch
- Set a long random `NEXA_SECRET_KEY` environment variable.
- Disable Flask debug mode (`FLASK_DEBUG=0`).
- Use HTTPS, a production WSGI server, PostgreSQL, secure file storage, backups, CSRF protection, rate limiting, email/OAuth provider configuration, privacy policy and security review.
- Review model licensing, hosting costs and privacy requirements.
