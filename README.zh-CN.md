# PoniaMDM（Ponia Metadata Manager）

[English](README.md) | 简体中文 | [繁體中文](README.zh-TW.md)

Windows 桌面程序：把游戏 metadata 转成 Ponia metadata（`metadata.ponia.txt`），并在你自己的电脑上检查街机 romset。

技术：Python（FastAPI + pywebview）／Vue 3（Vite）。

## 转换
- Pegasus Frontend（`metadata.pegasus.txt`）
- EmuELEC／EmulationStation（`gamelist.xml`）
- 你自己整理的 ROM 文件夹：依扩展名、压缩文件内容、光盘文件头与文件夹名称判断每个文件的平台。请一个文件夹只放同一种平台；判断不出的文件会跟随同文件夹其他文件的平台。

每个来源都会在原有 metadata 旁边新增 `metadata.ponia.txt`；原文件、图片与 ROM 一律不动。重新转换只会覆盖本工具自己写的文件，“删除数据”也只删这些。自定义文件夹另有一个选项，可以替换别人写的 `metadata.ponia.txt`（旧文件另存为 `.bak`，其中的游戏名称与说明会保留）。

文字可以保持原样、转成繁体，或转成简体（来源已经是哪一种，那个选项就会变灰）。

## 街机检查
用内置的 [PoniaIdent](https://github.com/ponia2026/PoniaIdent) 读取每个街机压缩包：哪些组是完整的、缺哪些文件、缺哪个母版或 BIOS。接着在这台电脑上用 libretro 核心实际运行一次，列出哪些能玩。PoniaIdent 已经有公开实测记录的文件，会直接列为能玩，不再重跑。

- “播放”按钮会打开一个有画面和声音的窗口，让你用肉眼确认。
- 你指定的 BIOS 文件夹优先于扫描文件夹里找到的文件；BIOS 对某个核心不够用时会提醒你。
- 你跑出来的结果可以导出成一批（`runs.csv` 加 `scan.json`），提供给 PoniaIdent。程序不会上传任何东西。
- 核心需要另外下载（GitHub Release 的 `arcade-pack`），第一次打开街机检查时才会获取。

不含任何 ROM 或 BIOS。

## 目录
- `backend/ponia_mdm/`：API、检测、转换、写文件、街机检查
- `runner/`：`ponia-l3run`，加载核心并运行一个游戏的小程序（播放窗口也是它）
- `frontend/`：Vue 3 界面（`src/locales/` 是九种语言的界面文字，zh-TW 是源语言）
- `docs/`：Ponia metadata 定义与 PoniaGDB 计划

## 从源码运行
```
cd frontend && npm install && npm run build
cd ../backend && python3 -m ponia_mdm.app            # 原生窗口（pywebview），不行就用浏览器
python3 -m ponia_mdm.app --headless --lan            # 只启动服务，用浏览器打开 http://<主机>:8765/
python3 -m ponia_mdm convert pegasus <roms 文件夹>   # 命令行：pegasus | emuelec | folder
```

## Windows 绿色版
把 `PoniaMDM-portable.zip` 解压到任意位置，运行 `PoniaMDM.exe`：免安装，设置保存在 exe 旁边的 `_internal` 文件夹
（Windows 10／11；使用系统自带的 WebView2，没有的话改用默认浏览器）。

发布包还包含 `poniaident` 及其数据包，以及 `ponia-l3run.exe`；`packaging/` 放打包脚本（`build_pack.py` 生成数据包，`runner/Makefile` 用 mingw-w64 编译 runner）。
`.github/workflows/build-windows.yml` 只能手动触发，只编译 exe，不会生成发布包。

## 许可
GPL-3.0-or-later。由于 FBNeo 与 MAME 2003-Plus 的条款，整个套件不可销售，也不可放进付费产品；详见 `NOTICE.md`。
