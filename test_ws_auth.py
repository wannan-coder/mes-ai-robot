"""测试WebSocket连接（带认证）"""
import asyncio
import hashlib
import time
import websockets

async def test_connection():
    # 认证参数（从环境变量读取）
    import os
    bot_id = os.getenv("WECHAT_BOT_ID", "aibQ5Q0TF5CRHEyKBu_HntZB3FDQl5FnP8G")
    bot_secret = os.getenv("WECHAT_BOT_SECRET", "LfqmjlWOOWN2lmqAOMtnqlPDo6yao6poPBN9FlaJCdZ")

    # 生成签名
    timestamp = str(int(time.time()))
    nonce = hashlib.md5(timestamp.encode()).hexdigest()[:16]
    sign_str = f"{bot_id}{timestamp}{nonce}{bot_secret}"
    signature = hashlib.sha256(sign_str.encode()).hexdigest()

    # 构建URL
    url = f"wss://qyapi.weixin.qq.com/aibot/subscribe?bot_id={bot_id}&timestamp={timestamp}&nonce={nonce}&signature={signature}"

    print(f"正在连接: wss://qyapi.weixin.qq.com/aibot/subscribe")
    print(f"认证参数: bot_id={bot_id[:20]}..., timestamp={timestamp}, nonce={nonce}")
    print(f"签名: {signature[:40]}...")

    try:
        async with asyncio.timeout(30):
            ws = await websockets.connect(url)
            print("WebSocket连接成功!")

            # 等待接收消息
            try:
                async with asyncio.timeout(10):
                    msg = await ws.recv()
                    print(f"收到消息: {msg[:200]}")
            except asyncio.TimeoutError:
                print("等待消息超时（10秒）")

            await ws.close()
            print("连接已关闭")
            return True

    except asyncio.TimeoutError:
        print("连接超时（30秒）")
        return False
    except websockets.exceptions.InvalidStatus as e:
        print(f"服务器拒绝连接: {e}")
        print("可能原因：认证参数无效或Bot未激活")
        return False
    except Exception as e:
        print(f"连接失败: {type(e).__name__}: {e}")
        return False

if __name__ == "__main__":
    asyncio.run(test_connection())
