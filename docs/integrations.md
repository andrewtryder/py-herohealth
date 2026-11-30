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