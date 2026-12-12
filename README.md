# Perseus AutoTools - 珀尔修斯 AT

<p align="center">
  <img src="sources/icon.jpeg" alt="PerseusAT" width="200">
</p>

<p align="center">
  <a href="https://deepwiki.com/lajiovo/PerseusAutoScript"><img src="https://deepwiki.com/badge.svg" alt="DeepWiki"></a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.14-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/github/license/lajiovo/PerseusAutoScript?style=flat-square&label=License&color=2ea44f" alt="License">
  <img src="https://img.shields.io/github/stars/lajiovo/PerseusAutoScript?style=flat-square&label=Stars&color=ffcc00" alt="Stars">
  <img src="https://img.shields.io/github/forks/lajiovo/PerseusAutoScript?style=flat-square&label=Forks&color=58a6ff" alt="Forks">
  <img src="https://img.shields.io/github/issues/lajiovo/PerseusAutoScript?style=flat-square&label=Issues&color=f85149" alt="Issues">
</p>

<p align="center">
  <img src="https://img.shields.io/github/last-commit/lajiovo/PerseusAutoScript?style=flat-square&label=Last%20Commit&color=8b949e" alt="Last Commit">
  <img src="https://img.shields.io/github/commit-activity/m/lajiovo/PerseusAutoScript?style=flat-square&label=Commit%20Activity&color=8957e5" alt="Commit Activity">
  <img src="https://img.shields.io/github/repo-size/lajiovo/PerseusAutoScript?style=flat-square&label=Repo%20Size&color=orange" alt="Repo Size">
  <img src="https://img.shields.io/github/languages/top/lajiovo/PerseusAutoScript?style=flat-square&label=Top%20Language&color=3776AB" alt="Top Language">
</p>

<p align="center">
  <img src="https://img.shields.io/github/contributors/lajiovo/PerseusAutoScript?style=flat-square&label=Contributors&color=00b4d8" alt="Contributors">
  <img src="https://img.shields.io/github/issues-pr/lajiovo/PerseusAutoScript?style=flat-square&label=Pull%20Requests&color=ffb703" alt="Pull Requests">
  <img src="https://img.shields.io/github/issues-pr-closed/lajiovo/PerseusAutoScript?style=flat-square&label=PRs%20Closed&color=2ea44f" alt="Closed Pull Requests">
</p>

---

## ⚙️ 核心功能详解

### 1. 🎮 游戏自动化运维 (AzurPilot & MuMu)
针对《碧蓝航线》自动化工具 AzurPilot (Alas) 与 MuMu 模拟器深度定制的监控系统：
*   🙈 **静默运行**：自动隐藏各窗口
    *   **暴力隐藏**: `win32gui.ShowWindow(hwnd, win32con.SW_HIDE)`等措施
    *   **OCR**: 基于OCR的自动处理AzurPilot启动器更新提示
    *   **自动最小化**: 基于相对位置的Webview窗口的最小化按钮点击 
*   🔄 **自愈流程**：自动定时检查
    *   **定时任务**: 支持定时启动，临时运行，周期运行等
    *   **窗口隐藏**: 定期检查是否窗口重新弹出
    *   **状态更新**: 使用浏览器检查后台等是否异常
*   🌐 **网页操作**：基于Playwright实现对其Webui的控制与数据抓取
*   📲 **Push代收**：
    *   **信息解析**：解析红尖尖委托、行动力等消息
    *   **异常处理**：收到报错消息时重启游戏
    *   **多端推送**：同步推送到BarkApp及QQ群
    *   **日志附件**: 错误消息自动附上日志再推送
*   📁 **网页后端**：可在网页后端控制进程，监视运行状态与资源任务信息

### 2. 🤖 QBot
基于 `botpy` 实现的深度交互机器人，集成在 [`QBot/`](QBot/) 目录下：
*   💬 **单聊群聊**：支持群聊与私聊模式
*   🤖 **AI养鱼**:
    *   **自定义**：支持自定义人设
    *   **功能开关**：支持总开关、群聊私聊分开关
    *   **统计信息**：支持上下文、token用量查询
    *   **无感聊天**：接管全量聊天消息
