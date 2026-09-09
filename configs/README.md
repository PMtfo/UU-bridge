# 多机目标配置

`targets.<role>.json` 是非敏感的 UU 路由配置模板。部署到某台发起机器时，复制对应角色文件为：

```bash
mkdir -p ~/.config/uu-bridge
cp configs/targets.<role>.json ~/.config/uu-bridge/targets.json
chmod 600 ~/.config/uu-bridge/targets.json
```

每个目标的 `port` 是**发起机器本地**的 UU 映射端口；目标机器 bridge 统一监听
`127.0.0.1:7007`。`device_id` 只用于路由记录和现场核对，不是认证凭证。

配置只列出允许调用的目标。`self` 不得作为目标，主控角色故意没有自己的 bridge 目标。
如果设备 ID、名称或本地映射端口发生变化，先更新配置并回读，再执行任务。
