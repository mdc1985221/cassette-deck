# MUSIC 卡座风格本地音乐播放器

一台复古卡座造型的本地音乐播放器：**不用手动添加歌曲，双击打开就自动扫描电脑里所有音乐**，点一下就能听。

## 核心特点

- **懒人全盘扫描**：启动后自动扫描配置的音乐根目录（默认 `C:\ / D:\ / E:\`），电脑里的音乐自动进曲库，不需要建歌单、不需要手动导入。
- **格式覆盖广**：支持 50 多种音频格式——MP3 / WAV / FLAC / M4A / AAC / OGG / WMA / APE / WavPack / TTA / TAK / ALAC / AIFF / DSD(DSF、DFF) / DTS / AC3 / PCM 等，含高解析母带与 DSD。浏览器原生格式直出，其余由内置 ffmpeg 自动转码为 FLAC 播放。
- **复古卡座 UI**：磁带仓、双卷盘物理转速、LCD 电平表、机械电源琴键、音量旋钮、随机/顺序/循环、均衡与响度控制。
- **开箱即用**：EXE 为单文件（onefile），已内嵌 Python 运行时、`static/` 界面资源与 `ffmpeg.exe`，无需安装任何依赖；以 Edge/Chrome 应用模式打开，无浏览器标签栏和地址栏，支持一键全屏。
- **智能缓存**：转码缓存默认上限 2GB，按 LRU 自动淘汰；DSD 转码保留 24bit FLAC。

## 目录结构

| 文件 | 说明 |
|---|---|
| `DENON-Player.exe` | 可直接运行的 Windows 64 位程序（内嵌 ffmpeg 与界面资源） |
| `server.py` | 纯 Python 标准库本地 HTTP 服务、扫描、解码与缓存逻辑 |
| `launcher.py` | EXE 启动器，异常写日志并防止闪退 |
| `static/` | 界面（index.html / style.css / app.js） |
| `data/config.json` | 扫描根目录、自动扫描开关、缓存上限配置 |
| `bin/ffmpeg.exe` | 外置 ffmpeg（可选，EXE 已内嵌；外置存在时优先使用） |
| `denon.ico` | 程序图标（MUSIC 卷盘） |
| `build_exe.bat` | 一键重打包脚本 |
| `start.bat` | 源码方式启动 |
| `构建与交接手册.md` | 完整环境、架构、打包命令与踩坑记录 |
| `DSD自检清单.md` | DSD / 无损播放自检清单 |

## 使用

1. 双击 `DENON-Player.exe`，自动以应用模式打开 `http://127.0.0.1:8765/`。
2. 首次运行按 `data/config.json` 里的 `roots` 全盘扫描（约 54 万文件，几分钟）；之后秒开。
3. 想改扫描范围或缓存上限，在程序设置页调整并保存。
4. 底部 **FULLSCREEN** 键或 `F11` 进入真全屏。

## 从源码重新打包

需要 Python 3.13 + PyInstaller 6.20，执行 `build_exe.bat`：

```bat
pyinstaller --onefile --console --clean --noconfirm --name DENON-Player ^
  --icon denon.ico --add-data "static;static" --add-binary "bin\ffmpeg.exe;bin" ^
  --exclude-module tkinter --exclude-module matplotlib --exclude-module numpy ^
  --exclude-module PIL --exclude-module PyQt5 --exclude-module PySide6 ^
  launcher.py
```

注意：打包前先关闭正在运行的 EXE，否则 Windows 不允许覆盖。

## 说明

- 仓库**不包含**个人曲库索引 `data/index.json`、转码缓存 `cache/`、外置 `bin/ffmpeg.exe`（约 100MB，已内嵌在 EXE 中）与运行日志。
- 仅支持 Windows 64 位。
