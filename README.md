# B站 up 主更新通知（GitHub Actions 版）

关注 B站 up 主，每 10 分钟自动检测新投稿，发现新视频发邮件通知。
本版本专为 **GitHub 免费托管**改造：网页控制台 + 定时检测 + 状态存储，全部跑在 GitHub 上，零服务器、零费用（公开仓库）。

原版（Flask 常驻服务版）来自 Spec Kit 项目，核心模块 `bili.py` / `mailer.py` 原样复用。

> **定时触发现由 cron-job.org 外部驱动**（2026-12-05 上线）：GitHub 自带的 schedule 定时器实测全天零触发（重新挂号无效），故改用外部服务按秒表按按钮，见下文「定时触发：cron-job.org 外部闹钟」。

## 架构

```
cron-job.org（外部闹钟，每 10 分钟）   POST 调 GitHub dispatches API
        │  凭专用 fine-grained 令牌（仅 Actions: RW）
        ▼
web/index.html                控制台页面（本地打开或任意静态托管均可）
        │  读写 data/*.json（走 GitHub Contents API，凭你的 PAT）
        ▼
data/follows.json             关注列表   [{uid, name, added_at}]
data/seen.json                已看记录   {uid: {bvid: {...}}}，去重用
data/history.json             检测/通知历史（UI 展示用）
        │  每次运行读取
        ▼
.github/workflows/check.yml   触发入口（workflow_dispatch；schedule 仅作后备）
scripts/run_check.py          查 B站 → 发邮件 → 回写 data/（自动 commit 回仓库）
```

## 部署步骤（约 10 分钟，全程浏览器操作即可）

### 第 1 步：创建仓库并上传代码

1. 登录 GitHub → 右上角 + → **New repository**
2. 名称随意（如 `bili-notifier`），选 **Public**，不要勾选任何初始化选项 → Create
3. 仓库页面点 **uploading an existing file**，把本项目所有文件（含 `.github` 隐藏文件夹）
   整体拖进去 → Commit changes
   > 用 git 命令的话：`git clone https://github.com/<你>/<仓库名>.git` → 把文件拷进去 → `git add . && git commit -m init && git push`

### 第 2 步：配置密钥（Secrets）

仓库页面 → Settings → Secrets and variables → **Actions** → New repository secret，
逐个添加：

| Secret 名称 | 值 | 必填 |
|---|---|---|
| `SMTP_USER` | 发件邮箱（如 63******@qq.com） | ✅ |
| `SMTP_PASS` | 该邮箱的 SMTP 授权码（不是登录密码） | ✅ |
| `MAIL_TO` | 收通知的邮箱（如 lee*******@outlook.com） | ✅ |
| `BILI_COOKIE` | B站登录 cookie（浏览器 F12 → Network → api.bilibili.com 请求头复制） | 强烈建议 |

> 不配 `BILI_COOKIE` 时，up 主昵称仍能获取，但视频检测大概率被 B站风控拦截（-352/-412）。
> cookie 一般一两个月过期，过期后重复上述最后一步更新即可。

### 第 3 步：跑一次验证

1. 仓库 → **Actions** 标签 → 左侧「B站更新检测」→ **Run workflow** → 运行
2. 点进去看日志：`本轮完成：检测 0 个 up 主` 说明链路通了（此时还没有关注任何人）

### 第 4 步：添加关注

1. 生成 PAT：GitHub 头像 → Settings → Developer settings → Personal access tokens →
   **Fine-grained tokens** → Generate new token：
   - Repository access：Only select repositories → 选本仓库
   - Permissions → Repository permissions → **Contents: Read and write**
2. 把本项目的 `web/index.html` 下载到本地，**双击打开**（私有仓库也适用，无需托管）
3. 填入 `用户名/仓库名` 和 PAT → 保存 → 「关注管理」里输入 UID 添加
4. ≤10 分钟后收到「关注验证」邮件（最新一条视频），之后有更新自动通知

## 定时触发：cron-job.org 外部闹钟（2026-12-05 上线）

**背景**：check.yml 里的 GitHub schedule（`*/10 * * * *`）连续多日全天零触发（含删除后重新挂号），属于 GitHub 已知的老毛病（高负载时段 schedule 大面积延迟甚至跳过）。改用第三方免费服务 cron-job.org 从外部「按按钮」，不再依赖 GitHub 的闹钟。

### 1. 建专用令牌（一次性）

GitHub → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token：

| 项 | 填什么 |
|---|---|
| Name | `cronjob-dispatch` |
| Expiration | 90 days（到期 GitHub 发邮件提醒换新） |
| Repository access | Only select repositories → 只勾 `bili-notifier` |
| Permissions | **Actions: Read and write**，其余全部 No access（尤其不开 Contents——泄露最多被人代按检测按钮，读不了代码改不了文件） |

