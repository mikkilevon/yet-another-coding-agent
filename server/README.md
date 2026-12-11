This runs LiteLLM, Ollama and the Temporal server on docker, on a server or on the local machine. Tested on Ubuntu 26.

It has three parts:
- **LiteLLM + Ollama**: model access. Port 4000.
- **Temporal**: the workflow server, its web UI and its own Postgres. Ports 7233 (workers and CLI) and 8233 (UI).
- The worker and the CLI do not run here. They run on the developer's machine (see "Developer machine" below).

## Server setup

1. Create a `.env` file based on `.env.example` and fill in the values. Then run this command to create the LiteLLM master key, LiteLLM salt key, and the two Postgres passwords (LiteLLM and Temporal). Add these values to `.env`:
    ```bash
    printf 'LITELLM_MASTER_KEY=sk-%s\nLITELLM_SALT_KEY=sk-%s\nPOSTGRES_PASSWORD=%s\nTEMPORAL_POSTGRES_PASSWORD=%s\n' \
    "$(openssl rand -hex 32)" \
    "$(openssl rand -hex 32)" \
    "$(openssl rand -hex 16)" \
    "$(openssl rand -hex 16)"
    ```

    Also set these in `.env`:
    - `TEMPORAL_VERSION=1.32.3`: the Temporal server and admin-tools image. Both must use the same version.
    - `TEMPORAL_UI_VERSION=2.60.1`: the Temporal web UI.
    - `TEMPORAL_BIND_IP`: this server's LAN address (for example `192.168.1.50`), so your PC can reach the Temporal ports. Use `127.0.0.1` only if everything runs on one machine.
    - `TEMPORAL_NAMESPACE=harness` and `TEMPORAL_RETENTION=7d`: the namespace the agent uses and how long history is kept.

    Check the versions against the [Temporal releases](https://github.com/temporalio/temporal/releases) and the [Docker Hub tags](https://hub.docker.com/r/temporalio/server/tags) before you use them. Do not use `latest`.

    NOTE:
    ```text
    Back up the salt key with the database

    There is no in-place rotation for LITELLM_SALT_KEY. Regenerating it makes every provider credential already stored in the database unreadable. A pg_dump alone cannot decrypt those keys either: your backup unit is the database dump plus the .env containing the salt key. Store them together. Lose one and the other is useless.
    ```

    NOTE:
    ```text
    Set TEMPORAL_POSTGRES_PASSWORD before the first start

    The Temporal database is created with this password the first time it starts. To change it later, change it in Postgres as well, or delete the temporal_postgres_data volume, which deletes all Temporal history.
    ```

2. Check `litellm_config.yaml` and modify the models as wished. Will be adding configurations to the harness to then match these models.

3. Make sure the `dynamicconfig/` folder is next to `docker-compose.yml`. The Temporal server reads `dynamicconfig/docker.yaml` at startup and fails without it. If you copy the files to the server by hand, copy this folder too.

4. Start everything:
    ```bash
    docker compose up -d
    ```
    Temporal starts in this order: `temporal-db`, then `temporal-schema` (creates and upgrades the Temporal databases and exits), then `temporal`, then `temporal-namespace` (creates the namespace and exits), then `temporal-ui`.

5. Run `docker compose exec ollama ollama pull qwen2.5-coder:7b` or whichever LLM you have chosen to pull it to ollama.

6. Login to LiteLLM via <serverIp/dns/localhost>:4000/ui with credentials `admin / <LITELLM_MASTER_KEY set in .env>`.

7. Test out your LLMs in the playground.

## Checking Temporal

- Check the jobs ran: `docker compose ps -a`. `temporal-schema` and `temporal-namespace` should show `Exited (0)`. `temporal` and `temporal-ui` should show `running`.
- If `temporal` restarts or exits, read its log: `docker compose logs temporal`. A missing dynamic config file is the most likely cause (see step 3).
- Open the UI at `http://<TEMPORAL_BIND_IP>:8233`. The `harness` namespace should be listed.
- Check the port from your development machine (PowerShell):
    ```powershell
    Test-NetConnection -ComputerName <TEMPORAL_BIND_IP> -Port 7233
    ```

## Network and security

- Ports 4000, 7233 and 8233 must be reachable from your PC. Allow only your LAN, for example `sudo ufw allow from 192.168.1.0/24 to any port 7233`, and the same for `8233` and `4000`.
- The Temporal ports are published on `TEMPORAL_BIND_IP` only. Do not open them to the internet.
- Temporal OSS has no login on the UI or the gRPC port here, and no TLS. Keep them on a private network or a VPN.
- The Temporal server logs a warning about `--allow-no-auth`. It does not stop the server. It means no authorizer is set.

## Developer machine

The worker and the CLI run on your PC. Set these in the root `.env`:

```
TEMPORAL_ADDRESS=<TEMPORAL_BIND_IP>:7233
TEMPORAL_NAMESPACE=harness
```

Then, from the repo root:

```powershell
invoke worker
```

Leave the worker running. In another terminal, run the agent:

```powershell
invoke agent --task "Fix the failing test in test_cart.py" --dir some-project
```

## Backups

Back up both Postgres databases together with the `.env` file:
- `litellm` (the `postgres_data` volume) and the salt key in `.env`.
- `temporal` and `temporal_visibility` (the `temporal_postgres_data` volume). These hold the history of every workflow. Without them, runs in progress cannot be resumed.
