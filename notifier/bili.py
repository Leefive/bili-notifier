"""B站公开接口封装：获取 up 主信息与视频列表。

背景：B站对视频列表接口有严格风控。匿名请求（无登录态）会被 -352/-412 拦截。
解决办法：
1. up 主信息走 `x/web-interface/card` 接口（稳定，无需登录）；
2. 视频列表走 `x/space/wbi/arc/search`（需 wbi 签名），强烈建议在 Secrets
   里配置 `BILI_COOKIE`（从浏览器登录 B站 后复制），登录态能大幅降低风控。

wbi 签名算法是公开的：从 nav 接口取两个密钥（img_key/sub_key），按固定顺序
重排得到 mixin_key，再对参数做 MD5 得到 w_rid，随请求一起发送。
"""
import hashlib
import re
import time
import urllib.parse

import requests

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": "https://space.bilibili.com/",
    "Origin": "https://space.bilibili.com",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

_MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35, 27, 43, 5, 49,
    33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13, 37, 48, 7, 16, 24, 55, 40,
    61, 26, 17, 0, 1, 60, 51, 30, 4, 22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11,
    36, 20, 34, 44, 52,
]


class BiliClient:
    def __init__(self, cookie: str = ""):
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        if cookie:
            self.set_cookie(cookie)
        # 先访问首页获取基础 cookie（buvid3 等），降低风控概率
        try:
            self.session.get("https://www.bilibili.com/", timeout=5)
        except requests.RequestException:
            pass

    def set_cookie(self, cookie: str) -> None:
        """设置/更新 B站 cookie。"""
        for item in cookie.split(";"):
            item = item.strip()
            if "=" in item:
                k, v = item.split("=", 1)
                self.session.cookies.set(k, v)

    def _get_mixin_key(self) -> str:
        resp = self.session.get("https://api.bilibili.com/x/web-interface/nav", timeout=10)
        resp.raise_for_status()
        wbi = resp.json()["data"]["wbi_img"]
        img_key = wbi["img_url"].rsplit("/", 1)[1].split(".")[0]
        sub_key = wbi["sub_url"].rsplit("/", 1)[1].split(".")[0]
        raw = img_key + sub_key
        return "".join(raw[i] for i in _MIXIN_KEY_ENC_TAB)[:32]

    def _signed(self, params: dict) -> dict:
        mixin_key = self._get_mixin_key()
        params = dict(params)
        params["wts"] = int(time.time())
        params = dict(sorted(params.items()))
        params = {
            k: "".join(ch for ch in str(v) if ch not in "!'()*")
            for k, v in params.items()
        }
        query = urllib.parse.urlencode(params)
        params["w_rid"] = hashlib.md5((query + mixin_key).encode()).hexdigest()
        return params

    def get_up_info(self, uid: int) -> dict:
        """获取 up 主昵称与头像（走 card 接口，稳定无需登录）。"""
        resp = self.session.get(
            "https://api.bilibili.com/x/web-interface/card", params={"mid": uid}, timeout=10
        )
        data = resp.json()
        if data.get("code") != 0:
            raise ValueError(f"找不到 UID {uid} 对应的 up 主")
        card = data["data"]["card"]
        return {"name": card.get("name", str(uid)), "avatar": card.get("face", "")}

    def get_videos(self, uid: int, count: int = 10) -> list:
        """获取某 up 主最新投稿（按发布时间倒序）。

        若被风控拦截（-352/-412），抛出带说明的异常，提示用户配置 cookie。
        """
        params = self._signed(
            {
                "mid": uid,
                "ps": 30,
                "tid": 0,
                "pn": 1,
                "order": "pubdate",
                "platform": "web",
                "web_location": "1550101",
            }
        )
        resp = self.session.get(
            "https://api.bilibili.com/x/space/wbi/arc/search",
            params=params,
            timeout=10,
        )
        data = resp.json()
        code = data.get("code")
        if code in (-352, -412):
            raise RuntimeError(
                "B站风控拦截（code=%s）。请在仓库 Secrets 配置 BILI_COOKIE"
                "（浏览器登录 B站 后，F12 复制请求头里的 Cookie）。" % code
            )
        if code != 0:
            raise RuntimeError(f"B站接口错误 code={code}: {data.get('message')}")
        vlist = data["data"]["list"]["vlist"]
        videos = []
        for v in vlist[:count]:
            bvid = v["bvid"]
            videos.append(
                {
                    "bvid": bvid,
                    "title": v["title"],
                    "pub_date": v.get("created"),
                    "url": f"https://www.bilibili.com/video/{bvid}",
                }
            )
        return videos


def extract_uid(text: str):
    """从用户输入中提取 UID：支持纯数字、space.bilibili.com/123 链接、短链接。"""
    text = (text or "").strip()
    if not text:
        return None
    if text.isdigit():
        return int(text)
    m = re.search(r"space\.bilibili\.com/(\d+)", text)
    if m:
        return int(m.group(1))
    try:
        resp = requests.get(text, headers=HEADERS, timeout=10, allow_redirects=True)
        m = re.search(r"space\.bilibili\.com/(\d+)", resp.url)
        if m:
            return int(m.group(1))
    except requests.RequestException:
        return None
    return None
