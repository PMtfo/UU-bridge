# 贡献指南

## 环境

- Python ≥ 3.9（仅标准库，无第三方依赖）
- macOS（部署与 UU 联调需要；单元测试可在 Linux 跑）
- 目标 Mac 安装 `pi` CLI

## 本地检查

```bash
python3 -m unittest test_uu_bridge.py test_uu_flow.py
python3 uu-flow.py prepare   # 语法 + 测试 + 打包 + 包内 SHA-256 校验
```

## 提交约定

- 不要提交真实 Secret、设备 ID、内网地址或会话日志。
- 新增角色配置时使用 `configs/targets.<role>.json`，不要改代码里的固定角色列表。
- 变更涉及端口、认证或自动执行边界时，同步更新 `README.md` 与 `SECURITY.md`。
