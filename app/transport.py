"""上游 HTTP 传输：多地址竞速 + 阶段计时 + 连接复用。

为什么有这一层（2026-12-13 移植自 `~/.claude/toolkit/od_think_proxy.py` 的
`_connect_first`）：

  httpcore 的 `SyncBackend.connect_tcp` 走 `socket.create_connection`，它按
  `getaddrinfo` 结果**顺序**逐个地址尝试，每个地址都要吃满超时才会试下一个。
  odproxy 2026-12-07 对 amr-link.open-design.ai 的 8 次实测：
  12.3 / 1.2 / 7.2 / 3.2 / 2.3 / 2.2 / 12.3 / 12.3 秒——吃到黑洞地址的那几次
  每次都要等满超时；同一时刻 curl（happy eyeballs）全程 < 0.3s。于是同一个
  上游，curl 好好的，程序里却「连接超时」。

  这里的做法与 odproxy 一致：每个解析出的地址一个线程，第一个**连上且 TLS
  握手完成**的赢，输家关掉；整场竞速受 connect 超时约束，一个黑洞地址最多
  花一次超时，而不是乘上地址个数。TLS 也放进竞速里，因为「TCP 通了但
  ClientHello 没人应答」是同一类黑洞。

另外两件事，都是「首字慢」的直接度量与控制：

  - 计时：resolve / tcp / tls 分别记到线程本地，供账本区分「连接慢」与
    「模型生成慢」。不分开的话，latency_ms 一个数字永远说不清是哪一段。
  - 复用：llm.py 原先每次调用新建 httpx.Client，每次重做 TCP+TLS。本机实测
    `/v1/models` 新建中位 1.31s vs 复用 0.66s（n=6+6）。客户端按
    (base_url, proxy) 缓存，空闲连接留 60s；httpcore 会在取用前用
    `is_readable` 剔除服务端已关闭的空闲连接。
"""

from __future__ import annotations

import select
import socket
import ssl
import threading
import time

import httpcore
import httpx

# 整场竞速的兜底时长。httpcore 总会把 connect 超时传进来（llm.py 里是 15s），
# 这个值只在调用方没给超时时用，与 odproxy 的 CONNECT_RACE_TIMEOUT 对齐。
DEFAULT_RACE_TIMEOUT = 10.0

# ── 阶段计时（线程本地）───────────────────────────────────────────────
#
# httpcore 在调用方线程里做 connect/TLS，所以线程本地就够：一次请求的
# 「解析/建连/握手」三段耗时互不串台。连接复用时不会有这三段（没建连），
# 读出来是空字典——「复用了」本身也是一个有用的信号。

_local = threading.local()


def _record(**kw) -> None:
    data = getattr(_local, "timing", None)
    if data is None:
        data = {}
        _local.timing = data
    data.update(kw)


def pop_timing() -> dict:
    """取走本线程最近一次连接的阶段耗时，并清空。

    llm.py 在每次请求前清空、请求后读取，所以同一个值不会被下一次请求误用。
    """
    data = getattr(_local, "timing", None) or {}
    _local.timing = {}
    return data


# ── 竞速 ──────────────────────────────────────────────────────────────


