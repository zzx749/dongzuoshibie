from app.db.base import Base
from app.db.session import engine
from app import models  # noqa: F401  导入即注册全部模型


def init_db() -> None:
    """建表（幂等）+ 轻量迁移 + 索引。"""
    Base.metadata.create_all(bind=engine)
    _ensure_column("analysis_task", "device", "device VARCHAR(32)")
    _ensure_column("detection_frame", "track_count", "track_count INTEGER DEFAULT 0")
    _ensure_indexes()


def _ensure_column(table: str, col: str, ddl: str) -> None:
    """幂等补列：列不存在时执行 ALTER TABLE ADD COLUMN。"""
    with engine.connect() as conn:
        rows = conn.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()
        cols = {r[1] for r in rows}
        if col not in cols:
            conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {ddl}")
            conn.commit()


def _ensure_indexes() -> None:
    """常用查询索引（幂等）。"""
    indexes = [
        "CREATE INDEX IF NOT EXISTS ix_detection_task_frame ON detection (task_id, frame_index)",
        "CREATE INDEX IF NOT EXISTS ix_detection_task_track ON detection (task_id, track_id)",
        "CREATE INDEX IF NOT EXISTS ix_detection_frame_task_frame ON detection_frame (task_id, frame_index)",
    ]
    with engine.connect() as conn:
        for ddl in indexes:
            conn.exec_driver_sql(ddl)
        conn.commit()
