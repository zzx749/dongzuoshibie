"""视频源服务测试：逐帧读取、帧编号/时间戳、EOF、按时间定位、资源释放。

用法（项目根目录）：
    ./.venv/Scripts/python.exe backend/tests/test_video_source.py <视频路径>
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.video_source import VideoSourceError, open_source, probe_video


def main(video_path: str) -> None:
    print("=== 视频源服务测试 ===")
    meta = probe_video(video_path)
    print("元数据:", meta)

    src = open_source(video_path, "file")
    src.open()
    print("视频源类型:", src.kind)

    total = 0
    first_ts = None
    last_ts = None
    widths = set()
    heights = set()
    while True:
        f = src.read()
        if f is None:
            break
        if total == 0:
            assert f.frame_index == 0, "首帧编号应为 0"
            first_ts = f.timestamp
        assert f.frame_index == total, f"帧编号不连续: {f.frame_index} != {total}"
        assert f.width > 0 and f.height > 0, "帧尺寸异常"
        widths.add(f.width)
        heights.add(f.height)
        last_ts = f.timestamp
        total += 1
    print(f"读取帧数: {total} | 首帧时间戳: {first_ts:.3f}s | 末帧: {last_ts:.3f}s")

    assert total == meta.frame_count, f"帧数与元数据不符 {total} != {meta.frame_count}"
    assert widths == {meta.width}, f"宽度不一致 {widths}"
    assert heights == {meta.height}, f"高度不一致 {heights}"
    assert src.read() is None, "EOF 后 read 应返回 None（不抛错）"

    ok = src.seek(2.0)
    print("seek(2.0) 定位:", ok)
    f = src.read()
    assert f is not None and f.frame_index == 0, "seek 后首帧编号应重置为 0"
    print(f"定位后读取: index={f.frame_index} ts={f.timestamp:.3f}s")

    src.close()
    try:
        src.read()
        raise SystemExit("close 后 read 未报错")
    except VideoSourceError:
        print("close 后 read 正确报错 -> 资源已释放")

    with open_source(video_path, "file") as s2:
        n = 0
        while n < 5:
            if s2.read() is None:
                break
            n += 1
    print("with 上下文读取:", n, "帧，退出后自动释放 OK")
    print("全部通过 PASS")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("用法: test_video_source.py <视频路径>")
    main(sys.argv[1])
