from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings

engine = create_engine(
    settings.database_url(),
    connect_args={"check_same_thread": False},  # SQLite 供 FastAPI 多线程使用
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragma(dbapi_connection, connection_record):  # noqa: ARG001
    """SQLite 并发配置：WAL 允许读写并发，busy_timeout 避免后台任务与 API 相互锁库。"""
    cur = dbapi_connection.cursor()
    cur.execute("PRAGMA journal_mode=WAL")
    cur.execute("PRAGMA busy_timeout=5000")
    cur.execute("PRAGMA synchronous=NORMAL")
    cur.close()

SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)


def get_db():
    """FastAPI 依赖注入用会话。"""
    db: Session = SessionLocal()
    try:
        yield db
    finally:
        db.close()
