# AutoResearchLab

面向个人科研的通用智能体工作区。使用你已有的 Codex、Claude Code、Gemini CLI 或其它可访问本地文件及终端的智能体，开展有实验数据、有证据链的研究。

## 立即开始

```bash
git clone https://github.com/w13754680391-crypto/AutoResearchLab.git
cd AutoResearchLab
python scripts/research.py init demo --question "我的科研问题"
```

建议 Python 3.12；Windows 用户如需时区支持可安装 `tzdata`。将克隆目录作为智能体项目根目录打开，对它说：

> 阅读 AGENTS.md 和 skills/index.md，针对 research/demo 开展研究。先完成可证伪的实验协议和查新，再进行真实实验。保留负结果，核验原始证据，最后根据结果决定是否写论文。

本项目不需要额外的模型 API 才能运行上述人工驱动的智能体流程。你仍然需要自己的智能体账号、模型及执行权限。本仓库不会自动启动完整的无人值守多智能体科研流水线。

## 核心功能

- 通用 Skill：研究设计、证据与复现、论文与图表。
- 持久化本地 CPU 实验队列：SQLite、任务重试、断点恢复、暂停与停止。当前提供经过审查的固定合成示例，而非任意训练命令。
- GPU 离线规划：卡型、显存、时间窗与卡时预算；仅模拟验收，并未部署真实集群训练。
- 研究工作区：问题、协议、决策记录及证据清单与 SHA-256 完整性检查。
- 可选 Codex CLI 单轮订阅调用适配器，需要兼容的已登录客户端。

运行本地 CPU 示例：

```bash
python scripts/local_jobs.py --db runs/demo/jobs.sqlite enqueue demo --seed 11 --steps 45
python scripts/local_jobs.py --db runs/demo/jobs.sqlite work --owner local
python scripts/local_jobs.py --db runs/demo/jobs.sqlite status demo
```

## 如何更新 Skill

以 `my-skill` 为例，直接编辑 `skills/my-skill/SKILL.md`，同时更新 `skills/index.md` 和 `CHANGELOG.md`，然后运行：

```bash
python scripts/sync_skills.py
python scripts/sync_skills.py --check
python -m pip install -r requirements-dev.txt
python -m pytest -q
git add -- skills/index.md skills/my-skill/ .agents/skills/my-skill/ .claude/skills/my-skill/ CHANGELOG.md
git diff --cached --name-only
git diff --cached --check
git commit -m "Improve research skill"
```

原生发现目录由同步脚本生成：`.agents/skills/` 用于支持该布局的 Codex、Gemini CLI、VS Code Copilot，`.claude/skills/` 用于 Claude Code。已验证文件同步与新克隆的运行；尚未独立验证所有客户端的实际调用。通用智能体可以直接读取 AGENTS.md。

请不要提交私有研究数据、未公开论文、账号密码、服务器配置或无权再分发的技能。

## 开源与来源

MIT License。项目最初基于 [AutoResearchClaw](https://github.com/aiming-lab/AutoResearchClaw) v0.5.0 搭建独立控制层，并不包含上游源码或原生 23 阶段全流程。见 [NOTICE](NOTICE.md) 和 [LICENSE](LICENSE)。

[English README](README.md)
