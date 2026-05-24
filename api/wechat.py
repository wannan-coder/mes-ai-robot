"""
企业微信回调端点
- GET: URL有效性验证
- POST: 消息回调处理
"""

from __future__ import annotations

from fastapi import APIRouter, Request, HTTPException, Query
from fastapi.responses import PlainTextResponse

from adapters.wechat_adapter import WeChatAdapter
from config.wechat_config import WeChatConfig
from tasks.wechat_processor import get_processor
from tracing.otel_config import trace_agent_call


router = APIRouter(prefix="/wechat", tags=["wechat"])
_adapter = WeChatAdapter()


@router.get("/callback")
async def wechat_url_verify(
    msg_signature: str = Query(..., description="消息签名"),
    timestamp: str = Query(..., description="时间戳"),
    nonce: str = Query(..., description="随机数"),
    echostr: str = Query(..., description="加密的响应字符串"),
):
    """
    企业微信URL有效性验证
    企微后台配置回调URL时会调用此接口
    """
    config = WeChatConfig()
    if not _adapter.verify_signature(msg_signature, timestamp, nonce, echostr):
        raise HTTPException(status_code=403, detail="签名验证失败")

    # 解密echostr并返回明文
    try:
        decrypted = _adapter.decrypt_message(echostr)
        return PlainTextResponse(decrypted)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"解密失败: {str(e)}")


@router.post("/callback")
async def wechat_message_callback(request: Request):
    """
    企业微信消息回调处理
    流程：验签 → 解密 → 解析 → @检测 → 异步处理 → 返回success
    """
    # 1. 获取签名参数
    msg_signature = request.query_params.get("msg_signature")
    timestamp = request.query_params.get("timestamp")
    nonce = request.query_params.get("nonce")

    if not all([msg_signature, timestamp, nonce]):
        raise HTTPException(status_code=400, detail="缺少签名参数")

    # 2. 读取请求体
    body = await request.body()

    # 3. 签名验证
    if not _adapter.verify_signature(msg_signature, timestamp, nonce, body):
        raise HTTPException(status_code=403, detail="签名验证失败")

    # 4. 解析XML获取加密消息
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(body.decode("utf-8"))
        encrypt = root.find("Encrypt")
        if encrypt is None or not encrypt.text:
            raise HTTPException(status_code=400, detail="缺少加密消息")
    except ET.ParseError:
        raise HTTPException(status_code=400, detail="XML解析失败")

    # 5. AES解密
    try:
        decrypted_xml = _adapter.decrypt_message(encrypt.text)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"解密失败: {str(e)}")

    # 6. 解析消息
    wechat_message = _adapter.parse_message(decrypted_xml)

    # 7. 群聊@检测
    if wechat_message.is_group_chat:
        if not _adapter.is_bot_mentioned(wechat_message):
            # 不包含@机器人，直接返回success不处理
            return PlainTextResponse("success")

    # 8. 启动异步处理
    processor = get_processor()
    processor.process_async(wechat_message)

    # 9. 立即返回success（企微要求5秒内响应）
    return PlainTextResponse("success")
