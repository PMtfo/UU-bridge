# 安全策略

## 报告漏洞

请通过 GitHub Security Advisories 私下报告：

https://github.com/PMtfo/UU-bridge/security/advisories/new

不要在公开 issue 中贴设备 ID、内网地址、凭证或可直接复现的攻击细节。

## 运行边界

- bridge 会把远端任务交给目标 Mac 上的 pi 执行，等价于远程命令执行入口。
- bridge 只监听 loopback；UU 端口映射是传输层，不要把映射端口暴露到公网。
- `device_id` 只用于路由核对，不是认证凭据。
- 目标 Mac 需要用户已登录；不承诺无人值守时可用。
- 更细的部署与排障边界见 [docs/references/operations.md](docs/references/operations.md)。

## 支持版本

仅支持 `main` 最新版本；历史版本不单独回补安全修复。