def _connect_one(addr, timeout: float | None, local_address: str | None) -> socket.socket:
    """按一条 getaddrinfo 结果建 TCP 连接。失败时抛原始异常（由 _race 归类）。"""
    family, socktype, proto, _canon, sockaddr = addr
    sock = socket.socket(family, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        if local_address:
            sock.bind((local_address, 0))
        sock.connect(sockaddr)
    except BaseException:
        sock.close()
        raise
    return sock


def _race_error(errors: list[tuple[object, BaseException]], timeout: float | None) -> BaseException:
    """把各地址的失败归纳成一个 httpcore 异常。

    超时优先：全是「连不上」的时候，超时说明更可能是黑洞而不是端口关闭，
    这正是我们想让人看见的那一种。httpcore 只对 ConnectError/ConnectTimeout
    做重试，所以两个都必须映射成它认识的类型。
    """
    for _addr, exc in errors:
        if isinstance(exc, (socket.timeout, TimeoutError)):
            return httpcore.ConnectTimeout(
                f"所有地址在 {timeout}s 内都没连上（最后一次超时：{exc!r}）"
            )
    first = errors[0][1] if errors else OSError("no address")
    return httpcore.ConnectError(f"所有地址都连不上：{first!r}")


def _race(addresses, timeout: float | None, connector):
    """所有地址并行发起连接，第一个成功的赢，输家全部关闭。

    返回 (sock, addr)。`connector(addr) -> socket` 是给测试留的注入点：
    单元测试可以用假 connector 模拟「一个地址黑洞、一个地址秒连」，
    不必在操作系统里真的造一个黑洞地址。
    """
    timeout = DEFAULT_RACE_TIMEOUT if timeout is None else timeout
    errors: list[tuple[object, BaseException]] = []
    got: list[tuple[socket.socket, object]] = []
    lock = threading.Lock()
    done = threading.Event()
    cancelled = threading.Event()
    settled = 0

    def one(addr) -> None:
        nonlocal settled
        try:
            sock = connector(addr)
        except BaseException as exc:  # noqa: BLE001 —— 每个地址的失败都要收着
            with lock:
                errors.append((addr, exc))
                settled += 1
                # **全部地址都失败了就立刻收场**：连接被拒、DNS 给了个坏地址这类
                # 情况本来就该秒失败，等满整个竞速超时只是把「快失败」拖成 15 秒。
                if settled >= len(addresses) and not got:
                    done.set()
            return
        with lock:
            if got or cancelled.is_set():
                # 已经有人赢了，或者整场竞速已经放弃：这条是多余连接，关掉。
                try:
                    sock.close()
                except OSError:
                    pass
                return
            got.append((sock, addr))
            done.set()

    threads = [
        threading.Thread(target=one, args=(addr,), daemon=True) for addr in addresses
    ]
    for t in threads:
        t.start()
    done.wait(timeout)
    if not got:
        cancelled.set()
        raise _race_error(errors, timeout)
    return got[0]


class _SocketStream(httpcore.NetworkStream):
    """把一条裸 socket 包成 httpcore 期望的 NetworkStream。

    不直接用 `httpcore._backends.sync.SyncStream`：那是私有模块，而
    requirements 只钉了 `httpx>=0.27`，私有布局随时会变。这里只复刻
    read/write/close 与异常映射这几个必须的语义。
    """

    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        try:
            self._sock.settimeout(timeout)
            return self._sock.recv(max_bytes)
        except socket.timeout as exc:
            raise httpcore.ReadTimeout(repr(exc)) from exc
        except OSError as exc:
            raise httpcore.ReadError(repr(exc)) from exc

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        if not buffer:
            return
        rest = buffer
        try:
            while rest:
                self._sock.settimeout(timeout)
                rest = rest[self._sock.send(rest):]
        except socket.timeout as exc:
            raise httpcore.WriteTimeout(repr(exc)) from exc
        except OSError as exc:
            raise httpcore.WriteError(repr(exc)) from exc

    def close(self) -> None:
        self._sock.close()

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        # TLS-in-TLS 这条路径本项目用不到（不在代理里再走 HTTPS 到同一 origin
        # 的 TLS 套 TLS 场景）；真走到了就明确失败，而不是悄悄降级成明文。
        raise httpcore.ConnectError("TLS-on-TLS is not supported by this backend")

    def get_extra_info(self, info: str):
        if info == "socket":
            return self._sock
        if info == "ssl_object" and isinstance(self._sock, ssl.SSLSocket):
            return self._sock._sslobj
        if info == "client_addr":
            return self._sock.getsockname()
        if info == "server_addr":
            return self._sock.getpeername()
        if info == "is_readable":
            return _is_readable(self._sock)
        return None


def _is_readable(sock: socket.socket) -> bool:
    """httpcore 用这个判断空闲连接是不是已被服务端关掉。"""
    try:
        readable, _, _ = select.select([sock], [], [], 0)
        return bool(readable)
    except OSError:
        return False


class RacingStream(httpcore.NetworkStream):
    """竞速赢下来的 TCP 连接；TLS 握手时再按地址竞速一次。"""

    def __init__(self, sock, host, port, addresses, local_address=None) -> None:
        self._sock = sock
        self._host = host
        self._port = port
        self._addresses = addresses
        self._local_address = local_address

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return _SocketStream(self._sock).read(max_bytes, timeout)

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        return _SocketStream(self._sock).write(buffer, timeout)

    def close(self) -> None:
        self._sock.close()

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        host = server_hostname or self._host
        started = time.perf_counter()
        # 快路径：这条 TCP 是竞速赢家，直接在上面握手，不重连。
        self._sock.settimeout(timeout)
        try:
            sock = ssl_context.wrap_socket(self._sock, server_hostname=host)
        except (ssl.SSLError, socket.timeout, OSError):
            # 慢路径：这个地址握手不通（典型是 TCP 通了但 ClientHello 无人应答），
            # 换地址连 TCP+TLS 一起重来。原 socket 状态已不可信，先关掉。
            try:
                self._sock.close()
            except OSError:
                pass

            def one(addr):
                s = _connect_one(addr, timeout, self._local_address)
                try:
                    return ssl_context.wrap_socket(s, server_hostname=host)
                except BaseException:
                    s.close()
                    raise

            try:
                sock, _addr = _race(self._addresses, timeout, one)
            except BaseException:
                _record(tls_ms=int((time.perf_counter() - started) * 1000))
                raise
        _record(tls_ms=int((time.perf_counter() - started) * 1000))
        return _SocketStream(sock)

    def get_extra_info(self, info: str):
        if info == "socket":
            return self._sock
        if info == "client_addr":
            return self._sock.getsockname()
        if info == "server_addr":
            return self._sock.getpeername()
        if info == "is_readable":
            return _is_readable(self._sock)
        return None


class RacingBackend(httpcore.SyncBackend):
    """同步 backend：把「逐个地址串行试」换成「并行竞速」。

    只覆盖 connect_tcp；Unix socket 沿用 httpcore 的实现（不涉及多地址）。
    """

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options=None,
    ) -> RacingStream:
        started = time.perf_counter()
        try:
            infos = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
        except OSError as exc:
            _record(resolve_ms=int((time.perf_counter() - started) * 1000))
            raise httpcore.ConnectError(f"DNS 解析失败：{exc!r}") from exc
        resolve_ms = int((time.perf_counter() - started) * 1000)
        # 确定性顺序，v4 优先：双 A 记录的中转不该每次碰巧被解析器顺序决定胜负。
        infos.sort(key=lambda item: item[0] != socket.AF_INET)

        tcp_started = time.perf_counter()
        try:
            sock, _addr = _race(
                infos,
                timeout,
                lambda addr: _connect_one(addr, timeout, local_address),
            )
        except BaseException:
            # 失败也要留时间：连接失败正是最需要「慢在哪一段」的场景。
            _record(
                resolve_ms=resolve_ms,
                connect_ms=int((time.perf_counter() - tcp_started) * 1000),
            )
            raise
        connect_ms = int((time.perf_counter() - tcp_started) * 1000)
        try:
            for option in socket_options or ():  # pragma: no cover —— 调用方没传
                sock.setsockopt(*option)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            sock.close()
            raise
        _record(resolve_ms=resolve_ms, connect_ms=connect_ms)
        return RacingStream(sock, host, port, infos, local_address or None)


