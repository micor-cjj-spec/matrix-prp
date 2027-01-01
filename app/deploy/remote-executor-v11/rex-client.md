# 远程沙箱客户端（rex_client.py）

把一份脚本加密发到 Issue #506，等 GitHub Actions 转给服务器沙箱执行，再取回结果并验签。
它复用 `protocol.py`，两端校验规则相同。它不会打开任何开关，也不会修改仓库变量。

只做过离线测试，还没有对真实 GitHub 和服务器运行过。

## 准备

1. Linux 或 WSL，Python 3.10 以上，`/usr/bin/openssl` 3.x。
2. 服务器上的两张**公钥**证书，放到 `~/.local/state/prp-rex/certs/`：
   - `/etc/matrix-prp-remote-executor-v11/recipient.crt`
   - `/etc/matrix-prp-remote-executor-v11/signer.crt`

   只复制 `.crt`，不要碰 `.key`。然后运行 `python3 rex_client.py certs`，把显示的指纹和服务器上
   `openssl x509 -noout -fingerprint -sha256 -in <证书>` 的结果逐字核对。
3. 仓库所有者的 GitHub 令牌，放在环境变量 `PRP_REX_TOKEN`。用细粒度令牌，只授权本仓库：
   Issues 读写；可选 Variables 只读（发送前确认通道已打开）、Actions 只读（失败时显示运行状态）。

通道打开期间，持有这个令牌就能以所有者身份提交任务。请设短有效期，用完撤销。

## 使用

```sh
python3 rex_client.py plan job.sh                     # 看清内容，拿到批准码；不联网
python3 rex_client.py run --approve <批准码> job.sh    # 提交、等待、取结果
python3 rex_client.py fetch <任务编号>                 # 中断或超时后继续取，不会重新提交
```

传参数写在 `--` 后面：`plan job.sh -- --name value`。附带文件用 `--file data.txt`。
选项要写在脚本名前面。`plan` 和 `run` 的脚本、参数、时限必须完全相同，否则批准码对不上。

批准码绑定的是内容，不能证明是谁批准的。给 AI 使用时，应由本人看过 `plan` 的输出再给出批准码。

没有令牌、由别的工具（例如 ChatGPT 的 GitHub 连接器）发评论时：

```sh
python3 rex_client.py prepare --approve <批准码> job.sh > comment.txt   # 5 分钟内发到 #506，只发一次
python3 rex_client.py open <任务编号> reply.txt                         # 打开收件回执
python3 rex_client.py query <任务编号> > comment.txt                    # 再发一条，取结果
python3 rex_client.py open <任务编号> reply.txt
```

回执超过 5 分钟才打开时，加 `--commented-at 2027-01-01T08:00:00Z`，填那条评论的发布时间（UTC）。

## 退出码

| 码 | 含义 | 该怎么做 |
| --- | --- | --- |
| 0 | 执行成功 | |
| 1 | 脚本失败，或任务过期未执行 | 看输出 |
| 2 | 已拒绝，没有发送任何内容 | 按提示修正 |
| 3 | 结果不明 | **不要重新提交**，用 `fetch` |
| 4 | 还没有最终结果 | 稍后 `fetch` |
| 5 | 服务器无法确认执行结果 | 人工核对，在此之前后续任务都不会执行 |

## 限制

- 文件合计 8 KiB，脚本最长 115 秒，stdout 和 stderr 各返回前 1000 字节。
- 沙箱不能联网，看不到宿主机文件，不能管理服务器。
- 客户端默认加一个 `_prp_guard.sh`，在沙箱超时前 5 秒结束脚本。沙箱自己超时会让任务进入
  `RECONCILE_REQUIRED`，并挡住后面所有任务。不建议使用 `--no-guard`。
- 服务器永久保留每条请求，上限 1024 条；每个任务至少用 2 条。客户端每次最多查询 3 次。
- 24 小时内最多保留 32 个任务。

## 测试

```sh
python3 -m unittest discover -s app/deploy/remote-executor-v11 -p 'test_rex_client.py'
```

服务器一侧用的是项目真实的转发、接收、账本、CMS 和 `run_sandbox` 代码，只有 GitHub 由本机模拟。
设置 `PRP_REX_TEST_ROOTFS` 为最小系统目录（含空的 `/input`）后，脚本会在真实 Bubblewrap 沙箱中执行。
没有覆盖：真实 GitHub、SSH 连接、systemd 调度器和服务器上的账号隔离。
