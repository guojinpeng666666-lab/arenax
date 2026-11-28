"""
ArenaX 好友请求全链路端到端在线验证脚本
针对远程真实服务器 (oracle-osaka / 127.0.0.1:8888 & 127.0.0.1:8040)
全面测试：
1. A (test1) 与 B (testB2026) 登录认证
2. A 端通过搜索接口检索 B (核验 target/username 参数与响应结构)
3. A 端发起好友申请 -> 校验成功返回 "好友申请已发送"
4. 防重复机制 -> 校验 A 再次申请被拦截并提示 "已发送过申请"
5. B 端待处理列表 -> 校验实时收到通知，拉取待处理申请列表成功展示 A
6. B 端同意申请 -> 校验双向建立好友关系
7. 双方好友列表与在线状态 -> 校验 A/B 好友列表互显且在线状态为 online
8. 已是好友拦截 -> 校验再次添加提示 "对方已经是你的好友"
"""

import asyncio
import json
import urllib.request
import urllib.parse
from client.client import ChatClient
from protocol.messages import Message, MessageType

async def run_live_verification(host="127.0.0.1", tcp_port=8888, web_port=8040):
    print("=" * 70)
    print("🚀 开始执行 ArenaX 好友请求全链路现场验收验证...")
    print(f"目标节点: TCP {host}:{tcp_port} | Web Gateway: {host}:{web_port}")
    print("=" * 70)

    # 1. 验证 Web Gateway REST 接口 (搜索玩家)
    print("\n[Step 1] 测试前端搜索接口: GET /api/user/profile?target=testB2026")
    url = f"http://{host}:{web_port}/api/user/profile?target=testB2026"
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req) as resp:
        body = json.loads(resp.read().decode('utf-8'))
        assert body["success"] is True
        prof = body.get("profile", body)
        assert prof["username"] == "testB2026"
        print(f"  ✓ 搜索成功！获取到用户: {prof['username']}, 头像: {prof.get('avatar')}, 角色: {prof.get('role')}")

    # 2. 建立两路 TCP/WebSocket 原生客户端长连接
    print("\n[Step 2] 启动两路长连接: 账号 A (test1) 与 账号 B (testB2026)")
    client_a = ChatClient(host=host, port=tcp_port)
    client_b = ChatClient(host=host, port=tcp_port)
    await client_a.connect()
    await client_b.connect()

    b_notify_queue = asyncio.Queue()
    a_notify_queue = asyncio.Queue()
    client_b.add_listener(MessageType.FRIEND_REQUEST_NOTIFY, lambda m: b_notify_queue.put_nowait(m))
    client_a.add_listener(MessageType.FRIEND_RESPOND_RESP, lambda m: a_notify_queue.put_nowait(m))

    try:
        resp_a = await client_a.login("test1", "123456")
        assert "session_id" in resp_a
        print(f"  ✓ 账号 A (test1) 成功登录，Session: {resp_a['session_id'][:8]}...")

        resp_b = await client_b.login("testB2026", "123456")
        assert "session_id" in resp_b
        print(f"  ✓ 账号 B (testB2026) 成功登录，Session: {resp_b['session_id'][:8]}...")

        # 3. 账号 A 向 B 发起好友申请
        print("\n[Step 3] 账号 A (test1) 发起好友申请 -> 账号 B (testB2026)")
        req_msg = Message(
            msg_type=MessageType.FRIEND_REQUEST,
            data={"target_username": "testB2026", "verify_msg": "交个朋友，一起开黑答题吧！"}
        )
        req_resp = await client_a.send_request(req_msg)
        print(f"  A 端响应类型: {req_resp.msg_type}")
        print(f"  A 端返回数据: {req_resp.data}")
        assert req_resp.msg_type == MessageType.FRIEND_REQUEST_RESP
        assert req_resp.data.get("success") is True
        assert "好友申请已发送" in req_resp.data.get("message", "")
        print("  ✓ [修复要求1已满足] 点击添加后明确反馈:「好友申请已发送」")

        # 4. 防重复测试: 账号 A 再次向 B 发送好友申请
        print("\n[Step 4] 防重复机制校验: 账号 A 再次发送好友申请")
        dup_resp = await client_a.send_request(Message(
            msg_type=MessageType.FRIEND_REQUEST,
            data={"target_username": "testB2026", "verify_msg": "重复申请测试"}
        ))
        print(f"  A 端防重拦截响应类型: {dup_resp.msg_type}")
        print(f"  A 端防重拦截信息: {dup_resp.data.get('message')}")
        assert dup_resp.msg_type == MessageType.ERROR
        assert "已发送过申请" in dup_resp.data.get("message", "")
        print("  ✓ [修复要求3已满足] 重复发送成功拦截并提示:「已发送过申请」")

        # 5. 校验账号 B 端实时通知与待处理申请拉取
        print("\n[Step 5] 账号 B 检查实时通知与待处理列表")
        b_notif = await asyncio.wait_for(b_notify_queue.get(), timeout=3.0)
        print(f"  B 端实时收到推送: 来自 [{b_notif.data.get('from_username')}]，附言: \"{b_notif.data.get('verify_msg')}\"")
        assert b_notif.data.get("from_username") == "test1"

        b_overview = await client_b.send_request(Message(msg_type=MessageType.FRIEND_LIST, data={}))
        pending = b_overview.data.get("pending_requests", [])
        print(f"  B 端拉取到待处理申请数量: {len(pending)}")
        assert len(pending) >= 1
        matched_req = next((r for r in pending if (r.get("from_username") or r.get("from_user")) == "test1"), None)
        assert matched_req is not None
        print(f"  待处理申请详情: from={matched_req.get('from_username')}, avatar={matched_req.get('avatar')}, msg={matched_req.get('verify_msg')}")
        print("  ✓ [排查点2与3已满足] B 端登录/打开好友面板均能稳定拉取待处理申请与红点")

        # 6. 账号 B 同意好友申请
        print("\n[Step 6] 账号 B (testB2026) 点击「同意」好友申请")
        respond_resp = await client_b.send_request(Message(
            msg_type=MessageType.FRIEND_RESPOND,
            data={"from_username": "test1", "action": "agree"}
        ))
        assert respond_resp.msg_type == MessageType.FRIEND_RESPOND_RESP
        assert respond_resp.data.get("success") is True
        print(f"  B 端同意响应: {respond_resp.data.get('message')}")

        # 校验 A 端实时收到通过同步
        a_accept_notif = await asyncio.wait_for(a_notify_queue.get(), timeout=3.0)
        print(f"  A 端实时收到好友同意广播: {a_accept_notif.data.get('message')}")

        # 7. 校验双方好友列表互显且在线状态正确
        print("\n[Step 7] 双方好友列表与在线状态互相核验")
        overview_a = await client_a.send_request(Message(msg_type=MessageType.FRIEND_LIST, data={}))
        friends_of_a = overview_a.data.get("friends", [])
        b_in_a = next((f for f in friends_of_a if f.get("username") == "testB2026"), None)
        assert b_in_a is not None
        print(f"  A 的好友列表中出现 B: username={b_in_a['username']}, online_status={b_in_a['online_status']}")
        assert b_in_a["online_status"] == "online"

        overview_b = await client_b.send_request(Message(msg_type=MessageType.FRIEND_LIST, data={}))
        friends_of_b = overview_b.data.get("friends", [])
        a_in_b = next((f for f in friends_of_b if f.get("username") == "test1"), None)
        assert a_in_b is not None
        print(f"  B 的好友列表中出现 A: username={a_in_b['username']}, online_status={a_in_b['online_status']}")
        assert a_in_b["online_status"] == "online"
        print("  ✓ [修复要求2已满足] 同意后双方好友列表立即互相出现，在线状态正确为 online！")

        # 8. 校验已是好友再次添加的防重复提示
        print("\n[Step 8] 已是好友再次尝试添加校验")
        already_friend_resp = await client_a.send_request(Message(
            msg_type=MessageType.FRIEND_REQUEST,
            data={"target_username": "testB2026"}
        ))
        print(f"  再次添加返回信息: {already_friend_resp.data.get('message')}")
        assert already_friend_resp.msg_type == MessageType.ERROR
        assert "对方已经是你的好友" in already_friend_resp.data.get("message", "")
        print("  ✓ [修复要求3已满足] 已是好友再点添加成功拦截并提示:「对方已经是你的好友」")

        print("\n" + "=" * 70)
        print("🎉 全部 8 项链路与防重复验收测试 100% 顺利通过！")
        print("=" * 70)

    finally:
        await client_a.disconnect()
        await client_b.disconnect()

if __name__ == "__main__":
    asyncio.run(run_live_verification())
