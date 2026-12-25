"""第一步冒烟测试：配置加载、目录创建、数据库建表与增删查闭环。

用法（项目根目录）：
    ./.venv/Scripts/python.exe backend/tests/smoke_test.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # backend 目录

from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import sessionmaker

from app.core.config import PROJECT_ROOT, settings
from app.db.base import Base
from app import models  # noqa: F401  注册全部模型

EXPECTED_TABLES = {"video_source", "analysis_task", "track", "detection"}


def main() -> None:
    print("=== 第一步冒烟测试 ===")
    print("项目根目录:", PROJECT_ROOT)
    for key in ("storage_dir", "video_dir", "result_dir", "model_dir", "db_dir", "db_path"):
        print(f"  {key}: {getattr(settings, key)}")
    print("  配置 device:", settings.device, "| model:", settings.model_path())

    settings.ensure_dirs()
    assert settings.video_dir.is_dir(), "video_dir 未创建"
    assert settings.result_dir.is_dir(), "result_dir 未创建"
    assert settings.model_dir.is_dir(), "model_dir 未创建"
    assert settings.db_dir.is_dir(), "db_dir 未创建"
    print("目录创建 OK")

    # 在临时库上校验表结构，避免污染真实库
    tmp_db = Path(tempfile.mkdtemp(prefix="dzx_smoke_")) / "smoke.db"
    engine = create_engine(f"sqlite:///{tmp_db.as_posix()}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)

    insp = inspect(engine)
    tables = set(insp.get_table_names())
    print("建表:", sorted(tables))
    missing = EXPECTED_TABLES - tables
    if missing:
        raise SystemExit(f"缺少表: {missing}")
    for t in sorted(tables):
        print(f"  {t}: {[c['name'] for c in insp.get_columns(t)]}")

    # 增删查闭环
    Session = sessionmaker(bind=engine)
    s = Session()
    vs = models.VideoSource(name="smoke", source_type="file", path="x.mp4", fps=30.0)
    s.add(vs)
    s.flush()
    task = models.AnalysisTask(video_source_id=vs.id, status="pending")
    s.add(task)
    s.flush()
    s.add(models.Track(task_id=task.id, track_id=1, class_name="person",
                       first_frame=0, last_frame=10, frame_count=11))
    s.add(models.Detection(task_id=task.id, frame_index=0, track_id=1,
                           class_name="person", confidence=0.91, bbox=[1, 2, 3, 4]))
    s.commit()

    det_count = s.query(models.Detection).count()
    track_count = s.query(models.Track).count()
    task_count = s.query(models.AnalysisTask).count()
    vs_count = s.query(models.VideoSource).count()
    s.close()
    assert det_count == 1 and track_count == 1 and task_count == 1 and vs_count == 1, "增查失败"
    print("增删查闭环 OK (video_source=1, analysis_task=1, track=1, detection=1)")

    engine.dispose()  # 释放临时库文件锁，避免清理失败
    shutil.rmtree(tmp_db.parent)
    print("全部通过 PASS")


if __name__ == "__main__":
    main()
