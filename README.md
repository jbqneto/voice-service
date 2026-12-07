# Voice Studio — MVP 0.2

Self-hosted Pocket TTS studio for a CPU-only VPS. Public playground, private admin dashboard, voice cloning, OpenAI-style speech API and optional outgoing OmniRoute routing. Portuguese UI, English/Portuguese model selection. No GPU or database service required.

## What is implemented

- `/`: public playground, built-in voice allowlist, WAV preview/download. Server inference disabled by default; admin can enable it. External link to a community browser inference demo (not embedded or audited).
- `/admin`: username/password login, generation with local models or configured OmniRoute provider, WAV/MP3, speed adjustment, private voice library, microphone recording or upload, voice deletion, toggle public inference, API example.
- Private `/v1/models`, `/v1/audio/voices`, `/v1/audio/speech`: Bearer authentication with an independent env-defined key. Admin browser login uses an HttpOnly opaque session cookie instead. No API key in frontend code.
- Pocket TTS v4.0.1 Python library, CPU-only PyTorch, one local inference/clone at a time; model loaded lazily, one language retained in memory. Concurrent calls receive 429 instead of forming an unbounded queue. SQLite persists voice metadata, counters and public enable/disable state. Reference audio is temporary; voice state is stored as `.safetensors`, specific to language/model version.
- Public limits: 250 chars/request, 5 requests/client/day, 40 global/day by default, one configured language, only built-in voices, no uploads, no private voices, no OmniRoute. Both successful and failed admitted requests count toward quota. Limits reset at UTC midnight. Proxy IP handling is fail-closed (see below). Public requests cannot reserve priority over an already running job; keep demo disabled for important production workloads.
- 2 vCPU and 3 GB RAM container caps are initial operational limits, not measured requirements. The system may need adjustment based on actual model performance and concurrent VPS workloads.

## 1. Deploy privately first

Clone the `voice-service` repository on your VPS, or extract the ZIP and upload the directory via SCP (replace user/IP; use a non-root account with Docker permissions when practical):

```bash
ssh USER@VPS_IP
git clone https://github.com/jbqneto/voice-service.git
cd voice-service
cp .env.example .env
chmod 600 .env
```

Generate **two different** secrets with `openssl rand -hex 32` (run twice), and fill `ADMIN_USERNAME`, `ADMIN_PASSWORD` and `ADMIN_API_KEY` in `.env`. Never commit `.env`. For cloning, accept the Hugging Face conditions for https://huggingface.co/kyutai/pocket-tts and supply a read token with access in `HF_TOKEN`. Check all model and individual voice terms before public or commercial use. Public preset voices have CC0/CC-BY attribution requirements depending on source; see https://huggingface.co/kyutai/tts-voices (Portuguese reference comes from Common Voice per upstream README; verify its specific terms before public use). The public UI links to the voice catalog; for reuse add any required attribution to the produced content.

For an SSH-only test over plain HTTP, set `SECURE_COOKIE=false` in `.env` temporarily. Keep `PUBLIC_ENABLED=false` initially.

```bash
docker compose up -d --build
docker compose logs -f voice-studio
curl http://127.0.0.1:8085/health
```

From your local machine in another shell:

```bash
ssh -N -L 8085:127.0.0.1:8085 USER@VPS_IP
```

Open http://localhost:8085/admin. First generation downloads model weights; first clone requires approved weights. Check `docker stats` and test both languages and recording. A health status of `ok` means the web app is up, not that weights or cloning permissions have been validated.

## 2. Deploy via existing Traefik (Hostinger Docker Manager)

Create an A record for your chosen subdomain pointing to your VPS. Example: `voice.thedevlab.site` (suggestion, not a configured DNS record). In `.env`, set `VOICE_DOMAIN` accordingly and restore `SECURE_COOKIE=true` before exposing publicly.

Verify the actual network and Traefik resolver/entrypoint:

```bash
docker network ls
docker ps --format '{{.Names}}' | grep -i traefik
```

The Hostinger template uses `traefik-proxy`, `websecure`, `letsencrypt`; change the overlay if your installation differs. Deploy:

```bash
docker compose -f compose.yaml -f compose.traefik.yaml up -d --build
```

Open `https://YOUR_DOMAIN/admin`. The only exposed public entrypoint is Traefik; port 8085 binds to loopback. HTTPS is required for browser microphone access (localhost is an exception). Verify HTTP-to-HTTPS redirects in your Traefik configuration; the overlay only creates a TLS router. Keep admin credentials long and random, consider restricting `/admin` and `/api/admin` to VPN or trusted IPs. Docker labels include body-size and request-rate limits.

Hostinger's Docker Manager can deploy a Git repository/Compose URL, but a build context with Dockerfile and static assets must be present. This ZIP is intentionally not published to GitHub. The terminal deployment works without a repository; to manage it from hPanel, use a dedicated Git repository or an available local project import option. Do not paste only the Compose YAML if the manager cannot access the build context. Do not commit credentials.

### Proxy client quota

`TRUSTED_PROXY_IPS` defaults empty; requests behind Traefik then share one client quota (safe but restrictive). To distinguish visitors, inspect the proxy's actual container IP on its network and set that single address (or a strictly trusted dedicated proxy CIDR) in `.env`:

```bash
docker network inspect traefik-proxy
```

The app ignores forwarded headers unless the direct peer matches this configuration and uses the rightmost untrusted valid address. Ensure Traefik does not trust arbitrary client-forwarded headers; do not trust a network containing untrusted containers. Recheck if the proxy IP changes. Quotas are not proof of identity; distributed abuse still needs edge protection (e.g. CAPTCHA or WAF). The hard daily global cap applies regardless of IP. Enable public generation only after review and monitor resource usage.

