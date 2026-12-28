import os, sys, json
with open(os.environ['AG_CHAT_MARK'], 'a') as f:
    f.write(json.dumps(sys.argv[1:], ensure_ascii=False) + '\n')
if '--resolve' in sys.argv:
    print(json.dumps({'ok': True, 'session': 'session-fake', 'name': 'chenfangse'}))
else:
    print(json.dumps({'ok': True, 'code': 0, 'session': 'session-fake', 'turn': 1}))
