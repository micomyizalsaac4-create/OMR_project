# NESA OMR Results Portal

Flask web portal and OpenCV OMR scanner for QR-identified examination results.

## Run locally

Install dependencies:

```powershell
python -m pip install -r requirements.txt
```

Configure the environment using `.env.example`, then start the portal:

```powershell
python web_app.py
```

Open `http://127.0.0.1:5000`.

## Scan an examination sheet

```powershell
python main.py exam_sheet.png --key B,C,A,D,B --require-qr --save-db
```

The QR payload must contain numeric IDs:

```json
{"candidate_id": 123, "exam_id": 2026}
```

## Security

Passwords and session secrets must be supplied through environment variables. Never commit a real `.env` file or database credential.
