import json
import os

path = '/home/ubuntu/arenax_p4/server/users.json'
with open(path, 'r', encoding='utf-8') as f:
    data = json.load(f)

# Use test1 salt & hash so password is known: 123456
salt = 'dd794d1f368aa0790468eafe1d4d11ab'
p_hash = 'e32c8bb06b9815b087e99aaa3840426b1aec0587892e6b687b0cd888fbc723f7'

for uname, av in [('test1', '🐯'), ('testB2026', '🦊')]:
    u = data['users'].setdefault(uname, {})
    u['username'] = uname
    u['password_hash'] = p_hash
    u['salt'] = salt
    u['avatar'] = av
    u['role'] = 'player'
    u['friends'] = {}
    u['pending_friend_requests'] = []
    u['sent_friend_requests'] = []
    u['blacklist'] = []
    u.setdefault('privacy', {
        'profile_scope': 'public',
        'show_friends': True,
        'show_stats': True,
        'allow_stranger_chat': True
    })

with open(path, 'w', encoding='utf-8') as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

print('Updated test1 and testB2026 successfully!')
