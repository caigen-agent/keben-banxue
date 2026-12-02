# 课本伴学

一个在本机运行的中国学生教材学习与练习 Agent。在线试用：<https://keben-banxue.onrender.com>（免费实例，闲置会休眠，首次打开需等半分钟左右）。教材来自开源项目 [TapXWorld/ChinaTextbook](https://github.com/TapXWorld/ChinaTextbook)，共 2000 多册，覆盖小学、初中、高中和大学。打开网页就能按章节读课本、让 AI 出题、自动批改、收集错题，并查看自己的薄弱知识点。

## 能做什么

- **教材库**：按学段、学科、出版社筛选，含中考真题与答案。
- **按需下载**：教材只在第一次打开时从 GitHub 下载，目录与文字抽取后缓存在本地，之后秒开；拆分 PDF 自动合并。
- **章节阅读**：按课本目录切章，逐页翻看原版页面，可跳转原 PDF。
- **AI 出题**：按章节原文出选择题、填空题、判断题、简答题，先出题再独立作答校验，降低答案错误。
- **智能批改**：客观题精确判定，填空和简答由 AI 按参考答案评分，给出逐题解析。
- **错题本**：错题自动归档，标记「已弄懂」后移出待复习。
- **问老师**：贴着当前章节原文回答，可调用工具读取其他章节，不脱离课本乱讲。
- **知识卡片**：把一节教材整理成要点、例子和易错点。
- **学情统计**：今日练习、连续天数、正确率、薄弱知识点。
- **账号登录**：注册／登录后使用，练习、错题、对话按账号隔离，互相看不到。第一个注册的账号是管理员，负责配置 AI。
- **数据持久**：线上账号、AI 配置和学习记录存在 Postgres，重新部署、休眠、重启都不丢；本机默认用 SQLite。

## 快速开始

```bash
./run.sh
```

首次运行会自动建虚拟环境、装依赖，然后打开 <http://127.0.0.1:8000>。8000 被占用时会自动顺延到下一个空闲端口，以终端输出的地址为准。

也可以手动启动：

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000
```

## 账号

打开网页先注册或登录。用户名 2–20 位，密码至少 6 位。第一个注册的账号是管理员，只有管理员能改 AI 设置；其余账号共用这个模型，但只能看到自己的练习、错题和对话。

公网部署时建议设一个邀请码，只把邀请码发给要用的学生：

```bash
KEBEN_INVITE_CODE='自己设一个邀请码' uvicorn app.main:app --port 8000
```

会话有效期 30 天；改密码后其他设备自动退出。设了环境变量 `DATABASE_URL` 就用 Postgres 存账号、AI 配置和学习记录，不设就用本机 SQLite（`data/study.db`）。

线上用的是 Render 免费 Postgres，创建后 30 天到期，到期前需在 Render 后台升级为付费实例，否则数据库会先停用、宽限期后删除。

## 配置 AI

出题、批改、问答需要一个大模型接口。管理员进入网页「我的 → AI 设置」，选服务商并填 API Key：

| 服务商 | 默认接口 | 默认模型 |
|---|---|---|
| DeepSeek（推荐） | `https://api.deepseek.com` | `deepseek-chat` |
| 通义千问 | 阿里云百炼兼容接口 | `qwen-plus` |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| Claude | `https://api.anthropic.com` | `claude-sonnet-5-5` |
| 本地 Ollama | `http://localhost:11434/v1` | `qwen2.5:7b` |

也可以用环境变量提供 Key，省去写文件：

```bash
export DEEPSEEK_API_KEY=sk-...
```

不配置也能正常浏览、下载、阅读教材，只是出题、批改、问答会提示去设置。

## 临时公网访问

默认只监听本机。临时给别人看时，先设一个访问密码再启动，然后用隧道工具把 8001 端口暴露出去：

```bash
PORT=8001 KEBEN_ACCESS_PASSWORD='自己设一个密码' ./run.sh
ssh -R 80:localhost:8001 nokey@localhost.run
```

隧道工具会打印一个 `https://…` 网址，打开时浏览器会要求输入用户名 `keben` 和上面设的密码。地址随隧道进程存活，关掉终端就失效。账号名可用 `KEBEN_ACCESS_USER` 改。

## 目录结构

```
app/
  main.py      FastAPI 路由
  auth.py      密码哈希与会话令牌
  catalog.py   教材目录检索
  books.py     下载、拆分合并、PDF 抽取、章节切分、页面渲染
  agent.py     出题、校验、批改、问答、知识卡片
  llm.py       OpenAI / Anthropic 兼容调用
  db.py        数据层：本地 SQLite / 线上 Postgres（设 DATABASE_URL），账号、会话、档案、练习、错题、聊天、事件
web/           原生 HTML/CSS/JS，无构建步骤
scripts/
  build_catalog.py  从 GitHub 重建教材目录
data/          目录、教材、抽取结果、页面缓存、学习数据
tests/         pytest
```

教材目录已生成在 `data/catalog.json`。需要更新书单时，在「我的 → 更新教材目录」点一下，或运行：

```bash
.venv/bin/python scripts/build_catalog.py
```

## 测试

```bash
.venv/bin/python -m pytest
```

## 版权与边界

- 教材版权归各原出版单位所有。本工具只提供本地索引和阅读，**仅供个人学习使用，请勿商用或再分发教材文件**。
- 教材仓库无 License，使用时请遵守原项目说明与所在地法律。
- AI 生成的题目和讲解可能有错。重要考试请以课本和老师为准；发现错题可在结果页对照解析。
- 扫描版页面可能抽不出文字，这类章节暂时无法出题，换一章即可。
