# Host Engram on a Windows PC

Run the whole stack in Docker inside WSL on an always-on Windows PC, and reach
it from your other devices over Tailscale.

```
your Mac --(Tailscale, real HTTPS certificate)--> WSL :8443
   tailscale serve --> nginx 127.0.0.1:8444 --> django (dashboard, API)
                                            --> mcp    (/mcp)
                                                db, ollama (not published)
```

**60-second summary:** clone in WSL, write `.env`, generate the internal
certificate, `docker compose up`, pull the model, migrate, `tailscale serve`.
Nothing is opened to the LAN and Windows Firewall needs no changes.

## Before you start

- Docker Desktop with WSL integration on for your distro, and an NVIDIA driver
  in Windows (the `ollama` service reserves a GPU).
- Tailscale running **inside WSL**, with MagicDNS and HTTPS Certificates turned
  on in the admin console.
- Docker Desktop set to start at sign-in. It starts only after someone signs in
  to Windows, so engram stays down after a reboot until then.

## Install

Run everything in WSL, not PowerShell.

```bash
git clone https://github.com/jblacketter/engram.git ~/projects/engram
cd ~/projects/engram
mkdir -p ~/.engram/identity      # or clone your identity repo there
./scripts/generate_certs.sh      # used only between Tailscale and nginx
```

Create `.env` (`chmod 600 .env`). Generate each secret with
`openssl rand -hex 32`. Compose refuses to start without the last three.

```ini
DJANGO_SECRET_KEY=<secret>
DJANGO_ALLOWED_HOSTS=localhost,<machine>.<tailnet>.ts.net
ENGRAM_TIME_ZONE=America/Los_Angeles
ENGRAM_HTTPS_PORT=8444
ENGRAM_HTTP_PORT=8081
ENGRAM_PUBLIC_REST_URL=https://<machine>.<tailnet>.ts.net:8443/api
ENGRAM_PUBLIC_MCP_URL=https://<machine>.<tailnet>.ts.net:8443/mcp
POSTGRES_PASSWORD=<secret>
MCP_API_KEY=<secret>
REST_API_KEY=<secret>
```

Keep `localhost` in `DJANGO_ALLOWED_HOSTS`: the health check uses it.

```bash
export COMPOSE_FILE=docker-compose.prod.yml
docker compose up -d --build
docker compose exec ollama ollama pull nomic-embed-text
docker compose exec django python manage.py migrate
docker compose exec django python manage.py createsuperuser   # dashboard sign-in
sudo tailscale serve --bg --https=8443 https+insecure://127.0.0.1:8444
```

Never use `tailscale funnel` here: it would publish engram to the internet.

## Check it

```bash
curl https://<machine>.<tailnet>.ts.net:8443/api/health/   # from another device
docker compose ps                                          # every service healthy
docker compose exec ollama ollama ps                       # model on GPU after a search
```

The dashboard is at the same address. Sign in at `/admin/` first.

## Connect a project

From the engram checkout on your Mac, with SSH access to the PC:

```bash
python3 scripts/connect_project.py ~/projects/my-project \
  --url https://<machine>.<tailnet>.ts.net:8443 --ssh <user>@<machine>
```

This gives Claude Code and Codex one key each, limited to that project's
memories, and points the recall hook at this server. Keys go only into files git
ignores. Run it again safely: a connected project is left alone. Revoke a key
with `manage.py agent_keys revoke <name>`.

## Back up

```bash
crontab -e
17 3 * * * BACKUP_DIR=$HOME/engram-backups BACKUP_KEEP_DAYS=14 $HOME/projects/engram/scripts/backup.sh >> $HOME/engram-backups/backup.log 2>&1
```

Create `~/engram-backups` first. Restore with `scripts/restore.sh <file>`. These
dumps sit on the same disk as the database, so copy them elsewhere now and then.

## Update

```bash
cd ~/projects/engram && scripts/backup.sh && git pull --ff-only
docker compose -f docker-compose.prod.yml up -d --build
docker compose -f docker-compose.prod.yml exec django python manage.py migrate
```

<details>
<summary>Good to know</summary>

- **Identity is read-only here.** Compose mounts `~/.engram/identity` read-only,
  so the dashboard cannot edit it. Edit the files on the host.
- **Scheduled maintenance** (decay, weekly digest) is off unless you add
  `--profile scheduler`.
- **LAN without Tailscale:** set `ENGRAM_BIND=0.0.0.0`, add the PC's address to
  `DJANGO_ALLOWED_HOSTS`, and allow the port in Windows Firewall. Clients will
  see a self-signed certificate.
- **502 from nginx:** a container behind it is down. See `docker compose ps`.

</details>
