"""邮件通知：用标准库 smtplib 发送，SMTP 配置来自 config.json（宪法原则 III）。

GitHub Actions 跑在海外服务器，连国内 SMTP（如 smtp.qq.com）偶发
「Connection unexpectedly closed」，因此 _send 内置重试 + 双端口兜底：
- 最多尝试 3 次，465(SSL) 与 587(STARTTLS) 轮换；
- 认证错误（535，授权码错/服务未开）不重试，直接抛出——重试无意义。
"""
import logging
import smtplib
import time
from email.header import Header
from email.mime.text import MIMEText

log = logging.getLogger("mailer")

SEND_ATTEMPTS = 3   # 总尝试次数（两个端口轮换）
RETRY_INTERVAL = 3  # 重试间隔（秒）
SMTP_TIMEOUT = 20   # 单次连接超时（秒）


def _send_once(host: str, port: int, mode: str, user: str,
               password: str, msg: MIMEText, to_addr: str) -> None:
    """按指定端口/模式建立连接并发送，失败抛异常。"""
    if mode == "ssl":
        server = smtplib.SMTP_SSL(host, port, timeout=SMTP_TIMEOUT)
    else:
        server = smtplib.SMTP(host, port, timeout=SMTP_TIMEOUT)
        server.starttls()
    try:
        # 认证失败（授权码错误/服务未开启）在此抛出，错误信息清晰可见
        server.login(user, password)
        server.sendmail(user, [to_addr], msg.as_string())
    finally:
        try:
            server.quit()
        except Exception:
            pass  # 关闭连接失败不影响主流程，忽略


def _send(smtp_config: dict, to_addr: str, subject: str, body: str) -> None:
    """带重试与端口兜底的发送。登录失败（535 等）直接抛出，由调用方处理。"""
    host = smtp_config.get("host")
    port = int(smtp_config.get("port", 465))
    user = smtp_config.get("user")
    password = smtp_config.get("password")

    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = user
    msg["To"] = to_addr

    # 以配置端口为主，另一个常用端口兜底
    if port == 465:
        candidates = [(port, "ssl"), (587, "starttls")]
    else:
        candidates = [(port, "starttls"), (465, "ssl")]

    last_err: Exception = None
    for attempt in range(SEND_ATTEMPTS):
        p, mode = candidates[attempt % len(candidates)]
        try:
            _send_once(host, p, mode, user, password, msg, to_addr)
            if attempt > 0:
                log.info("第 %d 次尝试成功（%s:%s %s）", attempt + 1, host, p, mode)
            return
        except smtplib.SMTPAuthenticationError:
            raise  # 授权码错误/服务未开，重试无意义
        except Exception as e:
            last_err = e
            log.warning(
                "发送失败（第 %d 次，%s:%s %s）: %s", attempt + 1, host, p, mode, e
            )
            if attempt < SEND_ATTEMPTS - 1:
                time.sleep(RETRY_INTERVAL)
    raise last_err


def send_notification(config: dict, up_name: str, title: str, url: str) -> bool:
    """发送一条「up 主更新」通知邮件。成功返回 True，失败抛异常由调用方记录。"""
    body = f"你关注的 up 主「{up_name}」更新了视频：\n\n《{title}》\n{url}\n"
    _send(config.get("smtp", {}), config.get("email"), f"[B站更新] {up_name}：《{title}》", body)
    return True


def send_alert(config: dict, subject: str, body: str) -> None:
    """发送系统提醒邮件（检测异常等），与通知邮件共用发送通道。"""
    _send(config.get("smtp", {}), config.get("email"), subject, body)


def send_test(config: dict) -> None:
    """发送一封测试邮件，验证 SMTP 配置是否正确（FR-011）。"""
    body = "这是一封测试邮件，说明你的 SMTP 配置正确，通知功能可以正常使用。\n\n—— B站 up 主更新通知工具"
    _send(
        config.get("smtp", {}),
        config.get("email"),
        "Feature Specification: B站 up 主更新邮件通知",
        body,
    )