生成后立即复制，令牌只显示一次。

### 2. 配 cron-job.org

1. https://cron-job.org 注册（用收通知的邮箱，失败告警才发得到）；登录 → CRONJOBS → **CREATE CRONJOB**
2. COMMON：Title 随意（`bili-notifier`）；URL 填：
   ```
   https://api.github.com/repos/<用户名>/bili-notifier/actions/workflows/check.yml/dispatches
   ```
   Schedule 选 Custom → **Every 10 minutes**；时区确认 Asia/Shanghai
3. ADVANCED：
   - Request method：**POST**
   - Headers 加三行：
     | Key | Value |
     |---|---|
     | `Authorization` | `Bearer <第1步的令牌>`（Bearer 后一个半角空格，令牌务必完整粘贴） |
     | `Accept` | `application/vnd.github+json` |
     | `Content-Type` | `application/json` |
   - Request body：`{"ref":"main"}`
   - 勾上 Save responses in job history（出问题留存原始回应）
4. NOTIFICATIONS：勾 **Failure**（任务失败 → 告警邮件，与 GitHub Actions 自己的失败邮件双保险）
5. SAVE → 拨 **Enable job** 开关 → TEST RUN 验证

### 3. 验收

- TEST RUN 状态码 **204**（正文空白属正常）＝ GitHub 已接令
- 仓库 Actions 页立刻多一条 `workflow_dispatch` 运行
- 之后每个整 10 分钟自动一条，无需人工

> **踩坑实录（2026-12-05 首配 401，两轮修复）**：
>
> 1. **症状**：TEST RUN 报 `401 Unauthorized`。判别口诀：**401＝认证失败**（GitHub 没认出令牌），**403＝权限不足**（令牌认出来了但权限不够）——所以 401 不去查仓库勾选，先查令牌本身。
> 2. **取证**：展开 Header 输入框逐字符检查，发现两处问题——值尾部混入一个杂字符，且令牌明显偏短。fine-grained 令牌的标准长度：`github_pat_` + 22 字符 + `_` + 59 字符，共 93 字符；对照可见第二段只有 12 字符就断了，即复制粘贴时尾部截断。
> 3. **修复**：把整行 Authorization 删掉重加——`Bearer ` 手敲（半角，末尾恰好一个半角空格），令牌回 GitHub 页面用**复制按钮**重新复制（页面已看不到完整令牌的就 Regenerate 换新）粘贴后不再碰键盘，防输入法混入。SAVE → TEST RUN。
> 4. **确认**：状态码 **204**，且响应头出现 `x-accepted-github-permissions: actions=write`＝GitHub 收货确认，权限对得上。
>
> 经验小结：401 查令牌（截断/杂字符/缺 `Bearer ` 前缀/空格全角）、403 查权限（仓库勾选＋Actions RW）；响应头是 GitHub 给的「权限回执」，比状态码多一层信息。

## 改检测频率

改 **cron-job.org** 任务的 Schedule（网页上点开 bili-notifier 任务 → COMMON → Minutes 改成 Every 5/15/30 minutes）——这是现在真正的触发源。

`check.yml` 里的 schedule 已退居后备（GitHub schedule 本来就没触发过，两路同时开也不会双跑），想一起改的话同样在网页上铅笔图标编辑 cron 行：

```yaml
- cron: "*/10 * * * *"   # 每10分钟；改 */15 = 每15分钟，*/30 = 每30分钟
```

## 常见问题

| 现象 | 处理 |
|---|---|
| 日志出现 `B站风控拦截（code=-352/-412）` | 更新 `BILI_COOKIE` Secret |
| 邮件发送失败（535） | 授权码错误或 SMTP 服务未开启，去邮箱设置重新生成授权码 |
| Actions 突然不跑了 | 仓库 60 天无活动会被 GitHub 暂停定时任务；回 Actions 手动 Run workflow 一次即恢复 |
| UI 页面读取失败 401 | PAT 过期或权限不足，重新生成（注意 Contents 要 Read and write） |
| Actions 页没有定时运行了 | cron-job.org 任务被停用/账号休眠 → 登录 cron-job.org 查看任务开关和 HISTORY；令牌 90 天到期 → 换新令牌后更新 Header |
| cron-job.org TEST RUN 报 401 | Header 里令牌粘贴截断/杂字符/少了 `Bearer ` → 删行重贴；报 403 → 检查令牌勾选仓库与 Actions: RW 权限 |
| 想停掉 | Actions 页面选中工作流 → 右上 `···` → Disable workflow；或直接删仓库；cron-job.org 里删任务 |

## 运行测试

```bash
python -m pytest tests/ -q
```
