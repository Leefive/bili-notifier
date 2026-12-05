# -*- coding: utf-8 -*-
"""run_check 核心逻辑单元测试（不联网）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.run_check import diff_videos, trim_seen

VIDEOS = [
    {"bvid": "BVold3", "title": "第三个", "pub_date": 3, "url": "u3"},
    {"bvid": "BVold2", "title": "第二个", "pub_date": 2, "url": "u2"},
    {"bvid": "BVold1", "title": "第一个", "pub_date": 1, "url": "u1"},
]


def test_first_time_baseline():
    """首次检测：全部记基线，只推最新一条。"""
    new, baseline = diff_videos({}, VIDEOS)
    assert baseline is True
    assert len(new) == 1
    assert new[0]["bvid"] == "BVold3"


def test_first_time_no_videos():
    """首次检测但 up 主没有视频：不推任何东西。"""
    new, baseline = diff_videos({}, [])
    assert baseline is True
    assert new == []


def test_normal_new_video():
    """常规检测：只挑出 seen 里没有的。"""
    seen = {"BVold3": {"title": "第三个", "pub": 3}, "BVold2": {"title": "第二个", "pub": 2}}
    new, baseline = diff_videos(seen, VIDEOS)
    assert baseline is False
    assert [v["bvid"] for v in new] == ["BVold1"]


def test_no_new_video():
    """没有新视频：空列表。"""
    seen = {v["bvid"]: {} for v in VIDEOS}
    new, baseline = diff_videos(seen, VIDEOS)
    assert baseline is False
    assert new == []


def test_trim_seen():
    """截尾：只保留最近 N 条。"""
    seen = {f"BV{i}": {} for i in range(100)}
    trimmed = trim_seen(seen, keep=50)
    assert len(trimmed) == 50
    assert "BV0" not in trimmed and "BV99" in trimmed
