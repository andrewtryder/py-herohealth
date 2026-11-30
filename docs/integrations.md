# Integrations

Home Assistant and other async frameworks can use the synchronous `HeroClient` from a worker executor:

```python
import asyncio
from functools import partial
from herohealth import HeroClient

async def fetch_status():
    loop = asyncio.get_running_loop()

    def read_status():
        with HeroClient(load_dotenv=False, persist_tokens=True) as client:
            client.login()
            return client.user.status()

    return await loop.run_in_executor(None, read_status)
```

Use a private `token_path` per integration instance. Respect rate limits; never retry dispense automatically when the outcome is unknown.

## Downstream compatibility notes

The public [dakahler/ha_herohealth](https://github.com/dakahler/ha_herohealth) custom component currently declares
`requirements: ["aiohttp>=3.8.0"]` only and does not pin this package. That integration was not audited in-tree;
verify its transport and auth assumptions before adopting `herohealth` v0.2.x helpers (`HeroClientConfig`,
injected transports, refresh locking). This repository makes no guarantees about third-party release cadence.