# ── 客户端缓存 ────────────────────────────────────────────────────────
#
# 复用连接是本机实测出来的收益（1.31s → 0.66s 中位）。客户端按
# (base_url, proxy) 缓存，超时逐请求传，所以不同任务共用同一个池子。

_clients: dict[tuple[str, str], httpx.Client] = {}
_clients_lock = threading.Lock()


def _build_client(proxy: str | None) -> httpx.Client:
    class _Transport(httpx.HTTPTransport):
        def __init__(self) -> None:
            super().__init__(
                proxy=proxy,
                # 不在这里重试：竞速 backend 已经把所有地址并行试过一遍，
                # httpcore 再来一遍会把「黑洞地址」的代价翻倍；重试统一放在
                # llm.py（那里要记账、要区分读超时）。
                retries=0,
                limits=httpx.Limits(
                    max_connections=8,
                    max_keepalive_connections=4,
                    keepalive_expiry=60.0,
                ),
            )
            pool = getattr(self, "_pool", None)
            # 走代理时 pool 是 HTTPProxy/SOCKSProxy：出口只有一个本地地址，
            # 竞速无处可赛，保持 httpx 默认 backend（也避免碰代理的私有构造）。
            if isinstance(pool, httpcore.ConnectionPool):
                pool._network_backend = RacingBackend()

    return httpx.Client(transport=_Transport(), timeout=httpx.Timeout(120.0, connect=15.0))


def client_for(base_url: str, proxy: str | None) -> httpx.Client:
    key = (base_url, proxy or "")
    with _clients_lock:
        client = _clients.get(key)
        if client is None:
            client = _build_client(proxy or None)
            _clients[key] = client
        return client
