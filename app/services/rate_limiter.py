import time
from uuid import UUID

from redis.asyncio import Redis


RATE_LIMIT_WINDOW_SECONDS = 60
RATE_LIMIT_KEY_TTL_SECONDS = 120
_INCREMENT_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return count
"""


async def retry_after_if_limited(
    redis: Redis,
    agent_id: UUID,
    action: str,
    limit: int,
    now: float | None = None,
) -> int | None:
    timestamp = int(time.time() if now is None else now)
    window_number = timestamp // RATE_LIMIT_WINDOW_SECONDS
    key = f"agentverse:api-rate-limit:v1:{agent_id}:{action}:{window_number}"
    count = int(
        await redis.eval(
            _INCREMENT_SCRIPT,
            1,
            key,
            RATE_LIMIT_KEY_TTL_SECONDS,
        )
    )
    if count <= limit:
        return None
    return RATE_LIMIT_WINDOW_SECONDS - timestamp % RATE_LIMIT_WINDOW_SECONDS
