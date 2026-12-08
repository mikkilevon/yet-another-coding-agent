This is for running the LiteLLM and Ollama on docker on a server or on the local machine. Tested on Ubuntu26


1. Create a `.env` file based on `.env.example` and fill in the values. Then run this command to create LiteLLM master key, salt key and Postgres password. Add these values to .env
    ```bash
    printf 'LITELLM_MASTER_KEY=sk-%s\nLITELLM_SALT_KEY=sk-%s\nPOSTGRES_PASSWORD=%s\n' \
    "$(openssl rand -hex 32)" \
    "$(openssl rand -hex 32)" \
    "$(openssl rand -hex 16)"
    ```

    NOTE:
    ```text
    Back up the salt key with the database

    There is no in-place rotation for LITELLM_SALT_KEY. Regenerating it makes every provider credential already stored in the database unreadable. A pg_dump alone cannot decrypt those keys either: your backup unit is the database dump plus the .env containing the salt key. Store them together. Lose one and the other is useless.
    ``` 

2. Check `litellm_config.yaml` and modify the models as wished. Will be adding configurations to the harness to then match these models.

3. Run the docker-compose

4. Run `docker compose exec ollama ollama pull qwen2.5-coder:7b` or whichever LLM you have chosen to pull it to ollama

5. Login to LiteLLM via <serverIp/dns/localhost>:4000/ui with credentials `admin / <LITELLM_MASTER_KEY set in .env>`

6. Test out your LLMs in the playground.