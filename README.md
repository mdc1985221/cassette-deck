# 磁带机 · Cassette Deck（卡座风格本地音乐播放器）

开源地址：https://github.com/mdc1985221/cassette-deck （原仓库名 `music-player` 已由 GitHub 设置旧链接自动重定向至新名）

一台复古卡座造型的本地音乐播放器：**不用手动添加歌曲，双击打开就自动扫描电脑里所有音乐**，点一下就能听。

## 核心特点

- **懒人全盘扫描**：启动后自动扫描配置的音乐根目录（默认 `C:\ / D:\ / E:\`），电脑里的音乐自动进曲库，不需要建歌单、不需要手动导入。
- **格式覆盖广**：识别 48 种音频扩展名——MP3 / WAV / FLAC / M4A / AAC / OGG / WMA / APE / WavPack / TTA / TAK / ALAC / AIFF / DSD(DSF、DFF) / DTS / AC3 / PCM 等，含高解析母带与 DSD。浏览器原生格式直出，其余由内置 ffmpeg 自动转码播放（详见下方「支持的音频格式」）。
- **复古卡座 UI**：磁带仓、双卷盘物理转速、LCD 电平表、机械电源琴键、音量旋钮、随机/顺序/循环、均衡与响度控制。
- **开箱即用**：EXE 为单文件（onefile），已内嵌 Python 运行时、`static/` 界面资源与 `ffmpeg.exe`，无需安装任何依赖；以 Edge/Chrome 应用模式打开，无浏览器标签栏和地址栏，支持一键全屏。
- **智能缓存**：转码缓存默认上限 2GB，按 LRU 自动淘汰；DSD 转码保留 24bit FLAC。

## 界面预览

### 主界面 · 复古卡座与 LCD 电平表

![主界面](screenshots/01-main.png)

磁带仓双卷盘随真实带速转动，LCD 显示曲目、格式、码率、电平与时间；右侧为音量旋钮，底部为机械功能键。

### 音乐库 · 播放列表与格式筛选

![播放列表](screenshots/02-playlist.png)

支持按歌名 / 歌手 / 专辑 / 路径搜索，按「全部格式 / 仅无损 / 显示所有文件」筛选，以及一键「重新扫描全盘」。

### 选项 / 说明 · 解码策略与快捷键

![选项与说明](screenshots/03-options.png)

可切换转码目标（无损 FLAC / 320 kbps MP3）、Hi-Res 直通、ReplayGain、均衡器，并列出快捷键与本地运行说明。

### 扫描设置 · 扫描根目录与 DSD 输出

![扫描设置](screenshots/04-scan-settings.png)

配置扫描磁盘（默认 `C:\ / D:\ / E:\`）、追加目录、foobar2000 便携版路径与 DSD 原生输出（DoP / native DSD）。

## 支持的音频格式

扫描器共识别 **48 种音频扩展名**（见 `server.py` 的 `AUDIO_EXT`），其中 **19 种为无损 / 母带编码**、**15 种可由浏览器原生直出**，其余由 EXE 内嵌的 ffmpeg 自动转码播放。

| 播放链路 | 数量 | 扩展名 |
|---|---|---|
| 浏览器原生直出（零重编码） | 15 | `.mp3` `.wav` `.wave` `.flac` `.m4a` `.m4b` `.aac` `.ogg` `.oga` `.opus` `.webm` `.mp4` `.mka` `.3gp` `.spx` |
| 内置 ffmpeg 转码播放 | 33 | `.mp2` `.mp1` `.wma` `.ape` `.wv` `.mpc` `.tta` `.tak` `.aif` `.aiff` `.aifc` `.alac` `.pcm` `.caf` `.au` `.snd` `.shn` `.dsf` `.dff` `.dsd` `.ac3` `.dts` `.amr` `.ra` `.rm` `.m4r` `.vqf` `.mid` `.midi` `.xm` `.mod` `.it` `.s3m` |

**无损 / 母带编码（19 种）**：`.flac` `.wav` `.wave` `.aif` `.aiff` `.aifc` `.alac` `.ape` `.wv` `.tta` `.tak` `.shn` `.pcm` `.caf` `.au` `.snd` `.dsf` `.dff` `.dsd`

**完整 48 种扩展名（按类别）**：

- 常见有损：`.mp3` `.mp2` `.mp1` `.aac` `.m4a` `.m4b` `.m4r` `.ogg` `.oga` `.opus` `.spx` `.wma` `.vqf` `.amr` `.3gp`
- PCM / 无损压缩：`.wav` `.wave` `.flac` `.aif` `.aiff` `.aifc` `.alac` `.ape` `.wv`（WavPack）`.tta` `.tak` `.mpc` `.shn` `.pcm` `.caf` `.au` `.snd`
- 高解析 / 母带：`.dsf` `.dff` `.dsd`（DSD）`.ac3` `.dts`
- 容器 / 其他：`.mp4` `.mka` `.webm` `.ra` `.rm`
- MIDI / 模块音乐：`.mid` `.midi` `.xm` `.mod` `.it` `.s3m`

**解码与过滤策略**：

1. 主流格式（MP3 / FLAC / WAV / M4A / AAC / OGG / Opus 等）直接送原文件给浏览器解码，无重编码损耗。
2. 浏览器不识别的格式由内嵌 ffmpeg 自动转码；默认无损转 **FLAC**，可在「选项」中改为 320 kbps MP3（体积更小、但有二次有损）。
3. DSD（`.dsf` / `.dff` / `.dsd`）默认转 24bit FLAC；若本机安装 foobar2000 便携版，可在「扫描设置」中启用 DoP / native DSD 原生输出。
4. 自动跳过系统目录与语音 / 音效文件（`.amr` `.awb` `.3gp` `.m4r` `.vox` `.dct` `.snd` `.au` `.ra` `.rm` 等），以及 ≤16 kHz 的低码率录音，避免微信语音和系统提示音混进曲库。

## 目录结构

| 文件 | 说明 |
|---|---|
| `Cassette-Deck.exe` | 可直接运行的 Windows 64 位程序（内嵌 ffmpeg 与界面资源） |
| `server.py` | 纯 Python 标准库本地 HTTP 服务、扫描、解码与缓存逻辑 |
| `launcher.py` | EXE 启动器，异常写日志并防止闪退 |
| `static/` | 界面（index.html / style.css / app.js） |
| `screenshots/` | 界面预览截图（主界面 / 播放列表 / 选项 / 扫描设置） |
| `data/config.json` | 扫描根目录、自动扫描开关、缓存上限配置 |
| `bin/ffmpeg.exe` | 外置 ffmpeg（可选，EXE 已内嵌；外置存在时优先使用） |
| `cassette.ico` | 程序图标（磁带双卷轴，深灰金属圆角） |
| `build_exe.bat` | 一键重打包脚本 |
| `start.bat` | 源码方式启动 |
| `构建与交接手册.md` | 完整环境、架构、打包命令与踩坑记录 |
| `DSD自检清单.md` | DSD / 无损播放自检清单 |
| `项目说明.md` | AI 接力交接说明（进度、决策原因、环境命令与下一步） |

## 使用

1. 双击 `Cassette-Deck.exe`，自动以应用模式打开 `http://127.0.0.1:8765/`。
2. 首次运行按 `data/config.json` 里的 `roots` 全盘扫描（约 54 万文件，几分钟）；之后秒开。
3. 想改扫描范围或缓存上限，在程序设置页调整并保存。
4. 底部 **FULLSCREEN** 键或 `F11` 进入真全屏。

## 从源码重新打包

需要 Python 3.13 + PyInstaller 6.20，执行 `build_exe.bat`：

```bat
pyinstaller --onefile --console --clean --noconfirm --name Cassette-Deck ^
  --icon cassette.ico --add-data "static;static" --add-binary "bin\ffmpeg.exe;bin" ^
  --exclude-module tkinter --exclude-module matplotlib --exclude-module numpy ^
  --exclude-module PIL --exclude-module PyQt5 --exclude-module PySide6 ^
  launcher.py
```

注意：打包前先关闭正在运行的 EXE，否则 Windows 不允许覆盖。

## 说明

- 仓库**不包含**个人曲库索引 `data/index.json`、转码缓存 `cache/`、运行日志、外置 `bin/ffmpeg.exe`（约 100MB，已内嵌在 EXE 中）与 EXE 二进制本身（EXE 请从程序包或 Release 获取）。
- 运行日志文件名：`cassette-deck.log`（生成在 EXE 同级目录，只读目录下自动退到系统临时目录）。
- 仅支持 Windows 64 位。