*   🧩 **插件拓展**：支持自定义插件，将自动导入
*   📜 **管理员远程控制**：
    *   **系统监控**：查看统计信息、运行状态
    *   **进程管理**：指令控制主服务
    *   **内网穿透**：开启内网穿透隧道远程访问
*   🖼️ **日志查看**：支持远程查看日志，支持翻页，支持游戏截图
*   🎮 **附加玩法**：内置钓鱼、拆弹专家、21 点、算术 24 点、战力排行榜等养成与互动玩法
*   🖥️ **网页后端**：提供带密码验证的 WebUI 管理后台，可以收发消息，支持备注
*   🔌 **云崽 Bot 接入**：支持基于 `WebSocket` 与 `OneBot v11` 协议链接云崽 Bot（Yunzai-bot），并支持 `phi-plugin` 等插件扩展 (已弃坑)

### 3. 📚 轻小说管理 (LK & iNovel)
*   🕵️ **轻之国度爬虫**：
    *   **常规模拟**：基于 Playwright 逐卷逐章爬取，支持棍木
    *   **断点缓存**：支持断点续爬，也支持只读本地缓存
    *   **插图处理**：自动下载补齐插图
    *   **EPUB生成**：自动打包成epub
    *   **TKgui**：提供独立的Tkinter GUI桌面程序进行可视化管理
