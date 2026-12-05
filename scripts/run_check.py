# -*- coding: utf-8 -*-
"""无头检测脚本：GitHub Actions 定时调用。

职责：读关注列表 → 查 B站新投稿 → 发邮件 → 把状态回写为 JSON 文件
（follows.json / seen.json / history.json，由 Actions 提交回仓库持久化）。

去重规则与原版一致（FR-005 / FR-008 / FR-010）：
- 首次检测某 up 主：当前视频全部记为基线，另推送最新一条验证通道；
- 之后每次：只对 seen.json 中没有的 bvid 发通知；
- 发送失败的视频暂不记入已看，下一轮自动重发，通知不丢失。
- 检测失败（如 cookie 过期）仅在状态翻转的第一轮发一封提醒邮件，恢复后清零。
"""
import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from notifier.bili import BiliClient
from notifier import mailer

log = logging.getLogger("run_check")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# 注意：公开仓的 Actions 日志任何人可读。日志中禁止出现 up 主昵称、视频标题、
# 收件邮箱等隐私信息，UID 一律只打后四位（尾号）用于排障对照。

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SEEN_KEEP_PER_UP = 50   # 每个 up 主最多保留多少条已看记录，防止 seen.json 无限膨胀
HISTORY_KEEP = 100      # history.json 最多保留多少条记录


def load_json(name: str, default):
    path = DATA / name
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as e:
        log.warning("读取 %s 失败（%s），使用默认值", name, e)
        return default


def save_json(name: str, obj) -> None:
    DATA.mkdir(exist_ok=True)
    (DATA / name).write_text(
        json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def diff_videos(seen_map: dict, videos: list) -> tuple:
    """对比已看记录，返回 (待通知视频列表, 是否首次基线)。

    纯函数，方便单元测试。
    """
    if not seen_map:
        # 首次：全部记基线，只推最新一条验证通道
        return ([videos[0]] if videos else [], True)
    new = [v for v in videos if v["bvid"] not in seen_map]
    return (new, False)


def trim_seen(seen_map: dict, keep: int = SEEN_KEEP_PER_UP) -> dict:
    """保留最近 keep 条已看记录（按列表顺序截尾）。"""
    items = list(seen_map.items())
    return dict(items[-keep:])


def build_mail_config() -> dict:
    """从环境变量组装 mailer 所需配置。"""
    return {
        "smtp": {
            # Secrets 未配置时环境变量为空字符串，用 or 兜底而非默认值参数
            "host": os.environ.get("SMTP_HOST") or "smtp.qq.com",
            "port": int(os.environ.get("SMTP_PORT") or 465),
            "user": os.environ.get("SMTP_USER", ""),
            "password": os.environ.get("SMTP_PASS", ""),
        },
        "email": os.environ.get("MAIL_TO", ""),
    }


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def run() -> int:
    doc = load_json("follows.json", {"follows": []})
    follows = doc.get("follows", []) if isinstance(doc, dict) else doc
    seen = load_json("seen.json", {})      # {uid_str: {bvid: {"title":..., "pub":...}}}
    history = load_json("history.json", [])

    if not follows:
        log.info("关注列表为空，无事可做")
        save_json("history.json", history[-HISTORY_KEEP:])
        return 0

    missing = [k for k in ("SMTP_USER", "SMTP_PASS", "MAIL_TO") if not os.environ.get(k)]
    if missing:
        log.error("缺少必需环境变量: %s（请在仓库 Secrets 中配置）", ", ".join(missing))
        return 2

    mail_cfg = build_mail_config()
    client = BiliClient(cookie=os.environ.get("BILI_COOKIE", ""))
    notified = 0

    for up in follows:
        uid = int(up["uid"])
        # 先补齐 up 主昵称（UI 添加时只填了 UID；card 接口匿名可用，不受视频接口风控影响）
        if not up.get("name"):
            try:
                up["name"] = client.get_up_info(uid)["name"]
                log.info("已补齐 UID 尾号 %04d 的昵称", uid % 10000)
            except Exception as e:
                log.warning("获取 UID 尾号 %04d 昵称失败: %s", uid % 10000, e)
                up["name"] = str(uid)

        try:
            videos = client.get_videos(uid)
        except Exception as e:
            log.warning("获取 UID 尾号 %04d 视频失败: %s", uid % 10000, e)
            # 检测失败提醒：仅状态从「正常」翻转为「失败」的第一轮发一封邮件，
            # 连续失败不重复轰炸；恢复后自动回归正常检测
            already_failing = any(
                h.get("uid") == uid and h.get("event") == "检测失败"
                for h in history[-50:]
            )
            history.append({
                "time": _now(), "uid": uid, "name": up.get("name", ""),
                "event": "检测失败", "detail": str(e)[:200], "status": "error",
            })
            if not already_failing:
                try:
                    mailer.send_alert(
                        mail_cfg,
                        "[B站更新] 检测异常提醒",
                        f"获取「{up.get('name', uid)}」({uid}) 视频列表失败：\n\n{e}\n\n"
                        "常见原因：BILI_COOKIE 过期（重新复制 Cookie 到 Secrets 即可）"
                        "或 B站 接口临时故障。\n"
                        "本提醒只在故障开始时发一次；期间的新视频在恢复后下一轮自动补发。",
                    )
                    log.info("已发送检测异常提醒邮件")
                except Exception as me:
                    log.error("发送检测异常提醒失败: %s", me)
            continue

        # 检测成功：清掉该 up 主旧的「检测失败」记录，让上面的「状态翻转」判断重新归零；
        # 否则历史里的旧失败记录会压住提醒，同一个 up 主第二次出故障就永远静默
        history = [h for h in history if not (h.get("uid") == uid and h.get("event") == "检测失败")]

        uid_key = str(uid)
        up_seen = seen.get(uid_key, {})
        new_videos, baseline = diff_videos(up_seen, videos)

        send_failed = set()
        for v in new_videos:
            event = "关注验证" if baseline else "更新通知"
            try:
                mailer.send_notification(mail_cfg, up["name"], v["title"], v["url"])
                status = "success"
                notified += 1
                log.info("%s 已发送（UID 尾号 %04d，收件人已脱敏）", event, uid % 10000)
            except Exception as e:
                status = "failed"
                send_failed.add(v["bvid"])
                log.error("发送 %s 失败（UID 尾号 %04d）: %s", event, uid % 10000, e)
            history.append({
                "time": _now(), "uid": uid, "name": up["name"],
                "event": event, "title": v["title"], "url": v["url"], "status": status,
            })

        # 把本轮拿到的全部视频记入已看（含基线），并截尾防膨胀；
        # 发送失败的暂不记入 —— 下一轮自动重发，通知不丢失
        for v in videos:
            if v["bvid"] in send_failed:
                log.info("有视频发送失败，暂不记入基线，下轮重试（UID 尾号 %04d）", uid % 10000)
                continue
            up_seen[v["bvid"]] = {"title": v["title"][:100], "pub": v.get("pub_date")}
        seen[uid_key] = trim_seen(up_seen)

    save_json("follows.json", {"follows": follows})
    save_json("seen.json", seen)
    save_json("history.json", history[-HISTORY_KEEP:])
    log.info("本轮完成：检测 %d 个 up 主，发送 %d 封通知", len(follows), notified)
    return 0


if __name__ == "__main__":
    sys.exit(run())
