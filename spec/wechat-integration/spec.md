# 企业微信对接技术方案

> 文档创建日期: 2026-05-21
> 方案状态: 设计确认

================================================================================

## 知识来源清单

| 来源类型 | 文件路径 | 支持的结论 |
|------|------|----------|
| code | api/main.py | 现有 REST API 入口、ChatRequest 结构 |
| code | agents/supervisor.py | Agent 编排流程、状态定义 |
| code | memory/short_term.py | 短期记忆实现、Redis 存储 |
| code | mcp/mcp_server.py | MCP 工具协议实现 |

================================================================================

## 用户确认内容

- 接收模式: 回调模式（企业微信主动推送消息）
- 部署环境: 公网云服务器（可直接配置回调 URL）
- 消息类型: 仅文本消息
- 响应方式: 异步响应（先返回 success，后续主动发送）

================================================================================

## 一、架构设计

### 1.1 整体架构

企业微信服务器 -> POST /wechat/callback -> FastAPI 服务
                                              |
                                              v
                                        WeChatAdapter
                                        (消息格式转换)
                                        (用户ID映射)
                                        (签名验证)
                                              |
                                              v
                                        ChatRequest
                                              |
                                              v
                                        Supervisor
                                        (Agent编排)
                                              |
                                              v
                                        子Agent处理
                                              |
                                              v
                                        WeChatService
                                        (发送响应)

### 1.2 新增文件结构

python-impl/
├── api/wechat.py            # 企业微信回调端点
├── adapters/wechat_adapter.py    # 消息适配器
├── services/wechat_service.py    # API 调用封装
└── config/wechat_config.py       # 配置管理

================================================================================

## 二、接口设计

### 2.1 回调接口

端点: POST /wechat/callback

请求头:
  X-WX-Signature: <签名>
  X-WX-Timestamp: <时间戳>
  X-WX-Nonce: <随机数>

请求体:
{
    "ToUserName": "ww1234567890abcdef",
    "FromUserName": "UserID123",
    "CreateTime": 1234567890,
    "MsgType": "text",
    "Content": "查询订单 ORD-001",
    "MsgId": "1234567890123456"
}

响应: HTTP 200 + "success"

### 2.2 用户与会话映射

| 企业微信字段 | 系统字段 | 映射规则 |
|------------|---------|---------|
| FromUserName | user_id | f"wechat_{FromUserName}" |
| FromUserName + 日期 | session_id | f"wx_{FromUserName}_{YYYYMMDD}" |

================================================================================

## 三、核心代码

### 3.1 WeChatAdapter

class WeChatAdapter:
    def convert(self, wechat_message: dict) -> ChatRequest:
        from_user = wechat_message["FromUserName"]
        content = wechat_message.get("Content", "")
        return ChatRequest(
            message=content,
            user_id=f"wechat_{from_user}",
            session_id=self._generate_session_id(from_user)
        )

    def verify_signature(self, signature, timestamp, nonce, body) -> bool:
        import hashlib
        token = settings.WECHAT_TOKEN
        arr = sorted([token, timestamp, nonce])
        sha1 = hashlib.sha1("".join(arr).encode()).hexdigest()
        return sha1 == signature

### 3.2 WeChatService

class WeChatService:
    async def get_access_token(self) -> str:
        # 自动刷新 token

    async def send_message(self, user_id: str, message: str) -> dict:
        # 发送文本消息

### 3.3 回调端点

@router.post("/wechat/callback")
async def wechat_callback(request: Request):
    # 1. 验证签名
    # 2. 解析消息
    # 3. 异步处理
    return PlainTextResponse("success")

================================================================================

## 四、异常处理

| 异常类型 | 处理策略 |
|---------|---------|
| 签名验证失败 | HTTP 403 |
| Token 过期 | 自动刷新重试 |
| Agent 超时 | 发送"系统繁忙" |
| 发送失败 | 重试3次 |

================================================================================

## 五、配置管理

# .env 新增
WECHAT_CORP_ID=ww1234567890abcdef
WECHAT_AGENT_ID=1000001
WECHAT_SECRET=your_agent_secret
WECHAT_TOKEN=your_callback_token

================================================================================

## 六、部署步骤

1. 企业微信管理后台配置回调 URL
2. 设置 Token 和 EncodingAESKey
3. 启用消息回调
4. 部署 FastAPI 服务

================================================================================

## 七、变更记录

| 日期 | 变更内容 |
|------|---------|
| 2026-05-21 | 初始设计文档创建 |
