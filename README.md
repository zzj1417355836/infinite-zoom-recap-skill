# Infinite Zoom Recap Skill (`无限循环缩放`)

A **universal AI Agent Skill** (`SKILL.md` standard — works with **Claude Code, Codex, Cursor, Antigravity, Gemini CLI**, and any `SKILL.md`-compatible agent) plus a standalone Python CLI renderer for creating seamless looping Droste infinite-zoom-in (**"2026无限循环缩放" / "套娃缩放" / "My2026 memories"**) recap videos from any batch of images and video clips (3+ items, ideal around 16).

一个**通用的 AI Agent Skill**（兼容 **Claude Code / Codex / Cursor / Antigravity / Gemini CLI** 等任意支持 `SKILL.md` 规范的 Agent，也可作为独立 Python CLI 直接运行）：给定 ~16 张（或任意 3+ 张）图片/视频，一键生成首尾无缝衔接的 **无限循环缩放** 回顾视频，同时输出 **暖琥珀手写文字 + 复古微尘版** 与 **无字纯净版**。

---

## Features / 功能特点

- **Mixed Photos & Videos**：支持任意顺序的图片（自动 EXIF 旋转校正）与视频片段混排（视频自动归一化裁剪、截取高光片段并随缩放节奏同步步进）。
- **Auto Aspect Ratio (`--aspect auto`)**：自动根据素材中位宽高比选择 `1920×1080`（16:9）、`1440×1080`（4:3）、`1080×1440`（3:4）或 `1080×1920`（9:16），避免竖图被强行横裁。
- **Stepped Stop-Motion Cadence (`--hold`)**：
  - `--hold 2`（默认）：**`15fps` 轻抽帧**，兼具胶片定格感与流畅度
  - `--hold 4`：**`7.5fps` 复古强抽帧**（贴合抖音原模板抽帧感）
  - `--hold 1`：**`30fps` 丝滑连续缩放**
- **Borderless Droste Nesting**：5 层子像素抗锯齿多层嵌套 + 4 级 Mipmap 防闪烁 + 微弱柔和阴影 + 首尾无缝循环。
- **Dual Output**：默认同时输出 `文字版.mp4`（暖琥珀手写 `My2026` / `memories` + 复古微尘）与 `无字纯净版.mp4`。
- **Flexible BGM**：支持 `--bgm <音频或视频>`（传入 mp4/mov 也会自动提取音轨）或 `--no-bgm` 输出静音视频。

> **Note on Audio / 音频说明**：本公开仓库不包含受版权保护的提取音频。运行时请通过 `--bgm <你的音频或视频路径>` 指定背景音乐，或在本地将自己的音乐放到 `resources/default_bgm.mp3`（已在 `.gitignore` 中忽略）作为默认 BGM。

---

## Prerequisites / 环境要求

- **FFmpeg & FFprobe**（需在 `PATH` 中可用）
- **Python 3.10+**
- Python 依赖：
  ```bash
  pip install pillow opencv-python-headless numpy
  ```

---

## Installation as a Universal Agent Skill / 安装为通用 Skill

只需把本仓库克隆到你所用 AI Agent 的 `skills` 目录即可（目录名建议保持 `infinite-zoom-recap`）：

| Agent / 场景 | 目标目录 | 安装命令 |
| :--- | :--- | :--- |
| **Claude Code** | `~/.claude/skills/infinite-zoom-recap` | `git clone https://github.com/zzj1417355836/infinite-zoom-recap-skill.git ~/.claude/skills/infinite-zoom-recap` |
| **Codex** | `~/.codex/skills/infinite-zoom-recap` | `git clone https://github.com/zzj1417355836/infinite-zoom-recap-skill.git ~/.codex/skills/infinite-zoom-recap` |
| **Cursor** | `~/.cursor/skills/infinite-zoom-recap` | `git clone https://github.com/zzj1417355836/infinite-zoom-recap-skill.git ~/.cursor/skills/infinite-zoom-recap` |
| **Antigravity / Gemini** | `~/.gemini/config/skills/infinite-zoom-recap` | `git clone https://github.com/zzj1417355836/infinite-zoom-recap-skill.git ~/.gemini/config/skills/infinite-zoom-recap` |
| **项目级通用目录** | `.agents/skills/infinite-zoom-recap`（或 `.claude/skills/...`） | `git clone https://github.com/zzj1417355836/infinite-zoom-recap-skill.git .agents/skills/infinite-zoom-recap` |

> **Windows PowerShell 提示**：把命令里的 `~` 换成 `$env:USERPROFILE` 即可，例如：
> ```powershell
> git clone https://github.com/zzj1417355836/infinite-zoom-recap-skill.git "$env:USERPROFILE\.claude\skills\infinite-zoom-recap"
> ```

安装完成后，在**任意支持 Skill 的 AI Agent** 中直接发送文件夹路径或一组图片/视频，说 *“用这个文件夹做 2026 无限循环缩放视频”* 即可自动触发。

---

## Standalone CLI Usage / 独立命令行用法

### 1. Render from a folder (natural sort order) / 从文件夹一键生成
```bash
python scripts/render_infinite_zoom.py \
  --input-dir ./media \
  --bgm ./bgm.mp3 \
  --out-dir ./output \
  --prefix "2026无限循环缩放"
```

### 2. Render from ordered files / 指定素材顺序
```bash
python scripts/render_infinite_zoom.py \
  --inputs 01.jpg 02.mp4 03.png 04.jpg \
  --bgm ./bgm.mp3 \
  --out-dir ./output \
  --prefix "年度回顾"
```

### 3. Fine-grained control with JSON manifest / 使用 JSON 清单精细控制裁剪与起点
```json
[
  {"path": "./media/01_cover.png", "trim": [0, 0, 0, 0]},
  {"path": "./media/02_clip.mp4", "start": 12.5, "duration": 5.0, "crop": "iw*0.94:ih*0.94:iw*0.04:ih*0.03"}
]
```
```bash
python scripts/render_infinite_zoom.py \
  --manifest shots.json \
  --bgm ./bgm.mp3 \
  --hold 2 \
  --left-text "My2026" \
  --right-text "memories" \
  --out-dir ./output \
  --prefix "2026年度游戏回顾"
```

### Useful Flags / 常用参数
| Flag | Default | Description |
| :--- | :--- | :--- |
| `--aspect` | `auto` | `auto` / `16:9` / `4:3` / `3:4` / `9:16` |
| `--width`, `--height` | auto | 显式指定输出分辨率 |
| `--hold` | `2` | 抽帧定格帧数：`2`=`15fps` 轻抽帧，`4`=`7.5fps` 复古抽帧，`1`=`30fps` 丝滑 |
| `--ratio` | `0.34` | 嵌套卡片缩放比例（推荐 `0.25–0.42`） |
| `--mode` | `both` | `both`（双版本）/ `text`（仅文字版）/ `clean`（仅无字纯净版） |
| `--bgm` / `--no-bgm` | auto local | 指定音频/视频 BGM，或输出静音视频 |
| `--left-text`, `--right-text` | `My2026`, `memories` | 左右手写文字内容 |
| `--font`, `--font-size` | auto, `70` | 自定义 TTF/OTF 字体与字号 |
| `--no-dust` | off | 关闭文字版的复古白色微尘颗粒 |
| `--duration` | match BGM | 手动指定总时长（秒） |
| `--crf`, `--preset` | `17`, `medium` | x264 编码质量与预设 |