*   📖 **哔哩轻小说 & [iNovel](https://github.com/yjl9903/lnovel)**：
    *   **资源下载**：解析哔哩轻小说链接，并从iNovel站获取资源
    *   **XML解析缓存**：自动解析 `feed.xml` ，并识别解析分卷
    *   **插图处理**：自动下载补齐插图
    *   **EPUB生成**：自动打包成epub
    *   **TKgui**：提供独立的Tkinter GUI桌面程序进行可视化管理
    *   **WEBui**：提供的后端网页入口进行可视化管理
*   📖 **Rar转Epub**：(特殊用法)
    *   **自动解压**：支持rar解压，解压后将自动销毁缓存
    *   **解析正文**：支持压缩包内的txt和docx作为正文，自动分章
    *   **导入插图**：支持读取压缩包内的插图并导入epub

### 4. 🛠️ 百宝箱工具集 (Addition)
*   🌐 **完整网页后端**：自带导航网页 [`index.html`](main/webassets/index.html) ，快捷跳转各板块
*   📻 **实时日志**：网页后端实时查看各进程日志
*   🛡️ **管理员提权**：校验管理员权限
*   📈 **统计信息**：从Push处理次数到运行时长统计等
*   🌐 **Cpolar内网穿透**：一键启动 HTTP 隧道，自动关停保护
*   🎵 **MusicDL控制**：
    *   **局域网内访问**：基于端口重用与双向流量透传
    *   **自动隐藏**：自动隐藏Webview窗口
*   🎬 **FFmpeg音乐加工**：自动将 MP3 转换为 64k 低比特率版本，并抹除冗余元数据标签
*   🍎 **Pgrjz签到**：针对水果软件站的 Playwright 模拟Webapp登录与每日签到任务
*   🌐 **棍木浏览器**：地理位置伪装、剪切板穿透的独立棍木浏览器（已废弃）
*   📃 **在线剪切板**：内置网页实现在局域网内文件互传

---

## 📁 项目目录结构

<details>
<summary>点击展开：</summary>

```
Perseus/
├── 南北绿豆
```

</details>

---

## 🚀 安装与启动教程 （必看）

### 1. 依赖包安装
本项目基于 Python 3.10+ 开发，核心依赖包括 `Flask`, `playwright`, `botpy` 等等。
```bash
# 安装 Python 依赖包
pip install aiohttp botpy beautifulsoup4 ebooklib flask opencc playwright psutil pynput requests urllib3 pywin32 patool pillow python-docx pyautogui pytesseract tomlkit tomli
```

#### 安装Tesseract
1. 在官网 [`https://github.com/UB-Mannheim/tesseract/wiki`](https://github.com/UB-Mannheim/tesseract/wiki)下载安装Tesseract
2. 在`C:\Program Files\Tesseract-OCR\tessdata`或你的安装目录中手动下载
```
https://github.com/tesseract-ocr/tessdata/raw/main/eng.traineddata
```

#### 安装 Playwright 浏览器内核
```
playwright install chromium
```

### 2. 配置文件初始化
1.   将 [`main/config.example.yaml`](main/config.example.yaml) 复制并重命名为 `config.yaml`，按需填入模拟器路径、Bark Key、Token 等。
2.   将 [`main/auth.example.json`](main/auth.example.json) 复制并重命名为 `auth.json`，在指示位置`azurpilot.access-password` 填入Webui访问密码。
3.   将 [`QBot/key.example.json`](QBot/key.example.json) 复制并重命名为 `key.json`，填入自定义密码。
4.   将 [`Begin.example.bat`](Begin.example.bat) 复制并重命名为 `Begin.bat`，修改填入绝对路径。

### 3. AzurPilot配置
*   在 错误推送设置、大世界推送设置 等当中填入
```
provider: bark
key: http://127.0.0.1:25566/push
```

### 4. PRGJZ配置(可选)
*   使用python运行[`main/zPgrjzLogin.py`](main/zPgrjzLogin.py)，登录账户再关闭浏览器，登录信息就会保存到`pgrjzauth.json`。

### 5. 加入系统自动化(可选)

<details>
<summary>点击展开：</summary>

1. **打开任务计划程序**
* 按下 `Win + R` 键，输入 `taskschd.msc` 并回车。

2. **创建基本任务**
* 在右侧操作面板点击 **“创建基本任务...”**。
* **名称**：填写自定义任务名称（如 `PerseusAutoRun`）。

3. **设置触发器 (何时运行)**
* 根据需求选择触发时机：
* **计算机启动时**：系统开机即运行（无需用户登录）。
* **当前用户登录时**：用户进入桌面时运行。
* **定时 (每天/每周)**：指定每日固定时间段运行。

4. **设置操作 (执行内容)**
* 选择 **“启动程序”**。
* **程序或脚本**：选择[`begin.vbs`](begin.vbs)


5. **完成并启用**
* 勾选 “完成时打开此任务的属性对话框”。
* 在属性界面的“常规”选项卡中，按需勾选 **“使用最高权限运行”**（如需管理员权限）。

</details>

### 6. 主服务多级启动入口
Perseus 提供了优雅的多级防闪退、静默挂载启动链：
1.  （推荐）**一级启动入口 [`begin.vbs`](begin.vbs)**：推荐日常双击使用的无窗口 VBS 脚本。它会自动检测后端 25566 端口，若未运行则自动调用权限提权并拉起批处理脚本。
2.  **二级启动入口 [`Begin.bat`](Begin.bat)**：负责初始化环境变量并调用 Python 后端。
3.  **三级启动入口 [`begin.pyw`](begin.pyw)**：通用 Python 入口，自动加载 [`zOnepush.py`](main/zOnepush.py) 。

### 7. QBot配置
关于如何获取我的ID和机器人ID并填入配置
1.  填入appid和appsecret并正常启动QBot
2.  给机器人设置全量消息
3.  @机器人并发送该消息
4.  在`QBot/log/app.log`找到最新一条日志，大致如下
```
2026-10-01 21:19:59,305 - [INFO] - root - [on_group_message_create] 群消息 | 群ID: DR61C959404C5BS6GB3NBFFB3CD4677E | 发送者: 3A777891DA3G1BM2OP136620HAAF89A | 内容: <@G1BM2OP13669U777891DA320HAAF89A>
```
5.  设置初始主人后，发送`#op help`获取指令菜单

### 8. 可独立模块
这些代码可以直接运行，也就是复制下来就能用

支持列表如下：
1. [`main/zLK.py`](main/zLK.py) - 稳定入口,tkinter
<details>
<summary>⭐ 食用方法：</summary>

1. 在`config.yaml`填好proxy地址
2. 用 python 直接运行[`main/zLK.py`](main/zLK.py)
3. 输入`Book ID`，即书籍页链接`https://www.lightnovel.fun/cn/book/{book_id}`中的book_id部分
4. `仅纯缓存提取`开启后将不再联网爬取，一般是爬了一半想提前导出时才用
5. `仅补齐/重载图片`开启后跳过章节内容爬取，仅读取缓存中的插图链接并下载补齐
6. `不下载图片`千万不要打开，会导致缓存损坏⚠
7. `繁体转简体`字面意思
8. `无头模式`是否弹出浏览器窗口
9. 点击`开始处理/下载`开始任务
10. 在`main/Novels`文件夹收获你的小说
11. （可选）清空`main/lkcache`文件夹中的缓存
12. 支持断点衔接，可以随时关闭进程喵


</details>

2. [`main/ziNovel.py`](main/ziNovel.py) - 备选入口,tkinter
3. [`main/zBNP.py`](main/zBNP.py) - 稳定方法,tkinter

### 9. 云崽接入
该功能稳定性差，教程略

---

## 🧩 插件拓展

* 详见[`plugin/example`](plugin/example)

---

## 📖 使用说明与访问地址

### 本地控制台的WebUI
*   **主服务后台**：`http://localhost:25566/main/`
*   **QBot后台**：`http://localhost:25567/bot`

---

## ❤ 依赖与相关项目 (Dependencies & Related Projects)

| 依赖/相关项目 | 说明 |
| --- | --- |
| [AzurPilot](https://github.com/wess09/AzurPilot) | 碧蓝航线自动化辅助工具 |
| [botpy](https://github.com/tencent-connect/botpy) | 基于机器人开放平台API实现的机器人框架 |
| [Go Music DL](https://github.com/guohuiyuan/go-music-dl) | 一个音乐搜索与下载工具 |
| [TRSS-Yunzai](https://github.com/TimeRainStarSky/Yunzai) | Yunzai 应用端 |
| [lnovel](https://github.com/yjl9903/lnovel) | 提供轻小说开放接口和 RSS 订阅 |
| [bili_novel_packer](https://github.com/montaro2017/bili_novel_packer) | 可以将支持的轻小说网站中的小说打包成EPUB格式 |
| [Playwright](https://github.com/microsoft/playwright-python) | a Python library to automate browsers with a single API |
| [beautifulsoup4](https://www.crummy.com/software/BeautifulSoup/) | HTML/XML 解析库，常用于网页爬虫与数据提取 |
| [ebooklib](https://github.com/aerkalov/ebooklib) | a Python library for managing EPUB2/EPUB3 |
| [Flask](https://github.com/pallets/flask) | a lightweight WSGI web application framework |

---

## ⚖️ 开源/个人项目免责声明 (Disclaimer)

1.  **仅供学习交流**：本仓库所提供的所有自动化脚本、爬虫工具、模拟器控制插件及 QBot 互动功能，**仅供计算机技术爱好者进行学习、研究与交流使用**。
2.  **遵守服务条款**：使用者必须严格遵守目标软件、游戏（如《碧蓝航线》）、网站（如轻之国度等）的服务条款、用户协议及相关法律法规。**严禁**将本工具用于任何商业营利、恶意破坏、刷量作弊或违反服务商规定的非法用途。
3.  **风险自负原则**：使用本工具所产生的一切后果（包括但不限于账号封禁、数据丢失、设备异常、服务商追责等）均由使用者自行承担，原作者及项目贡献者不承担任何直接或间接的法律责任。
4.  **开源协议约束**：本项目遵循 [GNU GENERAL PUBLIC LICENSE Version 3](LICENSE) (GPL v3) 开源协议，在遵循协议的前提下可自由使用、修改与分发。

---

## 📜 证书 (License)

本项目采用 [GNU GENERAL PUBLIC LICENSE Version 3](LICENSE) 协议授权。

---
<div align="right">
  <i>Update Time: 2026-11-08</i>
</div>