## 3. Connect OmniRoute to Voice Studio (incoming routing)

In OmniRoute create a **custom OpenAI-compatible provider**, with API type `audio-speech`, prefix `voice-studio` (if available), and base URL `https://YOUR_DOMAIN/v1`. Use `ADMIN_API_KEY` as the upstream provider's credential. Register local models `pocket-tts-en` and `pocket-tts-pt`. Recent OmniRoute releases support this provider type; installed version and model registration UI need verification. Restrict the provider/models to your own OmniRoute API keys; otherwise any other authorized router user might access your private voices. If custom nodes do not support audio-speech in your version, update or use the direct endpoint instead. Never configure a public route to the private provider.

```bash
curl --fail https://YOUR_DOMAIN/v1/audio/speech \
  -H "Authorization: Bearer $ADMIN_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"model":"pocket-tts-pt","input":"Olá, mundo!","voice":"rafael","response_format":"wav"}' \
  --output speech.wav
```

For a cloned voice, use its UUID from the private library or `GET /v1/audio/voices`, with the model matching its language. Available formats: wav/mp3. Speed 0.5–2 is implemented locally using FFmpeg; text cap is 4000 chars. Response is buffered binary, not streaming or a fully compliant OpenAI service. For lengthy scripts, split paragraphs and concatenate WAV/PCM in the client; do not concatenate WAV headers directly. The synchronous route is not ideal for hour-long narration; persistent job queue and async generation are future work.

After provider setup, test the OmniRoute `/v1/audio/speech` endpoint with its own API key and a model ID like `voice-studio/pocket-tts-pt` (confirm prefix and registered model in your instance). This has not been tested against your installed version.

## 4. Voice Studio → OmniRoute (outgoing routing)

To use a TTS provider already configured in OmniRoute, set in `.env`:

```env
OMNIROUTE_BASE_URL=https://YOUR_OMNIROUTE_DOMAIN/v1
OMNIROUTE_API_KEY=YOUR_ROUTER_KEY
OMNIROUTE_MODELS=provider/your-tts-model
OMNIROUTE_VOICES=alloy
```

Use your actual model and supported voice names; comma-separated allowlists are accepted. Restart the service with `docker compose ... up -d` using the same Compose files. Admin Studio will offer OmniRoute. For automation, `/api/private/omniroute/speech` accepts the same JSON as `/v1/audio/speech` and the private Bearer key. Outgoing requests are never accessible from public playground; texts sent to an external upstream are governed by its privacy terms. Restrict the OmniRoute key to intended models, and **never point outgoing routing at the same Voice Studio provider** (routing loop). No automatic fallback to paid providers. The app rejects mismatched requested WAV/MP3 output; providers may support only some formats or speed options.

## 5. Privacy and maintenance

Voice profiles are private by design; do not publish model state files, backups or database. Volume data is not encrypted at application level. Protect VPS access and backup volumes, remove backups when deleting a voice if necessary. Raw voice recordings are processed in temporary files and not retained intentionally; deletion is not forensic erasure. No public cloning or uploads. The community browser demo is external and not part of this deployment: evaluate its network behavior, model licensing and consent safeguards before adding a first-party public cloning UI. Public terms and applicable privacy law (including GDPR where relevant) must be reviewed before launch. The app is a single-instance MVP, not security-audited or HA. Session tokens expire after 8 hours and are stored only as keyed hashes in SQLite. Logout revokes the token server-side; rotating any of the three admin credentials invalidates existing sessions. Rotate secrets by editing `.env` and recreating containers. Protect the admin with VPN/Traefik auth if appropriate.

## Tests

```bash
pip install fastapi httpx pytest python-multipart
pytest -q
node --check static/admin.js
node --check static/public.js
```

Tests exercise HTTP auth, public quotas, private voice isolation, CSRF, size limit, engine busy response and forwarded header spoofing using mocked inference. They do not download models. Docker image build, real synthesis/cloning, microphone recording on the actual browser and end-to-end OmniRoute integration require a deployment smoke test. Keep public server inference disabled until that passes.

## Research references

- https://github.com/kyutai-labs/pocket-tts (MIT code; model and voice terms separate)
- https://github.com/kyutai-labs/pocket-tts/releases/tag/v4.0.1
- https://github.com/AnnettHolta/Pocket-TTS-WebUI
- https://github.com/nickyg666/hermes-pocket-tts-panel
- https://github.com/KevinAHM/pocket-tts-onnx-export
- https://github.com/HijackHornet/tts_webui_extension.pocket_tts
- https://github.com/dpm63/pocket-tts-timestamped
- https://github.com/cheaper-inference/OmniRoute/blob/release/v3.8.56/docs/reference/OPENAI_COMPATIBILITY.md
- https://www.hostinger.com/support/connecting-multiple-docker-compose-projects-using-traefik-in-hostinger-docker-manager/

Original MVP code, not a fork of those projects. No model weights or third-party source code are bundled.

### Single-admin authentication

Set `ADMIN_USERNAME` (non-empty), `ADMIN_PASSWORD` (at least 12 characters, prefer random 32+), and `ADMIN_API_KEY` (at least 32 characters, distinct from password). Login at `/admin` uses username and password. UI requests use an HttpOnly, SameSite=Strict, Secure session cookie and a CSRF header. Private `/api/admin/*` endpoints accept the same session or a Bearer `ADMIN_API_KEY`; `/v1/*` and `/api/private/*` require the Bearer key, even when logged into the UI. Logout revokes the session. No signup, public API keys, or key management. Optional outgoing `OMNIROUTE_API_KEY` and `HF_TOKEN` are upstream credentials, not admin keys. The public UI uses a narrowly scoped anonymous endpoint, disabled by default; enabling it permits direct anonymous calls subject to the same quotas.
