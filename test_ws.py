"""测试WebSocket连接"""
import asyncio
import websockets

async def test_connection():
    url = "wss://qyapi.weixin.qq.com/aibot/subscribe"
    print(f"正在连接: {url}")
    try:
        async with asyncio.timeout(15):
            ws = await websockets.connect(url)
            print("✅ WebSocket连接成功!")
            await ws.close()
            return True
    except asyncio.TimeoutError:
        print("❌ 连接超时（15秒）")
        return False
    except Exception as e:
        print(f"❌ 连接失败: {type(e).__name__}: {e}")
        return False

if __name__ == "__main__":
    asyncio.run(test_connection())
