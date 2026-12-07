from redis import Redis
from rq import Worker, Queue
from app.core.config import settings
if __name__=='__main__':
    connection=Redis.from_url(settings.VALKEY_URL)
    Worker([Queue('default',connection=connection),Queue('tryon',connection=connection),Queue('notifications',connection=connection)],connection=connection).work(with_scheduler=True)
