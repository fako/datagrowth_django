# datagrowth_django
A library with utilities to work Datagrowth in conjunction with Django

## Setup

Copy `.env.example` to `.env`:

```bash
cp .env.example .env
```

Then generate a value for `HUMANLOOP_ENCRYPTION_KEY` and paste it into `.env`:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```
