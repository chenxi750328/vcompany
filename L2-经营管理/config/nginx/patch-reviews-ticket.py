import pathlib, shutil, subprocess, sys, time

P = pathlib.Path("/etc/nginx/sites-enabled/jianghu-auth.conf")
s = P.read_text(encoding="utf-8")

if "_reviews_auth_check" in s:
    print("SKIP: already patched")
    sys.exit(0)

snippet = '''    # 2026-12-04 评审台免密票（总裁：手机点链接不要再输账号密码）
    location = /reviews/go {
        auth_basic off;
        proxy_pass         http://127.0.0.1:13082/go;
        proxy_set_header   Host $host;
        proxy_set_header   X-Real-IP $remote_addr;
        proxy_connect_timeout 10s;
        proxy_read_timeout  30s;
    }
    # 票 → 8300 验签；票无效(401) 退回 DSH 会话校验，保持原行为
    location = /_reviews_auth_check {
        internal;
        proxy_pass         http://127.0.0.1:13082/__auth_check;
        proxy_pass_request_body off;
        proxy_set_header   Content-Length "";
        proxy_set_header   Cookie $http_cookie;
        proxy_connect_timeout 5s;
        proxy_read_timeout  10s;
        error_page 401 = /_dsh_auth_check;   # 票无效 ⇒ 退回原有 DSH 会话校验（不重复定义）
    }
'''

marker = "    location /reviews/ {"
n = s.count(marker)
assert n >= 1, "no reviews location"

# 只在含 DSH 校验的 server 块里换 auth_request；其它块不动
out = []
patched_blocks = 0
i = 0
while True:
    j = s.find(marker, i)
    if j < 0:
        out.append(s[i:])
        break
    head, rest = s[i:j], s[j:]
    out.append(head)
    out.append(snippet)
    # 在该 location 块内替换 auth_request 指向
    end = rest.find("\n    }", 0)
    block = rest[:end]
    if "auth_request /_dsh_auth_check;" in block:
        block = block.replace("auth_request /_dsh_auth_check;", "auth_request /_reviews_auth_check;")
        patched_blocks += 1
    out.append(block)
    i = j + len(block)
    snippet = ""   # 每个 server 块只插一次的位置声明（重复会 duplicate）

s2 = "".join(out)
print("reviews blocks:", n, "| auth_request 换向:", patched_blocks)
assert patched_blocks >= 1, "没有块含 DSH 校验，不按预期"

bak = pathlib.Path("/etc/nginx/backups/jianghu-auth.conf.bak-reviews-ticket-%s" % time.strftime("%Y%m%d-%H%M%S"))
shutil.copy2(P, bak)
P.write_text(s2, encoding="utf-8")
print("backup:", bak)

r = subprocess.run(["nginx", "-t"], capture_output=True, text=True)
print("nginx -t rc=%d\n%s%s" % (r.returncode, r.stdout, r.stderr))
if r.returncode != 0:
    shutil.copy2(bak, P)
    print("ROLLBACK: config restored")
    sys.exit(1)
subprocess.run(["systemctl", "reload", "nginx"], check=True)
print("reloaded")
