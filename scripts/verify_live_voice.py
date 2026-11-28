import asyncio
import json
import sys
import websockets

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

async def test_live_voice():
    uri = "wss://guojinpeng.dev/ws"
    print(f"Connecting to live production WebSocket: {uri}...")
    async with websockets.connect(uri) as ws:
        # 1. Login
        login_req = {
            "type": "LOGIN",
            "req_id": "test_req_login",
            "data": {"username": "VoiceTester"}
        }
        await ws.send(json.dumps(login_req))
        resp = json.loads(await ws.recv())
        print("Login resp:", resp.get("type"), resp.get("data", {}).get("username"))
        assert resp.get("type") == "LOGIN_RESP"

        # 2. Create room
        create_room_req = {
            "type": "CREATE_ROOM",
            "req_id": "test_req_create_room",
            "data": {
                "name": "Live Discord Voice Room",
                "room_id": "voice_test_room",
                "max_players": 8,
                "role": "player"
            }
        }
        await ws.send(json.dumps(create_room_req))
        resp = json.loads(await ws.recv())
        print("Create room resp:", resp.get("type"), resp.get("data", {}).get("room_id") or resp.get("data", {}).get("room", {}).get("room_id"))

        # 3. Join Voice Channel
        join_voice_req = {
            "type": "VOICE_JOIN",
            "req_id": "test_req_voice_join",
            "data": {"room_id": "voice_test_room"}
        }
        await ws.send(json.dumps(join_voice_req))
        resp = json.loads(await ws.recv())
        print("Voice join resp:", resp.get("type"), resp.get("data"))
        assert resp.get("type") == "VOICE_JOIN_RESP"
        assert resp.get("data", {}).get("room_id") == "voice_test_room"
        assert resp.get("data", {}).get("count") == 1

        # 4. Broadcast Voice State (Speaking & Mute)
        state_req = {
            "type": "VOICE_STATE",
            "req_id": "test_req_voice_state",
            "data": {
                "room_id": "voice_test_room",
                "is_speaking": True,
                "is_muted": False,
                "is_deafened": False
            }
        }
        await ws.send(json.dumps(state_req))
        print("Voice state sent successfully!")

        # 5. Leave Voice Channel
        leave_voice_req = {
            "type": "VOICE_LEAVE",
            "req_id": "test_req_voice_leave",
            "data": {"room_id": "voice_test_room"}
        }
        await ws.send(json.dumps(leave_voice_req))
        resp = json.loads(await ws.recv())
        print("Voice leave resp:", resp.get("type"), resp.get("data"))
        assert resp.get("type") == "VOICE_LEAVE_RESP"
        assert resp.get("data", {}).get("status") == "left"

        print("All live voice WebSocket tests succeeded on Osaka production server!")

if __name__ == "__main__":
    asyncio.run(test_live_voice())
