# SNIP Frontend

React + TypeScript + Vite + Tailwind frontend for the SNIP FastAPI backend.

## Local development

### 1. Start the backend

From the backend project directory:

```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8002
```

Backend Swagger: `http://127.0.0.1:8002/docs`

### 2. Start ngrok

Keep your configured ngrok tunnel running for public short-link redirects and Google OAuth:

```powershell
& "$env:LOCALAPPDATA\Microsoft\WindowsApps\ngrok.ngrok_1g87z0zv29zzc\ngrok.exe" http 8002
```

If the executable path differs, use the path that works on your machine.

### 3. Configure the frontend

The included development `.env` uses:

- `VITE_API_BASE_URL=/api` — browser requests go through the Vite proxy.
- `VITE_BACKEND_TARGET=http://127.0.0.1:8002` — Vite forwards API requests to FastAPI.
- `VITE_SHORT_BASE_URL=https://swipe-flyable-ferocity.ngrok-free.dev` — displayed/copied short URLs use the current ngrok host.

If ngrok gives you a different hostname, update `VITE_SHORT_BASE_URL` to that hostname and restart Vite.

### 4. Start the frontend

From the frontend directory:

```powershell
npm install
npm run dev
```

Open `http://localhost:3000`.

## Integration notes

- API calls use `/api` and are proxied to FastAPI; the browser does not need to call the backend directly for ordinary API requests.
- QR images are fetched from `GET /links/{link_id}/qr` with the user's Bearer token.
- Short-link labels and copied URLs use `VITE_SHORT_BASE_URL`; the helper no longer hardcodes `snip.to`.
- Google OAuth currently starts at `/auth/google/login`. The backend's Google callback must be configured with the ngrok callback URL in Google Cloud and backend `.env`.
- The ngrok hostname is a temporary development hostname, not a production domain. Replace it with a domain you own before production deployment.
- Do not commit `.env` files containing secrets. The frontend `.env` here contains only public Vite configuration.

## Build and tests

```powershell
npm run typecheck
npm run build
npm test
```

## Sessions (cookies, not localStorage)
The API keeps the session in `HttpOnly` cookies (`snip_access`, `snip_refresh`) that page JavaScript cannot read. The only readable cookie is
`snip_csrf`, which `src/api/client.ts` copies into the `X-CSRF-Token` header of every POST/PUT/PATCH/DELETE. Every call also sends
`X-Snip-Client: web`, which is how the API knows to set cookies instead of returning tokens. Sign-out calls `POST /auth/logout`.
Keep `VITE_API_BASE_URL=/api` so the browser stays on one origin (the Vite proxy); a cross-origin API would need CORS with credentials.
If you test over plain http on a non-localhost address, set `COOKIE_SECURE=false` in the API's `.env`.
