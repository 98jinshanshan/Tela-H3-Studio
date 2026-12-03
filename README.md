# Tela Studio v1.7（非官方可视化启动与创作中台）

为 [sfumato-ai/tela](https://github.com/sfumato-ai/tela) 打造的第三方可视化 Web 工作台，提供一键环境自检、模型下载/ComfyUI 复用，以及角色换人、超清多参生图、多参 Ref2VA / 首尾帧 FL2VA 有声视频、官方标准提示词模板等完整界面。

> **说明**：本项目为非官方社区前端，与 Sfumato AI 官方无关，**不包含** `tela` 主程序、CUDA 运行库或任何模型权重。

---

## 一、使用条件（需要提前手动准备什么）

### 需要你自己提前准备
1. **系统与显卡**：Windows 10 / 11 + NVIDIA 显卡（RTX 20 / 30 / 40 / 50 系，显存 ≥ 6GB，推荐 12GB / 24GB+），提前安装好 [NVIDIA 官方显卡驱动](https://www.nvidia.cn/geforce/drivers/)（建议 **550+** 版本，支持 CUDA 12）。
   - *内存提示*：若物理内存 ≤ 32GB，建议在 Windows 虚拟内存里设置 **45GB–65GB**（放在 SSD 上），防止流式加载 27GB 文本编码器时闪退。
2. **Python 环境（3.9+，推荐 3.10–3.12）**：请提前安装 [Python 官方版本](https://www.python.org/downloads/windows/)（安装时勾选 `Add python.exe to PATH`；如电脑已有 Anaconda / Miniconda 或 ComfyUI 便携包，启动脚本也可自动识别）。
3. **Tela 核心引擎（本仓库不含，需手动下载）**：
   前往 [sfumato-ai/tela Releases](https://github.com/sfumato-ai/tela/releases) 下载最新 Windows 压缩包并解压（内含 `bin/tela.exe`、`assets/`、`presets/` 等）。

### 无需手动安装（启动后自动处理）
- **Python 界面依赖**（`fastapi`、`uvicorn` 等）：首次启动自动安装。
- **CUDA 12 运行库（`cudart` / `cublas` / `cublasLt`）**：优先自动识别本机已装 CUDA 12 / ComfyUI 环境；缺失时可在软件内点击一键补齐（通过标准 `pip install` 完整安装 NVIDIA 官方 PyPI 包，不拆包、不复制进 `bin/`）。
- **FFmpeg / FFprobe**：软件内一键免安装自动配置。
- **MiniMax-H3 系列模型权重**：可在软件内通过魔搭 / HF-Mirror 一键下载，也可直接复用已有的 ComfyUI `models/` 目录。

<details>
<summary>如需手动安装 CUDA 12 运行库（任选其一，自动补齐失败或偏好官方安装时可用）</summary>

1. **方式一：安装 NVIDIA 官方 CUDA Toolkit 12（推荐 12.8+）**  
   前往 [NVIDIA CUDA Toolkit 官方下载页](https://developer.nvidia.com/cuda-downloads) 下载对应 Windows 安装包安装，重启本程序即可自动识别。
2. **方式二：手动通过 pip 安装 NVIDIA 官方精简运行库**
   ```bash
   pip install nvidia-cuda-runtime-cu12 nvidia-cublas-cu12
   ```
   安装后本程序会在启动时自动将其加入运行路径，无需手动复制 DLL。

</details>

---

## 二、使用流程

### 第 1 步：准备好目录
1. 解压从官方下载的 `tela` Windows 包到任意目录（例如 `D:\Tela\`）。
2. 将本仓库中的 **`studio/` 文件夹** 和 **`启动Tela创作中台.bat`** 放进同一个目录，结构如下：

```text
D:\Tela\
├── bin\tela.exe          # 从 sfumato-ai/tela Releases 手动下载
├── assets\               # 来自官方包
├── presets\              # 来自官方包
├── studio\               # 来自本仓库
└── 启动Tela创作中台.bat   # 来自本仓库
```

### 第 2 步：启动程序
双击运行 **`启动Tela创作中台.bat`**，等待几秒自动弹出独立界面窗口（后台黑框请勿关闭）。

### 第 3 步：首次向导配置
打开后会自动完成环境体检：
- **已有 ComfyUI**：点击「连接已有 ComfyUI」，选择你的 ComfyUI 目录即可零空间复用模型；若缺 CUDA 12 或 FFmpeg，点一键补齐。
- **纯新手**：选择一个剩余空间充足的目录，点击 **「一键全自动配齐」**，自动完成 CUDA 12、FFmpeg 与模型下载。

### 第 4 步：开始生成
顶部切换 **「极速换人」「超清生图」「有声视频」**，上传素材并填写描述即可生成；不会写提示词可直接点顶部 **「用法与提示词宝典」** 一键套用模板。

换人面板只需填两句话：**「原视频里要换掉谁」**（单人视频可留空）和 **「换成什么样的角色」**，其余指令自动生成；想精修时展开 **「✍️ 高级：查看 / 手动修改完整提示词」**。

**可选：接入大模型，上传即自动填表**
在右上角 **「⚙ 设置」** 里选择服务商（OpenAI 兼容格式：阿里云百炼、DeepSeek、智谱、Moonshot、OpenAI、Gemini、本地 Ollama / LM Studio，或自定义中转地址），可 **拉取模型** 并 **测试连接**。
- 使用**支持看图的模型**（如 `qwen-vl-max`、`glm-4.5v`、`gpt-4o-mini`）时，换人面板上传角色图与原视频后会自动识别并填写上面两栏，也可点输入框右侧的 **「🤖 AI识别」**；识别结果请核对后再生成，开关在设置里。
- 开启后，参考图与视频截图帧会发送给你所配置的大模型服务商；纯文本模型（如 `deepseek-chat`）只用于「✨ AI 扩写」。不配置则完全离线，功能不受影响。

---

## 三、许可协议

本项目沿用 `sfumato-ai/tela` 同款的 **Source-Available Community License v1.0**（源码可用社区许可，详见 [LICENSE](./LICENSE)）：

- **免费范围**：个人非商业使用、学术/非营利研究，以及**年总营收 < 100 万美元且累计外部融资 < 100 万美元**的组织可免费使用、修改与再分发。
- **商业门槛**：达到或超过上述营收/融资门槛的商业实体，需另行取得商业授权。
- **再分发要求**：任何再分发均须保留本协议与版权声明，并延续相同条款。
- **第三方声明**：`sfumato-ai/tela`、MiniMax-H3 / Qwen 等模型权重、NVIDIA CUDA 运行库及 FFmpeg 均各自受其原协议约束。
