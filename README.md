# 验证改动的影响

`portable` 分支只提供一个技能 `verify-impact` 和一个按需运行的检查命令。两者共用同一目录。适用于 Claude Code、Codex CLI、Antigravity CLI（agy）和 pi。上游源码保留在 [main](https://github.com/szxypi/agent-workflows/tree/main)。

## 什么时候用

- 改了字段后，旧客户端还读得出来吗？先找到仍在使用旧格式的调用方，再验证它实际读到的值。
- 配置文件改对了，为什么另一个工作目录没有生效？核对加载路径和同名覆盖。
- 改动让启动快了多少？区分冷、热启动。缺少可比基线时，只报告测到的数值。

日常代码审查、修复、端到端验证和上线审计继续使用原有流程。这个技能只在需要时读取正文。它不注册 hook、不配置模型，也不安装后台服务。

| 客户端 | 调用示例 | 个人技能目录 |
| --- | --- | --- |
| Claude Code | `/verify-impact 检查旧调用方` | `~/.claude/skills` |
| Codex CLI | `$verify-impact 检查配置是否生效` | `~/.agents/skills` |
| agy | `/verify-impact 检查实际加载来源` | `~/.gemini/config/skills` |
| pi | `/skill:verify-impact 比较前后耗时` | `~/.pi/agent/skills` 或 `~/.agents/skills` |

## 只启用需要的客户端

以下示例面向支持符号链接的 Linux 和 WSL。在链接技能前查看 [技能正文](skills/verify-impact/SKILL.md) 和 [检查脚本](skills/verify-impact/scripts/check_clients.py)。根据上表选择目标目录。若多个客户端已经共用目录，只链接一次。保留已有的同名文件。

```sh
git clone --depth=1 --single-branch --branch portable https://github.com/szxypi/agent-workflows.git
cd agent-workflows
root="$HOME/.claude/skills"
mkdir -p "$root"
ln -sT "$PWD/skills/verify-impact" "$root/verify-impact"
```

在新会话中检查结果。链接随本地检出内容变化。移除前用 `readlink` 核实目标，只解除自己创建的链接。其他客户端和上游插件不会随本示例安装。

## 检查客户端实际加载的技能

需要 Python 3.10+ 和所选客户端。仅在可信目录运行。脚本使用 `PATH` 中的可执行文件，跳过交互式 shell 中的别名和函数。客户端初始化可能执行已配置的 hook 或扩展。脚本调用本地清单接口，不提交业务提示词，不打印完整配置或会话内容。

```sh
check=skills/verify-impact/scripts/check_clients.py
python3 "$check" --client claude verify-impact
python3 "$check" --client agy --cwd "$HOME" --expect skills/verify-impact verify-impact
python3 "$check" --client codex --client pi --json verify-impact
```

如需使用短命令 `agent-skill-check`，先确认 `~/.local/bin` 已存在且位于 `PATH`。在仓库根目录执行 `ln -sT "$PWD/skills/verify-impact/scripts/check_clients.py" "$HOME/.local/bin/agent-skill-check"`。

省略 `--client` 时检查四端。省略技能名时检查 `verify-impact`。`--cwd` 只改变客户端的启动目录。相对的 `--expect` 路径以调用脚本的目录为基准。输出中的 `path` 是客户端报告的路径，`resolved` 是解析符号链接后的文件。

| 客户端 | 检查渠道 | 证据范围 |
| --- | --- | --- |
| Claude | 流式控制协议的 `initialize` | 命令名和来源类别，无法证明磁盘路径 |
| Codex | `debug prompt-input` | 初始技能列表中的可见项，隐藏项可能仍可手动调用 |
| agy | `/skills` 的 JSON 输出 | 当前工作目录选中的技能 |
| pi | RPC 的 `get_commands` | 已注册的 `skill:` 命令 |

退出码 `0` 表示清单可见或路径匹配，`1` 表示缺失、重复、断链或路径不符，`2` 表示检查失败或无法确认指定来源。清单检查不验证模型会选中某个技能，也不执行技能中的业务操作。

## 参考

借鉴 Cursor 的 [verify-this](https://github.com/cursor/plugins/blob/af458a9b16b38f5777f6961c27cd628910380dfa/cursor-team-kit/skills/verify-this/SKILL.md)、[CLI for Agents](https://github.com/cursor/plugins/blob/af458a9b16b38f5777f6961c27cd628910380dfa/cli-for-agent/skills/cli-for-agents/SKILL.md) 和 pstack 的 [blast-radius](https://github.com/cursor/plugins/blob/af458a9b16b38f5777f6961c27cd628910380dfa/pstack/skills/blast-radius/SKILL.md)。保留对照验证、跨边界检查和非交互命令。四端使用原生技能发现机制，无需 Cursor 工具、云端代理或额外模型。见 [MIT 许可](LICENSE)。
